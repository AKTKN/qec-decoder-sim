"""Single-writer, durable Parquet checkpoints and streaming compaction."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from itertools import chain, pairwise
from pathlib import Path
from time import monotonic
from typing import NamedTuple
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from ..models import DecoderBatch, EvaluatedBatch
from .codec import BatchLayout

CaseKey = tuple[str, str]
Segment = dict
_SEGMENT_NAME = re.compile(r"segment-[0-9a-f]{32}\.parquet")


@dataclass(frozen=True, slots=True)
class CaseLayout:
    layout: BatchLayout
    shots: int


class Span(NamedTuple):
    start: int
    stop: int


def _key(batch: EvaluatedBatch) -> CaseKey:
    return batch.sample_set_id, batch.decoder_case_id


def _span(batch: EvaluatedBatch) -> Span:
    return Span(batch.shot_start, batch.shot_stop)


def _slice(batch: EvaluatedBatch, start: int, stop: int) -> EvaluatedBatch:
    if start == batch.shot_start and stop == batch.shot_stop:
        return batch
    section = slice(start - batch.shot_start, stop - batch.shot_start)
    decoder = batch.decoder
    return EvaluatedBatch(
        batch.sample_set_id,
        batch.decoder_case_id,
        start,
        DecoderBatch(
            decoder.estimated_obs_value[section],
            decoder.correction_weight[section],
            {name: col[section] for name, col in decoder.metadata.items()},
        ),
        batch.actual_obs_value[section],
    )


def _same_payload(left: EvaluatedBatch, right: EvaluatedBatch, intersection: Span) -> bool:
    def columns(batch):
        slc = slice(intersection.start - batch.shot_start, intersection.stop - batch.shot_start)
        decoder = batch.decoder
        return (
            batch.actual_obs_value[slc],
            decoder.estimated_obs_value[slc],
            decoder.correction_weight[slc],
            *(decoder.metadata[name][slc] for name in sorted(decoder.metadata)),
        )

    return all(
        np.array_equal(a, b, equal_nan=True)
        for a, b in zip(columns(left), columns(right), strict=True)
    )


def _intersection(left: Span, right: Span) -> Span | None:
    start, stop = max(left.start, right.start), min(left.stop, right.stop)
    return Span(start, stop) if start < stop else None


def _union(spans: Iterable[Span]) -> list[Span]:
    result: list[Span] = []
    for start, stop in sorted(spans):
        if result and start <= result[-1].stop:
            result[-1] = Span(result[-1].start, max(stop, result[-1].stop))
        else:
            result.append(Span(start, stop))
    return result


def _subtract(wanted: Span, existing: Iterable[Span]) -> Iterator[Span]:
    start = wanted.start
    for current in existing:
        overlap = _intersection(wanted, current)
        if overlap is None:
            continue
        if start < overlap.start:
            yield Span(start, overlap.start)
        start = max(start, overlap.stop)
    if start < wanted.stop:
        yield Span(start, wanted.stop)


def _coverage(entries: list[Segment]) -> dict[CaseKey, list[Span]]:
    grouped: defaultdict[CaseKey, list[Span]] = defaultdict(list)
    for entry in entries:
        for sample, case, start, stop in entry["coverage"]:
            grouped[(sample, case)].append(Span(start, stop))
    return {key: _union(spans) for key, spans in grouped.items()}


def _coverage_rows(coverage: Mapping[CaseKey, Iterable[Span]]) -> list[list]:
    return [
        [sample, case, *span]
        for sample, case in sorted(coverage)
        for span in coverage[(sample, case)]
    ]


def pending_ranges(
    coverage: Mapping[CaseKey, Iterable[Span]],
    sample_set_id: str,
    case_ids: tuple[str, ...],
    shots: int,
) -> Iterator[tuple[int, int, tuple[str, ...]]]:
    """Partition missing rows by the case subset needed in each contiguous range."""
    missing = [
        (start, stop, case)
        for case in case_ids
        for start, stop in _subtract(Span(0, shots), coverage.get((sample_set_id, case), ()))
    ]
    starts: defaultdict[int, list[str]] = defaultdict(list)
    stops: defaultdict[int, list[str]] = defaultdict(list)
    for start, stop, case in missing:
        starts[start].append(case)
        stops[stop].append(case)
    boundaries = sorted(starts.keys() | stops.keys())
    active: set[str] = set()
    for start, stop in pairwise(boundaries):
        active.difference_update(stops[start])
        active.update(starts[start])
        if active:
            yield start, stop, tuple(case for case in case_ids if case in active)


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes) -> None:
    """Durably replace a file on the destination filesystem."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".commit-", delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
        _sync_directory(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@contextmanager
def _open_regular(path: Path, *, create: bool = False):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(f"Expected a regular dataset file: {path}") from error
        raise
    with os.fdopen(descriptor, "r+b" if create else "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError(f"Expected a regular dataset file: {path}")
        yield handle


@contextmanager
def run_lock(path: Path, *, exclusive: bool, dataset: bool = False) -> Iterator[None]:
    """Readers pin one generation. Writers and compactors take the same lock."""
    lock = path / ".coordinator.lock"
    opened = (
        _open_regular(lock, create=exclusive)
        if dataset
        else lock.open("a+b" if exclusive else "rb")
    )
    with opened as handle:
        try:
            fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(
                f"Run directory already has an active coordinator or reader: {path}"
            ) from error
        yield


def _progress_digest(manifest: Mapping) -> str:
    science = {key: value for key, value in manifest.items() if key != "progress_sha256"}
    payload = json.dumps(science, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(b"qec-decoder-sim/dataset/progress/v2\0" + payload.encode()).hexdigest()


def load_progress(path: Path, *, dataset: bool = False) -> dict:
    target = path / "progress.json"
    reader = _open_regular(target) if dataset else target.open(encoding="utf-8")
    duplicate_keys: set[str] = set()

    def object_from_pairs(pairs: list[tuple[str, object]]) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                duplicate_keys.add(key)
            result[key] = value
        return result

    with reader as handle:
        result = json.load(handle, object_pairs_hook=object_from_pairs)
    if (
        not isinstance(result, dict)
        or type(result.get("version")) is not int
        or result["version"] not in ((2,) if dataset else (1, 2))
        or type(result.get("generation")) is not int
        or result["generation"] < 0
    ):
        raise ValueError("Unsupported progress manifest")
    if result["version"] == 2:
        if duplicate_keys:
            raise ValueError(
                f"Duplicate key in dataset progress manifest: {sorted(duplicate_keys)}"
            )
        if result.get("progress_sha256") != _progress_digest(result):
            raise ValueError("Dataset progress manifest checksum mismatch")
    segments = result.get("segments")
    if type(segments) is not list:
        raise ValueError("Invalid committed segment inventory")
    for segment in segments:
        ranges = segment.get("coverage") if isinstance(segment, dict) else None
        if (
            not isinstance(ranges, list)
            or not ranges
            or any(
                not isinstance(row, list)
                or len(row) != 4
                or any(not isinstance(identity, str) or not identity for identity in row[:2])
                or type(row[2]) is not int
                or type(row[3]) is not int
                or not 0 <= row[2] < row[3]
                for row in ranges
            )
        ):
            raise ValueError("Invalid shot range in committed segment")
        if type(segment.get("rows")) is not int or segment["rows"] != sum(
            stop - start for _, _, start, stop in ranges
        ):
            raise ValueError("Segment row count disagrees with its coverage")
        if type(segment.get("row_group_rows")) is not int or segment["row_group_rows"] <= 0:
            raise ValueError("Invalid row group size in committed segment")
    coverage = _coverage(segments)
    if result.get("coverage") != _coverage_rows(coverage):
        raise ValueError("Progress coverage disagrees with committed segments")
    if sum(item["rows"] for item in segments) != sum(
        stop - start for spans in coverage.values() for start, stop in spans
    ):
        raise ValueError("Committed segment row count disagrees with covered shot IDs")
    names = [item.get("name") for item in segments]
    if any(not isinstance(name, str) or not _SEGMENT_NAME.fullmatch(name) for name in names) or (
        len(set(names)) != len(names)
    ):
        raise ValueError("Invalid committed segment names")
    return result


def _read_segment(
    directory: Path, segment: Segment, rows_per_batch: int, *, dataset: bool = False
) -> Iterator[EvaluatedBatch]:
    file = directory / segment["name"]
    source = _open_regular(file) if dataset else nullcontext(file)
    with source as opened, pq.ParquetFile(opened) as reader:
        if reader.metadata.num_rows != segment["rows"]:
            raise ValueError(f"Parquet row count disagrees with segment {segment['name']}")
        layout = BatchLayout.from_schema(reader.schema_arrow)
        if layout.schema_key != segment["schema"]:
            raise ValueError(f"Schema mismatch in segment {segment['name']}")
        limit = min(rows_per_batch, segment["row_group_rows"])
        for record in reader.iter_batches(batch_size=limit, use_threads=False):
            yield from layout.decode(record)


def read_batches(
    path: Path,
    *,
    cases: set[str] | None = None,
    rows_per_batch: int = 4096,
    verify: bool = True,
    expected_run_id: str | None = None,
) -> Iterator[EvaluatedBatch]:
    """Read only the committed generation, without decoding unrelated segments."""
    if rows_per_batch <= 0:
        raise ValueError("rows_per_batch must be positive")
    directory = path / "segments"
    with run_lock(path, exclusive=False):
        manifest = load_progress(path)
        if expected_run_id is not None and manifest["run_id"] != expected_run_id:
            raise ValueError("Progress manifest belongs to a different run")
        for segment in manifest["segments"]:
            if cases is not None and not any(row[1] in cases for row in segment["coverage"]):
                continue
            if verify and _digest(directory / segment["name"]) != segment["sha256"]:
                raise ValueError(f"Corrupt committed segment {segment['name']}")
            for batch in _read_segment(directory, segment, rows_per_batch):
                if cases is None or batch.decoder_case_id in cases:
                    yield batch


class ParquetStore:
    """Keep complete task deliveries in a bounded buffer until durable publication.

    The caller owns the exclusive run lock for the lifetime of this object.
    """

    _progress_version = 1

    def __init__(
        self,
        path: Path,
        run_id: str,
        layouts: Mapping[CaseKey, CaseLayout],
        *,
        writer_bytes: int,
        row_group_bytes: int,
        segment_bytes: int,
        checkpoint_seconds: float,
        scratch_directory: Path | None = None,
        fault: Callable[[str], None] | None = None,
    ) -> None:
        if not 0 < row_group_bytes <= min(segment_bytes, writer_bytes):
            raise ValueError("Row group bytes must fit in both writer and segment budgets")
        if checkpoint_seconds <= 0:
            raise ValueError("Checkpoint interval must be positive")
        self.path = path
        self.directory = path / "segments"
        self.directory.mkdir(exist_ok=True)
        _sync_directory(path)
        self.writer_bytes = writer_bytes
        self.row_group_bytes = row_group_bytes
        self.segment_bytes = segment_bytes
        self.checkpoint_seconds = checkpoint_seconds
        self.scratch_directory = None
        if scratch_directory is not None:
            self.scratch_directory = self._scratch_path(scratch_directory)
        self._fault = fault
        self._pending: list[EvaluatedBatch] = []
        self.buffered_bytes = 0
        self.peak_buffered_bytes = 0
        self.last_commit = monotonic()
        self.tainted = False

        target = path / "progress.json"
        exists = target.exists() or (self._progress_version == 2 and target.is_symlink())
        if exists:
            self.progress = load_progress(path, dataset=self._progress_version == 2)
            if (
                self.progress.get("run_id") != run_id
                or self.progress["version"] != self._progress_version
            ):
                raise ValueError("Run science, dependency or artifact identity changed")
        else:
            self.progress = self._initial_progress(run_id)
        self.layouts = self._resolve_layouts(layouts)
        if not exists:
            self._save_progress(self.progress)
        self.committed_coverage = _coverage(self.progress["segments"])
        for schema in {entry.layout.schema_key for entry in self.layouts.values()}:
            self._rows_per_group(schema)
        for key, spans in self.committed_coverage.items():
            if (
                key not in self.layouts
                or spans[0].start < 0
                or spans[-1].stop > self.layouts[key].shots
            ):
                raise ValueError("Committed coverage falls outside the registered case budgets")
        self._validate_segments()
        self._visible_coverage = {
            key: spans.copy() for key, spans in self.committed_coverage.items()
        }
        self._gc_unreferenced()

    def _scratch_path(self, directory: Path) -> Path:
        scope = hashlib.sha256(str(self.path.resolve()).encode()).hexdigest()[:24]
        selected = directory / f"qec-decoder-sim-{scope}"
        selected.mkdir(parents=True, exist_ok=True)
        return selected

    def _initial_progress(self, run_id: str) -> dict:
        return {
            "version": self._progress_version,
            "run_id": run_id,
            "generation": 0,
            "segments": [],
            "coverage": [],
        }

    def _resolve_layouts(self, supplied: Mapping[CaseKey, CaseLayout]) -> dict[CaseKey, CaseLayout]:
        if not supplied:
            raise ValueError("Storage requires at least one declared case layout")
        return dict(supplied)

    def _batches_in_segment(self, segment: Segment, limit: int) -> Iterator[EvaluatedBatch]:
        return _read_segment(self.directory, segment, limit, dataset=self._progress_version == 2)

    def _validate_segments(self) -> None:
        for segment in self.progress["segments"]:
            if _digest(self.directory / segment["name"]) != segment["sha256"]:
                raise ValueError(f"Corrupt committed segment {segment['name']}")
            self._validate_persisted_coverage(segment)

    def _validate_persisted_coverage(self, segment: Segment) -> None:
        actual: defaultdict[CaseKey, list[Span]] = defaultdict(list)
        for batch in self._batches_in_segment(segment, 4096):
            key = _key(batch)
            case = self.layouts.get(key)
            if case is None or case.layout.schema_key != segment["schema"]:
                raise ValueError("Committed segment contains an unregistered case or schema")
            actual[key] = _union([*actual[key], _span(batch)])
        if _coverage_rows(actual) != segment["coverage"]:
            raise ValueError("Committed Parquet rows disagree with segment coverage")

    def _gc_unreferenced(self) -> None:
        referenced = {segment["name"] for segment in self.progress["segments"]}
        for file in self.directory.iterdir():
            if (_SEGMENT_NAME.fullmatch(file.name) and file.name not in referenced) or (
                file.name.startswith(".segment-") and file.suffix == ".tmp"
            ):
                file.unlink()
        _sync_directory(self.directory)
        if self.scratch_directory is not None:
            for file in self.scratch_directory.glob(".segment-*.tmp"):
                file.unlink()

    def _save_progress(self, manifest: dict) -> None:
        payload = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode() + b"\n"
        atomic_write(self.path / "progress.json", payload)

    def _inject(self, event: str) -> None:
        if self._fault is not None:
            self._fault(event)

    def _read_overlaps(self, key: CaseKey, requested: Span) -> Iterator[EvaluatedBatch]:
        limit = self._rows_per_group(self.layouts[key].layout.schema_key)
        for segment in self.progress["segments"]:
            if any(
                (sample, case) == key and _intersection(requested, Span(start, stop))
                for sample, case, start, stop in segment["coverage"]
            ):
                for batch in self._batches_in_segment(segment, limit):
                    if _key(batch) == key and _intersection(requested, _span(batch)):
                        yield batch

    def _verify_retry(
        self, batch: EvaluatedBatch, previous: Iterable[EvaluatedBatch], spans: list[Span]
    ) -> None:
        checked = []
        for stored in previous:
            overlap = _intersection(_span(batch), _span(stored))
            if overlap is None:
                continue
            if not _same_payload(batch, stored, overlap):
                raise ValueError(f"Conflicting retry for {_key(batch)} shots {overlap}")
            checked.append(overlap)
        if _union(checked) != spans:
            raise ValueError(f"Stored rows disagree with progress coverage for {_key(batch)}")

    def put(self, batches: tuple[EvaluatedBatch, ...]) -> None:
        if self.tainted:
            raise RuntimeError("Store must be reopened after an interrupted transaction")
        accepted: list[EvaluatedBatch] = []
        new_coverage = self._visible_coverage.copy()
        for batch in batches:
            key = _key(batch)
            if key not in self.layouts or batch.shot_stop > self.layouts[key].shots:
                raise ValueError(f"Result has unknown case or invalid shot range: {key}")
            layout = self.layouts[key].layout
            batch.decoder.validate(layout.metadata_schema, num_observables=layout.num_observables)
            span = _span(batch)
            existing = new_coverage.get(key, [])
            overlaps = [overlap for item in existing if (overlap := _intersection(span, item))]
            if overlaps:
                previous = chain(
                    self._read_overlaps(key, span),
                    (item for item in chain(self._pending, accepted) if _key(item) == key),
                )
                self._verify_retry(batch, previous, overlaps)
            accepted.extend(_slice(batch, *part) for part in _subtract(span, existing))
            new_coverage[key] = _union([*existing, span])

        size = sum(self.estimate_buffer_bytes(batch) for batch in accepted)
        if size > self.writer_bytes:
            raise ValueError("One delivered task exceeds the writer buffer budget")
        if size + self.buffered_bytes > self.writer_bytes:
            self.flush()
        self._admit(accepted)
        self._pending.extend(accepted)
        self._visible_coverage = new_coverage
        self.buffered_bytes += size
        self.peak_buffered_bytes = max(self.peak_buffered_bytes, self.buffered_bytes)
        self.checkpoint_if_due()

    def _admit(self, accepted: list[EvaluatedBatch]) -> None:
        """Update any working state for these unique slices before a checkpoint."""

    def estimate_buffer_bytes(self, batch: EvaluatedBatch) -> int:
        key = _key(batch)
        # Allow arrays, Arrow conversion buffers and a bounded Python envelope.
        return (
            batch.nbytes
            + 2 * batch.count * self.layouts[key].layout.estimated_bytes_per_row(*key)
            + 1024
        )

    def checkpoint_if_due(self) -> None:
        if self._pending and monotonic() - self.last_commit >= self.checkpoint_seconds:
            self.flush()

    def _rows_per_group(self, schema: str) -> int:
        widest = max(
            entry.layout.estimated_bytes_per_row(*key)
            for key, entry in self.layouts.items()
            if entry.layout.schema_key == schema
        )
        if widest > self.row_group_bytes:
            raise ValueError("Row group budget cannot hold one row of the declared schema")
        return self.row_group_bytes // widest

    def _write_segments(
        self, batches: Iterable[EvaluatedBatch], layout: BatchLayout
    ) -> Iterator[Segment]:
        limit = self._rows_per_group(layout.schema_key)
        groups: list[pa.RecordBatch] = []
        group_rows = 0
        coverage: defaultdict[CaseKey, list[Span]] = defaultdict(list)
        total_rows = 0
        identifier = uuid4().hex
        staged_dir = self.scratch_directory or self.directory
        staged = staged_dir / f".segment-{identifier}.tmp"
        handle = staged.open("xb")
        writer = pq.ParquetWriter(handle, layout.arrow_schema, compression="zstd")
        try:
            for batch in batches:
                record = layout.encode(batch)
                offset = 0
                while offset < batch.count:
                    take = min(limit - group_rows, batch.count - offset)
                    groups.append(record.slice(offset, take))
                    key = _key(batch)
                    coverage[key] = _union(
                        [
                            *coverage[key],
                            Span(batch.shot_start + offset, batch.shot_start + offset + take),
                        ]
                    )
                    offset += take
                    group_rows += take
                    total_rows += take
                    if group_rows == limit:
                        self._write_group(writer, groups, layout.arrow_schema)
                        groups = []
                        group_rows = 0
                        if handle.tell() >= self.segment_bytes:
                            writer.close()
                            handle.close()
                            yield self._publish_segment(
                                staged, identifier, total_rows, layout, coverage
                            )
                            identifier = uuid4().hex
                            staged = staged_dir / f".segment-{identifier}.tmp"
                            handle = staged.open("xb")
                            writer = pq.ParquetWriter(
                                handle, layout.arrow_schema, compression="zstd"
                            )
                            total_rows = 0
                            coverage = defaultdict(list)
            if groups:
                self._write_group(writer, groups, layout.arrow_schema)
            writer.close()
            handle.close()
            if total_rows:
                yield self._publish_segment(staged, identifier, total_rows, layout, coverage)
        finally:
            if not handle.closed:
                try:
                    writer.close()
                finally:
                    handle.close()
            staged.unlink(missing_ok=True)

    def _write_group(
        self, writer: pq.ParquetWriter, groups: list[pa.RecordBatch], schema: pa.Schema
    ) -> None:
        self._inject("before_row_group_write")
        writer.write_table(pa.Table.from_batches(groups, schema=schema))
        self._inject("after_row_group_write")

    def _publish_segment(
        self,
        staged: Path,
        identifier: str,
        rows: int,
        layout: BatchLayout,
        coverage: Mapping[CaseKey, list[Span]],
    ) -> Segment:
        destination = self.directory / staged.name
        if destination != staged:
            with staged.open("rb") as source, destination.open("xb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
        with destination.open("rb") as handle:
            os.fsync(handle.fileno())
        checksum = _digest(destination)
        self._inject("before_segment_rename")
        final = self.directory / f"segment-{identifier}.parquet"
        os.replace(destination, final)
        _sync_directory(self.directory)
        self._inject("after_segment_rename")
        if _digest(final) != checksum:
            raise OSError(f"Segment checksum changed during publication: {final.name}")
        staged.unlink(missing_ok=True)
        return {
            "name": final.name,
            "sha256": checksum,
            "size": final.stat().st_size,
            "rows": rows,
            "schema": layout.schema_key,
            "row_group_rows": self._rows_per_group(layout.schema_key),
            "coverage": _coverage_rows({key: _union(spans) for key, spans in coverage.items()}),
        }

    def _publish(self, segments: list[Segment], *, operation: str) -> None:
        coverage = _coverage(segments)
        total = sum(segment["rows"] for segment in segments)
        if total != sum(stop - start for spans in coverage.values() for start, stop in spans):
            raise ValueError("Proposed segment generation has duplicate or missing rows")
        manifest = {
            **self.progress,
            **self._progress_fields(coverage),
            "generation": self.progress["generation"] + 1,
            "segments": segments,
            "coverage": _coverage_rows(coverage),
        }
        self._inject(f"before_{operation}_manifest")
        self._save_progress(manifest)
        self._inject(f"after_{operation}_manifest")
        self.progress = manifest
        self.committed_coverage = coverage
        self.last_commit = monotonic()

    def _progress_fields(self, coverage: Mapping[CaseKey, list[Span]]) -> dict:
        return {}

    def flush(self) -> None:
        if self.tainted:
            raise RuntimeError("Store must be reopened after an interrupted transaction")
        if not self._pending:
            return
        grouped: defaultdict[str, list[EvaluatedBatch]] = defaultdict(list)
        for batch in self._pending:
            grouped[self.layouts[_key(batch)].layout.schema_key].append(batch)
        self.tainted = True
        segments = self.progress["segments"].copy()
        for selected in grouped.values():
            layout = self.layouts[_key(selected[0])].layout
            segments.extend(self._write_segments(selected, layout))
        self._publish(segments, operation="checkpoint")
        self._pending.clear()
        self.buffered_bytes = 0
        self.tainted = False

    def iter_committed(self, *, rows_per_batch: int = 4096) -> Iterator[EvaluatedBatch]:
        for segment in self.progress["segments"]:
            yield from self._batches_in_segment(segment, rows_per_batch)

    def compact(self, *, min_segments: int = 2) -> bool:
        """Rewrite small closed segments without reading an entire run into memory."""
        self.flush()
        groups: defaultdict[str, list[Segment]] = defaultdict(list)
        for segment in self.progress["segments"]:
            if segment["size"] < self.segment_bytes:
                groups[segment["schema"]].append(segment)
        selected = [group for group in groups.values() if len(group) >= min_segments]
        if not selected:
            return False
        discarded = {segment["name"] for group in selected for segment in group}
        replacement = [item for item in self.progress["segments"] if item["name"] not in discarded]
        self.tainted = True
        for group in selected:
            schema = group[0]["schema"]
            layout = next(
                item.layout for item in self.layouts.values() if item.layout.schema_key == schema
            )
            rows = self._rows_per_group(schema)
            replacement.extend(
                self._write_segments(
                    (
                        batch
                        for segment in group
                        for batch in self._batches_in_segment(segment, rows)
                    ),
                    layout,
                )
            )
        if _coverage(replacement) != self.committed_coverage:
            raise ValueError("Compaction would change committed shot coverage")
        self._publish(replacement, operation="compaction")
        for name in discarded:
            (self.directory / name).unlink()
        _sync_directory(self.directory)
        self.tainted = False
        return True
