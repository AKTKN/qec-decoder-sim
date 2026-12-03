from dataclasses import replace
from pathlib import Path

import pytest

from qec_decoder_sim.benchmark.api import preflight
from qec_decoder_sim.benchmark.config import ExperimentSpec
from qec_decoder_sim.benchmark.runtime import resources
from qec_decoder_sim.benchmark.runtime.observations import RunObservations
from qec_decoder_sim.benchmark.runtime.scratch import pbs_scratch


def test_discovery_intersects_scheduler_cpu_and_memory(monkeypatch):
    gib = 1024**3
    monkeypatch.setattr(
        resources, "_cgroup_limits", lambda _: ([("cgroup:test", 48)], [("cgroup:test", 24 * gib)])
    )
    monkeypatch.setattr(resources.os, "sched_getaffinity", lambda _: set(range(64)))
    monkeypatch.setattr(
        resources,
        "pbs_limits",
        lambda _: ([("PBS.select.ncpus", 96)], [("PBS.select.mem", 32 * gib)]),
    )
    snapshot = resources.discover_resources(environ={"PBS_JOBID": "99.server", "PBS_NP": "1"})
    assert snapshot.cpu_limit == 48
    assert snapshot.memory_limit <= 24 * gib
    assert ("PBS.select.mem", 32 * gib) in snapshot.memory_sources
    assert ("PBS_NP", 1) not in snapshot.cpu_sources
    assert not snapshot.memory_is_fallback


@pytest.fixture
def scenario(tmp_path):
    repository = Path(__file__).resolve().parents[2]
    source = ExperimentSpec.from_yaml(repository / "examples/surface_memory_z/small.yaml")
    return replace(
        source,
        points=source.points[:1],
        sampling=replace(source.sampling, shots_per_point=8),
        execution=replace(source.execution, cpus=1),
        storage=replace(source.storage, path=tmp_path / "durable/run"),
    )


def test_preflight_compiles_without_creating_run(scenario):
    result = preflight(scenario, revision="preflight-test")
    assert result["revision"] == "preflight-test"
    assert result["expected_decoder_rows"] == 8 * len(scenario.cases)
    assert result["available_output_bytes"] > 0
    assert result["estimated_uncompressed_writer_row_bytes"] > 0
    assert all(policy["cpus"] == 1 for policy in result["point_policies"].values())
    assert not scenario.storage.path.parent.exists()


def test_private_pbs_staging_never_moves_durable_path(scenario, tmp_path):
    staging = tmp_path / "site-temp"
    staging.mkdir()
    env = {"PBS_JOBID": "99.server", "TMPDIR": str(staging)}
    with pbs_scratch(scenario, env) as spec:
        scratch = spec.storage.scratch_directory
        assert scratch.is_relative_to(staging) and scratch.is_dir()
        assert spec.storage.path == scenario.storage.path
        assert spec.science_id == scenario.science_id
    assert not scratch.exists()
    with pbs_scratch(
        scenario, {"PBS_JOBID": "99.server", "TMPDIR": str(staging / "absent")}
    ) as spec:
        assert spec.storage.scratch_directory is None
    invalid = replace(scenario, storage=replace(scenario.storage, path=staging / "durable"))
    with pytest.raises(ValueError, match="durable output"), pbs_scratch(invalid, env):
        pass


def test_resource_observations_are_bounded_and_report_durable_inventory():
    observed = RunObservations()
    assert observed.sample() is not None
    assert observed.sample() is None
    record = observed.summary({"generation": 4, "segments": [{"rows": 11, "size": 29}]})
    assert record["samples"] == 1
    assert record["durable_generation"] == 4
    assert record["durable_decoder_rows"] == 11
    assert record["durable_parquet_files"] == 1
    assert record["durable_parquet_bytes"] == 29
    assert record["observed_peak_process_tree_rss_bytes"] > 0
