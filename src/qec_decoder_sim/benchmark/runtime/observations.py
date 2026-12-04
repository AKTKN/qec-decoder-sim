"""Low-frequency process and durable-storage observations for a benchmark run."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from ..dataset.policy import LoggingSpec

_EventCallback = Callable[[dict], None]
_TERMINAL_EVENTS = frozenset({"point_end", "run_checkpointed"})
_SAMPLE_EVENTS = frozenset({"pool_drained", "point_end"})
_OFF_SAMPLE_EVENTS = _SAMPLE_EVENTS | _TERMINAL_EVENTS
_DIAGNOSTIC_EVENTS = frozenset({"warning", "error"})
_SUMMARY_EVENTS = _DIAGNOSTIC_EVENTS | _TERMINAL_EVENTS | {
    "preflight",
    "run_start",
    "point_start",
}
_CUMULATIVE_SUMS = (
    "wall_seconds",
    "process_cpu_seconds_including_reaped_children",
    "coordinator_kernel_write_bytes",
    "samples",
    "completed_tasks",
    "computed_decoder_rows",
    "discarded_decoder_rows",
    "worker_restarts",
    "decoder_seconds",
    "sampling_seconds",
    "writer_seconds",
    "ordered_wait_seconds",
    "debug_records_dropped",
    "attempts",
)
_CUMULATIVE_PEAKS = (
    "observed_peak_aggregate_child_rss_bytes",
    "observed_peak_process_tree_rss_bytes",
    "observed_peak_child_processes",
    "observed_peak_child_os_threads",
    "worker_peak_rss_bytes",
    "peak_reserved_result_bytes",
    "peak_in_flight_tasks",
    "writer_peak_buffered_bytes",
)
_MAX_WORKER_WITNESSES = 8


class RunObservations:
    """Sample live children together. RSS includes shared pages in each process."""

    def __init__(self) -> None:
        self.parent = psutil.Process()
        self.started = monotonic()
        self.last_sample = float("-inf")
        self.samples = 0
        self.peak_aggregate_child_rss = 0
        self.peak_process_tree_rss = 0
        self.peak_child_count = 0
        self.peak_child_threads = 0
        self._cpu_start = self._cpu()
        self._write_start = self._write()

    def _cpu(self) -> float:
        times = self.parent.cpu_times()
        return sum(
            getattr(times, field, 0.0)
            for field in ("user", "system", "children_user", "children_system")
        )

    def _write(self) -> int | None:
        try:
            return self.parent.io_counters().write_bytes
        except (AttributeError, NotImplementedError, psutil.Error):
            return None

    def sample(self, *, force: bool = False) -> dict | None:
        now = monotonic()
        if not force and now - self.last_sample < 5:
            return None
        self.last_sample = now
        self.samples += 1
        parent_rss = self.parent.memory_info().rss
        rss = count = max_threads = 0
        for child in self.parent.children(recursive=True):
            try:
                with child.oneshot():
                    rss += child.memory_info().rss
                    max_threads = max(max_threads, child.num_threads())
                    count += 1
            except psutil.Error:
                continue
        self.peak_aggregate_child_rss = max(self.peak_aggregate_child_rss, rss)
        self.peak_process_tree_rss = max(self.peak_process_tree_rss, parent_rss + rss)
        self.peak_child_count = max(self.peak_child_count, count)
        self.peak_child_threads = max(self.peak_child_threads, max_threads)
        return {
            "observed_child_rss_bytes": rss,
            "observed_parent_rss_bytes": parent_rss,
            "observed_child_processes": count,
            "observed_max_child_os_threads": max_threads,
        }

    def summary(self, progress: dict) -> dict:
        written = self._write()
        segments = progress["segments"]
        return {
            "wall_seconds": monotonic() - self.started,
            "process_cpu_seconds_including_reaped_children": self._cpu() - self._cpu_start,
            "coordinator_kernel_write_bytes": (
                None
                if written is None or self._write_start is None
                else written - self._write_start
            ),
            "samples": self.samples,
            "observed_peak_aggregate_child_rss_bytes": self.peak_aggregate_child_rss,
            "observed_peak_process_tree_rss_bytes": self.peak_process_tree_rss,
            "observed_peak_child_processes": self.peak_child_count,
            "observed_peak_child_os_threads": self.peak_child_threads,
            "scope": "sampled coordinator descendants including multiprocessing helpers",
            "durable_generation": progress["generation"],
            "durable_parquet_files": len(segments),
            "durable_parquet_bytes": sum(segment["size"] for segment in segments),
            "durable_decoder_rows": sum(segment["rows"] for segment in segments),
        }


class _DebugLog:
    """Bounded JSONL retention, owned by the point's coordinator."""

    def __init__(self, path: Path, max_file_bytes: int, max_files: int) -> None:
        self.path = path
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.dropped = 0
        self.size = path.stat().st_size if path.exists() else 0
        for index, archive in self._archives():
            if index >= max_files or archive.stat().st_size > max_file_bytes:
                archive.unlink()
        if self.size > max_file_bytes:
            # This log was created with a different retention limit.
            path.unlink()
            self.size = 0
        elif self.size:
            self._trim_partial_record()

    def _archives(self):
        for archive in self.path.parent.glob(f"{self.path.name}.*"):
            suffix = archive.name.removeprefix(f"{self.path.name}.")
            if suffix.isascii() and suffix.isdecimal() and not suffix.startswith("0"):
                yield int(suffix), archive

    def _trim_partial_record(self) -> None:
        with self.path.open("r+b") as handle:
            end = self.size
            while end:
                start = max(0, end - 8192)
                handle.seek(start)
                block = handle.read(end - start)
                newline = block.rfind(b"\n")
                if newline >= 0:
                    self.size = start + newline + 1
                    break
                end = start
            else:
                self.size = 0
            handle.truncate(self.size)

    def write(self, record: dict) -> None:
        line = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        encoded = f"{line}\n".encode()
        if len(encoded) > self.max_file_bytes:
            self.dropped += 1
            return
        if self.size + len(encoded) > self.max_file_bytes:
            self._rotate()
        with self.path.open("ab") as handle:
            handle.write(encoded)
        self.size += len(encoded)

    def _rotate(self) -> None:
        if self.max_files == 1:
            self.path.unlink()
        else:
            for index, archive in sorted(self._archives(), reverse=True):
                if index + 1 >= self.max_files:
                    archive.unlink()
                else:
                    archive.replace(self.path.with_name(f"{self.path.name}.{index + 1}"))
            self.path.replace(self.path.with_name(f"{self.path.name}.1"))
        self.size = 0


