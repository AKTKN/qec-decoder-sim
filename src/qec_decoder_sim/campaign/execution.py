"""Execute verified campaign points with the existing durable dataset runner."""

from __future__ import annotations

import os
import platform
import socket
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import uuid4

from ..benchmark.config import ExecutionSpec, StorageSpec
from ..benchmark.dataset.config import DatasetAnalysisSpec
from ..benchmark.dataset.identity import canonical_json, file_digest
from ..benchmark.dataset.policy import LoggingSpec, StoppingPolicy
from ..benchmark.dataset.runner import DatasetRunResult, _preflight_prepared, _run_prepared
from ..benchmark.runtime.resources import ResourceSnapshot, discover_resources
from ..benchmark.runtime.scratch import pbs_scratch
from ..benchmark.storage.coordinator import atomic_write
from .lock import ResolvedCampaign, point_from_lock
from .spec import RuntimeProfile


@dataclass(frozen=True, slots=True)
class PointInvocation:
    name: str
    points: tuple[dict, ...]
    cases: tuple[dict, ...]
    policy: StoppingPolicy
    analysis: DatasetAnalysisSpec
    execution: ExecutionSpec
    storage: StorageSpec
    logging: LoggingSpec


def _selected(plan: ResolvedCampaign, shard: str | None) -> tuple[dict, ...]:
    if shard is None:
        return plan.points
    selected = tuple(point for point in plan.points if point["point_store_id"] == shard)
    if len(selected) != 1:
        raise ValueError(f"No shard for full point store id {shard!r}")
    return selected


def _scheduler_memory(text: str) -> int:
    shifts = {"kb": 10, "mb": 20, "gb": 30, "tb": 40}
    return int(text[:-2]) << shifts[text[-2:].lower()]


def _execution(runtime: RuntimeProfile, allocation: ResourceSnapshot) -> ExecutionSpec:
    selected = runtime.execution
    scheduler = runtime.scheduler
    if scheduler.kind == "pbs":
        cpus = min(selected.cpus or scheduler.cpus_per_node, allocation.cpu_limit)
        memory = min(_scheduler_memory(scheduler.memory), allocation.memory_limit)
        selected = replace(
            selected, cpus=cpus, memory_limit=min(selected.memory_limit or memory, memory)
        )
    return selected


def _invocation(
    plan: ResolvedCampaign,
    point: dict,
    runtime: RuntimeProfile,
    allocation: ResourceSnapshot,
    policy: StoppingPolicy | None = None,
) -> PointInvocation:
    policy = policy or plan.policy
    return PointInvocation(
        plan.name,
        (point,),
        tuple(point["cases"]),
        policy,
        DatasetAnalysisSpec(**point["analysis"]),
        _execution(runtime, allocation),
        runtime.storage,
        runtime.logging,
    )


def preflight_campaign(
    plan: ResolvedCampaign,
    *,
    runtime: RuntimeProfile,
    shard: str | None = None,
) -> dict:
    """Validate prepared artifacts and capacity using descriptors and resource records."""
    selected = _selected(plan, shard)
    scheduler = runtime.scheduler
    allocation = discover_resources()
    if scheduler.kind == "pbs" and "PBS_JOBID" not in os.environ:
        cpus = scheduler.cpus_per_node
        memory = _scheduler_memory(scheduler.memory)
        allocation = ResourceSnapshot(
            cpus,
            memory,
            (("requested_pbs_cpus", cpus),),
            (("requested_pbs_memory", memory),),
            False,
        )
    records = []
    for point in selected:
        invocation = _invocation(plan, point, runtime, allocation)
        with pbs_scratch(invocation, os.environ) as resolved:
            record = _preflight_prepared(
                resolved,
                lambda p: point_from_lock(plan, p, resolved.policy, matrices=False),
                allocation=allocation,
            )
        records.extend(record["points"])
    return {
        "experiment": plan.name,
        "lock_sha256": plan.sha256,
        "path": str(runtime.storage.path),
        "allocation": asdict(allocation),
        "installation": plan.installation,
        "selected_points": len(selected),
        "configured_points": len(plan.points),
        "max_additional_decoder_rows": sum(
            point["max_additional_decoder_rows"] for point in records
        ),
        "points": records,
    }


def run_campaign(
    plan: ResolvedCampaign,
    *,
    runtime: RuntimeProfile,
    shard: str | None = None,
    max_shots: int | None = None,
    policy: StoppingPolicy | None = None,
    stop_requested=None,
    on_summary=None,
) -> DatasetRunResult:
    """Run a prepared campaign or one shard, continuing compatible committed prefixes."""
    from .pbs import verify_installation

    selected = _selected(plan, shard)
    actual = discover_resources()
    policy = policy or plan.policy
    if (policy.version, policy.error_metric, policy.confidence_level) != (
        plan.policy.version,
        plan.policy.error_metric,
        plan.policy.confidence_level,
    ):
        raise ValueError("Campaign overrides may change only completion budgets")
    if max_shots is not None:
        policy = replace(policy, max_shots=max_shots)
    environment = runtime.scheduler.environment
    if environment is not None and environment.receipt is not None:
        verify_installation(environment.receipt)
    stop = stop_requested or (lambda: False)
    execution_id = uuid4().hex
    context = {
        "execution_id": execution_id,
        "campaign_lock_sha256": plan.sha256,
        "stopping_policy": policy.to_dict(),
    }
    outcomes = []
    dataset_id = None
    for point in selected:
        if stop():
            break
        invocation = _invocation(plan, point, runtime, actual, policy)
        with pbs_scratch(invocation, os.environ) as resolved:
            result = _run_prepared(
                resolved,
                lambda p: point_from_lock(plan, p, resolved.policy, matrices=True),
                configured_points=len(plan.points),
                configured_cases=len(point["cases"]),
                receipt=context,
                stop_requested=stop,
                on_summary=on_summary,
            )
        outcomes.extend(result.points)
        dataset_id = result.dataset_id or dataset_id
    if dataset_id is not None:
        _execution_receipt(plan, runtime, context, actual, selected, outcomes, stop())
    return DatasetRunResult(
        runtime.storage.path,
        dataset_id,
        tuple(outcomes),
        len(selected),
        len(plan.points),
        max(len(point["cases"]) for point in selected),
        max(len(point["cases"]) for point in plan.points),
        stop(),
    )


def _execution_receipt(plan, runtime, context, allocation, selected, outcomes, interrupted) -> Path:
    path = runtime.storage.path / "executions" / context["execution_id"] / "execution.json"
    path.parent.mkdir(parents=True)
    receipt = {
        "schema_version": 1,
        **context,
        "lock": str(plan.path),
        "runtime": str(runtime.path),
        "runtime_sha256": file_digest(runtime.path),
        "experiment": plan.name,
        "host": socket.gethostname(),
        "platform": platform.platform(),
        "python": sys.executable,
        "installation": plan.installation,
        "scheduler_job_id": os.environ.get("PBS_JOBID"),
        "allocation": asdict(allocation),
        "storage": str(runtime.storage.path),
        "requested_scratch": str(runtime.storage.scratch_directory)
        if runtime.storage.scratch_directory
        else None,
        "requested_execution": runtime.execution.to_dict(),
        "selected_shards": [point["point_store_id"] for point in selected],
        "outcomes": [asdict(outcome) for outcome in outcomes],
        "interrupted": interrupted,
    }
    atomic_write(path, canonical_json(receipt))
    return path
