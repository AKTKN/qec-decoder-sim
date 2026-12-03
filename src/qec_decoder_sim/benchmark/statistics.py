"""Additive endpoint mismatch statistics for committed decoder rows."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from .models import EvaluatedBatch


@dataclass(frozen=True, slots=True)
class CaseCounts:
    n: int
    k: int
    nonconverged_count: int | None

    @property
    def memory_error_rate(self) -> float | None:
        return self.k / self.n if self.n else None

    def __add__(self, other: CaseCounts) -> CaseCounts:
        if (self.nonconverged_count is None) != (other.nonconverged_count is None):
            raise ValueError("convergence schema changed within a decoder case")
        nonconverged = self.nonconverged_count
        if nonconverged is not None:
            assert other.nonconverged_count is not None
            nonconverged += other.nonconverged_count
        return CaseCounts(self.n + other.n, self.k + other.k, nonconverged)


def count_batch(batch: EvaluatedBatch) -> CaseCounts:
    converged = batch.decoder.metadata.get("relay_bp.converged")
    if converged is not None and (converged.dtype != np.bool_ or converged.shape != (batch.count,)):
        raise ValueError("relay_bp.converged must contain one boolean per shot")
    nonconverged = None if converged is None else batch.count - int(np.count_nonzero(converged))
    return CaseCounts(
        batch.count, int(np.count_nonzero(batch.logical_mismatch.any(axis=1))), nonconverged
    )


def aggregate(batches: Iterable[EvaluatedBatch]) -> dict[tuple[str, str], CaseCounts]:
    """Aggregate a stream whose shot ranges have already been committed or deduplicated."""
    counts: dict[tuple[str, str], CaseCounts] = {}
    for batch in batches:
        key = (batch.sample_set_id, batch.decoder_case_id)
        addition = count_batch(batch)
        counts[key] = counts[key] + addition if key in counts else addition
    return counts
