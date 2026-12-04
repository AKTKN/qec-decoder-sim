"""Opt-in original-paper Relay F64 model using pinned CheckMatrices semantics."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import stim
from numpy.typing import NDArray
from scipy.sparse import csc_matrix

from ...decoder_api import CorrectionWeightSpec, DecoderDescriptor, PreparedView
from ..profiles import PAPER_RELAY, paper_relay_parameters
from ._paper_relay_vendor.beliefmatching_checks import (
    UndecomposedHyperedge,
    detector_error_model_to_check_matrices,
)
from ._paper_relay_vendor.relay_priors import clamp_priors, combine_independent_priors
from .relay import _SCHEMA, _csr_hash, _RelayOutput

RELAY_CHECK_MATRICES_COMMIT = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
BELIEFMATCHING_COMMIT = "4458c278bbec273c8c1a26411dadccc49222f8ef"


@dataclass(frozen=True, slots=True)
class PaperCheckMatrices:
    checks: csc_matrix
    observables: csc_matrix
    decoder_priors: NDArray[np.float64]
    original_priors: NDArray[np.float64]
    syndrome_bias: NDArray[np.uint8] | None
    observables_bias: NDArray[np.bool_] | None
    route: str
    fixed_zero: int
    fixed_one: int


def paper_check_matrices(dem: stim.DetectorErrorModel) -> PaperCheckMatrices:
    """Apply Relay's auto route, clamp and decision pruning in source order.

    Use the edge conversion when the selected DEM is graphlike after processing
    separators. If any component is undecomposed, use the source's merged
    hyperedges. The pre-clamp effective priors of the surviving columns define
    the conditional cost. Decided events are fixed and contribute only biases.
    """
    try:
        source = detector_error_model_to_check_matrices(dem)
    except UndecomposedHyperedge:
        source = detector_error_model_to_check_matrices(dem, allow_undecomposed_hyperedges=True)
        checks, observables = source.check_matrix, source.observables_matrix
        effective_priors = source.priors
        route = "merged_hyperedges"
    else:
        checks, observables = source.edge_check_matrix, source.edge_observables_matrix
        effective_priors = combine_independent_priors(
            source.hyperedge_to_edge_matrix, source.priors
        )
        route = "independent_graph_edges"

    decoder_priors = clamp_priors(effective_priors)
    to_zero = decoder_priors <= 0.0
    to_one = decoder_priors >= 1.0
    keep = ~(to_zero | to_one)
    fixed_one = int(np.count_nonzero(to_one))
    syndrome_bias = observables_bias = None
    if fixed_one:
        syndrome_bias = (np.asarray(checks[:, to_one].sum(axis=1)).ravel() % 2).astype(np.uint8)
        observables_bias = (np.asarray(observables[:, to_one].sum(axis=1)).ravel() % 2).astype(
            np.bool_
        )
    return PaperCheckMatrices(
        checks=checks[:, keep],
        observables=observables[:, keep],
        decoder_priors=decoder_priors[keep],
        original_priors=effective_priors[keep],
        syndrome_bias=syndrome_bias,
        observables_bias=observables_bias,
        route=route,
        fixed_zero=int(np.count_nonzero(to_zero)),
        fixed_one=fixed_one,
    )


def _hash_array(array: NDArray | None, dtype: str) -> str | None:
    if array is None:
        return None
    return hashlib.sha256(np.asarray(array, dtype=dtype).tobytes()).hexdigest()


class PaperRelayAdapter(_RelayOutput):
    """Decode a worker-local CheckMatrices model and score its selected variables."""

    def __init__(self, view: PreparedView, parameters: Mapping[str, object]) -> None:
        native = paper_relay_parameters(parameters, PAPER_RELAY)
        input_dem = native.pop("input_dem")
        native.pop("implementation")
        text = view.raw_dem if input_dem == "raw" else view.decomposed_dem
        if text is None:
            raise ValueError("Paper Relay requires its selected decomposed DEM")

        dem = stim.DetectorErrorModel(text)
        self._num_detectors = view.num_detectors
        self._num_observables = view.num_observables
        if (dem.num_detectors, dem.num_observables) != (self._num_detectors, self._num_observables):
            raise ValueError("Paper Relay DEM dimensions do not match the prepared view")
        matrices = paper_check_matrices(dem)
        priors = matrices.original_priors
        self._observables = matrices.observables
        self._prior_log_odds = np.log1p(-priors) - np.log(priors)
        self._syndrome_bias = matrices.syndrome_bias
        self._observables_bias = matrices.observables_bias
        self._max_iterations = native["pre_iter"] + native["num_sets"] * native["set_max_iter"]

        self._weight_artifact = {
            "representation": "relay_bp.paper_check_matrices.v1",
            "relay_check_matrices_commit": RELAY_CHECK_MATRICES_COMMIT,
            "beliefmatching_commit": BELIEFMATCHING_COMMIT,
            "dem_kind": input_dem,
            "input_dem_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "route": matrices.route,
            "cost_conditioning": "fixed_variables_define_bias_only",
            "num_mechanisms": len(priors),
            "fixed_zero_mechanisms": matrices.fixed_zero,
            "fixed_one_mechanisms": matrices.fixed_one,
            "check_matrix_csr_v1_sha256": _csr_hash(matrices.checks.tocsr()),
            "observable_matrix_csr_v1_sha256": _csr_hash(matrices.observables.tocsr()),
            "ordered_float64_le_priors_sha256": _hash_array(priors, "<f8"),
            "ordered_float64_le_decoder_priors_sha256": _hash_array(matrices.decoder_priors, "<f8"),
            "syndrome_bias_sha256": _hash_array(matrices.syndrome_bias, "u1"),
            "observable_bias_sha256": _hash_array(matrices.observables_bias, "u1"),
        }
        artifact = json.dumps(self._weight_artifact, sort_keys=True, separators=(",", ":")).encode()
        self._descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula="prior_log_odds_sum",
                variable_domain="paper_relay_stochastic_variables",
                probability_source="preclamp_check_matrices_effective_priors",
                model_hash=hashlib.sha256(artifact).hexdigest(),
            ),
            metadata_schema=_SCHEMA,
            dem_kind=input_dem,
            batch_invariant=True,
        )

        from relay_bp import RelayDecoderF64

        self._decoder = RelayDecoderF64(matrices.checks, matrices.decoder_priors, **native)


def create_paper_relay(view: PreparedView, parameters: Mapping[str, object]) -> PaperRelayAdapter:
    """Construct the Relay F64 paper adapter for an expressly selected model."""
    return PaperRelayAdapter(view, parameters)
