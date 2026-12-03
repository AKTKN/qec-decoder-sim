"""Version 2 run, worker re-entry, and wide observable persistence."""

from dataclasses import replace

import numpy as np
import pytest

from qec_decoder_sim.benchmark import DecoderBatch, EvaluatedBatch, ExperimentSpec, open_run, run
from qec_decoder_sim.benchmark.config import BB_PROVIDER
from qec_decoder_sim.benchmark.models import MetadataSchema
from qec_decoder_sim.benchmark.statistics import count_batch
from qec_decoder_sim.benchmark.storage.codec import BatchLayout


def _experiment(path):
    return ExperimentSpec.from_mapping(
        {
            "schema_version": 2,
            "experiment": {
                "name": "bb runtime fixture",
                "circuit": {
                    "provider": BB_PROVIDER,
                    "provider_version": 1,
                    "parameters": {"codes": ["bb72"], "rounds": 2, "p_values": [0.003]},
                },
            },
            "decoders": [{"id": "bp", "adapter": "relay_bp", "views": ["xyz", "z_only"]}],
            "sampling": {"root_seed": 17, "shots_per_point": 41},
            "execution": {"cpus": 1, "tuning": {"task_shots": 5}},
            "storage": {
                "path": str(path),
                "compaction": True,
                "tuning": {"row_group_bytes": "1KiB"},
            },
        }
    )


def _rows(result):
    return {
        (item.sample_set_id, item.decoder_case_id, item.shot_id): (
            item.actual_obs_value.tobytes(),
            item.estimated_obs_value.tobytes(),
            item.correction_weight,
            {key: val.item() for key, val in item.metadata.items()},
        )
        for item in result.iter_shots()
    }


def test_v2_bb_resume_in_spawn_and_compact_keeps_all_observables(tmp_path):
    spec = _experiment(tmp_path / "resume")
    stop = False

    def callback(event):
        nonlocal stop
        if event["event"] == "completed":
            stop = True

    partial = run(spec, on_progress=callback, stop_requested=lambda: stop)
    before = partial.summary
    assert before["decoder_rows"] == 10
    assert not before["complete"]
    partial_rows = _rows(partial)
    resumed_spec = replace(
        spec,
        execution=replace(
            spec.execution,
            cpus=2,
            tuning=replace(spec.execution.tuning, task_shots=7),
        ),
    )
    resumed = run(resumed_spec)
    repeat = run(_experiment(tmp_path / "repeat"))
    final_rows = _rows(open_run(resumed.path))
    assert len(final_rows) == 82
    assert final_rows == _rows(repeat)
    assert all(final_rows[key] == value for key, value in partial_rows.items())
    assert resumed.summary["progress_generation"] >= before["progress_generation"] + 2
    assert resumed.summary["complete"]
    manifest = resumed.manifest
    [point] = manifest["points"]
    assert point["provider"] == BB_PROVIDER
    assert [entry["logical_id"] for entry in point["observable_table"]] == [
        f"L{index}" for index in range(12)
    ]
    assert "binary_sha256" in manifest["environment"]["native_builds"]["relay-bp"]
    for data in resumed.summary["cases"]:
        assert data["code_n"] == 72 and data["code_k"] == 12
        assert len(data["observable_counts"]) == 12
        assert sum(item["k"] for item in data["observable_counts"]) >= data["k"]
    assert all(len(item[0]) == len(item[1]) == 12 for item in final_rows.values())


def test_wide_arrow_slice_keeps_independent_block_and_last_bit_counts():
    predicted = np.zeros((4, 12), dtype=bool)
    predicted[1, [0, 8, 11]] = True
    predicted[2, 11] = True
    batch = EvaluatedBatch(
        "sample",
        "case",
        9,
        DecoderBatch(predicted, np.zeros(4)),
        np.zeros_like(predicted),
    )
    layout = BatchLayout(12, MetadataSchema())
    [read] = layout.decode(layout.encode(batch).slice(1, 2))
    assert read.shot_id.tolist() == [10, 11]
    np.testing.assert_array_equal(read.decoder.estimated_obs_value, predicted[1:3])
    counts = count_batch(read)
    assert counts.n == counts.k == 2
    assert counts.per_observable == (1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 2)


def test_native_build_identity_changes_resume_key(tmp_path, monkeypatch):
    from qec_decoder_sim.benchmark import api

    spec = _experiment(tmp_path / "run")
    result = run(spec)
    original = api._environment

    def different_native_binary(cases):
        environment = original(cases)
        environment["native_builds"]["relay-bp"]["binary_sha256"] = "0" * 64
        return environment

    monkeypatch.setattr(api, "_environment", different_native_binary)
    with pytest.raises(ValueError, match="identity changed"):
        run(spec)
    assert open_run(result.path).summary["decoder_rows"] == 82
