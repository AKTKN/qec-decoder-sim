"""Execute deterministic shot ranges through a bounded serial or spawn runtime."""

from __future__ import annotations

import multiprocessing as mp
import os
import signal
import sys
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from time import perf_counter

import psutil
from threadpoolctl import threadpool_limits

from ..models import DecoderDescriptor
from ..serial import PointExecutor, PointPlan, TaskResult
from .resources import RuntimePlan
from .tuning import MicrobatchCalibrator, TaskSizer

ShotRange = tuple[int, int, tuple[str, ...]]
_EventSink = Callable[[dict[str, object]], None]
_ResultSink = Callable[[TaskResult], None]


@dataclass(frozen=True, slots=True)
class _Work:
    start: int
    stop: int
    case_ids: tuple[str, ...]
    microbatch: dict[str, int]
    reserved_bytes: int

    @property
    def count(self) -> int:
        return self.stop - self.start


@dataclass(frozen=True, slots=True)
class _Report:
    result: TaskResult
    setup_seconds: float
    elapsed_seconds: float
    pid: int
    peak_rss_bytes: int
    cache_bytes: int


def _peak_rss_bytes() -> int:
    try:
        import resource
    except ImportError:
        memory = psutil.Process().memory_info()
        return int(getattr(memory, "peak_wset", memory.rss))
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


class _Worker:
    def __init__(
        self,
        plan: PointPlan,
        parent_sample_set: str,
        cache_bytes: int,
        expected_descriptors: dict[str, DecoderDescriptor] | None,
    ) -> None:
        if plan.sample_set_id != parent_sample_set:
            raise RuntimeError("worker sampling identity differs from the coordinator")
        self._plan = plan
        self._cache_bytes = cache_bytes
        self._expected_descriptors = expected_descriptors
        self._executor: PointExecutor | None = None

    def evaluate(self, work: _Work) -> _Report:
        setup_seconds = 0.0
        if self._executor is None:
            before_setup = perf_counter()
            self._executor = PointExecutor(
                self._plan,
                cache_bytes=self._cache_bytes,
                expected_descriptors=self._expected_descriptors,
            )
            setup_seconds = perf_counter() - before_setup
        start = perf_counter()
        result = self._executor.evaluate(
            work.start, work.stop, case_ids=work.case_ids, microbatch_shots=work.microbatch
        )
        return _Report(
            result,
            setup_seconds,
            perf_counter() - start,
            os.getpid(),
            _peak_rss_bytes(),
            self._executor.sampler.cached_bytes,
        )


_WORKER: _Worker | None = None
_THREAD_LIMIT: threadpool_limits | None = None


def _initialize_worker(
    plan: PointPlan,
    parent_sample_set: str,
    cache_bytes: int,
    expected_descriptors: dict[str, DecoderDescriptor] | None,
) -> None:
    global _WORKER, _THREAD_LIMIT
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _THREAD_LIMIT = threadpool_limits(limits=1)
    _WORKER = _Worker(plan, parent_sample_set, cache_bytes, expected_descriptors)


def _evaluate_in_worker(work: _Work) -> _Report:
    if _WORKER is None:
        raise RuntimeError("spawn worker was not initialized")
    return _WORKER.evaluate(work)


