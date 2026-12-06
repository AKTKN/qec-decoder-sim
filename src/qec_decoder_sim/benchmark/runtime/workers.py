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
from dataclasses import dataclass, replace
from time import perf_counter

import psutil
from threadpoolctl import threadpool_limits

from ..models import DecoderDescriptor
from ..serial import PointExecutor, PointPlan, TaskResult
from .memory import MemoryPressureError, MemoryWatch
from .resources import RuntimePlan
from .tuning import MicrobatchCalibrator, TaskSizer

ShotRange = tuple[int, int, tuple[str, ...]]
_EventSink = Callable[[dict[str, object]], None]
_ResultSink = Callable[[TaskResult], None]
_ActiveCase = Callable[[str], bool]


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
    package_origin: str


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
        expected_sampler: dict | None,
        ready=None,
    ) -> None:
        if plan.sample_set_id != parent_sample_set:
            raise RuntimeError("worker sampling identity differs from the coordinator")
        self._plan = plan
        self._cache_bytes = cache_bytes
        self._expected_descriptors = expected_descriptors
        self._expected_sampler = expected_sampler
        self._package_origin = os.path.realpath(sys.modules["qec_decoder_sim"].__file__)
        self._executor: PointExecutor | None = None
        self._ready = ready

    def evaluate(self, work: _Work) -> _Report:
        setup_seconds = 0.0
        if self._executor is None:
            before_setup = perf_counter()
            if self._expected_sampler is not None:
                from ..dataset.identity import sampler_fingerprint

                if sampler_fingerprint() != self._expected_sampler:
                    raise RuntimeError("worker native sampler fingerprint differs from preflight")
            self._executor = PointExecutor(
                self._plan,
                cache_bytes=self._cache_bytes,
                expected_descriptors=self._expected_descriptors,
            )
            if self._ready is not None:
                with self._ready.get_lock():
                    self._ready.value += 1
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
            self._package_origin,
        )


_WORKER: _Worker | None = None
_THREAD_LIMIT: threadpool_limits | None = None


