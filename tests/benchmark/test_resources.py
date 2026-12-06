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
GIB = 2**30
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
    with pytest.raises(ValueError, match="task_shots.*writer capacity"):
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


def test_large_allocation_fits_default_slots_for_the_wide_result_witness():
    # Ten metadata fields contribute 73 bytes per shot and 5 KiB of fixed overhead.
    case = replace(MATCHING, metadata_bytes_per_shot=73, num_metadata_fields=10)
    allocation = ResourceSnapshot(96, 350 * GIB)
    cases = (case.case_id,)
    auto = plan_resources(ExecutionSpec(), task_profiles=(case,), snapshot=allocation)
    assert auto.workers == 95
    assert auto.max_in_flight_tasks == auto.ipc_target_slots == 190
    assert auto.result_bytes == allocation.memory_limit // 8
    task_bytes = auto.reserved_result_bytes(16384, cases)
    assert task_bytes == 8_168_448
    assert auto.result_bytes >= 190 * task_bytes
    assert auto.to_dict()["fair_share_task_shots"] >= 16384
    assert auto.writer_bytes == 64 * MIB

    for cap, slots in ((64 * MIB, 8), (2 * GIB, 190)):
        tuning = ExecutionTuning(task_shots=16384, ipc_buffer_bytes=cap)
        plan = plan_resources(
            ExecutionSpec(tuning=tuning), task_profiles=(case,), snapshot=allocation,
        )
        assert plan.workers == 95 and plan.max_in_flight_tasks == 190
        assert plan.result_bytes == plan.requested_ipc_buffer_bytes == cap
        assert plan.ipc_target_slots == min(190, cap // task_bytes) == slots
        assert plan.to_dict()["fair_share_task_shots"] is None
        if slots < 95:
            assert any("IPC budget limits" in reason for reason in plan.reasons)


@pytest.mark.parametrize(("memory", "workers"), [(2 * GIB, 8), (4 * GIB, 19)])
def test_auto_ipc_yields_memory_to_resident_workers(memory, workers):
    plan = plan_resources(
        ExecutionSpec(), task_profiles=CASES, snapshot=ResourceSnapshot(96, memory),
        parent_bytes=128 * MIB,
    )
    minimum_worker_bytes = plan.worker_model_bytes + RELAY.scratch_bytes_per_shot
    available = memory * 9 // 10 - plan.parent_bytes - 2 * plan.writer_bytes
    assert available // minimum_worker_bytes == plan.workers == workers
    assert (available - memory // 8) // minimum_worker_bytes < workers
    assert plan.result_bytes == available - workers * minimum_worker_bytes
    assert plan.scratch_bytes_per_worker >= RELAY.scratch_bytes_per_shot
    assert plan.parent_bytes + 2 * plan.writer_bytes + plan.result_bytes + workers * (
        plan.worker_model_bytes + plan.scratch_bytes_per_worker
    ) <= memory * 9 // 10


def test_fixed_task_above_legacy_cap_can_raise_auto_budget_for_useful_slots():
    case = replace(MATCHING, model_bytes=0, metadata_bytes_per_shot=118)
    tuning = ExecutionTuning(task_shots=100_000)
    plan = plan_resources(
        ExecutionSpec(tuning=tuning), task_profiles=(case,),
        snapshot=ResourceSnapshot(9, 2 * GIB), writer_bytes=24 * MIB, parent_bytes=128 * MIB,
    )
    result = plan.reserved_result_bytes(tuning.task_shots, (case.case_id,))
    assert result > 64 * MIB
    assert plan.workers == plan.ipc_target_slots == 8
    assert plan.result_bytes == 8 * result > plan.memory_limit // 8
    assert plan.task_shots == tuning.task_shots
    with pytest.raises(ValueError, match="ipc_buffer_bytes=.*cannot fit task_shots"):
        plan_resources(
            ExecutionSpec(tuning=replace(tuning, ipc_buffer_bytes=64 * MIB)),
            task_profiles=(case,), snapshot=MACHINE, parent_bytes=128 * MIB,
        )


def test_serial_budget_charges_native_construction_and_model_once():
    # Retained bytes include the isolated native process and its model buffers.
    native = replace(
        RELAY, adapter="tesseract_upstream_matrix", model_bytes=1100 * MIB,
        construction_extra_bytes=300 * MIB, scratch_bytes_per_shot=20 * MIB,
        microbatch_capable=True,
    )
    plan = plan_resources(
        ExecutionSpec(cpus=1, tuning=ExecutionTuning(decoder_microbatch_shots=16)),
        task_profiles=(native,), snapshot=MACHINE, parent_bytes=220 * MIB,
    )
    assert plan.workers == 0 and plan.ipc_target_slots == 1
    assert plan.microbatch_shots[native.case_id] == (16,)
    assert plan.scratch_bytes_per_worker == 320 * MIB
    assert (
        plan.parent_bytes + 2 * plan.writer_bytes + plan.result_bytes + native.model_bytes
        + plan.cache_bytes + plan.scratch_bytes_per_worker
    ) == plan.memory_limit * 9 // 10
    with pytest.raises(ValueError, match="ipc_buffer_bytes=.*exceeds available memory"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(ipc_buffer_bytes=GIB)),
            task_profiles=(native,), snapshot=MACHINE, parent_bytes=plan.parent_bytes,
        )


def test_explicit_ipc_and_in_flight_limits_are_independent():
    caps = {"decoder_microbatch_shots": 1, "max_in_flight_tasks": 1, "ipc_buffer_bytes": MIB}
    plan = plan_resources(
        ExecutionSpec(tuning=ExecutionTuning(**caps)), task_profiles=CASES, snapshot=MACHINE,
    )
    assert plan.workers == 7 and plan.ipc_target_slots == plan.max_in_flight_tasks == 1
    assert plan.result_bytes == MIB
    assert any("max_in_flight_tasks limit" in reason for reason in plan.reasons)
    for cap in (True, 0, -1, "4GiB"):
        with pytest.raises(ValueError, match="ipc_buffer_bytes must be a positive integer"):
            plan_resources(
                ExecutionSpec(tuning=ExecutionTuning(ipc_buffer_bytes=cap)),
                task_profiles=CASES, snapshot=MACHINE,
            )
    with pytest.raises(ValueError, match="cannot fit one shot"):
        plan_resources(
            ExecutionSpec(tuning=ExecutionTuning(ipc_buffer_bytes=4096)),
            task_profiles=CASES, snapshot=MACHINE,
        )


def test_measured_admission_uses_cpu_budget_with_bounded_buffers():
    snapshot = ResourceSnapshot(96, 350 * GIB)
    case = replace(MATCHING, model_bytes=59 * GIB)
    estimated = plan_resources(ExecutionSpec(), task_profiles=(case,), snapshot=snapshot)
    measured = plan_resources(
        ExecutionSpec(tuning=ExecutionTuning(worker_admission="measured")),
        task_profiles=(case,),
        snapshot=snapshot,
    )
    assert estimated.workers == 5
    assert "memory_stop_bytes" not in estimated.to_dict()
    assert measured.workers == 95
    assert measured.memory_stop_bytes == 350 * GIB * 95 // 100
    assert measured.ipc_target_slots >= measured.workers
    assert measured.result_bytes == 350 * GIB // 8