class _Schedule:
    def __init__(
        self,
        plan: PointPlan,
        policy: RuntimePlan,
        ranges: Iterable[ShotRange],
        consume: _ResultSink,
        on_event: _EventSink | None,
        stop_requested: Callable[[], bool] | None,
    ) -> None:
        self.policy = policy
        self.sample_set_id = plan.sample_set_id
        self._shots = plan.sampling.shots_per_point
        self._block_size = plan.sampling.block_size
        self._ranges = iter(ranges)
        self._active: ShotRange | None = None
        self.retries: deque[_Work] = deque()
        self._sizer = TaskSizer(fixed=policy.task_shots)
        self._calibrators = {
            case_id: MicrobatchCalibrator(sizes)
            for case_id, sizes in policy.microbatch_shots.items()
        }
        if self._calibrators.keys() != {case.id for case in plan.cases}:
            raise ValueError("runtime policy does not cover the prepared decoder cases")
        self._consume = consume
        self._on_event = on_event
        self._stop_requested = stop_requested
        self._stopped = False

    def stopping(self) -> bool:
        if self._stop_requested is not None and self._stop_requested():
            self._stopped = True
        return self._stopped

    def event(self, kind: str, **fields: object) -> None:
        if self._on_event is not None:
            self._on_event({"event": kind, "sample_set_id": self.sample_set_id, **fields})

    def take(self, reserved: int, in_flight: int) -> _Work | None:
        if self.stopping():
            return None
        free = self.policy.result_bytes - reserved
        if self.retries:
            retry = self.retries[0]
            return self.retries.popleft() if retry.reserved_bytes <= free else None

        if self._active is None:
            self._active = next(self._ranges, None)
        if self._active is None:
            return None
        start, stop, cases = self._active
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= self._shots:
            raise ValueError("runtime shot range must be nonempty and within the shot budget")

        capacity = self.policy.result_capacity_shots(cases, free)
        if not capacity:
            if in_flight == 0:
                raise ValueError("result byte budget cannot fit one shot for the requested cases")
            self.event("backpressure", reserved_bytes=reserved, in_flight=in_flight)
            return None

        remaining = stop - start
        calibrating = [
            self._calibrators[case] for case in cases if not self._calibrators[case].complete
        ]
        candidate = max((calibrator.size for calibrator in calibrating), default=0)
        can_calibrate = (
            candidate > 0
            and max(self._block_spans(start, min(stop, start + capacity))) >= candidate
        )
        if can_calibrate and in_flight:
            return None

        if self.policy.task_shots is not None:
            desired = min(remaining, self.policy.task_shots)
            if desired > capacity:
                if in_flight:
                    self.event("backpressure", reserved_bytes=reserved, in_flight=in_flight)
                    return None
                raise ValueError("fixed task size exceeds the available result capacity")
            count = desired
        elif can_calibrate:
            # Exercise a full native batch even on expensive points where the
            # normal time target might shrink the next task below the candidate.
            first_span = self._block_size - start % self._block_size
            calibration_count = candidate if first_span >= candidate else first_span + candidate
            count = min(remaining, capacity, max(16, calibration_count))
        else:
            count = self._sizer.next_shots(
                remaining,
                capacity_shots=capacity,
                available_workers=max(1, self.policy.workers - in_flight),
                case_ids=cases,
            )

        end = start + count
        self._active = (end, stop, cases) if end < stop else None
        return _Work(
            start,
            end,
            cases,
            {case: self._calibrators[case].size for case in cases},
            self.policy.reserved_result_bytes(count, cases),
        )

    def _block_spans(self, start: int, stop: int) -> tuple[int, int]:
        first = min(stop - start, self._block_size - start % self._block_size)
        return first, min(self._block_size, stop - start - first)

    def deliver(self, work: _Work, report: _Report, reserved: int, in_flight: int) -> None:
        result = report.result
        if tuple(batch.decoder_case_id for batch in result.batches) != work.case_ids or any(
            batch.sample_set_id != self.sample_set_id
            or batch.shot_start != work.start
            or batch.shot_stop != work.stop
            for batch in result.batches
        ):
            raise RuntimeError("worker returned different scientific IDs than assigned")
        payload = sum(batch.nbytes for batch in result.batches)
        if payload > work.reserved_bytes or report.cache_bytes > self.policy.cache_bytes:
            raise RuntimeError("worker exceeded the declared array reservation")

        before_write = perf_counter()
        self._consume(result)
        write_seconds = perf_counter() - before_write
        self._sizer.observe(
            work.count, result.decoder_seconds, sampling_seconds=result.sampling_seconds
        )
        max_span = max(self._block_spans(work.start, work.stop))
        for case in work.case_ids:
            size = work.microbatch[case]
            calibrator = self._calibrators[case]
            if not calibrator.complete and size <= max_span and size == calibrator.size:
                elapsed = result.decoder_seconds[case]
                calibrator.observe(work.count, elapsed, size=size)
                self.event(
                    "calibration",
                    case_id=case,
                    tested_size=size,
                    next_size=calibrator.size,
                    complete=calibrator.complete,
                    shots=work.count,
                    elapsed_seconds=elapsed,
                )
        self.event(
            "completed",
            start=work.start,
            stop=work.stop,
            case_ids=work.case_ids,
            microbatch=work.microbatch,
            reserved_bytes=reserved,
            in_flight=in_flight,
            result_bytes=payload,
            elapsed_seconds=report.elapsed_seconds,
            worker_pid=report.pid,
            peak_rss_bytes=report.peak_rss_bytes,
            cache_bytes=report.cache_bytes,
            setup_seconds=report.setup_seconds,
            sampling_seconds=result.sampling_seconds,
            decoder_seconds=result.decoder_seconds,
            writer_seconds=write_seconds,
        )

    def submitted(self, work: _Work, reserved: int, in_flight: int) -> None:
        self.event(
            "submitted",
            start=work.start,
            stop=work.stop,
            case_ids=work.case_ids,
            reserved_bytes=reserved,
            in_flight=in_flight,
        )


