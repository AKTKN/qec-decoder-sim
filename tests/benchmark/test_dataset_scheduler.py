import os
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import qec_decoder_sim
from qec_decoder_sim.benchmark.config import (
    NOISE_KNOBS,
    DecoderCase,
    ExecutionSpec,
    ExecutionTuning,
    PhysicalPoint,
    SamplingSpec,
)
from qec_decoder_sim.benchmark.dataset.identity import sampler_fingerprint
from qec_decoder_sim.benchmark.models import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    EvaluatedBatch,
)
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.runtime import workers
from qec_decoder_sim.benchmark.runtime.resources import (
    CaseResources,
    ResourceSnapshot,
    case_resources,
    plan_resources,
)
from qec_decoder_sim.benchmark.serial import PointExecutor, PointPlan, TaskResult

_GIB = 1024**3


def _synthetic_plan(
    cap, case_ids, *, n_workers, in_flight, task=1, width=0, ipc=None, memory=48 * _GIB,
    microbatch=1,
):
    plan = SimpleNamespace(
        sample_set_id="mock-sample",
        sampling=SamplingSpec(cap, 10),
        cases=tuple(SimpleNamespace(id=case_id) for case_id in case_ids),
    )
    profiles = tuple(
        CaseResources(case_id, "synthetic", 4, 1, width, 0, 4096, True, bool(width), width + 80)
        for case_id in case_ids
    )
    tuning = ExecutionTuning(task, microbatch, in_flight, ipc_buffer_bytes=ipc)
    resources = ResourceSnapshot(cpu_limit=n_workers + 1, memory_limit=memory)
    policy = plan_resources(
        ExecutionSpec(tuning=tuning), task_profiles=profiles, snapshot=resources
    )
    assert policy.workers == n_workers
    return plan, policy


class _DeferredFuture(Future):
    def __init__(self, provide):
        super().__init__()
        self._provide = provide

    def result(self, timeout=None):
        if not self.done():
            self.set_result(self._provide())
        return super().result(timeout)


class _ScriptedPool:
    """Resolve successors first without depending on OS timing or running 95 processes."""

    def __init__(self, attempt, sample_id, width, failure):
        self.attempt = attempt
        self.sample_id = sample_id
        self.width = width
        self.failure = failure
        self.finished = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def submit(self, function, work):
        if self.failure == "submit" and self.attempt == 0 and work.start == 2:
            raise BrokenProcessPool("submit failure before enqueue")
        if work.start == 0:
            return _DeferredFuture(lambda: self._report(work))
        future = Future()
        if self.failure == "result" and self.attempt == 0 and work.start == 2:
            future.set_exception(BrokenProcessPool("failed process at the earliest gap"))
        else:
            future.set_result(self._report(work))
        return future

    def _report(self, work):
        self.finished.append(work.start)
        bits = (np.arange(work.start, work.stop)[:, None] % 2).astype(np.bool_)
        metadata = (
            {"mock.width": np.zeros((work.count, self.width), dtype=np.uint8)} if self.width else {}
        )
        batches = tuple(
            EvaluatedBatch(
                self.sample_id,
                case,
                work.start,
                DecoderBatch(bits.copy(), np.zeros(work.count), metadata),
                bits,
            )
            for case in work.case_ids
        )
        result = TaskResult(batches, 0.0, dict.fromkeys(work.case_ids, 0.0))
        return workers._Report(result, 0.0, 0.0, 1, 0, 0, "synthetic")


def _script_executor(monkeypatch, sample_id, *, width=0, failure=None):
    attempts = []

    def create(**kwargs):
        pool = _ScriptedPool(len(attempts), sample_id, width, failure)
        attempts.append(pool)
        return pool

    monkeypatch.setattr(workers, "ProcessPoolExecutor", create)
    return attempts


