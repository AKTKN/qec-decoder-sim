"""Native Relay-BP decoding with per-shot metadata and original DEM costs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

import numpy as np
from numpy.typing import NDArray

from ...decoder_api import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    MetadataField,
    MetadataSchema,
    PreparedView,
)
from ...decoder_api._parameters import _mapping
from ..profiles import RELAY_DEFAULTS, relay_parameters
from ._raw_dem import dem_matrices

_ITERATIONS = "relay_bp.iterations"
_CONVERGED = "relay_bp.converged"
_SCHEMA = MetadataSchema(
    (
        MetadataField(
            _ITERATIONS,
            "uint32",
            description="Total iterations across the initial BP stage and executed relay stages.",
        ),
        MetadataField(
            _CONVERGED,
            "bool",
            description="Native success: the returned correction reproduces the input syndrome.",
        ),
    )
)


def _csr_hash(matrix) -> str:
    digest = hashlib.sha256(np.asarray(matrix.shape, dtype="<i8").tobytes())
    digest.update(np.asarray(matrix.indptr, dtype="<i8").tobytes())
    digest.update(np.asarray(matrix.indices, dtype="<i8").tobytes())
    digest.update(np.asarray(matrix.data, dtype="uint8").tobytes())
    return digest.hexdigest()


class _RelayOutput:
    """Decode once and derive all per-shot fields from the returned correction."""

    _syndrome_bias: NDArray[np.uint8] | None = None
    _observables_bias: NDArray[np.bool_] | None = None

    @property
    def descriptor(self) -> DecoderDescriptor:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict[str, str | int | None]:
        """Identify the ordered model probabilities scored by this decoder."""
        return self._weight_artifact.copy()

    def decode_batch(self, detectors: NDArray[np.bool_]) -> DecoderBatch:
        """Decode one native microbatch from unpacked detector bits."""
        if (
            not isinstance(detectors, np.ndarray)
            or detectors.dtype != np.bool_
            or detectors.ndim != 2
            or detectors.shape[1] != self._num_detectors
        ):
            raise ValueError(f"detectors must be a bool array of shape (B, {self._num_detectors})")
        size = len(detectors)
        estimates = np.empty((size, self._num_observables), dtype=np.bool_)
        costs = np.empty(size, dtype=np.float64)
        iterations = np.empty(size, dtype=np.uint32)
        converged = np.empty(size, dtype=np.bool_)
        if size:
            syndromes = np.ascontiguousarray(detectors, dtype=np.uint8)
            if self._syndrome_bias is not None:
                syndromes ^= self._syndrome_bias
            results = self._decoder.decode_detailed_batch(syndromes)
            if len(results) != size:
                raise RuntimeError(
                    "Relay returned a different number of corrections than requested"
                )
            for index, result in enumerate(results):
                correction = result.decoding
                if (
                    correction.shape != self._prior_log_odds.shape
                    or correction.dtype != np.uint8
                    or np.any(correction > 1)
                ):
                    raise RuntimeError("Relay returned an invalid binary correction")
                estimates[index] = (self._observables @ correction) & 1
                costs[index] = np.sum(self._prior_log_odds[correction != 0], dtype=np.float64)
                count = result.iterations
                if not 1 <= count <= self._max_iterations:
                    raise RuntimeError("Relay returned an iteration count outside its budget")
                iterations[index] = count
                converged[index] = result.success
            if self._observables_bias is not None:
                estimates ^= self._observables_bias
        return DecoderBatch(estimates, costs, {_ITERATIONS: iterations, _CONVERGED: converged})


class RelayAdapter(_RelayOutput):
    """A worker-local decoder using the mechanisms of one raw DEM view."""

    def __init__(self, view: PreparedView, parameters: Mapping[str, object]) -> None:
        checked = _mapping(parameters, "relay_bp", optional=tuple(RELAY_DEFAULTS))
        native_parameters = relay_parameters(checked, "relay_bp")
        native_parameters.pop("implementation")
        self._max_iterations = (
            native_parameters["pre_iter"]
            + native_parameters["num_sets"] * native_parameters["set_max_iter"]
        )

        matrices = dem_matrices(view.raw_dem)
        priors = matrices.priors
        self._num_detectors = view.num_detectors
        self._num_observables = view.num_observables
        if matrices.H.shape != (self._num_detectors, len(priors)) or matrices.O.shape != (
            self._num_observables,
            len(priors),
        ):
            raise ValueError("Relay raw DEM dimensions do not match the prepared view")
        if np.any((priors <= 0) | (priors >= 1)):
            raise ValueError("Relay mechanism probabilities must be strictly between 0 and 1")
        self._observables = matrices.O
        self._prior_log_odds = np.log1p(-priors) - np.log(priors)

        self._weight_artifact = {
            "representation": "relay_bp.raw_dem_mechanisms.v1",
            "raw_dem_sha256": hashlib.sha256(view.raw_dem.encode("utf-8")).hexdigest(),
            "mechanism_order": "flattened_error_instruction_order",
            "num_mechanisms": len(priors),
            "check_matrix_csr_v1_sha256": _csr_hash(matrices.H),
            "observable_matrix_csr_v1_sha256": _csr_hash(matrices.O),
            "ordered_float64_le_priors_sha256": hashlib.sha256(
                np.asarray(priors, dtype="<f8").tobytes()
            ).hexdigest(),
        }
        artifact_bytes = json.dumps(
            self._weight_artifact, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        self._descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula="prior_log_odds_sum",
                variable_domain="dem_mechanism",
                probability_source="raw_dem",
                model_hash=hashlib.sha256(artifact_bytes).hexdigest(),
            ),
            metadata_schema=_SCHEMA,
            dem_kind="raw",
            batch_invariant=True,
        )

        from relay_bp import RelayDecoderF64

        self._decoder = RelayDecoderF64(matrices.H, priors, **native_parameters)


def create_relay(view: PreparedView, parameters: Mapping[str, object]) -> RelayAdapter:
    """Construct the built-in Relay-BP F64 adapter from a prepared raw DEM view."""
    return RelayAdapter(view, parameters)
