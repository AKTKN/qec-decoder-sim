"""Identity-aware, read-only access to committed dataset point stores."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
from scipy.special import betainccinv, betaincinv

from ..api import ShotResult
from ..config import MODES, _int, _string
from ..statistics import wilson
from ..storage.coordinator import (
    Span,
    _intersection,
    _open_regular,
    _read_segment,
    _union,
    atomic_write,
    load_progress,
    run_lock,
)
from ..storage.dataset import (
    DatasetCaseState,
    audit_dataset_segments,
    dataset_states,
    validate_dataset_segments,
)
from .config import _point_probability
from .identity import content_digest, full_digest, id_prefix
from .repository import (
    _directory,
    _present,
    is_point_store_candidate,
    read_case,
    read_dataset,
    read_store,
)

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

    from ..models import DecoderBatch, EvaluatedBatch

_POINT_IDS = ("physical_point_id", "point_store_id", "sample_set_id")
_POINT_FIELDS = ("distance", "p", "rounds", "construction", "provider")
_POINT_FILTERS = frozenset((*_POINT_IDS, *_POINT_FIELDS, "seed"))
_CASE_FILTERS = frozenset(("decoder_case_id", "decoder", "adapter", "mode"))
SUMMARY_SCHEMA = pa.schema(
    [
        ("dataset", pa.string()),
        ("dataset_id", pa.string()),
        ("physical_point_id", pa.string()),
        ("point_store_id", pa.string()),
        ("sample_set_id", pa.string()),
        ("decoder_case_id", pa.string()),
        ("decoder", pa.string()),
        ("aliases", pa.list_(pa.field("element", pa.string()))),
        ("adapter", pa.string()),
        ("mode", pa.string()),
        ("provider", pa.string()),
        ("provider_version", pa.int64()),
        ("construction", pa.string()),
        ("memory_basis", pa.string()),
        ("distance", pa.int64()),
        ("code_n", pa.int64()),
        ("code_k", pa.int64()),
        ("rounds", pa.int64()),
        ("p", pa.float64()),
        ("root_seed", pa.uint64()),
        ("shots", pa.int64()),
        ("errors", pa.int64()),
        ("per_observable_errors", pa.list_(pa.field("element", pa.int64()))),
        ("nonconverged_count", pa.int64()),
        ("failure_count", pa.int64()),
        ("endpoint_ler", pa.float64()),
        ("interval_method", pa.string()),
        ("confidence_level", pa.float64()),
        ("endpoint_ci_low", pa.float64()),
        ("endpoint_ci_high", pa.float64()),
        ("analysis_metric", pa.string()),
        ("per_round_rate", pa.float64()),
        ("per_round_ci_low", pa.float64()),
        ("per_round_ci_high", pa.float64()),
        ("per_round_interval_reason", pa.string()),
        ("policy_id", pa.string()),
        ("max_shots", pa.int64()),
        ("max_errors", pa.int64()),
        ("target_relative_ci_half_width", pa.float64()),
        ("stopping_confidence_level", pa.float64()),
        ("error_metric", pa.string()),
        ("stopping_errors", pa.int64()),
        ("stopping_rate", pa.float64()),
        ("stopping_ci_low", pa.float64()),
        ("stopping_ci_high", pa.float64()),
        ("relative_ci_half_width", pa.float64()),
        ("precision_met", pa.bool_()),
        ("satisfied_conditions", pa.list_(pa.field("element", pa.string()))),
        ("stop_reason", pa.string()),
        ("complete", pa.bool_()),
        ("status", pa.string()),
        ("progress_generation", pa.int64()),
        ("progress_sha256", pa.string()),
    ],
    metadata={b"qec_decoder_sim.dataset_summary_version": b"1"},
)


_ROLE_COLUMNS = (
    "syndrome_inconsistent_count",
    "logical_or_syndrome_inconsistent_count",
    "native_nonconverged_count",
)
_PLATFORM_SUMMARY_SCHEMA = pa.schema(
    [
        *SUMMARY_SCHEMA,
        pa.field("provider_revision", pa.string()),
        *(pa.field(name, pa.int64()) for name in _ROLE_COLUMNS),
    ],
    metadata={b"qec_decoder_sim.dataset_summary_version": b"2"},
)


def _validate_filters(filters: Mapping[str, Any]) -> dict:
    if unknown := filters.keys() - _POINT_FILTERS - _CASE_FILTERS:
        raise ValueError(f"Unknown dataset filters: {sorted(unknown)}")
    values = {}
    for key, value in filters.items():
        if value is None:
            continue
        if key in (*_POINT_IDS, "decoder_case_id"):
            value = full_digest(value, key)
        elif key in ("distance", "rounds"):
            value = _int(value, key)
        elif key == "seed":
            value = _int(value, key, low=0, high=2**64 - 1)
        elif key == "p":
            value = _point_probability(value, key)
        else:
            value = _string(value, key)
            if key == "mode" and value not in (*MODES, "x_only", "y_only"):
                raise ValueError(f"Unknown detector view {value!r}")
        values[key] = value
    return values


def _match_point(manifest: Mapping, query: Mapping) -> bool:
    point = manifest["physical_identity"]["point"]
    keys = {
        **point,
        **{key: manifest[key] for key in _POINT_IDS},
        "seed": manifest["sampling_identity"]["root_seed"],
    }
    return all(keys.get(key) == value for key, value in query.items() if key in _POINT_FILTERS)


def _match_case(state: DatasetCaseState, query: Mapping) -> bool:
    if "decoder" in query and query["decoder"] not in state.aliases:
        return False
    return all(
        state.record[key] == value
        for key, value in query.items()
        if key in _CASE_FILTERS and key != "decoder"
    )


def sinter_per_round(probability: float, rounds: int, values: int) -> float:
    """Sinter's per-piece conversion with stable arithmetic at small rates."""
    if not 0.0 <= probability <= 1.0 or rounds < 1 or values < 1:
        raise ValueError("Invalid Sinter probability, rounds, or observable count")
    if rounds == 1 or probability in (0.0, 1.0):
        return probability
    per_bit = probability if values == 1 else -math.expm1(math.log1p(-probability) / values)
    flip = min(per_bit, 1 - per_bit)
    per_piece = 0.5 if flip == 0.5 else -0.5 * math.expm1(math.log1p(-2 * flip) / rounds)
    if per_bit > 0.5:
        per_piece = 1.0 - per_piece
    if values == 1 or per_piece == 1.0:
        return per_piece
    return -math.expm1(values * math.log1p(-per_piece))