@pytest.mark.parametrize("slots", [1, 95])
def test_delayed_first_result_keeps_successors_charged_and_range_lazy(monkeypatch, slots):
    cap = 10**12
    case_ids = ("toy:xyz",)
    width = 8192
    plan, policy = _synthetic_plan(cap, case_ids, n_workers=95, in_flight=190, width=width)
    bytes_per_result = policy.reserved_result_bytes(1, case_ids)
    policy = replace(policy, result_bytes=bytes_per_result * slots)
    attempts = _script_executor(monkeypatch, plan.sample_set_id, width=width)
    consumed = []
    events = []

    def ranges():
        yield (0, cap, case_ids)
        pytest.fail("read another range after all cases had stopped")

    def consume(result):
        [batch] = result.batches
        consumed.extend(batch.shot_id.tolist())

    workers.execute_point(
        plan,
        policy,
        ranges(),
        consume,
        ordered=True,
        active_case=lambda _: len(consumed) < 256,
        on_event=events.append,
    )
    assert len(attempts) == 1
    assert consumed == list(range(256))
    assert attempts[0].finished[:slots] == [*range(1, slots), 0]
    completed = [event for event in events if event["event"] == "completed"]
    assert [event["start"] for event in completed] == list(range(255 + slots))
    assert sum(event["discarded_rows"] for event in completed) == slots - 1
    assert max(event.get("reserved_bytes", 0) for event in events) == policy.result_bytes
    assert max(event.get("in_flight", 0) for event in events) == slots
    [pressure] = [e for e in events if e["event"] == "backpressure"]
    assert pressure["reason"] == "no_result_capacity"
    [summary] = [e for e in events if e["event"] == "backpressure_totals"]
    assert summary["counts"] == {"no_result_capacity": 256}


@pytest.mark.parametrize(("ipc", "slots"), [(64 * 2**20, 8), (None, 190), (2 * _GIB, 190)])
def test_fixed_tasks_fill_large_allocation_queue_with_real_reservations(monkeypatch, ipc, slots):
    cases = ("wide:xyz",)
    size = 16384
    budget = 193 * size + 7
    plan, policy = _synthetic_plan(
        budget, cases, n_workers=95, in_flight=None, task=size, width=73, ipc=ipc,
        memory=350 * _GIB,
    )
    # Use lightweight fake reports. Admission still charges the full declared width.
    _script_executor(monkeypatch, plan.sample_set_id)
    events, ranges = [], []

    def consume(result):
        [batch] = result.batches
        ranges.append((batch.shot_start, batch.shot_stop))

    workers.execute_point(
        plan, policy, [(0, budget, cases)], consume, ordered=True, on_event=events.append
    )
    first_delivery = next(i for i, event in enumerate(events) if event["event"] == "completed")
    first_wave = [event for event in events[:first_delivery] if event["event"] == "submitted"]
    assert len(first_wave) == policy.ipc_target_slots == slots
    for index, event in enumerate(first_wave, start=1):
        assert event["in_flight"] == index
        assert event["reserved_bytes"] == index * policy.reserved_result_bytes(size, cases)
    [pressure] = [e for e in events if e["event"] == "backpressure"]
    assert pressure["reason"] == ("fixed_task_capacity" if slots == 8 else "max_in_flight_tasks")
    assert max(e.get("reserved_bytes", 0) for e in events) <= policy.result_bytes
    assert [start for start, _ in ranges] == list(range(0, budget, size))
    assert ranges[-1][1] - ranges[-1][0] == 7


