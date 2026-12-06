"""Detect memory pressure for CPU-sized worker pools."""

from __future__ import annotations

from time import monotonic

import psutil


class MemoryPressureError(RuntimeError):
    """The coordinator stopped with a resumable durable prefix."""

    def __init__(self, rss_bytes: int, threshold_bytes: int) -> None:
        self.rss_bytes = rss_bytes
        self.threshold_bytes = threshold_bytes
        super().__init__(
            f"Process-tree RSS reached {rss_bytes} bytes "
            f"(95% stop threshold {threshold_bytes} bytes); resume from committed progress"
        )


class MemoryWatch:
    """Poll the coordinator and descendants, including native decoder children."""

    interval = 0.25

    def __init__(self, threshold_bytes: int) -> None:
        self.threshold_bytes = threshold_bytes
        self.parent = psutil.Process()
        self.last_sample = float("-inf")

    def check(self) -> None:
        now = monotonic()
        if now - self.last_sample < self.interval:
            return
        self.last_sample = now
        rss = self.parent.memory_info().rss
        for child in self.parent.children(recursive=True):
            try:
                rss += child.memory_info().rss
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
        if rss >= self.threshold_bytes:
            raise MemoryPressureError(rss, self.threshold_bytes)
