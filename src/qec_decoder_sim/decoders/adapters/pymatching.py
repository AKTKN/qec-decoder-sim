"""Native matching with costs from the original, merged graph."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping

import numpy as np
import stim
from numpy.typing import NDArray

from ...decoder_api import CorrectionWeightSpec, DecoderBatch, DecoderDescriptor, PreparedView

_DOMAIN = "matching_graph_edge"


def _edge_key(first: int, second: int | None) -> tuple[int, int]:
    second = -1 if second is None else second
    return (first, second) if first < second else (second, first)


def _validate_decomposition(dem: stim.DetectorErrorModel) -> None:
    # Native uncorrelated matching silently drops nongraphlike components.
    for instruction in dem.flattened():
        if instruction.type != "error":
            continue
        components: list[list[int]] = [[]]
        for target in instruction.targets_copy():
            if target.is_separator():
                components.append([])
            elif target.is_relative_detector_id():
                components[-1].append(target.val)
        if any(len(component) > 2 for component in components):
            raise ValueError(f"PyMatching requires graphlike DEM components: {instruction}")
        if any(len(set(component)) != len(component) for component in components):
            raise ValueError(f"PyMatching component repeats a detector: {instruction}")
        if len(components) > 1 and not all(components):
            raise ValueError(
                f"PyMatching decomposition has an undetectable component: {instruction}"
            )


class PyMatchingDecoder:
    """Prepared PyMatching model. Each shot uses one native edge decode."""

    def __init__(self, view: PreparedView, *, enable_correlations: bool):
        import pymatching

        self._enable_correlations = enable_correlations
        self._num_detectors = view.num_detectors
        self._num_observables = view.num_observables
        if view.decomposed_dem is None:
            raise ValueError("PyMatching requires a strict decomposed DEM")
        dem = stim.DetectorErrorModel(view.decomposed_dem)
        if dem.num_detectors != self._num_detectors or dem.num_observables > self._num_observables:
            raise ValueError("PyMatching DEM dimensions disagree with the prepared view")
        _validate_decomposition(dem)
        self._matching = pymatching.Matching.from_detector_error_model(
            dem, enable_correlations=enable_correlations
        )
        if self._matching.num_detectors != self._num_detectors:
            raise ValueError("Native PyMatching graph has a different detector count from the view")

        self._edges: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {}
        artifact_edges = []
        for first, second, attributes in self._matching.edges():
            endpoints = _edge_key(first, second)
            weight = float(attributes["weight"])
            probability = float(attributes["error_probability"])
            faults = tuple(sorted(attributes["fault_ids"]))
            if not (0 < probability < 1 and math.isfinite(weight)):
                raise ValueError(f"PyMatching edge {endpoints} has no finite original prior weight")
            prior_llr = math.log1p(-probability) - math.log(probability)
            if not math.isclose(weight, prior_llr, rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError(f"PyMatching edge {endpoints} weight disagrees with its prior")
            if endpoints in self._edges or any(
                fault < 0 or fault >= self._num_observables for fault in faults
            ):
                raise ValueError(f"Invalid PyMatching graph edge {endpoints}")
            self._edges[endpoints] = weight, faults
            artifact_edges.append(
                {
                    "endpoints": endpoints,
                    "fault_ids": faults,
                    "original_weight": weight,
                    "error_probability": probability,
                }
            )

        artifact = {
            "schema_version": 1,
            "variable_domain": _DOMAIN,
            "num_detectors": self._num_detectors,
            "num_observables": self._num_observables,
            "edges": sorted(artifact_edges, key=lambda edge: edge["endpoints"]),
        }
        self._weight_json = json.dumps(
            artifact, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        self._descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula="prior_log_odds_sum",
                variable_domain=_DOMAIN,
                probability_source="pre_correlation_graph",
                model_hash=hashlib.sha256(self._weight_json.encode("utf-8")).hexdigest(),
            ),
            dem_kind="decomposed",
            batch_invariant=True,
        )

    @property
    def descriptor(self) -> DecoderDescriptor:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict[str, object]:
        """Snapshot of the canonical pre-correlation graph edge table."""
        return json.loads(self._weight_json)

    def decode_batch(self, detectors: NDArray[np.bool_]) -> DecoderBatch:
        if (
            not isinstance(detectors, np.ndarray)
            or detectors.dtype != np.bool_
            or detectors.ndim != 2
            or detectors.shape[1] != self._num_detectors
        ):
            raise ValueError(
                f"PyMatching requires a bool batch with {self._num_detectors} detectors"
            )
        estimates = np.zeros((len(detectors), self._num_observables), dtype=bool)
        weights = np.empty(len(detectors), dtype=np.float64)
        for row, syndrome in enumerate(detectors):
            selected = set()
            for first, second in self._matching.decode_to_edges_array(
                syndrome, enable_correlations=self._enable_correlations
            ):
                # Correction incidence is modulo two, including the virtual boundary.
                edge = _edge_key(int(first), int(second))
                if edge in selected:
                    selected.remove(edge)
                else:
                    selected.add(edge)
            costs = []
            for edge in selected:
                weight, faults = self._edges[edge]
                costs.append(weight)
                for fault in faults:
                    estimates[row, fault] ^= True
            weights[row] = math.fsum(costs)
        return DecoderBatch(estimates, weights)


def create_pymatching(view: PreparedView, parameters: Mapping[str, object]) -> PyMatchingDecoder:
    if set(parameters) - {"enable_correlations"}:
        raise ValueError("PyMatching accepts only the enable_correlations parameter")
    if view.mode not in ("xyz", "z_only"):
        raise ValueError(f"Unsupported PyMatching view: {view.mode!r}")
    expected = view.mode == "xyz"
    enable_correlations = parameters.get("enable_correlations", expected)
    if type(enable_correlations) is not bool or enable_correlations != expected:
        raise ValueError(f"enable_correlations must be {expected} for {view.mode}")
    return PyMatchingDecoder(view, enable_correlations=enable_correlations)