def test_auto_sizes_grow_within_queue_share_and_use_the_live_roster(monkeypatch):
    cases = ("fast:xyz", "slow:xyz")
    budget = 18_451
    plan, policy = _synthetic_plan(
        budget, cases, n_workers=3, in_flight=6, task=None, width=128, ipc=3 * 2**20
    )
    attempts = _script_executor(monkeypatch, plan.sample_set_id, width=128)
    events, accepted = [], dict.fromkeys(cases, 0)

    def consume(result):
        for batch in result.batches:
            assert batch.shot_start == accepted[batch.decoder_case_id]
            accepted[batch.decoder_case_id] = batch.shot_stop

    workers.execute_point(
        plan, policy, [(0, budget, cases)], consume, ordered=True, on_event=events.append,
        active_case=lambda case: case == cases[1] or accepted[case] < 2048,
    )
    assert len(attempts) == 1
    assert accepted[cases[1]] == budget
    submitted = [event for event in events if event["event"] == "submitted"]
    assert max(event["in_flight"] for event in submitted) == policy.ipc_target_slots == 6
    assert max(event["reserved_bytes"] for event in submitted) <= policy.result_bytes
    assert submitted[0]["stop"] == 16
    assert 0 < submitted[-1]["stop"] - submitted[-1]["start"] < 256
    for roster in (cases, cases[1:]):
        counts = [e["stop"] - e["start"] for e in submitted if e["case_ids"] == roster]
        share = policy.result_bytes // policy.ipc_target_slots
        assert all(policy.reserved_result_bytes(count, roster) <= share for count in counts)
        assert max(counts) == policy.result_capacity_shots(roster, share) // 256 * 256


def test_calibration_can_still_fill_a_native_batch_above_the_queue_share(monkeypatch):
    cases = ("wide:xyz",)
    plan, policy = _synthetic_plan(
        1027, cases, n_workers=3, in_flight=6, task=None, width=4096, ipc=2 * 2**20,
        microbatch=None,
    )
    _script_executor(monkeypatch, plan.sample_set_id)
    events = []
    workers.execute_point(
        plan, policy, [(0, 1027, cases)], lambda _: None, ordered=True, on_event=events.append,
    )
    sizes = policy.microbatch_shots[cases[0]]
    share = policy.result_bytes // policy.ipc_target_slots
    share_shots = policy.result_capacity_shots(cases, share)
    assert share_shots < max(sizes)
    calibration = [e for e in events if e["event"] == "calibration"]
    assert tuple(e["tested_size"] for e in calibration) == sizes
    assert calibration[-1]["complete"]
    steady = [e for e in events[events.index(calibration[-1]) + 1:] if e["event"] == "submitted"]
    assert all(0 < e["stop"] - e["start"] <= share_shots for e in steady)
    assert max(e.get("reserved_bytes", 0) for e in events) <= policy.result_bytes


@pytest.mark.parametrize("failure", ["submit", "result"])
def test_retry_keeps_the_earliest_gap_and_prunes_stopped_case(monkeypatch, failure):
    case_ids = ("fast:xyz", "slow:xyz")
    plan, policy = _synthetic_plan(10, case_ids, n_workers=3, in_flight=3, task=2)
    attempts = _script_executor(monkeypatch, plan.sample_set_id, failure=failure)
    consumed = {case: [] for case in case_ids}
    events = []

    def consume(result):
        for batch in result.batches:
            consumed[batch.decoder_case_id].extend(batch.shot_id.tolist())

    workers.execute_point(
        plan,
        policy,
        [(0, 10, case_ids)],
        consume,
        ordered=True,
        active_case=lambda case: case == "slow:xyz" or len(consumed[case]) < 2,
        on_event=events.append,
    )
    assert consumed == {"fast:xyz": [0, 1], "slow:xyz": list(range(10))}
    assert len(attempts) == 2
    [restart] = [i for i, event in enumerate(events) if event["event"] == "worker_restart"]
    submitted = [event for event in events[restart + 1 :] if event["event"] == "submitted"]
    assert [event["start"] for event in submitted] == [2, 4, 6, 8]
    assert all(event["case_ids"] == ("slow:xyz",) for event in submitted)
    after_gap = [
        event for event in events[:restart] if event["event"] == "completed" and event["start"] > 2
    ]
    if failure == "result":
        assert {event["start"] for event in after_gap} == {4, 6}
        assert all(event["discarded_rows"] == 2 * len(event["case_ids"]) for event in after_gap)
    else:
        assert not after_gap


def test_ordered_ranges_cannot_go_backwards_for_one_case(monkeypatch):
    case_ids = ("case:xyz",)
    plan, policy = _synthetic_plan(6, case_ids, n_workers=2, in_flight=2, task=2)
    _script_executor(monkeypatch, plan.sample_set_id)
    with pytest.raises(ValueError, match="increasing shot ranges"):
        workers.execute_point(
            plan, policy, [(3, 5, case_ids), (1, 3, case_ids)], lambda _: None, ordered=True
        )


