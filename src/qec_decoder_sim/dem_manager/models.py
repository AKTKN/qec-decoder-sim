"""Versioned matrix policies and immutable prepared DEM data."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.sparse import csr_matrix

from .identity import _canonical_json, _csr_digest, _vector_digest


@dataclass(frozen=True, slots=True)
class DemMatrixSpec:
    """Select an input DEM derivative, merge rule, and alias handling policy."""

    input_dem: Literal["raw", "decomposed"] = "raw"
    merge_policy: Literal["none", "detector_and_observable", "detector_only"] = (
        "detector_and_observable"
    )
    observable_conflicts: Literal["error", "last_wins"] = "error"
    version: int = 1

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version != 1:
            raise ValueError(f"Unsupported DEM matrix spec version {self.version!r}")
        for field_name, allowed in (
            ("input_dem", ("raw", "decomposed")),
            ("merge_policy", ("none", "detector_and_observable", "detector_only")),
            ("observable_conflicts", ("error", "last_wins")),
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or value not in allowed:
                raise ValueError(f"Invalid {field_name} {value!r}, expected one of {allowed}")
        if self.observable_conflicts == "last_wins" and self.merge_policy != "detector_only":
            raise ValueError(
                "observable_conflicts='last_wins' requires merge_policy='detector_only'"
            )

    def to_dict(self) -> dict[str, int | str]:
        """Return a detached JSON-compatible representation of the resolved spec."""
        return {
            "version": self.version,
            "input_dem": self.input_dem,
            "merge_policy": self.merge_policy,
            "observable_conflicts": self.observable_conflicts,
        }


@dataclass(frozen=True, slots=True)
class _CsrBuffers:
    shape: tuple[int, int]
    index_dtype: str
    indptr: bytes
    indices: bytes
    data: bytes

    @classmethod
    def from_canonical(cls, matrix: csr_matrix) -> _CsrBuffers:
        return cls(
            matrix.shape,
            matrix.indices.dtype.str,
            matrix.indptr.tobytes(),
            matrix.indices.tobytes(),
            matrix.data.tobytes(),
        )

    def view(self) -> csr_matrix:
        matrix = csr_matrix(
            (
                np.frombuffer(self.data, dtype=np.uint8),
                np.frombuffer(self.indices, dtype=self.index_dtype),
                np.frombuffer(self.indptr, dtype=self.index_dtype),
            ),
            shape=self.shape,
            copy=False,
        )
        matrix.has_canonical_format = True
        for array in (matrix.data, matrix.indices, matrix.indptr):
            array.setflags(write=False)
        return matrix

    @property
    def nbytes(self) -> int:
        return len(self.indptr) + len(self.indices) + len(self.data)


def _array_view(buffer: bytes, dtype: str) -> NDArray:
    result = np.frombuffer(buffer, dtype=dtype)
    result = result.astype(result.dtype.newbyteorder("="), copy=False)
    result.setflags(write=False)
    return result


@dataclass(frozen=True, slots=True, init=False)
class DemMatrixModel:
    """Prepared matrix model from :func:`build_dem_matrices`.

    Each matrix accessor returns a fresh CSR wrapper over read-only buffers.
    Use `H.copy()` or `H.tocsc()` for writable sparse storage. Priors and
    lineage are read-only arrays. Equality and hashing use the model digest.
    """

    spec: DemMatrixSpec = field(compare=False)
    input_dem_sha256: str = field(compare=False)
    detector_map: tuple[int, ...] = field(compare=False, repr=False)
    observable_conflict_count: int = field(compare=False)
    _checks: _CsrBuffers = field(compare=False, repr=False)
    _observables: _CsrBuffers = field(compare=False, repr=False)
    _priors: bytes = field(compare=False, repr=False)
    _lineage: bytes = field(compare=False, repr=False)
    _manifest: bytes = field(compare=False, repr=False)
    model_hash: str

    def __init__(self) -> None:
        raise TypeError("Use build_dem_matrices to construct a DemMatrixModel")

    @classmethod
    def _from_components(
        cls,
        *,
        spec: DemMatrixSpec,
        input_dem_sha256: str,
        detector_map: tuple[int, ...],
        detector_map_kind: Literal["explicit", "local_identity"],
        observable_conflict_count: int,
        checks: _CsrBuffers,
        observables: _CsrBuffers,
        priors: bytes,
        lineage: bytes,
    ) -> DemMatrixModel:
        model = cls.__new__(cls)
        object.__setattr__(model, "spec", spec)
        object.__setattr__(model, "input_dem_sha256", input_dem_sha256)
        object.__setattr__(model, "detector_map", detector_map)
        object.__setattr__(model, "observable_conflict_count", observable_conflict_count)
        object.__setattr__(model, "_checks", checks)
        object.__setattr__(model, "_observables", observables)
        object.__setattr__(model, "_priors", priors)
        object.__setattr__(model, "_lineage", lineage)
        manifest = {
            "schema_version": 1,
            "conversion_version": 1,
            "input_dem_sha256": input_dem_sha256,
            "spec": spec.to_dict(),
            "arithmetic": "bernoulli_xor_float64_source_order_v1",
            "column_order": "flattened_error_first_occurrence_v1",
            "num_detectors": model.num_detectors,
            "num_observables": model.num_observables,
            "num_mechanisms": model.num_mechanisms,
            "num_source_mechanisms": model.num_source_mechanisms,
            "detector_map": detector_map,
            "detector_map_kind": detector_map_kind,
            "check_matrix_sha256": _csr_digest("check_matrix", model.H),
            "observable_matrix_sha256": _csr_digest("observable_matrix", model.O),
            "priors_sha256": _vector_digest("priors", model.priors, "<f8"),
            "source_to_column_sha256": _vector_digest(
                "source_to_column", model.source_to_column, "<i8"
            ),
            "observable_conflict_count": observable_conflict_count,
            "joint_distribution_preserved": model.joint_distribution_preserved,
        }
        manifest_json = _canonical_json(manifest)
        object.__setattr__(model, "_manifest", manifest_json)
        object.__setattr__(model, "model_hash", hashlib.sha256(manifest_json).hexdigest())
        return model

    @property
    def H(self) -> csr_matrix:
        """Check matrix, with local detector rows and mechanism columns."""
        return self._checks.view()

    @property
    def O(self) -> csr_matrix:
        """Observable-flip matrix, in the input DEM's observable order."""
        return self._observables.view()

    @property
    def check_matrix(self) -> csr_matrix:
        return self.H

    @property
    def observables_matrix(self) -> csr_matrix:
        return self.O

    @property
    def priors(self) -> NDArray[np.float64]:
        """Original effective prior for each output column, in column order."""
        return _array_view(self._priors, "<f8")

    @property
    def source_to_column(self) -> NDArray[np.int64]:
        """Output column index by flattened source error ordinal, starting at zero."""
        return _array_view(self._lineage, "<i8")

    @property
    def num_detectors(self) -> int:
        return self._checks.shape[0]

    @property
    def num_observables(self) -> int:
        return self._observables.shape[0]

    @property
    def num_mechanisms(self) -> int:
        return self._checks.shape[1]

    @property
    def num_source_mechanisms(self) -> int:
        return len(self._lineage) // np.dtype(np.int64).itemsize

    @property
    def joint_distribution_preserved(self) -> bool:
        return self.observable_conflict_count == 0

    @property
    def nbytes(self) -> int:
        """Retained sparse buffers, priors, lineage, detector map and manifest bytes."""
        return (
            self._checks.nbytes
            + self._observables.nbytes
            + len(self._priors)
            + len(self._lineage)
            + sys.getsizeof(self.detector_map)
            + sum(map(sys.getsizeof, self.detector_map))
            + len(self._manifest)
        )

    def manifest(self) -> dict:
        """Return a detached JSON-compatible record of the ordered model."""
        return json.loads(self._manifest)

    def evaluate_corrections(
        self, corrections: ArrayLike
    ) -> tuple[NDArray[np.bool_], NDArray[np.float64]]:
        """Compute observable parity and original-prior cost for a bounded binary batch.

        Selecting an endpoint prior gives its signed infinite log odds. A row
        selecting both endpoints has an undefined cost and raises ValueError.
        """
        batch = np.asarray(corrections)
        if batch.ndim != 2 or batch.shape[1] != self.num_mechanisms:
            raise ValueError(f"corrections must have shape (B, {self.num_mechanisms})")
        if batch.dtype.kind not in "buif" or np.any((batch != 0) & (batch != 1)):
            raise ValueError("corrections must be binary")
        selected = batch.astype(np.bool_, copy=False)
        # uint8 sparse multiplication preserves parity even when its sum wraps.
        predictions = ((self.O @ selected.T).T & 1).astype(np.bool_, copy=False)
        priors = self.priors
        with np.errstate(divide="ignore"):
            log_odds = np.log1p(-priors) - np.log(priors)
        costs = np.empty(batch.shape[0], dtype=np.float64)
        with np.errstate(invalid="ignore"):
            for index, row in enumerate(selected):
                costs[index] = np.sum(log_odds[row], dtype=np.float64)
        if np.isnan(costs).any():
            raise ValueError("a correction selects both +inf and -inf original prior log odds")
        return predictions, costs
