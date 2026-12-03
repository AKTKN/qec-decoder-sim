"""Deterministic allocation and capacity tests."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from qec_decoder_sim.benchmark.config import ExecutionSpec, ExecutionTuning
from qec_decoder_sim.benchmark.runtime import resources
from qec_decoder_sim.benchmark.runtime.resources import (
    CaseResources,
    ResourceSnapshot,
    discover_resources,
    plan_resources,
)

MIB = 2**20
MATCHING = CaseResources("matching:xyz", "pymatching", 720, 1, 0, 24 * MIB, 1000, True)
RELAY = CaseResources("relay:xyz", "relay_bp", 720, 1, 5, 24 * MIB, 512_000, True, 2)
MACHINE = ResourceSnapshot(8, 2048 * MIB)
CASES = (MATCHING, RELAY)


def fake_proc(tmp_path, monkeypatch, mounts, membership, *, host_memory=12 * 1024 * MIB):
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self/mountinfo").write_text(mounts)
    (proc / "self/cgroup").write_text(membership)
    monkeypatch.setattr(resources.os, "sched_getaffinity", lambda _: set(range(12)), raising=False)
    monkeypatch.setattr(
        resources.psutil, "virtual_memory", lambda: SimpleNamespace(available=host_memory)
    )
    return proc


def cgroup_values(directory, **controls):
    directory.mkdir(parents=True, exist_ok=True)
    for name, value in controls.items():
        (directory / name.replace("__", ".")).write_text(str(value))


def test_cgroup_v2_ancestor_and_scheduler_limits(tmp_path, monkeypatch):
    cgroup = tmp_path / "cgroup mount"
    child = cgroup / "child"
    cgroup_values(
        cgroup, cpu__max="350000 100000", memory__max=4 * 1024 * MIB, memory__current=1024 * MIB
    )
    cgroup_values(child, cpu__max="max 100000", memory__max="max", memory__current=0)
    escape = str(cgroup).replace(" ", r"\040")
    proc = fake_proc(
        tmp_path,
        monkeypatch,
        f"11 9 0:11 /scope {escape} rw - cgroup2 cgroup rw\n",
        "0::/scope/child\n",
    )
    snapshot = discover_resources(
        proc=proc, environ={"SLURM_CPUS_PER_TASK": "2", "SLURM_MEM_PER_CPU": "1024"}
    )
    assert snapshot.cpu_limit == 2
    assert snapshot.memory_limit == 2048 * MIB
    assert dict(snapshot.cpu_sources)[f"cgroup:{cgroup}"] == 3
    assert dict(snapshot.memory_sources)[f"cgroup:{cgroup}"] == 3 * 1024 * MIB
    assert not snapshot.memory_is_fallback


def test_cgroup_v1_nested_limited_by_tight_memory_headroom(tmp_path, monkeypatch):
    cpu = tmp_path / "cpu"
    memory = tmp_path / "memory"
    cgroup_values(cpu, cpu__cfs_quota_us=50000, cpu__cfs_period_us=100000)
    cgroup_values(memory, memory__limit_in_bytes=2**63 - 4096)
    cgroup_values(
        memory / "job", memory__limit_in_bytes=3 * 1024 * MIB, memory__usage_in_bytes=800 * MIB
    )
    proc = fake_proc(
        tmp_path,
        monkeypatch,
        f"10 9 0:10 / {cpu} rw - cgroup cgroup rw,cpu,cpuacct\n"
        f"11 9 0:11 / {memory} rw - cgroup cgroup rw,memory\n",
        "5:cpu,cpuacct:/job\n6:memory:/job\n",
    )
    snapshot = discover_resources(proc=proc, environ={})
    assert snapshot.cpu_limit == 1
    assert snapshot.memory_limit == (3072 - 800) * MIB
    assert not snapshot.memory_is_fallback
    plan = plan_resources(ExecutionSpec(), task_profiles=CASES, snapshot=snapshot)
    assert plan.cpus == 1 and plan.workers == 0


def test_unknown_allocation_uses_fallback_and_accepts_explicit_override(tmp_path, monkeypatch):
    proc = fake_proc(tmp_path, monkeypatch, "", "")
    snapshot = discover_resources(proc=proc, environ={"PBS_NP": "9"})
    assert snapshot.cpu_limit == 9
    assert snapshot.memory_is_fallback
    assert snapshot.memory_limit == 2048 * MIB
    explicit = plan_resources(
        ExecutionSpec(cpus=8, memory_limit=3072 * MIB), task_profiles=CASES, snapshot=snapshot
    )
    assert explicit.memory_limit == 3072 * MIB
    assert explicit.workers == 7
    with pytest.raises(ValueError, match="available"):
        plan_resources(
            ExecutionSpec(memory_limit=16 * 1024 * MIB), task_profiles=CASES, snapshot=snapshot
        )


def test_memory_can_limit_resident_workers_and_candidates():
    memory = 512 * MIB
    plan = plan_resources(
        ExecutionSpec(cpus=8),
        task_profiles=CASES,
        snapshot=replace(MACHINE, memory_limit=memory),
        parent_bytes=128 * MIB,
    )
    assert plan.workers == 1
    assert plan.cpus == 8
    assert plan.memory_limit == memory
    assert plan.microbatch_shots["matching:xyz"] == (1,)
    assert plan.microbatch_shots["relay:xyz"] == (1, 4, 16, 32)
    assert any("limited by available memory" in reason for reason in plan.reasons)
    estimated_peak = (
        plan.parent_bytes
        + 2 * plan.writer_bytes
        + plan.result_bytes
        + plan.workers * (plan.worker_model_bytes + plan.scratch_bytes_per_worker)
    )
    assert estimated_peak <= memory * 9 // 10

    profile = replace(RELAY, scratch_bytes_per_shot=4 * MIB)
    bounded = plan_resources(
        ExecutionSpec(cpus=8),
        task_profiles=(MATCHING, profile),
        snapshot=replace(MACHINE, memory_limit=memory),
        parent_bytes=128 * MIB,
    )
    assert bounded.microbatch_shots["relay:xyz"][-1] < plan.microbatch_shots["relay:xyz"][-1]


def test_overrides_are_respected_or_rejected_before_execution():
    with pytest.raises(ValueError, match="available allocation"):
        plan_resources(ExecutionSpec(cpus=9), snapshot=MACHINE, task_profiles=CASES)
    with pytest.raises(ValueError, match="batch-capable"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(decoder_microbatch_shots=2)),
            snapshot=MACHINE,
            task_profiles=(MATCHING,),
        )
    with pytest.raises(ValueError, match="one 256-shot sampling block"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(decoder_microbatch_shots=257)),
            snapshot=MACHINE,
            task_profiles=CASES,
        )
    with pytest.raises(ValueError, match="exceeds fixed task_shots"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(task_shots=4, decoder_microbatch_shots=5)),
            snapshot=MACHINE,
            task_profiles=CASES,
        )
    with pytest.raises(ValueError, match="bounded IPC"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(task_shots=10_000_000)),
            snapshot=MACHINE,
            task_profiles=CASES,
        )
    with pytest.raises(ValueError, match="memory limit cannot fit"):
        plan_resources(
            ExecutionSpec(memory_limit=1),
            snapshot=MACHINE,
            task_profiles=CASES,
        )
    plan = plan_resources(
        ExecutionSpec(cpus=4, tuning=ExecutionTuning(97, 7, 5)),
        snapshot=MACHINE,
        task_profiles=CASES,
        writer_bytes=8 * MIB,
    )
    assert plan.workers == 3
    assert plan.task_shots == 97
    assert plan.max_in_flight_tasks == 5
    assert plan.writer_bytes == 8 * MIB
    assert plan.microbatch_shots == {"matching:xyz": (1,), "relay:xyz": (7,)}


def test_wide_schemas_consume_larger_result_reservations():
    wide = replace(RELAY, metadata_bytes_per_shot=1024, num_metadata_fields=16)
    plan = plan_resources(ExecutionSpec(), snapshot=MACHINE, task_profiles=(MATCHING, wide))
    match = (MATCHING.case_id,)
    relay = (wide.case_id,)
    for cases in (match, relay, match + relay):
        used = plan.reserved_result_bytes(32, cases)
        assert plan.result_capacity_shots(cases, used) == 32
        assert plan.result_capacity_shots(cases, used - 1) == 31
        assert plan.result_capacity_shots(cases, 1) == 0
    assert plan.reserved_result_bytes(32, relay) > 5 * plan.reserved_result_bytes(32, match)
    with pytest.raises(ValueError, match="unique, known"):
        plan.reserved_result_bytes(1, (MATCHING.case_id, "missing"))


def test_writer_budget_also_caps_a_task():
    case = replace(RELAY, writer_row_bytes=20)
    per_shot = case.result_bytes_per_shot + 40
    budget = 1024 + 11 * per_shot
    plan = plan_resources(
        ExecutionSpec(),
        task_profiles=(case,),
        snapshot=MACHINE,
        writer_bytes=budget,
    )
    assert plan.result_capacity_shots((case.case_id,)) == 11
    with pytest.raises(ValueError, match="writer buffer"):
        plan_resources(ExecutionSpec(), task_profiles=(case,), snapshot=MACHINE, writer_bytes=1024)
