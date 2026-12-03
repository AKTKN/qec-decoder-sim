import os
from dataclasses import replace
from functools import partial
from pathlib import Path
from time import sleep
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark.config import ExecutionSpec, ExecutionTuning, ExperimentSpec
from qec_decoder_sim.benchmark.models import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    MetadataField,
    MetadataSchema,
)
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.runtime import execute_point
from qec_decoder_sim.benchmark.runtime.resources import (
    ResourceSnapshot,
    case_resources,
    plan_resources,
)
from qec_decoder_sim.benchmark.serial import PointExecutor, PointPlan

_TEMPLATE = Path(__file__).resolve().parents[2] / "docs/architecture/baseline_10k.template.yaml"


def _configuration(shots, *, distance=3, p=0.003):
    data = yaml.safe_load(_TEMPLATE.read_text(encoding="utf-8"))
    data["experiment"].update(distances=[distance], p_values=[p])
    data["sampling"]["shots_per_point"] = shots
    return data


def _point(data):
    spec = ExperimentSpec.from_mapping(data)
    plan = PointPlan(prepare_point(spec.points[0]), spec.sampling, spec.cases)
    return plan, PointExecutor(plan).descriptors


def _policy(plan, descriptors, cpus, *, task=None, microbatch=None, in_flight=None):
    execution = ExecutionSpec(
        cpus=cpus,
        tuning=ExecutionTuning(
            task_shots=task,
            decoder_microbatch_shots=microbatch,
            max_in_flight_tasks=in_flight,
        ),
    )
    return plan_resources(
        execution,
        task_profiles=case_resources(plan, descriptors),
        snapshot=ResourceSnapshot(cpu_limit=4, memory_limit=2 * 1024**3),
    )


def _collect_rows(result, destination):
    for batch in result.batches:
        for offset, shot in enumerate(batch.shot_id):
            identity = (batch.sample_set_id, batch.decoder_case_id, int(shot))
            assert identity not in destination
            destination[identity] = (
                batch.actual_obs_value[offset].tobytes(),
                batch.decoder.estimated_obs_value[offset].tobytes(),
                batch.decoder.correction_weight[offset].tobytes(),
                {name: array[offset].tobytes() for name, array in batch.decoder.metadata.items()},
            )


def test_native_serial_and_spawn_replay_across_task_and_microbatch_changes():
    shots = 263
    plan, descriptors = _point(_configuration(shots))
    case_ids = tuple(descriptors)
    outcomes = []
    for cpus, task, microbatch in ((1, 53, 7), (2, 259, 17), (3, None, None)):
        policy = _policy(plan, descriptors, cpus, task=task, microbatch=microbatch)
        assert policy.workers == cpus - 1
        rows, events = {}, []
        execute_point(
            plan,
            policy,
            [(0, shots, case_ids)],
            partial(_collect_rows, destination=rows),
            expected_descriptors=descriptors,
            on_event=events.append,
        )
        assert len(rows) == shots * 4
        completed = [event for event in events if event["event"] == "completed"]
        assert completed
        pids = {event["worker_pid"] for event in completed}
        if cpus == 1:
            assert pids == {os.getpid()}
        else:
            assert os.getpid() not in pids
        assert all(event["cache_bytes"] <= policy.cache_bytes for event in completed)
        if cpus == 3:
            calibration = [event for event in events if event["event"] == "calibration"]
            for case_id in ("relay_bp:xyz", "relay_bp:z_only"):
                selected = [event for event in calibration if event["case_id"] == case_id]
                assert {event["tested_size"] for event in selected} == set(
                    policy.microbatch_shots[case_id]
                )
                assert selected[-1]["complete"]
        outcomes.append(rows)
    assert outcomes[0] == outcomes[1] == outcomes[2]


def fixture_factory(view, parameters):
    """Importable fault/load fixture exercising the actual spawn and result IPC path."""
    width = parameters["width"]

    def decode_batch(detectors):
        n = len(detectors)
        if n == 1 and parameters.get("crash_marker"):
            path = Path(parameters["crash_marker"])
            try:
                with path.open("x", encoding="utf-8") as file:
                    file.write(str(os.getpid()))
            except FileExistsError:
                if parameters.get("crash_always"):
                    os._exit(74)
            else:
                os._exit(73)
        if parameters.get("delay") and detectors.any():
            sleep(parameters["delay"])
        bits = detectors.any(axis=1)
        return DecoderBatch(
            bits[:, None],
            np.zeros(n),
            {"fixture.width": np.repeat(bits[:, None].astype(np.uint8), width, axis=1)},
        )

    return SimpleNamespace(
        descriptor=DecoderDescriptor(
            CorrectionWeightSpec("prior_log_odds_sum", "fixture", "raw_dem", view.model_hash),
            MetadataSchema((MetadataField("fixture.width", "uint8", (width,)),)),
            batch_invariant=True,
        ),
        decode_batch=decode_batch,
    )


