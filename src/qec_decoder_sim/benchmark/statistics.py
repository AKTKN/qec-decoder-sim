"""Endpoint counts, Wilson intervals and deterministic stopping decisions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import sqrt
from statistics import NormalDist

import numpy as np

from .dataset.policy import LOGICAL_OR_NONCONVERGED, MAX_SHOTS, StoppingPolicy
from .models import EvaluatedBatch


@dataclass(frozen=True, slots=True)
class CaseCounts:
    n: int
    k: int
    nonconverged_count: int | None
    per_observable: tuple[int, ...] = ()
    failure_count: int | None = None

    @property
    def memory_error_rate(self) -> float | None:
        return self.k / self.n if self.n else None

    @classmethod
    def empty(cls, num_observables: int, *, convergence: bool) -> CaseCounts:
        metric = 0 if convergence else None
        return cls(0, 0, metric, (0,) * num_observables, metric)

    def validate(self, num_observables: int, *, convergence: bool) -> None:
        _validate_binomial(self.n, self.k)
        if len(self.per_observable) != num_observables or any(
            type(count) is not int or not 0 <= count <= self.n for count in self.per_observable
        ):
            raise ValueError("Invalid per-observable counts")
        if not max(self.per_observable, default=0) <= self.k <= sum(self.per_observable):
            raise ValueError("Logical mismatch count disagrees with per-observable counts")
        nonconverged, failure = self.nonconverged_count, self.failure_count
        if convergence:
            if (
                type(nonconverged) is not int
                or type(failure) is not int
                or not 0 <= nonconverged <= self.n
                or not max(self.k, nonconverged) <= failure <= min(self.n, self.k + nonconverged)
            ):
                raise ValueError("Invalid convergence and union counts")
        elif nonconverged is not None or failure is not None:
            raise ValueError("Convergence counts require per-shot convergence metadata")

    def __add__(self, other: CaseCounts) -> CaseCounts:
        if len(self.per_observable) != len(other.per_observable):
            raise ValueError("observable count changed within a decoder case")
        return CaseCounts(
            self.n + other.n,
            self.k + other.k,
            _add_optional(self.nonconverged_count, other.nonconverged_count),
            tuple(left + right for left, right in zip(self.per_observable, other.per_observable)),
            _add_optional(self.failure_count, other.failure_count),
        )


def _add_optional(left: int | None, right: int | None) -> int | None:
    if left is None or right is None:
        if left is not right:
            raise ValueError("convergence schema changed within a decoder case")
        return None
    return left + right


def count_batch(batch: EvaluatedBatch) -> CaseCounts:
    converged = batch.decoder.metadata.get("relay_bp.converged")
    if converged is not None and (converged.dtype != np.bool_ or converged.shape != (batch.count,)):
        raise ValueError("relay_bp.converged must contain one boolean per shot")
    mismatch = batch.logical_mismatch
    mismatch_shot = mismatch.any(axis=1)
    return CaseCounts(
        batch.count,
        int(np.count_nonzero(mismatch_shot)),
        None if converged is None else batch.count - int(np.count_nonzero(converged)),
        tuple(int(count) for count in np.count_nonzero(mismatch, axis=0)),
        None if converged is None else int(np.count_nonzero(mismatch_shot | ~converged)),
    )


def aggregate(batches: Iterable[EvaluatedBatch]) -> dict[tuple[str, str], CaseCounts]:
    """Aggregate a stream whose shot ranges have already been committed or deduplicated."""
    counts: dict[tuple[str, str], CaseCounts] = {}
    for batch in batches:
        key = (batch.sample_set_id, batch.decoder_case_id)
        addition = count_batch(batch)
        counts[key] = counts[key] + addition if key in counts else addition
    return counts


@dataclass(frozen=True, slots=True)
class WilsonInterval:
    rate: float | None
    low: float | None
    high: float | None
    half_width: float | None
    relative_half_width: float | None


def _validate_binomial(shots: int, errors: int) -> None:
    if type(shots) is not int or type(errors) is not int or not 0 <= errors <= shots <= MAX_SHOTS:
        raise ValueError("Invalid binomial counts")


def wilson(shots: int, errors: int, confidence_level: float = 0.95) -> WilsonInterval:
    """Two-sided Wilson score interval in count form, including exact endpoints."""
    _validate_binomial(shots, errors)
    if not 0 < confidence_level < 1:
        raise ValueError("confidence_level must be in (0, 1)")
    if shots == 0:
        return WilsonInterval(None, None, None, None, None)
    # The lower normal tail avoids rounding (1 + level) / 2 to exactly one.
    z = -NormalDist().inv_cdf((1 - confidence_level) / 2)
    z2 = z * z
    denominator = shots + z2
    center = (errors + z2 / 2) / denominator
    half_width = z * sqrt((errors * (shots - errors)) / shots + z2 / 4) / denominator
    rate = errors / shots
    return WilsonInterval(
        rate,
        max(0.0, center - half_width) if errors else 0.0,
        min(1.0, center + half_width) if errors < shots else 1.0,
        half_width,
        half_width / rate if errors else None,
    )


@dataclass(frozen=True, slots=True)
class StopDecision:
    conditions: tuple[str, ...]
    precision_met: bool | None
    metric_errors: int
    interval: WilsonInterval

    @property
    def stop_reason(self) -> str | None:
        return self.conditions[0] if self.conditions else None

    @property
    def complete(self) -> bool:
        return bool(self.conditions)


def stopping_decision(counts: CaseCounts, policy: StoppingPolicy) -> StopDecision:
    """Evaluate all enabled criteria with a fixed primary reason priority."""
    if counts.n > policy.max_shots:
        raise ValueError("Requested max_shots is below the committed prefix")
    errors = counts.failure_count if policy.error_metric == LOGICAL_OR_NONCONVERGED else counts.k
    if errors is None:
        raise ValueError("logical_or_nonconverged requires per-shot boolean convergence metadata")
    interval = wilson(counts.n, errors, policy.confidence_level)
    relative = interval.relative_half_width
    target = policy.target_relative_ci_half_width
    precision = None if target is None else relative is not None and relative <= target
    conditions = tuple(
        reason
        for reason, satisfied in (
            ("target_precision", precision),
            ("max_errors", policy.max_errors is not None and errors >= policy.max_errors),
            ("max_shots", counts.n >= policy.max_shots),
        )
        if satisfied
    )
    return StopDecision(conditions, precision, errors, interval)
