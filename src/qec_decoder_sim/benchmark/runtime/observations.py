"""Low-frequency process and durable-storage observations for a benchmark run."""

from __future__ import annotations

from time import monotonic

import psutil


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