def _round_rate(rate: float, rounds: int, k: int, metric: str) -> float | None:
    if metric == "sinter_piece_error_per_round":
        return sinter_per_round(rate, rounds, k)
    if metric == "logical_block_survival_per_round":
        return 1.0 if rate == 1.0 else -math.expm1(math.log1p(-rate) / rounds)
    if metric != "logical_bit_parity_per_round" or k != 1:
        raise ValueError("Parity per-round normalization requires one observable")
    if rate > 0.5:
        return None
    return 0.5 if rate == 0.5 else -0.5 * math.expm1(math.log1p(-2 * rate) / rounds)


def _display_ler(state: DatasetCaseState, point: Mapping) -> dict:
    metric = state.analysis["metric"]
    method = state.analysis["interval"]
    confidence = state.analysis["confidence_level"]
    n, k = state.counts.n, state.counts.k
    rate = low = high = per_rate = per_low = per_high = reason = None
    if n:
        rate = k / n
        if method == "wilson":
            interval = wilson(n, k, confidence)
            low, high = interval.low, interval.high
        else:
            tail = (1 - confidence) / 2
            low = 0.0 if k == 0 else float(betaincinv(k, n - k + 1, tail))
            high = 1.0 if k == n else float(betainccinv(k + 1, n - k, tail))
        rounds = point.get("rounds")
        width = point.get("num_observables", point.get("k"))
        if metric == "logical_endpoint":
            reason = "Endpoint metric"
        elif rounds is None:
            reason = "Extraction rounds unavailable"
        elif metric == "logical_bit_parity_per_round" and width != 1:
            reason = "Parity per-round normalization requires one observable"
        else:
            per_rate = _round_rate(rate, rounds, width, metric)
            if metric == "logical_bit_parity_per_round" and high > 0.5:
                reason = "Raw interval exceeds 0.5"
                if state.record["implementation"].get("version") == 2:
                    per_low = _round_rate(low, rounds, width, metric)
            else:
                per_low = _round_rate(low, rounds, width, metric)
                per_high = _round_rate(high, rounds, width, metric)
    return {
        "analysis_metric": metric,
        "interval_method": method,
        "confidence_level": confidence,
        "endpoint_ler": rate,
        "endpoint_ci_low": low,
        "endpoint_ci_high": high,
        "per_round_rate": per_rate,
        "per_round_ci_low": per_low,
        "per_round_ci_high": per_high,
        "per_round_interval_reason": reason,
    }


