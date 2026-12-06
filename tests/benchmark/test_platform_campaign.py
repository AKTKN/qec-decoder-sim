"""Prepared campaign relocation, continuation and scheduler behavior."""

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.benchmark.runtime.resources import discover_resources
from qec_decoder_sim.campaign import (
    load_campaign_lock,
    load_runtime_profile,
    preflight_campaign,
    prepare_campaign,
    run_campaign,
)
from qec_decoder_sim.campaign.pbs import submit_campaign


def _experiment():
    return {
        "schema_version": 4,
        "experiment": {"name": "platform_test"},
        "sources": [
            {
                "id": "surface",
                "kind": "builtin",
                "provider_version": 1,
                "provider": "stim.surface_code.rotated_memory_z",
                "parameters": {
                    "distance": 3,
                    "rounds": 3,
                    "p": 0.003,
                    "noise": dict.fromkeys(
                        (
                            "after_clifford_depolarization",
                            "before_round_data_depolarization",
                            "before_measure_flip_probability",
                            "after_reset_flip_probability",
                        ),
                        "p",
                    ),
                },
            }
        ],
        "decoders": [
            {
                "id": "matching",
                "adapter": "pymatching",
                "views": ["z_only"],
                "parameters": {"enable_correlations": False},
            }
        ],
        "sampling": {"root_seed": 88, "max_shots": 259},
        "analysis": {"metrics": {"surface": "logical_bit_parity_per_round"}},
    }


def _runtime(path, *, cpus=1, pbs=False, ipc=None):
    scheduler = {"kind": "local"}
    if pbs:
        scheduler = {
            "kind": "pbs",
            "cpus_per_node": 2,
            "memory": "8gb",
            "walltime": "00:20:00",
            "environment": {"kind": "python", "executable": "./venv path/bin/python"},
        }
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "storage": {"path": "out", "checkpoint": "auto"},
                "execution": {
                    "cpus": cpus,
                    "tuning": "auto" if ipc is None else {"ipc_buffer_bytes": ipc},
                },
                "scheduler": scheduler,
            }
        )
    )
    return load_runtime_profile(path)


def _scientific_rows(path):
    rows = list(open_dataset(path).iter_batches(rows_per_batch=31))
    return (
        np.concatenate([batch.shot_id for batch in rows]),
        np.concatenate([batch.actual_obs_value for batch in rows]),
        np.concatenate([batch.decoder.estimated_obs_value for batch in rows]),
        np.concatenate([batch.decoder.correction_weight for batch in rows]),
    )


def test_campaign_relocation_and_resume_preserve_prefix(tmp_path, monkeypatch):
    path = tmp_path / "preparation" / "benchmark.lock.json"
    plan = prepare_campaign(_experiment(), output=path, offline=True)
    relocated = tmp_path / "relocated with spaces"
    shutil.copytree(path.parent, relocated)
    profile = _runtime(relocated / "runtime.yaml", ipc="64MiB")
    monkeypatch.chdir(tmp_path)
    copied = load_campaign_lock(relocated / path.name)
    assert copied.sha256 == plan.sha256 and copied.points == plan.points
    layout = preflight_campaign(copied, runtime=profile)
    assert layout["max_additional_decoder_rows"] == 259
    [point] = layout["points"]
    runtime_plan = point["runtime_plan"]
    assert runtime_plan["result_bytes"] == runtime_plan["requested_ipc_buffer_bytes"] == 64 * 2**20
    assert runtime_plan["ipc_target_slots"] == 1
    installation = layout["installation"]
    [decoder] = installation["decoders"]
    assert decoder["adapter"] == "pymatching"
    assert set(decoder["module_origins"]) >= {"pymatching._cpp_pymatching"}
    assert Path(installation["sampler"]["native_origin"]).is_file()

    prefix = run_campaign(copied, runtime=profile, max_shots=129)
    assert prefix.complete and prefix.decoder_rows == 129
    original = _scientific_rows(profile.storage.path)
    [point_root] = (profile.storage.path / "points").iterdir()
    initial_segments = {p: p.read_bytes() for p in (point_root / "segments").glob("*.parquet")}
    assert initial_segments
    profile = _runtime(profile.path, cpus=min(3, discover_resources().cpu_limit), ipc="auto")
    shard = plan.points[0]["point_store_id"]
    outcome = run_campaign(copied, runtime=profile, shard=shard)
    assert outcome.complete and outcome.decoder_rows == 259
    for before, after in zip(original, _scientific_rows(profile.storage.path), strict=True):
        np.testing.assert_array_equal(before, after[:129])
    assert open_dataset(profile.storage.path).verify().column("shots").to_pylist() == [259]
    assert all(p.read_bytes() == initial_segments[p] for p in initial_segments)

    reference = tmp_path / "reference"
    reference.mkdir()
    fresh = run_campaign(plan, runtime=_runtime(reference / "runtime.yaml"))
    assert fresh.points[0].point_store_id == outcome.points[0].point_store_id
    assert fresh.points[0].case_ids == outcome.points[0].case_ids
    for left, right in zip(
        _scientific_rows(fresh.path), _scientific_rows(outcome.path), strict=True
    ):
        np.testing.assert_array_equal(left, right)