def _run_pool(executor: ProcessPoolExecutor, schedule: _Schedule) -> BrokenProcessPool | None:
    active: dict[Future[_Report], _Work] = {}
    reserved = 0
    broken: BrokenProcessPool | None = None
    while True:
        while broken is None and len(active) < schedule.policy.max_in_flight_tasks:
            work = schedule.take(reserved, len(active))
            if work is None:
                break
            try:
                future = executor.submit(_evaluate_in_worker, work)
            except BrokenProcessPool as exc:
                schedule.retries.appendleft(work)
                broken = exc
                break
            active[future] = work
            del future
            reserved += work.reserved_bytes
            schedule.submitted(work, reserved, len(active))
        if not active:
            return broken

        done, not_done = wait(active, return_when=FIRST_COMPLETED)
        del not_done
        while done:
            future = done.pop()
            work = active[future]
            try:
                report = future.result()
            except BrokenProcessPool as exc:
                broken = exc
                schedule.retries.append(work)
            else:
                schedule.deliver(work, report, reserved, len(active))
                del report
            del active[future]
            del future
            reserved -= work.reserved_bytes


def execute_point(
    plan: PointPlan,
    policy: RuntimePlan,
    ranges: Iterable[ShotRange],
    consume: _ResultSink,
    *,
    expected_descriptors: Mapping[str, DecoderDescriptor] | None = None,
    on_event: _EventSink | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> None:
    """Execute disjoint shot/case ranges, passing completed tasks to a synchronous sink.

    The sink can retain arrays using the separate ``policy.writer_bytes`` budget.
    Worker and IPC reservations remain charged until the sink finishes its call.
    A stop request prevents new submissions and lets already submitted work drain.
    """
    schedule = _Schedule(plan, policy, ranges, consume, on_event, stop_requested)
    descriptors = None if expected_descriptors is None else dict(expected_descriptors)
    initargs = (plan, schedule.sample_set_id, policy.cache_bytes, descriptors)
    if policy.workers == 0:
        with threadpool_limits(limits=1):
            worker = _Worker(*initargs)
            while (work := schedule.take(0, 0)) is not None:
                schedule.submitted(work, work.reserved_bytes, 1)
                schedule.deliver(work, worker.evaluate(work), work.reserved_bytes, 1)
        return

    for attempt in range(2):
        with ProcessPoolExecutor(
            max_workers=policy.workers,
            mp_context=mp.get_context("spawn"),
            initializer=_initialize_worker,
            initargs=initargs,
        ) as executor:
            failed = _run_pool(executor, schedule)
            if failed is None:
                schedule.event("pool_drained")
        if failed is None or schedule.stopping():
            return
        if attempt:
            raise RuntimeError("benchmark worker pool died after one restart") from failed
        schedule.event("worker_restart", retry_ranges=len(schedule.retries))
