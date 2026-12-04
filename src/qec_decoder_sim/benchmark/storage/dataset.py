"""Version-two point checkpoints with atomic adaptive decisions and counts."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pyarrow.parquet as pq

from ..dataset.config import DatasetAnalysisSpec
from ..dataset.identity import canonical_json, full_digest
from ..dataset.policy import StoppingPolicy
from ..dataset.repository import _validate_case
from ..models import MetadataField, MetadataSchema
from ..statistics import CaseCounts, StopDecision, count_batch, stopping_decision
from .codec import BatchLayout
from .coordinator import (
    CaseKey,
    CaseLayout,
    ParquetStore,
    Segment,
    Span,
    _coverage_rows,
    _intersection,
    _key,
    _open_regular,
    _progress_digest,
    _read_segment,
    _span,
    _union,
)

if TYPE_CHECKING:
    from ..models import EvaluatedBatch

DECISION_SHOTS = 256
_ALIAS = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_EPOCH_REASONS = ("registered", "policy_changed", "satisfied_by_prior_data")


@dataclass(frozen=True, slots=True)
class CaseRegistration:
    """A verified case model, requested policy, and display settings."""

    record: Mapping
    layout: BatchLayout
    policy: StoppingPolicy
    analysis: Mapping


@dataclass(frozen=True, slots=True)
class DatasetCaseState:
    record: dict
    aliases: tuple[str, ...]
    layout: BatchLayout
    analysis: dict
    policy: StoppingPolicy
    counts: CaseCounts
    decision: StopDecision
    epochs: tuple[dict, ...]

    def _serialized(self) -> dict:
        return {
            "record": self.record,
            "aliases": list(self.aliases),
            "layout_sha256": self.layout.schema_key,
            "analysis": self.analysis,
            "policy": self.policy.to_dict(),
            "counts": _count_fields(self.counts, self.record),
            "decision": asdict(self.decision),
            "policy_epochs": list(self.epochs),
        }


_ROLE_COUNTS = (
    "syndrome_inconsistent_count", "logical_or_syndrome_inconsistent_count",
    "native_nonconverged_count",
)


def _count_fields(counts: CaseCounts, record: Mapping) -> dict:
    fields = asdict(counts)
    if record["implementation"].get("version") != 2:
        for name in _ROLE_COUNTS:
            del fields[name]
    return fields


def _roles(record: Mapping, layout: BatchLayout) -> dict[str, str] | None:
    if record["implementation"].get("version") != 2:
        return None
    bindings = record["descriptor"].get("metadata_roles", ())
    fields = {field.name: field for field in layout.metadata_schema.fields}
    roles = {}
    for role, name in bindings:
        field = fields.get(name)
        if (
            role not in ("syndrome_consistent", "native_converged") or role in roles
            or field is None or field.dtype != "bool" or field.trailing_shape or getattr(field, "nullable", False)
        ):
            raise ValueError(f"Invalid metadata role binding {role!r} to {name!r}")
        roles[role] = name
    return roles


def _count_schema(record: Mapping, layout: BatchLayout) -> dict:
    roles = _roles(record, layout)
    return {"convergence": roles is None and _convergence(layout), "roles": roles}


def _convergence(layout: BatchLayout) -> bool:
    for field in layout.metadata_schema.fields:
        if field.name == "relay_bp.converged":
            if field.dtype != "bool" or field.trailing_shape:
                raise ValueError("relay_bp.converged must contain one boolean per shot")
            return True
    return False


def _case_layout(record: Mapping) -> BatchLayout:
    _validate_case(record)
    try:
        schema = record["descriptor"]["metadata_schema"]
        return BatchLayout(
            record["view"]["num_observables"],
            MetadataSchema(
                tuple(MetadataField(**item) for item in schema["fields"]),
                version=schema["version"],
            ),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Invalid registered decoder batch layout: {error}") from error


def _analysis(values: Mapping) -> dict:
    return asdict(DatasetAnalysisSpec(**values))


def _alias(value: object) -> str:
    if not isinstance(value, str) or _ALIAS.fullmatch(value) is None:
        raise ValueError("Invalid registered decoder label")
    return value


def _read_epochs(value: object, policy: StoppingPolicy, shots: int) -> tuple[dict, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("A decoder case must have a nonempty policy history")
    previous_prefix = previous_id = None
    for epoch in value:
        epoch_policy = StoppingPolicy(**epoch["policy"])
        prefix = epoch["prefix"]
        if (
            type(prefix) is not int
            or not 0 <= prefix <= min(shots, epoch_policy.max_shots)
            or (previous_prefix is None and prefix != 0)
            or (previous_prefix is not None and prefix < previous_prefix)
            or epoch_policy.id == previous_id
            or epoch["policy_id"] != epoch_policy.id
            or epoch["reason"] not in _EPOCH_REASONS
            or (previous_prefix is None) != (epoch["reason"] == "registered")
            or not isinstance(epoch["provenance"], dict)
            or not isinstance(epoch["recorded_at"], str)
        ):
            raise ValueError("Invalid committed policy epoch")
        previous_prefix, previous_id = prefix, epoch_policy.id
    if previous_id != policy.id:
        raise ValueError("Committed policy disagrees with the last policy epoch")
    if shots not in (policy.max_shots, previous_prefix) and shots % DECISION_SHOTS:
        raise ValueError("Committed rows do not end at a statistical decision boundary")
    return tuple(value)


def _read_case_state(case_id: str, entry: Mapping) -> DatasetCaseState:
    full_digest(case_id, "decoder_case_id")
    try:
        record = entry["record"]
        if record["decoder_case_id"] != case_id:
            raise ValueError("Case key disagrees with registered decoder case ID")
        layout = _case_layout(record)
        if entry["layout_sha256"] != layout.schema_key:
            raise ValueError("Registered case layout hash mismatch")
        if not isinstance(entry["aliases"], list):
            raise TypeError("Decoder aliases must be a list")
        aliases = tuple(_alias(label) for label in entry["aliases"])
        if tuple(sorted(set(aliases))) != aliases or _alias(record["decoder"]) not in aliases:
            raise ValueError("Invalid decoder alias inventory")
        analysis = _analysis(entry["analysis"])
        policy = StoppingPolicy(**entry["policy"])
        fields = dict(entry["counts"])
        fields["per_observable"] = tuple(fields["per_observable"])
        counts = CaseCounts(**fields)
        counts.validate(layout.num_observables, **_count_schema(record, layout))
        decision = stopping_decision(counts, policy)
        if canonical_json(entry["decision"]) != canonical_json(asdict(decision)):
            raise ValueError("Committed stop state disagrees with policy and counts")
        epochs = _read_epochs(entry["policy_epochs"], policy, counts.n)
    except (KeyError, TypeError) as error:
        raise ValueError(f"Malformed checkpoint for decoder case {case_id}: {error}") from error
    return DatasetCaseState(record, aliases, layout, analysis, policy, counts, decision, epochs)


def _coverage_for(
    sample_set_id: str, states: Mapping[str, DatasetCaseState]
) -> dict[CaseKey, list[Span]]:
    return {
        (sample_set_id, case_id): [Span(0, state.counts.n)]
        for case_id, state in states.items()
        if state.counts.n
    }


def dataset_states(
    progress: Mapping, point_store_id: str, sample_set_id: str
) -> dict[str, DatasetCaseState]:
    """Read validated case states from an already checksum-checked generation."""
    full_digest(point_store_id, "point_store_id")
    full_digest(sample_set_id, "sample_set_id")
    if (
        progress.get("version") != 2
        or progress.get("run_id") != point_store_id
        or progress.get("sample_set_id") != sample_set_id
        or not isinstance(progress.get("cases"), dict)
        or not isinstance(progress.get("runtime"), dict)
    ):
        raise ValueError("Dataset progress has an incompatible store or sample identity")
    states = {
        case_id: _read_case_state(case_id, entry) for case_id, entry in progress["cases"].items()
    }
    if progress["coverage"] != _coverage_rows(_coverage_for(sample_set_id, states)):
        raise ValueError("Committed coverage does not match dataset case prefix counts")
    for segment in progress["segments"]:
        _validate_segment_cases(segment, sample_set_id, states)
    return states


def _validate_segment_cases(
    segment: Segment, sample_set_id: str, states: Mapping[str, DatasetCaseState]
) -> None:
    for sample, case, _, _ in segment["coverage"]:
        if sample != sample_set_id or case not in states:
            raise ValueError("Committed segment refers to an unregistered sample or case")
        if states[case].layout.schema_key != segment["schema"]:
            raise ValueError("Committed segment schema does not match its registered case")


def _verify_dataset_footer(directory: Path, segment: Segment, *, verify_checksums: bool) -> None:
    file = directory / segment["name"]
    with _open_regular(file) as source:
        if type(segment["size"]) is not int or os.fstat(source.fileno()).st_size != segment["size"]:
            raise ValueError(f"Corrupt committed segment size: {segment['name']}")
        if verify_checksums:
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
            if digest.hexdigest() != segment["sha256"]:
                raise ValueError(f"Corrupt committed segment {segment['name']}")
            source.seek(0)
        with pq.ParquetFile(source) as reader:
            if reader.metadata.num_rows != segment["rows"]:
                raise ValueError(f"Parquet row count disagrees with segment {segment['name']}")
            if BatchLayout.from_schema(reader.schema_arrow).schema_key != segment["schema"]:
                raise ValueError(f"Schema mismatch in segment {segment['name']}")
            if any(
                reader.metadata.row_group(i).num_rows > segment["row_group_rows"]
                for i in range(reader.metadata.num_row_groups)
            ):
                raise ValueError(f"Parquet row group exceeds its bound in {segment['name']}")


def validate_dataset_segments(
    path: Path,
    progress: Mapping,
    states: Mapping[str, DatasetCaseState],
    *,
    verify_checksums: bool = True,
) -> None:
    """Verify identity, checksums and Parquet footers under the caller's store lock."""
    directory = path / "segments"
    if not stat.S_ISDIR(directory.lstat().st_mode):
        raise ValueError(f"Expected a real dataset segments directory: {directory}")
    for segment in progress["segments"]:
        _validate_segment_cases(segment, progress["sample_set_id"], states)
        _verify_dataset_footer(directory, segment, verify_checksums=verify_checksums)


