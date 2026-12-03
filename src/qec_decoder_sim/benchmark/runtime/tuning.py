"""Runtime-only feedback for task ranges and native microbatches."""

from __future__ import annotations

import math
from collections.abc import Mapping


class TaskSizer:
    """Bounded multiplicative task updates from per-case timing observations."""

    def __init__(
        self, initial: int = 16, target_seconds: float = 1.0, fixed: int | None = None
    ) -> None:
        if initial < 1 or (fixed is not None and fixed < 1):
            raise ValueError("task sizes must be positive")
        if not math.isfinite(target_seconds) or target_seconds <= 0:
            raise ValueError("task target must be positive and finite")
        self.initial = initial
        self.target_seconds = target_seconds
        self.fixed = fixed
        self._seconds_per_shot: dict[str, float] = {}
        self._sampling_seconds = 0.0
        self._current: dict[tuple[str, ...], int] = {}

    def observe(
        self, count: int, case_seconds: Mapping[str, float], *, sampling_seconds: float = 0.0
    ) -> None:
        if count < 1 or any(
            not math.isfinite(seconds) or seconds < 0
            for seconds in (*case_seconds.values(), sampling_seconds)
        ):
            raise ValueError("task timing observations must be finite and nonnegative")
        for case_id, seconds in case_seconds.items():
            sample = seconds / count
            previous = self._seconds_per_shot.get(case_id, sample)
            self._seconds_per_shot[case_id] = 0.8 * previous + 0.2 * sample
        self._sampling_seconds = 0.8 * self._sampling_seconds + 0.2 * sampling_seconds / count

    def next_shots(
        self,
        remaining: int,
        *,
        capacity_shots: int,
        available_workers: int = 1,
        case_ids: tuple[str, ...] | None = None,
    ) -> int:
        if remaining < 0 or available_workers < 1:
            raise ValueError("remaining shots and worker capacity are inconsistent")
        if remaining == 0:
            return 0
        if capacity_shots < 1:
            raise ValueError("result budget cannot fit a single shot")
        if self.fixed is not None:
            count = min(self.fixed, remaining)
            if count > capacity_shots:
                raise ValueError("fixed task size exceeds the available result capacity")
            return count

        case_ids = tuple(sorted(self._seconds_per_shot if case_ids is None else case_ids))
        previous = self._current.get(case_ids, self.initial)
        known = all(name in self._seconds_per_shot for name in case_ids)
        desired = self.initial
        if case_ids and known:
            seconds = self._sampling_seconds + sum(
                self._seconds_per_shot[name] for name in case_ids
            )
            upper = 2 * previous
            target = int(min(upper, self.target_seconds / seconds)) if seconds else upper
            desired = max(1, (previous + 1) // 2, target)

        fair_slice = (remaining + available_workers - 1) // available_workers
        result = min(desired, capacity_shots, fair_slice)
        if result >= 256:
            result = result // 256 * 256
        self._current[case_ids] = result
        return result


class MicrobatchCalibrator:
    """Try feasible sizes and pick the smallest within 95% of the best throughput."""

    def __init__(self, candidates: tuple[int, ...]) -> None:
        if not candidates or candidates[0] < 1 or tuple(sorted(set(candidates))) != candidates:
            raise ValueError("calibration candidates must be positive and strictly increasing")
        self.candidates = candidates
        self._rates: dict[int, float] = {}
        self._selected: int | None = candidates[0] if len(candidates) == 1 else None

    @property
    def complete(self) -> bool:
        return self._selected is not None

    @property
    def size(self) -> int:
        return self._selected if self.complete else self.candidates[len(self._rates)]

    def observe(self, shots: int, seconds: float, *, size: int | None = None) -> None:
        current = self.size
        if self.complete or (size is not None and size != current) or shots < current:
            return
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("calibration time must be finite and nonnegative")
        self._rates[current] = shots / max(seconds, 1e-12)
        if len(self._rates) == len(self.candidates):
            threshold = 0.95 * max(self._rates.values())
            self._selected = min(size for size, rate in self._rates.items() if rate >= threshold)