def _point(case, budget):
    point = PhysicalPoint(3, 0.003, 3, dict.fromkeys(NOISE_KNOBS, 0.003))
    plan = PointPlan(prepare_point(point, (case,)), SamplingSpec(budget, 10), (case,))
    descriptors = PointExecutor(plan).descriptors
    return plan, descriptors


def _native_policy(plan, descriptors, *, task):
    return plan_resources(
        ExecutionSpec(cpus=3, tuning=ExecutionTuning(task_shots=task, max_in_flight_tasks=4)),
        task_profiles=case_resources(plan, descriptors),
        snapshot=ResourceSnapshot(cpu_limit=3, memory_limit=2 * _GIB),
    )


def test_ordered_spawn_uses_native_sampler_and_reports_package_origin():
    case = DecoderCase("matching:xyz", "matching", "pymatching", "xyz", {}, ())
    plan, descriptors = _point(case, 9)
    policy = _native_policy(plan, descriptors, task=2)
    events, accepted = [], []
    fingerprint = sampler_fingerprint()
    workers.execute_point(
        plan,
        policy,
        [(0, 9, (case.id,))],
        lambda result: accepted.extend(result.batches),
        ordered=True,
        on_event=events.append,
        expected_descriptors=descriptors,
        expected_sampler=fingerprint,
    )
    assert [batch.shot_start for batch in accepted] == [0, 2, 4, 6, 8]
    [direct] = PointExecutor(plan).evaluate(0, 9).batches
    for observed in ("actual_obs_value", "logical_mismatch"):
        np.testing.assert_array_equal(
            np.concatenate([getattr(batch, observed) for batch in accepted]),
            getattr(direct, observed),
        )
    done = [event for event in events if event["event"] == "completed"]
    assert {event["worker_package_origin"] for event in done} == {
        str(Path(qec_decoder_sim.__file__).resolve())
    }
    assert all(event["worker_pid"] != os.getpid() for event in done)
    with pytest.raises(RuntimeError, match="worker native sampler fingerprint differs"):
        workers.execute_point(
            plan,
            policy,
            [(0, 9, (case.id,))],
            lambda result: pytest.fail("incompatible native worker delivered shots"),
            ordered=True,
            expected_descriptors=descriptors,
            expected_sampler={**fingerprint, "native_sha256": "0" * 64},
        )


def crash_once_factory(view, parameters):
    """Exit once after an exclusive marker creation, then return a valid decoder."""
    marker = Path(parameters["marker"])

    def decode(detectors):
        try:
            with marker.open("x", encoding="utf-8") as stream:
                stream.write(str(os.getpid()))
        except FileExistsError:
            return DecoderBatch(detectors.any(axis=1)[:, None], np.zeros(len(detectors)))
        os._exit(72)

    return SimpleNamespace(
        descriptor=DecoderDescriptor(
            CorrectionWeightSpec("prior_log_odds_sum", "synthetic", "raw_dem", view.model_hash),
            batch_invariant=True,
        ),
        decode_batch=decode,
    )


def test_actual_pool_death_replays_only_unadmitted_ranges(tmp_path):
    marker = tmp_path / "crash-marker"
    case = DecoderCase(
        "failure:xyz",
        "failure",
        f"{__name__}:crash_once_factory",
        "xyz",
        {"marker": str(marker)},
        (),
    )
    plan, descriptors = _point(case, 17)
    policy = _native_policy(plan, descriptors, task=2)
    observed, events = [], []
    workers.execute_point(
        plan,
        policy,
        [(0, 17, (case.id,))],
        lambda result: observed.extend(result.batches[0].shot_id.tolist()),
        ordered=True,
        expected_descriptors=descriptors,
        on_event=events.append,
    )
    assert marker.is_file()
    assert observed == list(range(17))
    assert sum(event["event"] == "worker_restart" for event in events) == 1