def audit_dataset_segments(
    path: Path,
    progress: Mapping,
    states: Mapping[str, DatasetCaseState],
    *,
    rows_per_batch: int = 4096,
) -> dict[str, CaseCounts]:
    """Stream committed rows under the store lock and verify coverage and every tally."""
    if type(rows_per_batch) is not int or rows_per_batch <= 0:
        raise ValueError("rows_per_batch must be a positive integer")
    validate_dataset_segments(path, progress, states)
    counts = {
        case_id: CaseCounts.empty(
            state.layout.num_observables, **_count_schema(state.record, state.layout)
        )
        for case_id, state in states.items()
    }
    for segment in progress["segments"]:
        observed: defaultdict[CaseKey, list[Span]] = defaultdict(list)
        expected: defaultdict[CaseKey, list[Span]] = defaultdict(list)
        for sample, case, start, stop in segment["coverage"]:
            expected[sample, case].append(Span(start, stop))
        for batch in _read_segment(path / "segments", segment, rows_per_batch, dataset=True):
            key = _key(batch)
            span = _span(batch)
            if not any(start <= span.start and span.stop <= stop for start, stop in expected[key]):
                raise ValueError(
                    f"Parquet rows disagree with declared coverage in {segment['name']}"
                )
            if any(_intersection(span, previous) is not None for previous in observed[key]):
                raise ValueError(f"Duplicate Parquet rows in segment {segment['name']}")
            observed[key] = _union([*observed[key], span])
            state = states[key[1]]
            counts[key[1]] += count_batch(batch, roles=_roles(state.record, state.layout))
        if _coverage_rows(observed) != segment["coverage"]:
            raise ValueError(f"Parquet rows disagree with declared coverage in {segment['name']}")
    if counts != {case_id: state.counts for case_id, state in states.items()}:
        raise ValueError("Committed dataset counts differ from a streaming recount")
    return counts


