"""IonQ BeamSearch using the exact prepared matrix and a private patched binding."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import TYPE_CHECKING

import numpy as np

from ...decoder_api import (
    DecodeContext,
    DecoderBatch,
    DecoderDescriptorV2,
    DecoderPointContext,
    MetadataField,
    MetadataSchema,
    PreparedView,
    ResourceContext,
    ResourceEstimate,
    RngIdentity,
    matrix_correction_weight,
    validate_detector_batch,
)
from ._matrix_score import MatrixCorrectionScorer

if TYPE_CHECKING:
    from .. import ResolvedDecoderSpec

_POLICY = "deterministic-v1"
_BOUNDS = {
    "initial_iters": (30, 0, 2**31 - 2),
    "iters_per_round": (20, 1, 2**31 - 2),
    "max_rounds": (10, 1, 2**31 - 2),
    "beam_width": (8, 1, (2**31 - 1) // 4),
    "num_results": (1, 1, 2**31 - 1),
}
_MAX_DIMENSION = 2**31 - 101
_UINT64_MAX = 2**64 - 1
_SYNDROME = "beamsearch.syndrome_consistent"
_CONVERGED = "beamsearch.native_converged"
_TERMINATION = "beamsearch.termination_reason"
_COUNTERS = (
    (
        "total_bp_iterations",
        "branch_bp_sweep",
        "BP sweeps in the initial pass and searched branches",
    ),
    ("branches_explored", "searched_branch", "Branch assignments actually evaluated"),
    ("rounds_executed", "branching_round", "Branching rounds entered"),
    (
        "solutions_found",
        "converged_candidate",
        "Native convergence encounters, including zero input",
    ),
)
METADATA = MetadataSchema(
    (
        MetadataField(
            _SYNDROME, "bool", description="Returned correction matches the original syndrome"
        ),
        MetadataField(
            _CONVERGED, "bool", description="Native stop predicate for the selected correction"
        ),
        *(
            MetadataField(f"beamsearch.{name}", "uint64", description=desc, unit=unit)
            for name, unit, desc in _COUNTERS
        ),
        MetadataField(
            _TERMINATION,
            "uint8",
            description="1 zero syndrome, 2 requested solutions, 3 budget with candidate, 4 no solution",
        ),
    )
)
_FIELDS = {field.name: field for field in METADATA.fields}
_UNITS = {f"beamsearch.{name}": unit for name, unit, _ in _COUNTERS}
_ATTRIBUTES = {
    _CONVERGED: "selected_native_converged",
    _TERMINATION: "termination_reason",
    **{f"beamsearch.{name}": name for name, _, _ in _COUNTERS},
}


def _native():
    try:
        from beam_search_decoder import _beam_search_decoder as native
    except ImportError as error:
        raise ImportError(
            "beamsearch_matrix requires the private beam-search-decoder==0.1.0+qec.1 wheel"
        ) from error
    if getattr(native, "NATIVE_CONTRACT_VERSION", None) != 1:
        raise ImportError("beamsearch_matrix requires the reviewed BeamSearch native contract v1")
    return native


def _parameters(parameters: Mapping) -> dict[str, int]:
    if not isinstance(parameters, Mapping):
        raise TypeError("BeamSearch parameters must be a mapping")
    extra = parameters.keys() - _BOUNDS.keys()
    if extra:
        raise ValueError(f"Unsupported BeamSearch parameters {sorted(extra)}")
    resolved = {}
    for name, (default, low, high) in _BOUNDS.items():
        value = parameters.get(name, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"BeamSearch {name} must be an integer in [{low}, {high}]")
        resolved[name] = value
    branches = 2 * resolved["beam_width"] * resolved["max_rounds"]
    if resolved["initial_iters"] + branches * resolved["iters_per_round"] > _UINT64_MAX:
        raise ValueError("BeamSearch total BP sweep counter would overflow uint64")
    return resolved


def resolve_beamsearch(
    parameters: Mapping, point: DecoderPointContext | None, randomness: Mapping | None
) -> tuple[dict[str, int], RngIdentity]:
    """Resolve every native argument and require the deterministic policy."""
    options = {} if randomness is None else randomness
    if not isinstance(options, Mapping) or options.keys() - {"policy"}:
        raise ValueError("BeamSearch randomness accepts only the deterministic policy")
    if options.get("policy", _POLICY) != _POLICY:
        raise ValueError(f"BeamSearch requires RNG policy {_POLICY}")
    return _parameters(parameters), RngIdentity(_POLICY)


def _model(view: PreparedView, resolved: ResolvedDecoderSpec):
    model = view.matrix_model
    if model is None:
        raise ValueError("beamsearch_matrix requires a prepared DEM matrix model")
    if model.spec.input_dem != "raw" or model.spec.merge_policy != "detector_and_observable":
        raise ValueError("beamsearch_matrix requires raw exact joint-support matrix preprocessing")
    if resolved.preprocessing is not None and resolved.preprocessing != model.spec:
        raise ValueError("BeamSearch preprocessing differs from the prepared model")
    if not model.num_observables:
        raise ValueError("beamsearch_matrix requires a tracked observable")
    checks, variables, entries = model.num_detectors, model.num_mechanisms, model.H.nnz
    if checks + variables + entries > _MAX_DIMENSION:
        raise ValueError("BeamSearch check matrix exceeds the signed native entry/index range")
    priors = model.priors
    if np.any(~np.isfinite(priors) | (priors <= 0.0) | (priors >= 0.5)):
        raise ValueError("BeamSearch priors must be finite and in (0, 0.5)")
    return model


def estimate_beamsearch(view: PreparedView, resolved: ResolvedDecoderSpec) -> ResourceEstimate:
    """Account for the native graph, scorer, construction copies and scalar search."""
    model = _model(view, resolved)
    parameters = _parameters(resolved.parameters)
    layout = _native().native_layout()
    if layout["int"] != 4 or layout["double"] != 8:
        raise ValueError("BeamSearch requires a native int32 index and float64 message ABI")
    checks, variables = model.num_detectors, model.num_mechanisms
    edges_h, edges_o = model.H.nnz, model.O.nnz
    beam, rounds = parameters["beam_width"], parameters["max_rounds"]
    dsize, isize, vsize = layout["double"], layout["int"], layout["vector"]
    header_nodes = checks + variables
    native_retained = (
        layout["engine"]
        + layout["sparse"]
        + vsize
        + layout["entry"] * (header_nodes + edges_h)
        + layout["pointer"] * header_nodes
        + 3 * dsize * variables
        + variables
        + 2 * checks
    )
    # Two sparse CSC column indexes and original float64 prior log odds. Use
    # 64-bit indptr/index widths for a conservative bound regardless of SciPy.
    scorer = (1 + 8) * (edges_h + edges_o) + 2 * 8 * (variables + 1) + 8 * variables
    retained = native_retained + scorer + 32 * 1024
    # Cython builds a bounded CSR/COO conversion and a native prior copy.
    construction = retained + 64 * (edges_h + edges_o + checks + variables + 1)
    slots = 4 * beam
    search = (
        (slots + 1) * (dsize * edges_h + 2 * isize * (rounds + 1))
        + slots * (3 * vsize + isize)
        + 2 * (beam + 1) * (layout["queue_pair"] + isize)
        + (isize + dsize + 1) * variables
        + checks
        + 64 * (3 * slots + 32)
    )
    # One scalar native correction and transient sparse scoring work.
    scratch = search + 48 * variables + 4 * checks + model.num_observables
    if retained + max(construction - retained, scratch) > sys.maxsize:
        raise ValueError("BeamSearch workspace exceeds the process address range")
    selected = resolved.metadata if resolved.metadata is not None else METADATA.names
    unknown = set(selected) - _FIELDS.keys()
    if unknown:
        raise ValueError(f"BeamSearch does not provide metadata {sorted(unknown)}")
    output = (
        model.num_observables + 8 + sum(np.dtype(_FIELDS[name].dtype).itemsize for name in selected)
    )
    return ResourceEstimate(retained, construction, output, scratch, "conservative", threads=1)


class BeamSearchMatrixAdapter:
    """Own one native decoder and score its actual selected correction per shot."""

    def __init__(
        self, view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext
    ):
        if resolved.randomness != RngIdentity(_POLICY):
            raise ValueError("BeamSearch was not resolved with its deterministic RNG policy")
        estimate = estimate_beamsearch(view, resolved)
        limit = resources.max_workspace_bytes
        if limit is not None and estimate.retained_bytes > limit:
            raise ValueError(
                f"BeamSearch retained workspace {estimate.retained_bytes} exceeds {limit}"
            )
        self._model = view.matrix_model
        self._sample_set_id = resolved.sample_set_id
        self._scorer = MatrixCorrectionScorer(self._model)
        self._engine = _native().BeamSearchDecoder(
            self._model.H,
            error_channel=self._model.priors,
            **resolved.parameters,
        )
        if self.working_memory_bytes() > estimate.retained_bytes:
            raise RuntimeError(
                "BeamSearch native retained bytes exceed the source-derived estimate"
            )
        selected = resolved.metadata if resolved.metadata is not None else METADATA.names
        self.descriptor = DecoderDescriptorV2(
            correction_weight=matrix_correction_weight(self._model.model_hash),
            metadata_schema=MetadataSchema(tuple(_FIELDS[name] for name in selected)),
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=tuple(
                (role, name)
                for role, name in (
                    ("syndrome_consistent", _SYNDROME),
                    ("native_converged", _CONVERGED),
                )
                if name in selected
            ),
            iteration_units=tuple((name, _UNITS[name]) for name in selected if name in _UNITS),
        )

    @property
    def weight_artifact(self):
        return self._model.manifest()

    def working_memory_bytes(self) -> int:
        """Report native owned bytes, separate from Python and process RSS."""
        return self._engine.working_memory_bytes()

    def decode_batch(self, detectors, context: DecodeContext) -> DecoderBatch:
        if not isinstance(context, DecodeContext):
            raise TypeError("BeamSearch requires a DecodeContext")
        if context.randomness != RngIdentity(_POLICY) or (
            self._sample_set_id is not None and context.sample_set_id != self._sample_set_id
        ):
            raise ValueError("BeamSearch context differs from the resolved sample/RNG identity")
        batch = validate_detector_batch(detectors, self._model.num_detectors, context=context)
        predictions = np.empty((len(batch), self._model.num_observables), dtype=np.bool_)
        costs = np.empty(len(batch), dtype=np.float64)
        metadata = {
            field.name: np.empty(len(batch), dtype=field.dtype)
            for field in self.descriptor.metadata_schema.fields
        }
        for row, syndrome in enumerate(batch):
            correction = self._engine.decode(syndrome)
            predictions[row], costs[row], consistent = self._scorer.dense(correction, syndrome)
            if self._engine.returned_consistent != consistent:
                raise RuntimeError(
                    "BeamSearch native returned-candidate parity differs from the model"
                )
            for name, column in metadata.items():
                value = (
                    consistent if name == _SYNDROME else getattr(self._engine, _ATTRIBUTES[name])
                )
                if name in _UNITS and not 0 <= value <= _UINT64_MAX:
                    raise RuntimeError(f"BeamSearch emitted an out-of-range counter {name}")
                if name == _TERMINATION and not 1 <= value <= 4:
                    raise RuntimeError("BeamSearch did not report a completed termination code")
                column[row] = value
        return DecoderBatch(predictions, costs, metadata)


def create_beamsearch(
    view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext | None
) -> BeamSearchMatrixAdapter:
    return BeamSearchMatrixAdapter(view, resolved, resources or ResourceContext())