def _initialize_worker(
    plan: PointPlan,
    parent_sample_set: str,
    cache_bytes: int,
    expected_descriptors: dict[str, DecoderDescriptor] | None,
    expected_sampler: dict | None,
    ready=None,
) -> None:
    global _WORKER, _THREAD_LIMIT
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _THREAD_LIMIT = threadpool_limits(limits=1)
    _WORKER = _Worker(plan, parent_sample_set, cache_bytes, expected_descriptors, expected_sampler, ready)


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
        *,
        ordered: bool,
        active_case: _ActiveCase | None,
    ) -> None:
        self.policy = policy
        self.sample_set_id = plan.sample_set_id
        self._shots = plan.sampling.shots_per_point
        self._block_size = plan.sampling.block_size
        self._ranges = iter(ranges)
        self._active: ShotRange | None = None
        self.retries: deque[_Work] = deque()
        self._sizer = TaskSizer(fixed=policy.task_shots)
        self._ipc_target_slots = policy.ipc_target_slots
        self.backpressure_counts: dict[str, int] = {}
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
        self._ordered = ordered
        self._active_case = active_case
        self._issued_ends: dict[str, int] = {}

    def stopping(self) -> bool:
        if self._stop_requested is not None and self._stop_requested():
            self._stopped = True
        return self._stopped

    def event(self, kind: str, **fields: object) -> None:
        if self._on_event is not None:
            self._on_event({"event": kind, "sample_set_id": self.sample_set_id, **fields})

    def _live_cases(self, case_ids: tuple[str, ...]) -> tuple[str, ...]:
        if self._active_case is None:
            return case_ids
        return tuple(case for case in case_ids if self._active_case(case))

    def _backpressure(self, reason: str, reserved: int, in_flight: int) -> None:
        count = self.backpressure_counts.get(reason, 0) + 1
        self.backpressure_counts[reason] = count
        if count == 1:
            self.event(
                "backpressure", reason=reason, reserved_bytes=reserved, in_flight=in_flight
            )

    def _live_work(self, work: _Work) -> _Work | None:
        cases = self._live_cases(work.case_ids)
        if not cases:
            return None
        if cases == work.case_ids:
            return work
        return replace(
            work,
            case_ids=cases,
            microbatch={case: work.microbatch[case] for case in cases},
            reserved_bytes=self.policy.reserved_result_bytes(work.count, cases),
        )

    def _next_range(self) -> ShotRange | None:
        while True:
            if self._active is None:
                self._active = next(self._ranges, None)
                if self._active is None:
                    return None
                start, stop, cases = self._active
                if (
                    type(start) is not int
                    or type(stop) is not int
                    or not 0 <= start < stop <= self._shots
                ):
                    raise ValueError(
                        "runtime shot range must be nonempty and within the shot budget"
                    )
                if (
                    not cases
                    or len(set(cases)) != len(cases)
                    or not set(cases) <= self._calibrators.keys()
                ):
                    raise ValueError("runtime shot range requires unique, known decoder cases")
                if self._ordered:
                    if any(start < self._issued_ends.get(case, 0) for case in cases):
                        raise ValueError("ordered runtime requires increasing shot ranges per case")
                    self._issued_ends.update(dict.fromkeys(cases, stop))
            start, stop, cases = self._active
            if cases := self._live_cases(cases):
                return start, stop, cases
            self._active = None

    def take(self, reserved: int, in_flight: int) -> _Work | None:
        if self.stopping():
            return None
        if self._active_case is not None and not self._live_cases(tuple(self._calibrators)):
            self.retries.clear()
            return None
        if in_flight >= self.policy.max_in_flight_tasks:
            # Count known work without advancing the lazy range iterator at the limit.
            if self._active is not None or self.retries:
                self._backpressure("max_in_flight_tasks", reserved, in_flight)
            return None
        free = self.policy.result_bytes - reserved
        while self.retries:
            retry = self._live_work(self.retries[0])
            if retry is not None and retry.reserved_bytes > free:
                if in_flight == 0:
                    raise ValueError("result byte budget cannot fit the pending retry")
                self._backpressure("retry_capacity", reserved, in_flight)
                return None
            self.retries.popleft()
            if retry is not None:
                return retry

        active = self._next_range()
        if active is None:
            return None
        start, stop, cases = active

        capacity = self.policy.result_capacity_shots(cases, free)
        if not capacity:
            if in_flight == 0:
                raise ValueError("result byte budget cannot fit one shot for the requested cases")
            self._backpressure("no_result_capacity", reserved, in_flight)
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
                    self._backpressure("fixed_task_capacity", reserved, in_flight)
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
            # Size for the active cases, leaving room for the other slots
            # planned against the full roster. Calibration has its own bounds.
            share = self.policy.result_bytes // self._ipc_target_slots
            if free > share:
                capacity = self.policy.result_capacity_shots(cases, share)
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

    def deliver(
        self,
        work: _Work,
        report: _Report,
        reserved: int,
        in_flight: int,
        *,
        discard: bool = False,
        ordered_wait_seconds: float = 0.0,
    ) -> None:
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

        live = () if discard else self._live_cases(work.case_ids)
        write_seconds = 0.0
        if live:
            before_write = perf_counter()
            if live == work.case_ids:
                self._consume(result)
            else:
                self._consume(
                    replace(
                        result,
                        batches=tuple(b for b in result.batches if b.decoder_case_id in live),
                        decoder_seconds={case: result.decoder_seconds[case] for case in live},
                    )
                )
            write_seconds = perf_counter() - before_write
            self._observe_task(work, result)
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
            worker_package_origin=report.package_origin,
            peak_rss_bytes=report.peak_rss_bytes,
            cache_bytes=report.cache_bytes,
            setup_seconds=report.setup_seconds,
            sampling_seconds=result.sampling_seconds,
            decoder_seconds=result.decoder_seconds,
            writer_seconds=write_seconds,
            ordered_wait_seconds=ordered_wait_seconds,
            discarded_rows=(len(work.case_ids) - len(live)) * work.count,
        )

    def _observe_task(self, work: _Work, result: TaskResult) -> None:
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

    def submitted(self, work: _Work, reserved: int, in_flight: int) -> None:
        self.event(
            "submitted",
            start=work.start,
            stop=work.stop,
            case_ids=work.case_ids,
            reserved_bytes=reserved,
            in_flight=in_flight,
        )


_MODEL_STARTUP_BATCH = 8


def _check_pool(watch: MemoryWatch | None, ready, in_flight: int) -> bool:
    if watch is None:
        return True
    watch.check()
    return in_flight < ready.value + _MODEL_STARTUP_BATCH


def _run_pool(
    executor: ProcessPoolExecutor, schedule: _Schedule, watch: MemoryWatch | None, ready
) -> BrokenProcessPool | None:
    active: dict[Future[_Report], _Work] = {}
    reserved = 0
    broken: BrokenProcessPool | None = None
    while True:
        while broken is None and _check_pool(watch, ready, len(active)):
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

        done, not_done = wait(
            active, return_when=FIRST_COMPLETED, timeout=watch.interval if watch else None
        )
        if watch is not None:
            watch.check()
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


