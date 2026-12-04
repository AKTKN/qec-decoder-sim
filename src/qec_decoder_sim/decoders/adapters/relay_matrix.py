"""Native Relay-BP over an explicitly prepared DEM matrix model."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from ...decoder_api import DecoderDescriptor, PreparedView, matrix_correction_weight
from ...decoder_api._parameters import _mapping
from ..profiles import MATRIX_RELAY, RELAY_DEFAULTS, relay_parameters
from .relay import _SCHEMA, _RelayOutput


class RelayMatrixAdapter(_RelayOutput):
    """Decode and score the columns of one raw-input DEM matrix model."""

    def __init__(self, view: PreparedView, parameters: Mapping[str, object]) -> None:
        model = view.matrix_model
        if model is None:
            raise ValueError(f"{MATRIX_RELAY} requires explicit matrix preprocessing")
        if model.spec.input_dem != "raw":
            raise ValueError(f"{MATRIX_RELAY} requires raw input DEM matrices")

        priors = model.priors
        if np.any((priors <= 0) | (priors >= 1)):
            raise ValueError(f"{MATRIX_RELAY} priors must be strictly between 0 and 1")
        checked = _mapping(parameters, MATRIX_RELAY, optional=tuple(RELAY_DEFAULTS))
        native_parameters = relay_parameters(checked, MATRIX_RELAY)
        native_parameters.pop("implementation")
        self._max_iterations = (
            native_parameters["pre_iter"]
            + native_parameters["num_sets"] * native_parameters["set_max_iter"]
        )

        self._model = model
        self._num_detectors = model.num_detectors
        self._num_observables = model.num_observables
        self._observables = model.O
        self._prior_log_odds = np.log1p(-priors) - np.log(priors)
        self._descriptor = DecoderDescriptor(
            correction_weight=matrix_correction_weight(model.model_hash),
            metadata_schema=_SCHEMA,
            dem_kind="raw",
            batch_invariant=True,
        )

        from relay_bp import RelayDecoderF64

        self._decoder = RelayDecoderF64(model.H, priors, **native_parameters)

    @property
    def weight_artifact(self) -> dict:
        """Return a detached manifest of the original effective prior model."""
        return self._model.manifest()


def create_relay_matrix(view: PreparedView, parameters: Mapping[str, object]) -> RelayMatrixAdapter:
    """Construct Relay F64 using the matrix model already attached to the view."""
    return RelayMatrixAdapter(view, parameters)