def test_campaign_dry_run_inventory_and_tamper_detection(tmp_path):
    location = tmp_path / "ready plan"
    plan = prepare_campaign(_experiment(), output=location / "benchmark.lock.json", offline=True)
    interpreter = location / "venv path" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.symlink_to(sys.executable)
    runtime = _runtime(location / "runtime.yaml", pbs=True)
    assert runtime.scheduler.environment.executable == interpreter
    submission = submit_campaign(plan, runtime=runtime, output=tmp_path / "jobs", dry_run=True)
    job = submission["jobs"][0]
    script = Path(job["script"]).read_text()
    assert "#PBS -l select=1:ncpus=2:mem=8gb" in script
    assert "'" + str(runtime.scheduler.environment.executable) + "'" in script
    assert job["point_store_id"] in script and "--expected-lock-sha256" in script
    assert len(job["case_ids"]) == 1
    assert not list((tmp_path / "jobs").glob("*.submission.json"))
    updated = _runtime(runtime.path, pbs=True, ipc="512MiB")
    regenerated = submit_campaign(plan, runtime=updated, output=tmp_path / "new", dry_run=True)
    assert runtime.execution.tuning.ipc_buffer_bytes is None
    assert updated.execution.tuning.ipc_buffer_bytes == 512 * 2**20
    assert submission["lock_sha256"] == regenerated["lock_sha256"]
    assert submission["runtime_sha256"] != regenerated["runtime_sha256"]
    assert regenerated["runtime_sha256"] in Path(regenerated["jobs"][0]["script"]).read_text()
    bad = location / plan.points[0]["sampling"]["artifact"]["path"]
    bad.write_bytes(b"error(0.3) D0 L0")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_campaign_lock(plan.path)


def test_pbs_auto_memory_respects_discovery_without_qstat(tmp_path):
    from qec_decoder_sim.benchmark.runtime.resources import ResourceSnapshot
    from qec_decoder_sim.campaign.execution import _execution

    profile = _runtime(tmp_path / "runtime.yaml", cpus=2, pbs=True)
    fallback_bytes = 2 * 1024**3
    discovered = ResourceSnapshot(1, fallback_bytes, memory_is_fallback=True)
    adjusted = _execution(profile, discovered)
    assert adjusted.memory_limit == fallback_bytes
    assert adjusted.cpus == 1


def test_measured_memory_stop_preserves_prefix_for_native_resume(tmp_path, monkeypatch):
    from qec_decoder_sim.benchmark.runtime.memory import MemoryPressureError, MemoryWatch

    cpus = discover_resources().cpu_limit
    if cpus < 2:
        pytest.skip("requires two CPUs for a spawn worker")
    plan = prepare_campaign(_experiment(), output=tmp_path / "lock.json", offline=True)
    path = tmp_path / "runtime.yaml"
    legacy = _runtime(path)
    prefix = run_campaign(plan, runtime=legacy, max_shots=129)
    assert prefix.decoder_rows == 129
    old_rows = _scientific_rows(prefix.path)

    spec = yaml.safe_load(path.read_text())
    spec["execution"] = {
        "cpus": 2,
        "memory_limit": "1GiB",
        "tuning": {"worker_admission": "measured", "task_shots": 64},
    }
    path.write_text(yaml.safe_dump(spec))
    runtime = load_runtime_profile(path)
    calls = []

    def trigger_after_submit(watch):
        calls.append(1)
        if watch.parent.children(recursive=True):
            raise MemoryPressureError(watch.threshold_bytes, watch.threshold_bytes)

    with monkeypatch.context() as patch:
        patch.setattr(MemoryWatch, "check", trigger_after_submit)
        with pytest.raises(MemoryPressureError, match="resume from committed progress"):
            run_campaign(plan, runtime=runtime)
    assert calls
    [point] = (prefix.path / "points").iterdir()
    assert "memory_stop" in json.loads((point / "summary.json").read_text())["runtime"]
    assert open_dataset(prefix.path).verify().column("shots").to_pylist() == [129]

    resumed = run_campaign(plan, runtime=runtime)
    assert resumed.complete and resumed.decoder_rows == 259
    assert resumed.dataset_id == prefix.dataset_id
    for before, after in zip(old_rows, _scientific_rows(resumed.path), strict=True):
        np.testing.assert_array_equal(before, after[:129])
    assert open_dataset(resumed.path).verify().column("shots").to_pylist() == [259]