class DatasetStore(ParquetStore):
    """Point-local writer with decided-prefix-only adaptive admission."""

    _progress_version = 2

    def __init__(
        self,
        path: Path,
        point_store_id: str,
        sample_set_id: str,
        **writer_options,
    ) -> None:
        self.point_store_id = full_digest(point_store_id, "point_store_id")
        self.sample_set_id = full_digest(sample_set_id, "sample_set_id")
        if (path / "segments").is_symlink():
            raise ValueError(f"Expected a real dataset segments directory: {path / 'segments'}")
        super().__init__(path, self.point_store_id, {}, **writer_options)

    def _scratch_path(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        self._scratch_workspace = tempfile.TemporaryDirectory(
            prefix="qec-decoder-sim-", dir=directory
        )
        return Path(self._scratch_workspace.name)

    def _initial_progress(self, run_id: str) -> dict:
        return {
            **super()._initial_progress(run_id),
            "sample_set_id": self.sample_set_id,
            "cases": {},
            "runtime": {},
        }

    def _save_progress(self, manifest: dict) -> None:
        manifest["progress_sha256"] = _progress_digest(manifest)
        super()._save_progress(manifest)

    def _resolve_layouts(self, supplied: Mapping[CaseKey, CaseLayout]) -> dict[CaseKey, CaseLayout]:
        self._states = dataset_states(self.progress, self.point_store_id, self.sample_set_id)
        self._runtime = self.progress["runtime"]
        return self._loaded_layouts(self._states)

    def _loaded_layouts(self, cases: Mapping[str, DatasetCaseState]) -> dict[CaseKey, CaseLayout]:
        return {
            (self.sample_set_id, case_id): CaseLayout(state.layout, state.policy.max_shots)
            for case_id, state in cases.items()
        }

    def _validate_segments(self) -> None:
        validate_dataset_segments(self.path, self.progress, self._states)

    def state(self, case_id: str) -> DatasetCaseState:
        """Return working state including accepted rows awaiting the next checkpoint."""
        return self._states[case_id]

    def configure(self, registrations: Iterable[CaseRegistration], *, provenance: Mapping) -> None:
        """Durably register new cases or change policies without changing accepted rows."""
        if self.tainted or self._pending:
            raise RuntimeError("Configuration requires an untainted store with no buffered rows")
        states = self._states.copy()
        seen: dict[str, tuple] = {}
        provenance_record = json.loads(canonical_json(dict(provenance)))
        timestamp = datetime.now(timezone.utc).isoformat()
        for registration in registrations:
            record = json.loads(canonical_json(dict(registration.record)))
            case_id = record["decoder_case_id"]
            layout = _case_layout(record)
            if layout.schema_key != registration.layout.schema_key:
                raise ValueError("Proposed case layout differs from its registered model")
            label = _alias(record["decoder"])
            policy = registration.policy
            analysis = _analysis(registration.analysis)
            requested = (policy, analysis)
            if seen.setdefault(case_id, requested) != requested:
                raise ValueError(
                    "Conflicting policies for the same decoder model in one invocation"
                )
            previous = states.get(case_id)
            epoch_reason = None
            if previous is None:
                counts = CaseCounts.empty(layout.num_observables, **_count_schema(record, layout))
                aliases = (label,)
                epochs = ()
                epoch_reason = "registered"
            else:
                expected = {**previous.record, "decoder": label}
                if record != expected:
                    raise ValueError("Conflicting registration for an existing decoder model")
                counts = previous.counts
                aliases = tuple(sorted({*previous.aliases, label}))
                epochs = previous.epochs
                if previous.policy != policy:
                    epoch_reason = "policy_changed"
                record = previous.record
            decision = stopping_decision(counts, policy)
            if epoch_reason is not None:
                if epoch_reason == "policy_changed" and decision.complete:
                    epoch_reason = "satisfied_by_prior_data"
                epochs = (
                    *epochs,
                    {
                        "policy_id": policy.id,
                        "policy": policy.to_dict(),
                        "prefix": counts.n,
                        "reason": epoch_reason,
                        "recorded_at": timestamp,
                        "provenance": provenance_record,
                    },
                )
            states[case_id] = DatasetCaseState(
                record, aliases, layout, analysis, policy, counts, decision, epochs
            )
        # Case layouts with identical hashes compare equal. Verify the entire update before
        # installing it in working state or publishing a new registration generation.
        if states == self._states:
            return
        layouts = self._loaded_layouts(states)
        for key, case in layouts.items():
            if case.layout.estimated_bytes_per_row(*key) > self.row_group_bytes:
                raise ValueError("Row group budget cannot hold one row of the declared schema")
        operation = "registration" if states.keys() != self._states.keys() else "policy"
        self._states = states
        self.layouts = layouts
        self._publish_state(operation)

    def _publish_state(self, operation: str) -> None:
        self.tainted = True
        self._publish(self.progress["segments"], operation=operation)
        self.tainted = False

    def _admit(self, accepted: list[EvaluatedBatch]) -> None:
        staged = {}
        for batch in accepted:
            case_id = batch.decoder_case_id
            state = staged.get(case_id, self._states[case_id])
            start = state.counts.n
            decision_stop = min(
                (start // DECISION_SHOTS + 1) * DECISION_SHOTS, state.policy.max_shots
            )
            if (
                state.decision.complete
                or batch.shot_start != start
                or batch.shot_stop != decision_stop
            ):
                raise ValueError(
                    "Accepted dataset rows must constitute the next active decision range"
                )
            schema = _count_schema(state.record, state.layout)
            counts = state.counts + count_batch(batch, roles=schema["roles"])
            counts.validate(state.layout.num_observables, **schema)
            staged[case_id] = replace(
                state, counts=counts, decision=stopping_decision(counts, state.policy)
            )
        self._states.update(staged)

    def _progress_fields(self, coverage: Mapping[CaseKey, list[Span]]) -> dict:
        if coverage != _coverage_for(self.sample_set_id, self._states):
            raise ValueError("Dataset publication would disagree with accepted case prefix counts")
        return {
            "cases": {case_id: state._serialized() for case_id, state in self._states.items()},
            "runtime": self._runtime,
        }

    def set_runtime(self, runtime: Mapping) -> None:
        """Persist compact observations in the same generation as any buffered rows."""
        if self.tainted:
            raise RuntimeError("Store must be reopened after an interrupted transaction")
        record = json.loads(canonical_json(dict(runtime)))
        changed = record != self._runtime
        self._runtime = record
        if self._pending:
            self.flush()
        elif changed:
            self._publish_state("runtime")