@dataclass(frozen=True, slots=True)
class DatasetBatch:
    """One typed scientific batch and the point snapshot that supplied it."""

    evaluation: EvaluatedBatch
    physical_point_id: str
    point_store_id: str
    progress_generation: int

    @property
    def sample_set_id(self) -> str:
        return self.evaluation.sample_set_id

    @property
    def decoder_case_id(self) -> str:
        return self.evaluation.decoder_case_id

    @property
    def shot_start(self) -> int:
        return self.evaluation.shot_start

    @property
    def shot_stop(self) -> int:
        return self.evaluation.shot_stop

    @property
    def shot_id(self) -> NDArray[np.int64]:
        return self.evaluation.shot_id

    @property
    def count(self) -> int:
        return self.evaluation.count

    @property
    def decoder(self) -> DecoderBatch:
        return self.evaluation.decoder

    @property
    def actual_obs_value(self) -> NDArray[np.bool_]:
        return self.evaluation.actual_obs_value

    @property
    def logical_mismatch(self) -> NDArray[np.bool_]:
        return self.evaluation.logical_mismatch


@dataclass(frozen=True, slots=True)
class DatasetShot(ShotResult):
    """One lazy legacy-format row view with dataset snapshot identity."""

    physical_point_id: str
    point_store_id: str
    progress_generation: int


@dataclass(frozen=True, slots=True)
class DatasetCaseSnapshot:
    """One case's manifest, scientific counts, decision and immutable artifact access."""

    manifest: dict
    state: DatasetCaseState
    row: dict
    _path: Path

    @property
    def dataset_id(self) -> str:
        return self.manifest["dataset_id"]

    @property
    def progress_generation(self) -> int:
        return self.row["progress_generation"]

    @property
    def progress_sha256(self) -> str:
        return self.row["progress_sha256"]

    def read_point_artifact(self, name: str) -> bytes:
        """Read one point artifact from its verified manifest inventory."""
        inventory = self.manifest["physical_identity"]["artifacts"]
        return _artifact(self._path / "artifacts", inventory, name)

    def read_case_artifact(self, name: str) -> bytes:
        """Read one artifact from this exact case's verified model inventory."""
        record = self.state.record
        directory = self._path / "artifacts"
        _directory(directory)
        cases = directory / "cases"
        _directory(cases)
        return _artifact(cases / id_prefix(record["decoder_case_id"]), record["artifacts"], name)


def _artifact(directory: Path, inventory: Mapping, name: str) -> bytes:
    if not isinstance(name, str) or Path(name).name != name or name not in inventory:
        raise ValueError(f"Unknown dataset artifact {name!r}")
    _directory(directory)
    with _open_regular(directory / name) as handle:
        data = handle.read()
    if content_digest(data) != inventory[name]:
        raise ValueError(f"Dataset artifact checksum mismatch for {name}")
    return data


@dataclass(frozen=True, slots=True)
class _StoreSnapshot:
    path: Path
    dataset: dict
    manifest: dict
    progress: dict
    states: dict[str, DatasetCaseState]
    selected: tuple[str, ...]

    def case(self, case_id: str) -> DatasetCaseSnapshot:
        state = self.states[case_id]
        manifest, progress = self.manifest, self.progress
        point = manifest["physical_identity"]["point"]
        counts, policy, decision = state.counts, state.policy, state.decision
        provider_version = point["provider_version"]
        interval = decision.interval
        row = {
            "dataset": self.dataset["name"],
            "dataset_id": self.dataset["dataset_id"],
            **{key: manifest[key] for key in _POINT_IDS},
            **{key: state.record[key] for key in ("decoder_case_id", "decoder", "adapter", "mode")},
            **{key: point.get(key) for key in _POINT_FIELDS},
            "aliases": list(state.aliases),
            "provider_version": provider_version if type(provider_version) is int else None,
            "memory_basis": point["memory_basis"],
            "code_n": point.get("n"),
            "code_k": point.get("k", point.get("code_k")),
            "root_seed": manifest["sampling_identity"]["root_seed"],
            "shots": counts.n,
            "errors": counts.k,
            "per_observable_errors": list(counts.per_observable),
            "nonconverged_count": counts.nonconverged_count,
            "failure_count": counts.failure_count,
            **_display_ler(state, point),
            "policy_id": policy.id,
            "max_shots": policy.max_shots,
            "max_errors": policy.max_errors,
            "target_relative_ci_half_width": policy.target_relative_ci_half_width,
            "stopping_confidence_level": policy.confidence_level,
            "error_metric": policy.error_metric,
            "stopping_errors": decision.metric_errors,
            "stopping_rate": interval.rate,
            "stopping_ci_low": interval.low,
            "stopping_ci_high": interval.high,
            "relative_ci_half_width": interval.relative_half_width,
            "precision_met": decision.precision_met,
            "satisfied_conditions": list(decision.conditions),
            "stop_reason": decision.stop_reason,
            "complete": decision.complete,
            "status": "complete" if decision.complete else "incomplete",
            "progress_generation": progress["generation"],
            "progress_sha256": progress["progress_sha256"],
        }
        if state.record["implementation"].get("version") == 2:
            row["provider_revision"] = provider_version if isinstance(provider_version, str) else None
            row.update({name: getattr(counts, name) for name in _ROLE_COLUMNS})
        return DatasetCaseSnapshot(manifest, state, row, self.path)