def _append_witness(witnesses: list, value: object) -> None:
    if len(witnesses) < _MAX_WORKER_WITNESSES and value not in witnesses:
        witnesses.append(value)


class RuntimeRecorder:
    """Collect fixed-size runtime evidence and route explicit progress callbacks.

    Pass the previous durable runtime snapshot to `summary` for cumulative
    totals. The previous snapshot must precede this attempt. Runtime metrics
    describe observed work, including speculative and interrupted work.
    """

    def __init__(
        self,
        path: Path,
        logging: LoggingSpec,
        notify: _EventCallback | None = None,
        *,
        summary_notify: _EventCallback | None = None,
    ) -> None:
        self.level = logging.level
        self.notify = notify
        self.summary_notify = summary_notify
        self.observations = RunObservations()
        self._debug: _DebugLog | None = None
        if self.level == "debug":
            # Preserve logs written by the older format when resuming them.
            historic = any(
                (path / name).exists()
                for name in ("runtime_plan.json", "runtime_observations.json")
            )
            filename = "runtime_events.debug.jsonl" if historic else "runtime_events.jsonl"
            self._debug = _DebugLog(path / filename, logging.max_file_bytes, logging.max_files)
        self._last_checkpoint_notice = float("-inf")
        self._totals = {
            "attempts": 1,
            "completed_tasks": 0,
            "computed_decoder_rows": 0,
            "discarded_decoder_rows": 0,
            "worker_restarts": 0,
            "decoder_seconds": 0.0,
            "sampling_seconds": 0.0,
            "writer_seconds": 0.0,
            "ordered_wait_seconds": 0.0,
        }
        self._backpressure_counts: dict[str, int] = {}
        self._peaks = {
            "worker_peak_rss_bytes": 0,
            "peak_reserved_result_bytes": 0,
            "peak_in_flight_tasks": 0,
            "writer_peak_buffered_bytes": 0,
        }
        self._worker_pids: list[int] = []
        self._worker_origins: list[str] = []

    def __call__(self, data: dict) -> None:
        kind = data["event"]
        self._observe(kind, data)
        if self.level == "off" and kind not in _OFF_SAMPLE_EVENTS:
            sample = None
        else:
            sample = self.observations.sample(force=kind in _SAMPLE_EVENTS)
        now = monotonic()
        summary_visible = self.summary_notify is not None and self._show_summary(kind, now)
        if self._debug is None and self.notify is None and not summary_visible:
            return
        elapsed = now - self.observations.started
        record = {**data, "elapsed_seconds": elapsed}
        if self._debug is not None:
            self._debug.write(record)
            if sample is not None:
                self._debug.write(
                    {"event": "resource_sample", **sample, "elapsed_seconds": elapsed}
                )
        if summary_visible:
            self.summary_notify(record)
        if self.notify is not None:
            self.notify(record)

    def _show_summary(self, kind: str, now: float) -> bool:
        if self.level == "off":
            return kind in _DIAGNOSTIC_EVENTS
        if kind == "commit" and now - self._last_checkpoint_notice >= 60:
            self._last_checkpoint_notice = now
            return True
        return kind in _SUMMARY_EVENTS

    def _observe(self, kind: str, data: Mapping) -> None:
        if kind == "completed":
            self._totals["completed_tasks"] += 1
            if "start" in data and "stop" in data:
                self._totals["computed_decoder_rows"] += (
                    (data["stop"] - data["start"]) * len(data.get("case_ids", ()))
                )
            self._totals["decoder_seconds"] += sum(data.get("decoder_seconds", {}).values())
            self._totals["sampling_seconds"] += data.get("sampling_seconds", 0.0)
            self._totals["writer_seconds"] += data.get("writer_seconds", 0.0)
            self._totals["ordered_wait_seconds"] += data.get("ordered_wait_seconds", 0.0)
            if "worker_pid" in data:
                _append_witness(self._worker_pids, data["worker_pid"])
            origin = data.get("worker_package_origin", data.get("package_origin"))
            if origin is not None:
                _append_witness(self._worker_origins, str(origin))
        elif kind == "worker_restart":
            self._totals["worker_restarts"] += 1
        elif kind == "backpressure_totals":
            for reason, count in data["counts"].items():
                self._backpressure_counts[reason] = self._backpressure_counts.get(reason, 0) + count
        self._totals["discarded_decoder_rows"] += data.get("discarded_rows", 0)
        for metric, field in (
            ("worker_peak_rss_bytes", "peak_rss_bytes"),
            ("peak_reserved_result_bytes", "reserved_bytes"),
            ("peak_in_flight_tasks", "in_flight"),
            ("writer_peak_buffered_bytes", "writer_peak_buffered_bytes"),
        ):
            if field in data:
                self._peaks[metric] = max(self._peaks[metric], data[field])

    def summary(self, progress: dict, previous: Mapping | None = None) -> dict:
        latest = {
            **self.observations.summary(progress),
            **self._totals,
            **self._peaks,
            "debug_records_dropped": self._debug.dropped if self._debug else 0,
            "metrics_scope": "best effort across recorded attempts, including speculative work",
            "logging_level": self.level,
            "backpressure_counts": self._backpressure_counts.copy(),
            "worker_pids": self._worker_pids.copy(),
            "worker_package_origins": self._worker_origins.copy(),
        }
        if previous is None:
            return latest
        for metric in _CUMULATIVE_SUMS:
            prior = previous.get(metric)
            if prior is not None:
                current = latest[metric]
                latest[metric] = prior if current is None else prior + current
        for metric in _CUMULATIVE_PEAKS:
            latest[metric] = max(previous.get(metric, 0), latest[metric])
        counts = latest["backpressure_counts"]
        for reason, count in previous.get("backpressure_counts", {}).items():
            counts[reason] = counts.get(reason, 0) + count
        # Keep witnesses from the latest attempt so validation observes the actual workers
        # even after prior attempts used different processes.
        for metric in ("worker_pids", "worker_package_origins"):
            for witness in previous.get(metric, ()):
                _append_witness(latest[metric], witness)
        return latest
