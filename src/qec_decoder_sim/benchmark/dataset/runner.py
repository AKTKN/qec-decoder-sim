"""Execution and preflight for dataset point stores."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import psutil
from threadpoolctl import threadpool_limits

from ..api import _MIB, _durable_mkdir, _existing_parent, _filesystem
from ..runtime import execute_point
from ..runtime.memory import MemoryPressureError
from ..runtime.observations import RuntimeRecorder
from ..runtime.resources import ResourceSnapshot, discover_resources
from ..statistics import stopping_decision
from ..storage.coordinator import atomic_write, load_progress, pending_ranges, run_lock
from ..storage.dataset import (
    CaseRegistration,
    DatasetCaseState,
    DatasetStore,
    dataset_states,
    validate_dataset_segments,
)
from .admission import OrderedAdmission
from .config import DatasetSpec
from .identity import canonical_json
from .planning import PreparedDatasetPoint, prepare_dataset_point
from .policy import StoppingPolicy
from .repository import (
    initialize_dataset,
    initialize_store,
    read_case,
    read_dataset,
    read_store,
    save_case_artifacts,
    store_path,
)

if TYPE_CHECKING:
    import pyarrow as pa

    from .reader import DatasetBatch, DatasetShot


@dataclass(frozen=True, slots=True)
class PointOutcome:
    point_store_id: str
    case_ids: tuple[str, ...]
    complete: bool
    decoder_rows: int
    progress_generation: int


@dataclass(frozen=True, slots=True)
class DatasetRunResult:
    """Snapshot of the selected policies and path to the full dataset."""

    path: Path
    dataset_id: str | None
    points: tuple[PointOutcome, ...]
    selected_points: int
    configured_points: int
    selected_cases_per_point: int
    configured_cases_per_point: int
    interrupted: bool

    @property
    def complete(self) -> bool:
        return len(self.points) == self.selected_points and all(p.complete for p in self.points)

    @property
    def decoder_rows(self) -> int:
        return sum(point.decoder_rows for point in self.points)

    def summary(self, **filters) -> pa.Table:
        """Read a typed summary of the current committed dataset."""
        from .reader import open_dataset

        return open_dataset(self.path).summary(**filters)

    def iter_batches(self, *, rows_per_batch: int = 4096, **filters) -> Iterator[DatasetBatch]:
        """Read the current committed batches for the supplied dataset filters."""
        from .reader import open_dataset

        return open_dataset(self.path).iter_batches(rows_per_batch=rows_per_batch, **filters)

    def iter_shots(self, *, rows_per_batch: int = 4096, **filters) -> Iterator[DatasetShot]:
        """Read the current committed shots for the supplied dataset filters."""
        from .reader import open_dataset

        return open_dataset(self.path).iter_shots(rows_per_batch=rows_per_batch, **filters)


def _select(spec, distances, p_values, decoders, modes, constructions, policy):
    selected = spec.select(
        distances=distances,
        p_values=p_values,
        decoders=decoders,
        modes=modes,
        constructions=constructions,
    )
    if policy is not None:
        if not isinstance(policy, StoppingPolicy):
            raise TypeError("policy must be a StoppingPolicy")
        selected = replace(selected, policy=policy)
    if _filesystem(_existing_parent(spec.storage.path)) in {"tmpfs", "ramfs"}:
        raise ValueError("The durable dataset directory must use persistent storage")
    return selected


def preflight_dataset(
    spec: DatasetSpec,
    *,
    distances: Sequence[int] | None = None,
    p_values: Sequence[float | str] | None = None,
    decoders: Sequence[str] | None = None,
    modes: Sequence[str] | None = None,
    constructions: Sequence[str] | None = None,
    policy: StoppingPolicy | None = None,
    revision: str | None = None,
) -> dict:
    """Prepare only selected points and inspect compatible checkpoints without writing."""
    selected = _select(spec, distances, p_values, decoders, modes, constructions, policy)
    return _preflight_prepared(
        selected, lambda point: prepare_dataset_point(selected, point),
        revision=revision, configured_points=len(spec.points),
    )


def _preflight_prepared(
    selected, prepare, *, revision=None, allocation=None, configured_points=None
) -> dict:
    """Inspect prepared points and compatible checkpoints without writing."""
    allocation = allocation or discover_resources()
    root = selected.storage.path
    try:
        dataset = read_dataset(root)
    except FileNotFoundError:
        dataset = None
    if dataset is not None and dataset["name"] != selected.name:
        raise ValueError(f"Incompatible dataset name at {root}")
    if (root / "run_manifest.json").exists():
        raise ValueError(f"Legacy run directory cannot be used as a dataset: {root}")
    records = []
    with threadpool_limits(limits=1):
        for point in selected.points:
            prepared = prepare(point)
            path = store_path(root, prepared.identity)
            states = _preflight_states(path, dataset, prepared)
            decisions = []
            active = []
            expected_rows = 0
            for local, item in _unique_cases(prepared):
                state = states.get(item.decoder_case_id)
                n = 0 if state is None else state.counts.n
                if state is None:
                    status = "missing"
                elif stopping_decision(state.counts, selected.policy).complete:
                    status = "complete" if state.policy == selected.policy else "policy_satisfied"
                else:
                    status = "reopened" if state.decision.complete else "resume"
                if status in ("missing", "resume", "reopened"):
                    active.append(local)
                    expected_rows += selected.policy.max_shots - n
                decisions.append(
                    {
                        "decoder_case_id": item.decoder_case_id,
                        "alias": local,
                        "status": status,
                        "committed_shots": n,
                        "policy": selected.policy.to_dict(),
                    }
                )
            _, runtime, _ = prepared.runtime(
                selected,
                allocation,
                tuple(active) or tuple(alias for alias, _ in _unique_cases(prepared)),
            )
            estimate = 0
            if active:
                for profile in runtime.task_profiles:
                    identity = prepared.cases[profile.case_id].decoder_case_id
                    n = states[identity].counts.n if identity in states else 0
                    estimate += max(256, profile.writer_row_bytes) * (selected.policy.max_shots - n)
            records.append(
                {
                    **prepared.identity.point,
                    "physical_point_id": prepared.identity.physical_point_id,
                    "sample_set_id": prepared.identity.sample_set_id,
                    "point_store_id": prepared.identity.point_store_id,
                    "path": str(path),
                    "cases": decisions,
                    "runtime_plan": runtime.to_dict(),
                    "max_additional_decoder_rows": expected_rows,
                    "planning_storage_bytes": estimate + (128 * _MIB if active else 0),
                }
            )
            del prepared
    parent = _existing_parent(root)
    return {
        "dataset": selected.name,
        "output_path": str(root),
        "revision": revision,
        "configured_points": len(selected.points) if configured_points is None else configured_points,
        "selected_points": len(selected.points),
        "durable_filesystem": _filesystem(parent),
        "available_output_bytes": psutil.disk_usage(parent).free,
        "staging_path": str(selected.storage.scratch_directory or root),
        "allocation": asdict(allocation),
        "max_additional_decoder_rows": sum(row["max_additional_decoder_rows"] for row in records),
        "planning_storage_bytes": sum(row["planning_storage_bytes"] for row in records),
        "points": records,
    }


def _preflight_states(
    path: Path, dataset: dict | None, prepared: PreparedDatasetPoint
) -> dict[str, DatasetCaseState]:
    if not path.exists():
        return {}
    if dataset is None:
        raise ValueError(f"Point store has no dataset identity: {path}")
    try:
        with run_lock(path, exclusive=False, dataset=True):
            manifest = read_store(path, dataset, expected=prepared.identity)
            progress = load_progress(path, dataset=True)
            states = dataset_states(progress, manifest["point_store_id"], manifest["sample_set_id"])
            validate_dataset_segments(path, progress, states)
            for _, item in _unique_cases(prepared):
                if item.decoder_case_id in states:
                    read_case(path, states[item.decoder_case_id].record)
            return states
    except FileNotFoundError:
        if (path / "progress.json").exists():
            raise
        return {}


def run_dataset(
    spec: DatasetSpec,
    *,
    distances: Sequence[int] | None = None,
    p_values: Sequence[float | str] | None = None,
    decoders: Sequence[str] | None = None,
    modes: Sequence[str] | None = None,
    constructions: Sequence[str] | None = None,
    policy: StoppingPolicy | None = None,
    revision: str | None = None,
    on_progress: Callable[[dict], None] | None = None,
    on_summary: Callable[[dict], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> DatasetRunResult:
    """Run only the selected cases, extending compatible committed prefixes."""
    selected = _select(spec, distances, p_values, decoders, modes, constructions, policy)
    return _run_prepared(
        selected, lambda point: prepare_dataset_point(selected, point),
        configured_points=len(spec.points), configured_cases=len(spec.cases),
        revision=revision, on_progress=on_progress, on_summary=on_summary,
        stop_requested=stop_requested,
    )


def _run_prepared(
    selected, prepare, *, configured_points: int, configured_cases: int,
    revision=None, on_progress=None, on_summary=None, stop_requested=None, receipt=None,
) -> DatasetRunResult:
    """Run one prepared-point stream through the durable dataset transaction."""
    stop = stop_requested or (lambda: False)
    allocation = discover_resources()
    root = None
    job = {
        "revision": revision, "job_id": os.environ.get("PBS_JOBID") or uuid4().hex,
        **(receipt or {}),
    }
    outcomes = []
    with threadpool_limits(limits=1):
        for point in selected.points:
            if stop():
                break
            prepared = prepare(point)
            if root is None:
                root = initialize_dataset(selected.storage.path, selected.name, revision)
            path = store_path(selected.storage.path, prepared.identity)
            _durable_mkdir(path)
            with run_lock(path, exclusive=True, dataset=True):
                outcomes.append(
                    _run_point(
                        selected,
                        root,
                        path,
                        prepared,
                        allocation,
                        job,
                        stop,
                        on_progress,
                        on_summary,
                    )
                )
            del prepared
    return DatasetRunResult(
        selected.storage.path,
        root["dataset_id"] if root else None,
        tuple(outcomes),
        len(selected.points),
        configured_points,
        len(selected.cases),
        configured_cases,
        stop(),
    )


def _unique_cases(prepared: PreparedDatasetPoint):
    seen = set()
    for alias, identity in prepared.cases.items():
        if identity.decoder_case_id not in seen:
            seen.add(identity.decoder_case_id)
            yield alias, identity


def _run_point(
    spec: DatasetSpec,
    dataset: dict,
    path: Path,
    prepared: PreparedDatasetPoint,
    allocation: ResourceSnapshot,
    job: dict,
    stop: Callable[[], bool],
    on_progress: Callable[[dict], None] | None,
    on_summary: Callable[[dict], None] | None,
) -> PointOutcome:
    snapshot = prepared.config_snapshot
    if snapshot is None:
        snapshot = replace(spec, points=(prepared.plan.prepared.point,)).to_dict()
    manifest = initialize_store(path, dataset, prepared.identity, snapshot, job["revision"])
    progress = load_progress(path, dataset=True) if (path / "progress.json").exists() else None
    point_id = manifest["point_store_id"]
    sample_id = manifest["sample_set_id"]
    previous = {} if progress is None else dataset_states(progress, point_id, sample_id)
    active = tuple(
        alias
        for alias, identity in _unique_cases(prepared)
        if identity.decoder_case_id not in previous
        or not stopping_decision(previous[identity.decoder_case_id].counts, spec.policy).complete
    )
    plan, runtime, decision_memory = prepared.runtime(
        spec, allocation, active or tuple(alias for alias, _ in _unique_cases(prepared))
    )
    writer_bytes = runtime.writer_bytes
    tuning = spec.storage.tuning
    segment_bytes = tuning.segment_bytes or 128 * _MIB
    row_group_bytes = tuning.row_group_bytes or min(4 * _MIB, writer_bytes // 4, segment_bytes)
    store = DatasetStore(
        path,
        point_id,
        sample_id,
        writer_bytes=writer_bytes,
        row_group_bytes=row_group_bytes,
        segment_bytes=segment_bytes,
        checkpoint_seconds=spec.storage.checkpoint_interval or 600,
        scratch_directory=spec.storage.scratch_directory,
    )
    before = store.progress["generation"]
    registrations = []
    for alias, item in prepared.cases.items():
        if item.decoder_case_id in previous:
            read_case(path, previous[item.decoder_case_id].record)
            record = item.record
        else:
            record = save_case_artifacts(path, item)
        registrations.append(
            CaseRegistration(record, prepared.layouts[alias], spec.policy, asdict(spec.analysis))
        )
    store.configure(registrations, provenance=job)
    case_ids = tuple(sorted({item.decoder_case_id for item in prepared.cases.values()}))
    point = prepared.identity.point
    labels = {"distance": point.get("distance"), "p": point.get("p"), "point_store_id": point_id}
    recorder = RuntimeRecorder(path, spec.logging, on_progress, summary_notify=on_summary)
    memory_pressure = None
    measured_plan = (
        {"workers": runtime.workers, "cpus": runtime.cpus, "memory_stop_bytes": runtime.memory_stop_bytes}
        if runtime.memory_stop_bytes is not None else {}
    )
    recorder({"event": "point_start", **labels, **job, **measured_plan, "already_complete": not active})

    if active and not stop():
        mapping = {alias: prepared.cases[alias].decoder_case_id for alias in active}
        descriptors = {alias: prepared.descriptors[alias] for alias in active}
        admission = OrderedAdmission(store, mapping, descriptors)
        coverage = {
            (sample_id, alias): store.committed_coverage.get((sample_id, case_id), [])
            for alias, case_id in mapping.items()
        }
        ranges = pending_ranges(coverage, sample_id, active, spec.policy.max_shots)

        def consume(result) -> None:
            generation = store.progress["generation"]
            admission(result)
            if store.progress["generation"] != generation:
                _emit_commit(recorder, store)

        try:
            execute_point(
                plan,
                runtime,
                ranges,
                consume,
                expected_descriptors=descriptors,
                on_event=recorder,
                stop_requested=stop,
                ordered=True,
                active_case=admission.active,
                expected_sampler=prepared.identity.sampler_fingerprint,
            )
        except MemoryPressureError as error:
            memory_pressure = error
        finally:
            if not store.tainted:
                generation = store.progress["generation"]
                store.flush()
                if store.progress["generation"] != generation:
                    _emit_commit(recorder, store)
                recorder(
                    {
                        "event": "admission_end",
                        "discarded_rows": admission.discard_partial(),
                        "writer_peak_buffered_bytes": store.peak_buffered_bytes,
                    }
                )
        if spec.storage.compaction is not False and not stop() and memory_pressure is None:
            store.compact(min_segments=2 if spec.storage.compaction else 4)
        observations = recorder.summary(
            store.progress, store.progress.get("runtime", {}).get("observations")
        )
        observations["observed_data_generation"] = observations.pop("durable_generation")
        store.set_runtime(
            {
                "plan": runtime.to_dict(),
                "decision_reserve_bytes": decision_memory,
                "observations": observations,
                "writer_peak_buffered_bytes": store.peak_buffered_bytes,
                **job,
                **({"memory_stop": str(memory_pressure)} if memory_pressure else {}),
            }
        )

    outcome = PointOutcome(
        point_id,
        case_ids,
        all(store.state(identify).decision.complete for identify in case_ids),
        sum(store.state(identify).counts.n for identify in case_ids),
        store.progress["generation"],
    )
    if before != store.progress["generation"] or _summary_is_stale(path, store.progress):
        _write_summary(path, store)
    recorder({"event": "point_end", **labels, **asdict(outcome)})
    if memory_pressure is not None:
        raise memory_pressure
    return outcome


def _emit_commit(recorder: RuntimeRecorder, store: DatasetStore) -> None:
    recorder(
        {
            "event": "commit",
            "generation": store.progress["generation"],
            "decoder_rows": sum(item["rows"] for item in store.progress["segments"]),
            "segment_bytes": sum(item["size"] for item in store.progress["segments"]),
        }
    )


def _summary_is_stale(path: Path, progress: dict) -> bool:
    try:
        summary = json.loads((path / "summary.json").read_bytes())
        return (
            summary["progress_generation"] != progress["generation"]
            or summary["point_store_id"] != progress["run_id"]
        )
    except (OSError, ValueError, TypeError, KeyError):
        return True


def _write_summary(path: Path, store: DatasetStore) -> None:
    progress = store.progress
    cases = progress["cases"]
    summary = {
        "version": 1,
        "point_store_id": progress["run_id"],
        "progress_generation": progress["generation"],
        "complete": all(store.state(case).decision.complete for case in cases),
        "decoder_rows": sum(item["rows"] for item in progress["segments"]),
        "cases": cases,
        "runtime": progress.get("runtime"),
    }
    atomic_write(path / "summary.json", canonical_json(summary) + b"\n")