@dataclass(frozen=True, slots=True)
class DatasetResult:
    """Lazy reader for a named dataset with one snapshot per selected point store."""

    path: Path
    dataset_id: str

    def _stores(self, filters: Mapping, *, verify_artifacts: bool) -> Iterator[_StoreSnapshot]:
        dataset = read_dataset(self.path)
        if dataset["dataset_id"] != self.dataset_id:
            raise ValueError(f"Dataset identity changed since opening {self.path}")
        by_point = any(key in _POINT_FILTERS for key in filters)
        for path in sorted((self.path / "points").iterdir()):
            if not is_point_store_candidate(path):
                continue
            _directory(path)
            if by_point and _present(path / "run_manifest.json"):
                # Published manifests are immutable. Filter unrelated busy stores without
                # touching their progress or taking a shared reader lock.
                immutable = read_store(path, dataset, verify_artifacts=False)
                if not _match_point(immutable, filters):
                    continue
            if not _present(path / ".coordinator.lock"):
                raise ValueError(f"Point store has no coordinator lock: {path}")
            with run_lock(path, exclusive=False, dataset=True):
                manifest = read_store(path, dataset, verify_artifacts=verify_artifacts)
                if not _match_point(manifest, filters):
                    continue
                if not _present(path / "progress.json"):
                    raise ValueError(f"Point store has no committed progress yet: {path}")
                progress = load_progress(path, dataset=True)
                states = dataset_states(
                    progress, manifest["point_store_id"], manifest["sample_set_id"]
                )
                if not states:
                    raise ValueError(f"Point store has no registered decoder cases yet: {path}")
                selected = tuple(
                    case_id for case_id in sorted(states) if _match_case(states[case_id], filters)
                )
                point = manifest["physical_identity"]["point"]
                observable_count = point.get("num_observables", point.get("k"))
                for state in states.values():
                    if state.layout.num_observables != observable_count:
                        raise ValueError("Case layout does not match the point's observable width")
                for case_id in selected:
                    read_case(path, states[case_id].record, verify_artifacts=verify_artifacts)
                yield _StoreSnapshot(path, dataset, manifest, progress, states, selected)

    def _cases(self, filters: Mapping, *, verify_artifacts: bool) -> Iterator[DatasetCaseSnapshot]:
        with closing(self._stores(filters, verify_artifacts=verify_artifacts)) as stores:
            for store in stores:
                validate_dataset_segments(
                    store.path, store.progress, store.states, verify_checksums=False
                )
                for case_id in store.selected:
                    yield store.case(case_id)

    def iter_cases(self, **filters) -> Iterator[DatasetCaseSnapshot]:
        """Visit verified case snapshots, keeping variants and incomplete cases distinct."""
        return self._cases(_validate_filters(filters), verify_artifacts=True)

    def summary(self, **filters) -> pa.Table:
        """Return typed counts and intervals without reading historical shot columns."""
        return _summary_table(self._cases(_validate_filters(filters), verify_artifacts=False))

    def iter_batches(self, *, rows_per_batch: int = 4096, **filters) -> Iterator[DatasetBatch]:
        """Read matching committed batches while pinning each selected store."""
        return self._iter_batches(
            _validate_filters(filters), _int(rows_per_batch, "rows_per_batch")
        )

    def _iter_batches(self, filters: Mapping, limit: int) -> Iterator[DatasetBatch]:
        with closing(self._stores(filters, verify_artifacts=False)) as stores:
            for store in stores:
                yield from _store_batches(store, limit)

    def iter_shots(self, *, rows_per_batch: int = 4096, **filters) -> Iterator[DatasetShot]:
        """Read one shot at a time without materializing all rows."""
        batches = self.iter_batches(rows_per_batch=rows_per_batch, **filters)

        def shots() -> Iterator[DatasetShot]:
            with closing(batches):
                for batch in batches:
                    for offset in range(batch.count):
                        yield DatasetShot(
                            batch.evaluation,
                            offset,
                            batch.physical_point_id,
                            batch.point_store_id,
                            batch.progress_generation,
                        )

        return shots()

    def verify(self, *, rows_per_batch: int = 4096, **filters) -> pa.Table:
        """Verify selected stores against a streaming recount and return matched summary rows."""
        query = _validate_filters(filters)
        limit = _int(rows_per_batch, "rows_per_batch")

        def verified_cases() -> Iterator[DatasetCaseSnapshot]:
            with closing(self._stores(query, verify_artifacts=True)) as stores:
                for store in stores:
                    if store.selected or not any(key in _CASE_FILTERS for key in query):
                        audit_dataset_segments(
                            store.path, store.progress, store.states, rows_per_batch=limit
                        )
                    for case_id in store.selected:
                        yield store.case(case_id)

        return _summary_table(verified_cases())

    def export_summary(self, path: str | Path | None = None, **filters) -> Path:
        """Atomically write a versioned Parquet or portable CSV snapshot of the summary."""
        target = self.path / "summary.parquet" if path is None else Path(path).absolute()
        if target.resolve().is_relative_to((self.path / "points").resolve()):
            raise ValueError("Summary exports cannot be written inside point stores")
        if target.suffix not in (".parquet", ".csv"):
            raise ValueError("Summary export path must end in .parquet or .csv")
        table = self.summary(**filters)
        if target.suffix == ".parquet":
            sink = io.BytesIO()
            pq.write_table(table, sink, compression="zstd")
            payload = sink.getvalue()
        else:
            sink = io.StringIO(newline="")
            writer = csv.DictWriter(sink, fieldnames=table.schema.names)
            writer.writeheader()
            writer.writerows(
                {
                    key: json.dumps(value) if isinstance(value, list) else value
                    for key, value in row.items()
                }
                for row in table.to_pylist()
            )
            payload = sink.getvalue().encode()
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, payload)
        return target


