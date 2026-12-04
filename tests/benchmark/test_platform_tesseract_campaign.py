"""Prepared public Tesseract campaigns and allocation-aware continuation."""

import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import replace
from importlib import metadata

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.benchmark.runtime.resources import ResourceSnapshot, discover_resources
from qec_decoder_sim.benchmark.serial import PointExecutor
from qec_decoder_sim.campaign import (
    load_campaign_lock,
    load_runtime_profile,
    preflight_campaign,
    prepare_campaign,
    run_campaign,
)
from qec_decoder_sim.campaign.lock import point_from_lock
from qec_decoder_sim.campaign.pbs import submit_campaign

_GIB = 1024**3


@pytest.fixture(autouse=True)
def public_tesseract():
    try:
        version = metadata.version("tesseract-decoder")
    except metadata.PackageNotFoundError:
        pytest.skip("requires the installed public Tesseract package")
    if "+qec.1" in version:
        pytest.skip("requires the public Tesseract package, separate from the historical fork")


def _case(name="native", adapter="tesseract_upstream", **options):
    return {
        "id": name,
        "adapter": adapter,
        "views": ["xyz"],
        "parameters": {"num_det_orders": 21, "det_order_method": "Index", **options},
    }


def _experiment(*cases):
    return {
        "schema_version": 4,
        "experiment": {"name": "native_tesseract_test"},
        "sources": [
            {
                "id": "surface",
                "kind": "builtin",
                "provider": "stim.surface_code.rotated_memory_z",
                "provider_version": 1,
                "parameters": {
                    "distance": 3,
                    "rounds": 1,
                    "p": 0.01,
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
        "decoders": list(cases),
        "sampling": {"root_seed": 88, "max_shots": 259},
        "analysis": {"metrics": {"surface": "logical_endpoint"}},
    }


def _runtime(path, *, store, cpus=1, task=37, microbatch=1, workspace=None, memory=None, pbs=False):
    tuning = {"task_shots": task, "decoder_microbatch_shots": microbatch}
    if workspace is not None:
        tuning["native_workspace_bytes"] = workspace
    scheduler = {"kind": "local"}
    if pbs:
        scheduler = {
            "kind": "pbs",
            "cpus_per_node": 4,
            "memory": "8gb",
            "walltime": "00:15:00",
            "environment": {"kind": "python", "executable": sys.executable},
        }
    execution = {"cpus": cpus, "tuning": tuning}
    if memory is not None:
        execution["memory_limit"] = memory
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "storage": {"path": str(store), "compaction": False},
                "execution": execution,
                "scheduler": scheduler,
            }
        )
    )
    return load_runtime_profile(path)


def _rows(path):
    groups = defaultdict(list)
    for batch in open_dataset(path).iter_batches(rows_per_batch=31):
        groups[batch.decoder_case_id, batch.sample_set_id].append(
            (
                batch.shot_id,
                batch.actual_obs_value,
                batch.decoder.estimated_obs_value,
                batch.decoder.correction_weight,
                batch.logical_mismatch,
                *(batch.decoder.metadata[name] for name in sorted(batch.decoder.metadata)),
            )
        )
    return {
        key: tuple(np.concatenate(values) for values in zip(*rows, strict=True))
        for key, rows in groups.items()
    }


def test_21_order_campaign_replays_prefix_and_initializes_verified_workers(tmp_path):
    allocation = discover_resources()
    cpus = min(3, allocation.cpu_limit)
    if cpus < 2:
        pytest.skip("spawned worker comparison requires two available CPUs")
    memory = min(
        (
            value
            for name, value in allocation.memory_sources
            if name != "unknown_allocation_fallback"
        ),
        default=allocation.memory_limit,
    )
    memory = "2560MiB" if memory >= 2560 * 2**20 else None
    native = _case(det_order_method="BFS", pqlimit=400, seed=17)
    matrix = _case("shared", "tesseract_upstream_matrix", pqlimit=400)
    peer = {"id": "matching", "adapter": "pymatching", "views": ["xyz"]}
    locked = prepare_campaign(
        _experiment(native, matrix, peer),
        output=tmp_path / "prepared/benchmark.lock.json",
        offline=True,
    )
    [point] = locked.points
    for case in point["cases"][:2]:
        artifact = case["files"]["native.json"]
        receipt = json.loads((locked.path.parent / artifact["path"]).read_bytes())
        assert len(receipt["detector_orders"]) == 21
        assert artifact["sha256"] == case["record"]["artifacts"]["native.json"]
    assert "native.json" not in point["cases"][2]["files"]

    result = tmp_path / "continued"
    serial = _runtime(tmp_path / "serial.yaml", store=result)
    parallel = _runtime(
        tmp_path / "parallel.yaml",
        store=result,
        cpus=cpus,
        task=23,
        microbatch=4,
        memory=memory,
    )
    assert run_campaign(locked, runtime=serial, max_shots=129).decoder_rows == 129 * 3
    prefix = _rows(result)
    saved = {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in result.glob("points/*/segments/*.parquet")
    }
    assert saved
    [preflight] = preflight_campaign(locked, runtime=parallel)["points"]
    assert preflight["runtime_plan"]["workers"] >= 1
    if memory is not None:
        assert preflight["runtime_plan"]["workers"] == cpus - 1
    assert run_campaign(locked, runtime=parallel).decoder_rows == 259 * 3

    fresh_dir = tmp_path / "fresh"
    fresh = _runtime(tmp_path / "fresh.yaml", store=fresh_dir, task=51, microbatch=16)
    assert run_campaign(locked, runtime=fresh).decoder_rows == 259 * 3
    continued, complete = _rows(result), _rows(fresh_dir)
    assert continued.keys() == complete.keys() == prefix.keys()
    for key, columns in continued.items():
        assert key[1] == point["sample_set_id"]
        np.testing.assert_array_equal(columns[0], np.arange(259))
        for nth, column in enumerate(columns):
            np.testing.assert_array_equal(column[:129], prefix[key][nth])
            np.testing.assert_array_equal(column, complete[key][nth])
    assert open_dataset(result).verify().column("shots").to_pylist() == [259] * 3
    assert all(
        hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in saved.items()
    )
    assert "tesseract_decoder" not in sys.modules

    pbs = _runtime(tmp_path / "pbs.yaml", store=tmp_path / "pbs-result", pbs=True)
    submission = submit_campaign(locked, runtime=pbs, output=tmp_path / "jobs", dry_run=True)
    [job] = submission["jobs"]
    assert job["point_store_id"] == point["point_store_id"]
    assert job["script"].endswith(".pbs")