def _fixture_config(shots, **decoders):
    data = _configuration(shots)
    data["experiment"]["modes"] = ["xyz"]
    data["decoders"] = [
        {
            "id": name,
            "adapter": f"{__name__}:fixture_factory",
            "parameters": parameters,
            "metadata": ["fixture.width"],
        }
        for name, parameters in decoders.items()
    ]
    return data


def test_byte_pressure_blocks_submissions_while_a_slow_sink_owns_the_result():
    plan, descriptors = _point(
        _fixture_config(20, thin={"width": 1}, wide={"width": 4096, "delay": 0.01})
    )
    cases = tuple(descriptors)
    original = _policy(plan, descriptors, 3, task=4, microbatch=4, in_flight=4)
    policy = replace(original, result_bytes=original.reserved_result_bytes(4, cases))
    events, spans = [], []

    def slow_sink(result):
        before = len(events)
        sleep(0.02)
        assert len(events) == before
        for batch, width in zip(result.batches, (1, 4096), strict=True):
            assert batch.decoder.metadata["fixture.width"].shape == (4, width)
        spans.extend(batch.shot_start for batch in result.batches)

    execute_point(
        plan,
        policy,
        [(0, 20, cases)],
        slow_sink,
        expected_descriptors=descriptors,
        on_event=events.append,
    )
    assert sorted(spans) == [0, 0, 4, 4, 8, 8, 12, 12, 16, 16]
    assert any(event["event"] == "backpressure" for event in events)
    assert max(event.get("in_flight", 0) for event in events) == 1
    assert max(event.get("reserved_bytes", 0) for event in events) == policy.result_bytes
    assert all(event["writer_seconds"] >= 0.02 for event in events if event["event"] == "completed")


@pytest.mark.parametrize("crash_always", [False, True])
def test_spawn_crash_retries_the_same_undelivered_range_once(tmp_path, crash_always):
    marker = tmp_path / "worker-crash"
    data = _fixture_config(
        9, crashing={"width": 2, "crash_marker": str(marker), "crash_always": crash_always}
    )
    plan, descriptors = _point(data)
    cases = tuple(descriptors)
    expected = _policy(plan, descriptors, 2, task=4, microbatch=2, in_flight=1)
    ranges = [(0, 4, cases), (4, 5, cases), (5, 9, cases)]
    rows, events = {}, []

    def run():
        execute_point(
            plan,
            expected,
            ranges,
            lambda result: _collect_rows(result, rows),
            expected_descriptors=descriptors,
            on_event=events.append,
        )

    if crash_always:
        with pytest.raises(RuntimeError, match="died after one restart"):
            run()
        assert [key[2] for key in rows] == list(range(4))
    else:
        run()
        assert [key[2] for key in rows] == list(range(9))
        baseline = {}
        executor = PointExecutor(plan)
        _collect_rows(executor.evaluate(0, 9, microbatch_shots=1), baseline)
        assert rows == baseline
    assert marker.is_file()
    assert sum(event["event"] == "worker_restart" for event in events) == 1
    assert [event["start"] for event in events if event["event"] == "submitted"].count(4) == 2


def test_worker_reports_native_peak_rss_for_distance_nine():
    plan, descriptors = _point(_configuration(32, distance=9))
    cases = tuple(descriptors)
    policy = _policy(plan, descriptors, 3, task=8, microbatch=8)
    events = []
    execute_point(
        plan,
        policy,
        [(0, 32, cases)],
        lambda _: None,
        expected_descriptors=descriptors,
        on_event=events.append,
    )
    done = [event for event in events if event["event"] == "completed"]
    assert sorted(event["start"] for event in done) == [0, 8, 16, 24]
    assert len({event["worker_pid"] for event in done}) == 2
    assert all(event["peak_rss_bytes"] > 0 for event in done)
    assert sum(event["setup_seconds"] > 0 for event in done) == 2
    peak = max(event["peak_rss_bytes"] for event in done)
    print(f"Distance 9, p=.003, spawned native worker peak RSS: {peak} bytes")


def test_stop_request_drains_submitted_ranges_and_resumes_the_remaining_ranges():
    plan, descriptors = _point(_fixture_config(12, toy={"width": 1}))
    cases = tuple(descriptors)
    policy = _policy(plan, descriptors, 3, task=4, microbatch=2, in_flight=2)
    rows, events = {}, []
    execute_point(
        plan,
        policy,
        [(0, 12, cases)],
        partial(_collect_rows, destination=rows),
        expected_descriptors=descriptors,
        on_event=events.append,
        stop_requested=lambda: bool(rows),
    )
    assert [event["start"] for event in events if event["event"] == "submitted"] == [0, 4]
    assert sorted(key[2] for key in rows) == list(range(8))
    execute_point(
        plan,
        _policy(plan, descriptors, 1, task=3, microbatch=2),
        [(8, 12, cases)],
        partial(_collect_rows, destination=rows),
        expected_descriptors=descriptors,
    )
    assert sorted(key[2] for key in rows) == list(range(12))