def _summary_table(cases: Iterator[DatasetCaseSnapshot]) -> pa.Table:
    rows = [case.row for case in cases]
    schema = _PLATFORM_SUMMARY_SCHEMA if any(_ROLE_COLUMNS[0] in row for row in rows) else SUMMARY_SCHEMA
    table = pa.Table.from_pylist(rows, schema=schema)
    return table.sort_by(
        [
            ("provider", "ascending"),
            ("construction", "ascending"),
            ("distance", "ascending"),
            ("rounds", "ascending"),
            ("p", "ascending"),
            ("physical_point_id", "ascending"),
            ("sample_set_id", "ascending"),
            ("decoder_case_id", "ascending"),
        ]
    )


def _checked_batches(directory: Path, segment: Mapping, limit: int) -> Iterator[EvaluatedBatch]:
    expected = {(sample, case): [] for sample, case, _, _ in segment["coverage"]}
    for sample, case, start, stop in segment["coverage"]:
        expected[sample, case].append(Span(start, stop))
    seen = {key: [] for key in expected}
    for batch in _read_segment(directory, segment, limit, dataset=True):
        key = (batch.sample_set_id, batch.decoder_case_id)
        span = Span(batch.shot_start, batch.shot_stop)
        if not any(
            start <= span.start and span.stop <= stop for start, stop in expected.get(key, ())
        ):
            raise ValueError(f"Parquet rows disagree with declared coverage in {segment['name']}")
        if any(_intersection(span, previous) is not None for previous in seen[key]):
            raise ValueError(f"Duplicate Parquet rows in segment {segment['name']}")
        seen[key] = _union([*seen[key], span])
        yield batch
    if seen != expected:
        raise ValueError(f"Parquet rows disagree with declared coverage in {segment['name']}")


def _store_batches(store: _StoreSnapshot, limit: int) -> Iterator[DatasetBatch]:
    selected = frozenset(store.selected)
    for segment in store.progress["segments"]:
        if not any(case in selected for _, case, _, _ in segment["coverage"]):
            continue
        validate_dataset_segments(
            store.path, {**store.progress, "segments": [segment]}, store.states
        )
        with closing(_checked_batches(store.path / "segments", segment, limit)) as batches:
            for batch in batches:
                if batch.decoder_case_id in selected:
                    yield DatasetBatch(
                        batch,
                        store.manifest["physical_point_id"],
                        store.manifest["point_store_id"],
                        store.progress["generation"],
                    )


def open_dataset(path: str | Path) -> DatasetResult:
    """Validate a dataset root and open it without writing any state."""
    root = Path(path).absolute()
    return DatasetResult(root, read_dataset(root)["dataset_id"])
