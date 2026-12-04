"""Official Chromobius decoding with the native matching weight."""

from __future__ import annotations

import json
from collections.abc import Mapping

import numpy as np
from numpy.typing import NDArray

from ..deployment import CHROMOBIUS_RELEASE
from ..models import (
    CHROMOBIUS_STOCK_WEIGHT,
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    PreparedView,
)
from .chromobius import _sha256, _validated_view


class ChromobiusStockAdapter:
    """Decode an annotated raw DEM with upstream's weighted prediction API."""

    def __init__(self, view: PreparedView) -> None:
        dem = _validated_view(view)
        try:
            import chromobius
        except ModuleNotFoundError as error:
            if error.name != "chromobius":
                raise
            raise ImportError(
                f"Install the official chromobius=={CHROMOBIUS_RELEASE} wheel"
            ) from error
        if chromobius.__version__ != CHROMOBIUS_RELEASE or hasattr(
            chromobius, "original_prior_api_version"
        ):
            raise ValueError(f"Install the official chromobius=={CHROMOBIUS_RELEASE} wheel")

        self._decoder = chromobius.compile_decoder_for_dem(dem)
        self._num_detectors = view.num_detectors
        self._num_observables = view.num_observables
        self._observable_bytes = (self._num_observables + 7) // 8
        formula, domain, probability_source = CHROMOBIUS_STOCK_WEIGHT
        artifact = {
            "schema_version": 1,
            "representation": "chromobius.native_matching_weight.v1",
            "formula": formula,
            "variable_domain": domain,
            "probability_source": probability_source,
            "raw_dem_sha256": _sha256(view.raw_dem),
            "num_detectors": self._num_detectors,
            "num_observables": self._num_observables,
            "native_version": chromobius.__version__,
            "native_method": "predict_weighted_obs_flips_from_dets_bit_packed",
            "native_weight_dtype": "float32",
        }
        self._weight_json = json.dumps(
            artifact, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        self._descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula, domain, probability_source, _sha256(self._weight_json)
            ),
            dem_kind="raw",
            batch_invariant=True,
        )

    @property
    def descriptor(self) -> DecoderDescriptor:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict[str, object]:
        return json.loads(self._weight_json)

    def decode_batch(self, detectors: NDArray[np.bool_]) -> DecoderBatch:
        if (
            not isinstance(detectors, np.ndarray)
            or detectors.dtype != np.bool_
            or detectors.ndim != 2
            or detectors.shape[1] != self._num_detectors
        ):
            raise ValueError(
                f"Chromobius requires a bool array of shape (B, {self._num_detectors})"
            )
        if not len(detectors):
            return DecoderBatch(
                np.empty((0, self._num_observables), dtype=np.bool_),
                np.empty(0, dtype=np.float64),
            )
        packed = np.ascontiguousarray(np.packbits(detectors, axis=1, bitorder="little"))
        predictions, weights = self._decoder.predict_weighted_obs_flips_from_dets_bit_packed(packed)
        if (
            not isinstance(predictions, np.ndarray)
            or predictions.dtype != np.uint8
            or predictions.shape != (len(packed), self._observable_bytes)
            or not isinstance(weights, np.ndarray)
            or weights.dtype != np.float32
            or weights.shape != (len(packed),)
            or not np.isfinite(weights).all()
        ):
            raise RuntimeError("Chromobius returned invalid prediction or native weight arrays")
        remainder = self._num_observables % 8
        if remainder and np.any(predictions[:, -1] >> remainder):
            raise RuntimeError("Chromobius returned nonzero observable padding bits")
        estimates = np.unpackbits(
            predictions, count=self._num_observables, axis=1, bitorder="little"
        ).astype(np.bool_)
        return DecoderBatch(estimates, weights.astype(np.float64))


def create_chromobius_stock(
    view: PreparedView, parameters: Mapping[str, object]
) -> ChromobiusStockAdapter:
    if parameters:
        raise ValueError("Chromobius takes no parameters with the upstream defaults")
    return ChromobiusStockAdapter(view)
