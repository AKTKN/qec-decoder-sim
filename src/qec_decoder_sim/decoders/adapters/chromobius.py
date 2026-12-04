"""Native Chromobius decoding with the original merged Möbius prior cost."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

import numpy as np
import stim
from numpy.typing import NDArray

from ...decoder_api import CorrectionWeightSpec, DecoderBatch, DecoderDescriptor, PreparedView

ORIGINAL_PRIOR_API_VERSION = 1
CHROMOBIUS_FORK_COMMIT = "1332b24387d3fca0fe9788201594ed6b0ae65345"
_DOMAIN = "chromobius_mobius_graph_edge"
_PROBABILITY_SOURCE = "original_merged_mobius_graph"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_raw_errors(dem: stim.DetectorErrorModel) -> None:
    for instruction in dem:
        if isinstance(instruction, stim.DemRepeatBlock):
            _check_raw_errors(instruction.body_copy())
        elif instruction.type == "error" and any(
            target.is_separator() for target in instruction.targets_copy()
        ):
            raise ValueError("Chromobius requires raw DEM errors without decomposition separators")


def _validated_view(view: PreparedView) -> stim.DetectorErrorModel:
    if view.mode not in ("xyz", "z_only"):
        raise ValueError(f"Unsupported Chromobius view {view.mode!r}")
    if not view.color_coordinates or not view.num_detectors:
        raise ValueError("Chromobius requires authoritative detector basis/color coordinates")
    if view.num_observables > 64:
        raise ValueError("Chromobius supports at most 64 observables in its native prediction mask")
    dem = stim.DetectorErrorModel(view.raw_dem)
    if (dem.num_detectors, dem.num_observables) != (view.num_detectors, view.num_observables):
        raise ValueError("Chromobius raw DEM dimensions do not match the prepared view")
    minimum = 3 if view.mode == "z_only" else 0
    coordinates = dem.get_detector_coordinates()
    for detector in range(view.num_detectors):
        annotation = coordinates.get(detector, ())
        if len(annotation) < 4 or annotation[3] not in range(minimum, 6):
            raise ValueError(
                f"Chromobius detector D{detector} has an invalid basis/color label in {view.mode}"
            )
    _check_raw_errors(dem)
    return dem


def _original_graph_rows(
    endpoints: NDArray[np.int64], log_odds: NDArray[np.float64], num_nodes: int
) -> list[dict[str, object]]:
    if (
        not isinstance(endpoints, np.ndarray)
        or endpoints.dtype != np.int64
        or endpoints.ndim != 2
        or endpoints.shape[1] != 2
        or not isinstance(log_odds, np.ndarray)
        or log_odds.dtype != np.float64
        or log_odds.shape != (len(endpoints),)
        or not np.isfinite(log_odds).all()
    ):
        raise RuntimeError("Chromobius returned an invalid original Möbius graph")
    u, v = endpoints.T
    if np.any(u < 0) or np.any(u >= v) or np.any(v >= num_nodes):
        raise RuntimeError("Chromobius Möbius graph contains an invalid endpoint pair")
    if np.any((u[1:] < u[:-1]) | ((u[1:] == u[:-1]) & (v[1:] <= v[:-1]))):
        raise RuntimeError("Chromobius Möbius graph edges must be sorted and distinct")
    return [
        {"endpoints": pair, "original_weight": weight}
        for pair, weight in zip(endpoints.tolist(), log_odds.tolist(), strict=True)
    ]


class ChromobiusAdapter:
    """Worker-local decoder for an annotated raw DEM and immutable prior model."""

    def __init__(self, view: PreparedView) -> None:
        dem = _validated_view(view)
        try:
            import chromobius
        except ModuleNotFoundError as error:
            if error.name != "chromobius":
                raise
            raise ImportError(
                "Chromobius requires the pinned fork with original Möbius prior costs"
            ) from error
        marker = getattr(chromobius, "original_prior_api_version", None)
        if type(marker) is not int or marker != ORIGINAL_PRIOR_API_VERSION:
            raise RuntimeError(
                "Chromobius requires the pinned original-prior API version 1. "
                "The stock quantized matching weight cannot be used as correction_weight."
            )

        self._decoder = chromobius.compile_decoder_for_dem(dem)
        self._num_detectors = view.num_detectors
        self._num_observables = view.num_observables
        self._observable_bytes = (view.num_observables + 7) // 8
        mobius_dem = self._decoder.mobius_dem
        endpoints, log_odds = self._decoder.original_mobius_graph()
        num_mobius_nodes = 2 * self._num_detectors
        artifact = {
            "schema_version": 1,
            "representation": "chromobius.original_merged_mobius_graph.v1",
            "variable_domain": _DOMAIN,
            "probability_source": _PROBABILITY_SOURCE,
            "raw_dem_sha256": _sha256(view.raw_dem),
            "mobius_dem_sha256": _sha256(mobius_dem),
            "num_detectors": self._num_detectors,
            "num_observables": self._num_observables,
            "num_mobius_nodes": num_mobius_nodes,
            "packed_detector_bytes_per_shot": (self._num_detectors + 7) // 8,
            "packed_observable_bytes_per_shot": self._observable_bytes,
            "packed_bit_order": "little",
            "native_version": chromobius.__version__,
            "native_prior_api_version": marker,
            "pinned_native_fork_commit": CHROMOBIUS_FORK_COMMIT,
            "native_defaults": {
                "drop_mobius_errors_involving_remnant_errors": True,
                "ignore_decomposition_failures": False,
                "include_coords_in_mobius_dem": False,
            },
            "corner_probability": "Square the event probability when its decomposition includes a corner",
            "parallel_edge_merge": "Independent XOR of transformed event probabilities",
            "edge_prior": "Original float64 natural log odds ln((1-p)/p) before discretization",
            "edge_incidence": "Parity-reduced selected edges used by the native observable lift",
            "edges": _original_graph_rows(endpoints, log_odds, num_mobius_nodes),
        }
        self._weight_json = json.dumps(
            artifact, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        self._descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula="prior_log_odds_sum",
                variable_domain=_DOMAIN,
                probability_source=_PROBABILITY_SOURCE,
                model_hash=_sha256(self._weight_json),
            ),
            dem_kind="raw",
            batch_invariant=True,
        )

    @property
    def descriptor(self) -> DecoderDescriptor:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict[str, object]:
        """Return a copy of the canonical original merged Möbius graph."""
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
        packed = np.ascontiguousarray(
            np.packbits(detectors, axis=1, bitorder="little"), dtype=np.uint8
        )
        predictions, costs = self._decoder.predict_obs_and_prior_cost_from_dets_bit_packed(packed)
        if (
            not isinstance(predictions, np.ndarray)
            or predictions.dtype != np.uint8
            or predictions.shape != (len(packed), self._observable_bytes)
            or not isinstance(costs, np.ndarray)
            or costs.dtype != np.float64
            or costs.shape != (len(packed),)
            or not np.isfinite(costs).all()
        ):
            raise RuntimeError("Chromobius returned invalid prediction or prior cost arrays")
        remainder = self._num_observables % 8
        if remainder and np.any(predictions[:, -1] >> remainder):
            raise RuntimeError("Chromobius returned nonzero observable padding bits")
        estimates = np.unpackbits(
            predictions, count=self._num_observables, axis=1, bitorder="little"
        ).astype(np.bool_)
        return DecoderBatch(estimates, costs)


def create_chromobius(view: PreparedView, parameters: Mapping[str, object]) -> ChromobiusAdapter:
    """Construct a decoder with the pinned native Chromobius defaults."""
    if parameters:
        raise ValueError("Chromobius takes no parameters with the pinned native defaults")
    return ChromobiusAdapter(view)
