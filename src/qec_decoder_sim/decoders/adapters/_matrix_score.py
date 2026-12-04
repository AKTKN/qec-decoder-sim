"""Score one binary correction against the exact prepared matrix model."""

from __future__ import annotations

import numpy as np

from ...dem_manager import DemMatrixModel


class MatrixCorrectionScorer:
    """Retain sparse column access and original float64 prior log odds."""

    def __init__(self, model: DemMatrixModel) -> None:
        self.checks = model.H.tocsc(copy=False)
        self.observables = model.O.tocsc(copy=False)
        priors = model.priors
        if np.any(~np.isfinite(priors) | (priors <= 0) | (priors >= 0.5)):
            raise ValueError("extended matrix decoder priors must be in (0, 0.5)")
        self._log_odds = np.log1p(-priors) - np.log(priors)

    @staticmethod
    def _parity(matrix, selected: np.ndarray) -> np.ndarray:
        parity = np.zeros(matrix.shape[0], dtype=np.bool_)
        for col in selected:
            begin, end = matrix.indptr[col : col + 2]
            parity[matrix.indices[begin:end]] ^= True
        return parity

    def dense(self, correction, syndrome: np.ndarray) -> tuple[np.ndarray, float, bool]:
        """Validate one native binary row and score its selected columns."""
        bits = np.asarray(correction)
        if (
            bits.shape != self._log_odds.shape
            or bits.dtype.kind not in "bui"
            or np.any((bits != 0) & (bits != 1))
        ):
            raise ValueError("native decoder returned a malformed binary correction")
        return self.indices(np.flatnonzero(bits), syndrome)

    def indices(self, indices, syndrome: np.ndarray) -> tuple[np.ndarray, float, bool]:
        """Score distinct selected model-column indices in canonical column order."""
        selected = np.asarray(indices)
        if selected.ndim != 1 or (
            selected.size
            and (
                selected.dtype.kind not in "iu"
                or np.any(selected < 0)
                or np.any(selected >= len(self._log_odds))
            )
        ):
            raise ValueError("native decoder returned invalid correction indices")
        selected = np.sort(selected.astype(np.intp, copy=False))
        if np.any(selected[1:] == selected[:-1]):
            raise ValueError("native decoder returned repeated correction indices")
        observables = self._parity(self.observables, selected)
        checks = self._parity(self.checks, selected)
        score = float(np.sum(self._log_odds[selected], dtype=np.float64))
        return observables, score, bool(np.array_equal(checks, syndrome))
