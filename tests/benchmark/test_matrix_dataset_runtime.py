"""Bounded native dataset replay with distinct adaptive stops for paired DEM models."""

import json
import os
from dataclasses import replace
from math import sqrt
from statistics import NormalDist

import numpy as np
import pytest

from qec_decoder_sim.benchmark import DatasetSpec, SamplingIdentity, open_dataset, run_dataset
from qec_decoder_sim.benchmark.config import GENERATOR, MATRIX_RELAY, NOISE_KNOBS
from qec_decoder_sim.benchmark.dataset.policy import LOGICAL_OR_NONCONVERGED
from qec_decoder_sim.benchmark.runtime.resources import discover_resources
from qec_decoder_sim.benchmark.sampling import DemSampler
from qec_decoder_sim.benchmark.storage.coordinator import load_progress

_ATOM = 256
_CAP = 517
_ERROR_CAP = 115
_PRECISION = 0.12
_WRITER_BYTES = 128 * 1024


def _spec(path, scratch, *, cpus, task, microbatch, ipc="auto"):
    parameters = {"pre_iter": 1, "num_sets": 0, "set_max_iter": 0}
    return DatasetSpec.from_mapping(
        {
            "schema_version": 3,
            "experiment": {
                "name": "surface_matrix_runtime",
                "circuit": {
                    "provider": GENERATOR,
                    "provider_version": 1,
                    "parameters": {
                        "distances": [3],
                        "rounds": 7,
                        "p_values": [0.003],
                        "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                    },
                },
            },
            "sampling": {
                "root_seed": 20261203,
                "max_shots": _CAP,
                "error_metric": LOGICAL_OR_NONCONVERGED,
            },
            "decoders": [
                {"id": "raw", "adapter": "relay_bp", "views": ["xyz"], "parameters": parameters},
                {
                    "id": "merged",
                    "adapter": MATRIX_RELAY,
                    "views": ["xyz"],
                    "preprocessing": {},
                    "parameters": parameters,
                },
            ],
            "execution": {
                "cpus": cpus,
                "tuning": {
                    "task_shots": task, "decoder_microbatch_shots": microbatch,
                    "ipc_buffer_bytes": ipc,
                },
            },
            "storage": {
                "path": str(path),
                "scratch_directory": str(scratch),
                "compaction": True,
                "tuning": {
                    "writer_buffer_bytes": _WRITER_BYTES,
                    "row_group_bytes": 8 * 1024,
                    "segment_bytes": 128 * 1024,
                },
            },
        }
    )


def _rows(dataset, label):
    rows = np.concatenate(
        [
            np.rec.fromarrays(
                (
                    batch.shot_id,
                    batch.actual_obs_value[:, 0],
                    batch.decoder.estimated_obs_value[:, 0],
                    batch.decoder.correction_weight,
                    batch.decoder.metadata["relay_bp.iterations"],
                    batch.decoder.metadata["relay_bp.converged"],
                ),
                names=("id", "truth", "predicted", "cost", "iterations", "converged"),
            )
            for batch in dataset.iter_batches(decoder=label, rows_per_batch=31)
        ]
    )
    rows.sort(order="id")
    np.testing.assert_array_equal(rows["id"], np.arange(len(rows)))
    return rows


def _assert_prefix(dataset, label, reference, count):
    rows = _rows(dataset, label)
    assert rows.dtype == reference[label].dtype
    assert len(rows) == count and rows.tobytes() == reference[label][:count].tobytes()
    return rows


def _cases(dataset):
    return {case.row["decoder"]: case for case in dataset.iter_cases()}


def _verify_counts(snapshot, rows):
    misses = rows["truth"] != rows["predicted"]
    nonconverged = ~rows["converged"]
    failures = np.count_nonzero(misses | nonconverged)
    row = snapshot.row
    assert row["shots"] == len(rows)
    assert row["errors"] == np.count_nonzero(misses)
    assert row["per_observable_errors"] == [row["errors"]]
    assert row["nonconverged_count"] == np.count_nonzero(nonconverged)
    assert row["failure_count"] == row["stopping_errors"] == failures
    z = NormalDist().inv_cdf(0.975)
    n = len(rows)
    rate = failures / n
    relative_half_width = z * sqrt(rate * (1 - rate) / n + z**2 / (4 * n**2))
    relative_half_width /= (1 + z**2 / n) * rate
    assert row["relative_ci_half_width"] == pytest.approx(relative_half_width)
    return relative_half_width


def test_matrix_and_raw_native_adaptive_stops_resume_and_extend(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    cpus = min(3, discover_resources().cpu_limit)
    fixed = _spec(tmp_path / "fixed", scratch, cpus=cpus, task=107, microbatch=13, ipc="64MiB")
    events = []
    fixed_result = run_dataset(fixed, on_progress=events.append)
    assert fixed_result.complete and fixed_result.decoder_rows == 2 * _CAP
    if cpus > 1:
        assert any(e["event"] == "completed" and e["worker_pid"] != os.getpid() for e in events)
    fixed_reader = open_dataset(fixed_result.path)
    fixed_cases = _cases(fixed_reader)
    reference = {label: _rows(fixed_reader, label) for label in fixed_cases}
    for case in fixed_cases.values():
        assert case.row["satisfied_conditions"] == ["max_shots"]
    assert fixed_reader.verify().equals(fixed_reader.summary())

    model_case = fixed_cases["merged"]
    matrix_artifact = model_case.read_case_artifact("weight.json")
    model = json.loads(matrix_artifact)
    assert model["num_mechanisms"] < model["num_source_mechanisms"]
    assert model["joint_distribution_preserved"]
    assert model_case.state.record["view"]["preprocessing"] == model["spec"]
    assert set(model_case.state.record["artifacts"]) == {
        "weight.json",
        "detector_map.json",
        "view.raw.dem",
    }
    sampler = DemSampler(
        model_case.read_point_artifact("sampling.raw.dem").decode(),
        SamplingIdentity(**model_case.manifest["sampling_identity"]),
        _CAP,
    )
    original_truth = np.concatenate(
        [sampler.block(block).actual_obs_value[:, 0] for block in range(3)]
    )
    for rows in reference.values():
        np.testing.assert_array_equal(rows["truth"], original_truth)

    adaptive = _spec(tmp_path / "adaptive", scratch, cpus=1, task=137, microbatch=7, ipc="64MiB")
    seed = run_dataset(adaptive, decoders=["raw"], policy=replace(adaptive.policy, max_shots=7))
    reader = open_dataset(seed.path)
    assert seed.complete and seed.decoder_rows == 7
    old_raw = _cases(reader)["raw"]
    _assert_prefix(reader, "raw", reference, 7)
    adaptive = replace(
        adaptive,
        policy=replace(
            adaptive.policy, max_errors=_ERROR_CAP, target_relative_ci_half_width=_PRECISION
        ),
    )
    interrupted_events = []

    def stop_requested():
        return any(e["event"] == "completed" and e["stop"] > _ATOM for e in interrupted_events)

    midway = run_dataset(
        adaptive, on_progress=interrupted_events.append, stop_requested=stop_requested
    )
    assert midway.interrupted and not midway.complete and midway.decoder_rows == 2 * _ATOM
    assert midway.dataset_id == seed.dataset_id
    assert any(
        e["event"] == "admission_end" and e["discarded_rows"] > 0 for e in interrupted_events
    )
    paused = _cases(reader)
    assert paused["raw"].state.record == old_raw.state.record
    assert paused["raw"].row["satisfied_conditions"] == ["max_errors"]
    assert paused["merged"].row["satisfied_conditions"] == []
    for label in paused:
        _assert_prefix(reader, label, reference, _ATOM)

    resumed = replace(
        adaptive,
        execution=replace(
            adaptive.execution,
            cpus=min(2, cpus),
            tuning=replace(
                adaptive.execution.tuning, task_shots=101, decoder_microbatch_shots=19,
                ipc_buffer_bytes=None,
            ),
        ),
    )
    continued_events = []
    continued = run_dataset(
        resumed,
        decoders=["merged"],
        policy=replace(resumed.policy, max_errors=None),
        on_progress=continued_events.append,
    )
    assert continued.complete and not continued.interrupted and continued.decoder_rows == 2 * _ATOM
    completed = [e for e in continued_events if e["event"] == "completed"]
    assert completed and all(e["case_ids"] == ("merged:xyz",) for e in completed)
    if cpus > 1:
        assert any(e["worker_pid"] != os.getpid() for e in completed)
    stopped = _cases(reader)
    assert stopped["raw"].row["satisfied_conditions"] == ["max_errors"]
    assert stopped["raw"].row["max_errors"] == _ERROR_CAP
    assert stopped["merged"].row["max_errors"] is None
    assert stopped["merged"].row["satisfied_conditions"] == ["target_precision"]
    assert stopped["merged"].row["precision_met"] is True
    raw_rows = _assert_prefix(reader, "raw", reference, _ATOM)
    merged_rows = _assert_prefix(reader, "merged", reference, 2 * _ATOM)
    assert _verify_counts(stopped["raw"], raw_rows) > _PRECISION
    assert _verify_counts(stopped["merged"], merged_rows) <= _PRECISION

    final_caps = {"raw": _ATOM + 3, "merged": _CAP}
    for label, cap in final_caps.items():
        extension = run_dataset(
            resumed,
            decoders=[label],
            policy=replace(fixed.policy, max_shots=cap),
        )
        assert extension.complete and extension.decoder_rows == cap
        assert extension.dataset_id == seed.dataset_id
    assert reader.verify(rows_per_batch=29).equals(reader.summary())
    final = _cases(reader)
    for label, case in final.items():
        reference_case = fixed_cases[label]
        assert case.state.record == reference_case.state.record == stopped[label].state.record
        for field in ("physical_point_id", "point_store_id", "sample_set_id"):
            assert case.row[field] == reference_case.row[field] == old_raw.row[field]
        assert case.row["satisfied_conditions"] == ["max_shots"]
        rows = _assert_prefix(reader, label, reference, final_caps[label])
        _verify_counts(case, rows)
    assert final["merged"].read_case_artifact("weight.json") == matrix_artifact

    [point_root] = (reader.path / "points").iterdir()
    progress = load_progress(point_root, dataset=True)
    runtime = progress["runtime"]
    assert runtime["observations"]["logging_level"] == "summary"
    assert runtime["plan"]["requested_ipc_buffer_bytes"] is None
    assert runtime["observations"]["peak_reserved_result_bytes"] <= runtime["plan"]["result_bytes"]
    assert runtime["writer_peak_buffered_bytes"] <= _WRITER_BYTES
    assert sum(segment["rows"] for segment in progress["segments"]) == sum(final_caps.values())
    assert len(list(point_root.rglob("*.parquet"))) == len(progress["segments"]) <= 6
    assert not list(reader.path.rglob("*.jsonl"))
    assert not list(scratch.iterdir())