def test_native_resource_admission_does_not_scale_scratch_by_order_or_microbatch(
    tmp_path, monkeypatch
):
    locked = prepare_campaign(
        _experiment(_case(num_det_orders=31, det_beam=65535, pqlimit=12_000_000)),
        output=tmp_path / "prepared/benchmark.lock.json",
        offline=True,
    )
    runtime = _runtime(tmp_path / "runtime.yaml", store=tmp_path / "none", cpus=96, microbatch=16)
    record = locked.points[0]["cases"][0]
    resources = record["resources"]
    assert resources["retained_bytes"] > 384 * 1024**2
    assert resources["temporary_bytes_per_shot"] > _GIB

    def plan(allocation):
        monkeypatch.setattr(
            "qec_decoder_sim.campaign.execution.discover_resources",
            lambda: ResourceSnapshot(96, allocation),
        )
        [point] = preflight_campaign(locked, runtime=runtime)["points"]
        return point["runtime_plan"]

    large, small = plan(350 * _GIB), plan(12 * _GIB)
    assert 1 <= small["workers"] < large["workers"] < 95
    [profile] = large["task_profiles"]
    assert profile["fixed_scratch_bytes"] == resources["temporary_bytes_per_shot"]
    assert profile["scratch_bytes_per_shot"] < 1024
    assert large["microbatch_shots"][record["local_id"]] == (16,)
    with pytest.raises(ValueError, match=r"bytes.*12000000.*models/"):
        plan(_GIB)

    runtime = _runtime(
        tmp_path / "declared.yaml",
        store=tmp_path / "none",
        cpus=96,
        microbatch=16,
        workspace="2GiB",
    )
    bounded = plan(12 * _GIB)
    assert bounded["workers"] > small["workers"]
    assert bounded["task_profiles"][0]["fixed_scratch_bytes"] < profile["fixed_scratch_bytes"]
    assert record["record"]["parameters"]["pqlimit"] == 12_000_000


def test_case_identity_binds_scientific_settings_and_realized_receipt(tmp_path):
    first = [2, 0, 4, 7, 6, 1, 5, 3]
    second = [5, 1, 0, 6, 4, 3, 7, 2]
    variants = [
        _case("baseline", seed=1),
        _case("different_seed", seed=2),
        _case("different_count", seed=1, num_det_orders=20),
        _case("different_method", seed=1, det_order_method="BFS"),
        _case("literal", num_det_orders=None, det_order_method=None, det_orders=[first, second]),
        _case("swapped", num_det_orders=None, det_order_method=None, det_orders=[second, first]),
        _case("different_beam", seed=1, det_beam=6),
    ]
    locked = prepare_campaign(
        _experiment(*variants),
        output=tmp_path / "prepared/benchmark.lock.json",
        offline=True,
    )
    [point] = locked.points
    assert len({case["sample_set_id"] for case in locked.points}) == 1
    assert len({case["record"]["decoder_case_id"] for case in point["cases"]}) == len(variants)

    prepared = point_from_lock(locked, point, locked.policy, matrices=True)
    case = prepared.plan.prepared_cases["baseline_xyz"]
    wrong = replace(case, native_artifacts=("0" * 64, None))
    plan = replace(
        prepared.plan, cases=prepared.plan.cases[:1], prepared_cases={"baseline_xyz": wrong}
    )
    with pytest.raises(ValueError, match="receipt differs from the prepared case"):
        PointExecutor(plan)

    artifact = locked.path.parent / point["cases"][0]["files"]["native.json"]["path"]
    artifact.write_bytes(artifact.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Campaign checksum mismatch"):
        load_campaign_lock(locked.path)


def test_unlimited_native_queue_uses_operational_workspace(tmp_path):
    sentinel = 2**64 - 1
    locked = prepare_campaign(
        _experiment(_case(num_det_orders=2, det_beam=65535, pqlimit=sentinel)),
        output=tmp_path / "prepared/benchmark.lock.json",
        offline=True,
    )
    [case] = locked.points[0]["cases"]
    assert case["resources"]["kind"] == "unavailable"
    run_dir = tmp_path / "sentinel"
    selected = _runtime(tmp_path / "runtime.yaml", store=run_dir, workspace="640MiB")
    [point] = preflight_campaign(locked, runtime=selected)["points"]
    [profile] = point["runtime_plan"]["task_profiles"]
    assert profile["model_bytes"] >= 640 * 2**20
    assert profile["fixed_scratch_bytes"] == 0
    assert case["record"]["parameters"]["pqlimit"] == sentinel
    assert run_campaign(locked, runtime=selected, max_shots=8).decoder_rows == 8
    assert open_dataset(run_dir).verify().column("shots").to_pylist() == [8]