def _run_ordered_pool(
    executor: ProcessPoolExecutor, schedule: _Schedule, watch: MemoryWatch | None, ready
) -> BrokenProcessPool | None:
    # Finished successors stay charged in their futures while the oldest task
    # is delayed. Delivery can never fill a decision prefix across a failed gap.
    active: deque[tuple[Future[_Report], _Work]] = deque()
    reserved = 0
    broken: BrokenProcessPool | None = None
    failed_submit = None
    while True:
        while broken is None and _check_pool(watch, ready, len(active)):
            work = schedule.take(reserved, len(active))
            if work is None:
                break
            try:
                future = executor.submit(_evaluate_in_worker, work)
            except BrokenProcessPool as error:
                failed_submit = work
                broken = error
                break
            active.append((future, work))
            del future
            reserved += work.reserved_bytes
            schedule.submitted(work, reserved, len(active))
        if not active:
            if failed_submit is not None:
                schedule.retries.appendleft(failed_submit)
            return broken

        future, work = active[0]
        wait_started = perf_counter()
        if watch is not None:
            done, _ = wait((future,), timeout=watch.interval)
            watch.check()
            if not done:
                continue
        try:
            report = future.result()
        except BrokenProcessPool as error:
            active.popleft()
            # Successful reports past the failed task cannot be admitted. Replay
            # all unadmitted ranges in their original order in the fresh pool.
            replay = [work, *(item for _, item in active)]
            if failed_submit is not None:
                replay.append(failed_submit)
            schedule.retries.extendleft(reversed(replay))
            _discard_after_gap(schedule, active, reserved - work.reserved_bytes)
            return error
        if watch is not None:
            watch.check()
        active.popleft()
        schedule.deliver(
            work,
            report,
            reserved,
            len(active) + 1,
            ordered_wait_seconds=perf_counter() - wait_started,
        )
        del report, future
        reserved -= work.reserved_bytes


def _discard_after_gap(
    schedule: _Schedule, active: deque[tuple[Future[_Report], _Work]], reserved: int
) -> None:
    while active:
        future, work = active.popleft()
        # Count only results actually received from the broken pool. Work
        # without results remains unresolved and will be replayed.
        if not future.cancel() and future.exception() is None:
            report = future.result()
            schedule.deliver(work, report, reserved, len(active) + 1, discard=True)
            del report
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
    ordered: bool = False,
    active_case: _ActiveCase | None = None,
    expected_sampler: Mapping[str, object] | None = None,
) -> None:
    """Execute disjoint shot/case ranges, passing completed tasks to a synchronous sink.

    The sink can retain arrays using the separate ``policy.writer_bytes`` budget.
    Worker and IPC reservations remain charged until the sink finishes its call.
    A stop request prevents new submissions and lets already submitted work drain.
    Ordered callers supply increasing shot ranges for each case and receive
    results in submission order. Cases can become inactive as the sink admits
    results. Their unsubmitted work and speculative results are discarded.
    """
    schedule = _Schedule(
        plan,
        policy,
        ranges,
        consume,
        on_event,
        stop_requested,
        ordered=ordered,
        active_case=active_case,
    )
    descriptors = None if expected_descriptors is None else dict(expected_descriptors)
    sampler = None if expected_sampler is None else dict(expected_sampler)
    initargs = (plan, schedule.sample_set_id, policy.cache_bytes, descriptors, sampler)
    if policy.workers == 0:
        with threadpool_limits(limits=1):
            worker = _Worker(*initargs)
            while (work := schedule.take(0, 0)) is not None:
                schedule.submitted(work, work.reserved_bytes, 1)
                schedule.deliver(work, worker.evaluate(work), work.reserved_bytes, 1)
        return

    watch = MemoryWatch(policy.memory_stop_bytes) if policy.memory_stop_bytes is not None else None
    context = mp.get_context("spawn")
    try:
        for attempt in range(2):
            ready = context.Value("i", 0) if watch is not None else None
            with ProcessPoolExecutor(
                max_workers=policy.workers,
                mp_context=context,
                initializer=_initialize_worker,
                initargs=(*initargs, ready),
            ) as executor:
                run_pool = _run_ordered_pool if ordered else _run_pool
                try:
                    failed = run_pool(executor, schedule, watch, ready)
                except MemoryPressureError:
                    # Python 3.10–3.13 have no public immediate pool shutdown.
                    # Kill only this pool's workers, then join through its context.
                    processes = tuple(executor._processes.values())
                    descendants = []
                    for process in processes:
                        try:
                            descendants.extend(psutil.Process(process.pid).children(recursive=True))
                        except psutil.NoSuchProcess:
                            continue
                    for process in (*processes, *descendants):
                        try:
                            process.kill()
                        except (ProcessLookupError, psutil.NoSuchProcess):
                            continue
                    raise
                if failed is None:
                    schedule.event("pool_drained")
            if failed is None or schedule.stopping():
                return
            if watch is not None:
                raise RuntimeError("Measured-admission worker pool failed; resume from committed progress") from failed
            if attempt:
                raise RuntimeError("benchmark worker pool died after one restart") from failed
            schedule.event("worker_restart", retry_ranges=len(schedule.retries))
    finally:
        if schedule.backpressure_counts:
            schedule.event("backpressure_totals", counts=schedule.backpressure_counts)
