"""Protocol-2 MERO decoding on an exact, simulator-prepared matrix model."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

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
    derive_mero_seed,
    matrix_correction_weight,
    validate_detector_batch,
)
from ...dem_manager import DemMatrixModel

if TYPE_CHECKING:
    from .. import ResolvedDecoderSpec

ITERATIONS = "mero_bp.iterations"
CONVERGED = "mero_bp.converged"
ITERATION_UNIT = "bp_iteration"
METADATA = MetadataSchema((
    MetadataField(ITERATIONS, "uint32", description="Completed BP iterations", unit=ITERATION_UNIT),
    MetadataField(CONVERGED, "bool", description="Final correction matches the supplied syndrome"),
))

_POLICY = "mero-global-shot-v1"
_NATIVE_RNG_VERSION = "mero-keyed-offset-v1"
_UINT32_MAX = (1 << 32) - 1


def resolve_mero(
    parameters: Mapping,
    point: DecoderPointContext | None,
    randomness: Mapping | None,
) -> tuple[dict, RngIdentity]:
    """Validate user parameters and derive the effective native seed once."""
    from mero_bp import MeroBPParameters

    if point is None:
        raise ValueError("mero_bp_matrix requires a point context with a sample_set_id")
    options = {} if randomness is None else randomness
    if not isinstance(options, Mapping) or options.keys() - {"policy", "rng_stream_id"}:
        raise ValueError("MERO randomness accepts only policy and rng_stream_id")
    if options.get("policy", _POLICY) != _POLICY:
        raise ValueError(f"mero_bp_matrix requires RNG policy {_POLICY}")
    stream = options.get("rng_stream_id", "mero")
    resolved = MeroBPParameters.from_mapping(parameters).to_dict()
    requested_seed = resolved["rng_seed"]
    effective_seed = derive_mero_seed(requested_seed, point.sample_set_id, stream)
    resolved["rng_seed"] = effective_seed
    return resolved, RngIdentity(
        policy=_POLICY,
        rng_stream_id=stream,
        requested_seed=requested_seed,
        effective_seed=effective_seed,
        native_version=_NATIVE_RNG_VERSION,
    )


def _model(view: PreparedView, resolved: ResolvedDecoderSpec) -> DemMatrixModel:
    model = view.matrix_model
    if model is None:
        raise ValueError("mero_bp_matrix requires a prepared DEM matrix model")
    if model.spec.input_dem != "raw" or model.spec.merge_policy == "detector_only":
        raise ValueError("mero_bp_matrix requires raw matrices with exact joint support")
    if resolved.preprocessing is not None and resolved.preprocessing != model.spec:
        raise ValueError("mero_bp_matrix preprocessing differs from the prepared model")
    # PreparedView already verifies the model's DEM digest, dimensions and detector map.
    dimensions = (model.num_detectors, model.num_observables, model.num_mechanisms, model.H.nnz)
    if max(dimensions) > _UINT32_MAX:
        raise ValueError(
            f"mero_bp_matrix model {model.model_hash} exceeds native uint32 dimensions"
        )
    if model.num_mechanisms:
        priors = model.priors
        least, greatest = float(priors.min()), float(priors.max())
        if not 0 < least <= greatest < 0.5 or not math.isfinite((1 - least) / least):
            raise ValueError(
                f"mero_bp_matrix model {model.model_hash} prior range [{least}, {greatest}] "
                "requires finite probabilities in (0, 0.5) with finite native log odds"
            )
    return model


def estimate_mero(view: PreparedView, resolved: ResolvedDecoderSpec) -> ResourceEstimate:
    """Budget graph buffers, history rings and conversion for the supported native ABI."""
    model = _model(view, resolved)
    checks = model.num_detectors
    variables = model.num_mechanisms
    observables = model.num_observables
    check_edges, observable_edges = model.H.nnz, model.O.nnz
    memory = resolved.parameters["memory"]
    offset = resolved.parameters["offset"]

    graph = 8 * (checks + variables + observables + 3) + 8 * check_edges + 4 * observable_edges
    # Prior, V2C/C2V/edge history, marginal, degree scratch and unpacked bit buffers.
    workspace = (
        24 * check_edges + 17 * variables + 8 * min(checks, check_edges) + checks + observables
    )
    windows = memory["mean_window"] + (
        0 if memory["mean_window"] == memory["absolute_window"] else memory["absolute_window"]
    )
    history = 8 * variables * (windows + 2)
    # Offset phases are stored in both the parameters and the active workspace.
    offset_workspace = 128 * len(offset["phases"])
    if offset["enabled"]:
        window = 1 if offset["window"] == offset["period"] else offset["window"]
        offset_workspace += 8 * variables * (1 + 3 * window)
    retained = graph + workspace + history + offset_workspace + 16 * 1024

    # Charge signed CSR copies, native unsigned index conversion, prior conversion,
    # and the constructor's degree-count scratch separately from model retention.
    conversion = 32 * (checks + observables + check_edges + observable_edges + variables + 2)
    selected = set(resolved.metadata)
    output = observables + 8 + sum(
        np.dtype(field.dtype).itemsize for field in METADATA.fields if field.name in selected
    )
    return ResourceEstimate(
        retained_bytes=retained,
        construction_peak_bytes=retained + conversion,
        output_bytes_per_shot=output,
        # MERO returns both scalars natively. A DecoderBatch owns its selected output,
        # so native rows coexist briefly with the stored copy.
        temporary_bytes_per_shot=4 * checks + 16 + observables + 13,
        kind="conservative",
        threads=1,
    )


class MeroMatrixAdapter:
    """One reusable native MERO instance with bounded, truth-free decoder inputs."""

    def __init__(
        self, view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext
    ) -> None:
        from mero_bp import IOPolicy, MeroBPDecoder

        model = _model(view, resolved)
        if (
            resolved.sample_set_id is None
            or resolved.randomness.policy != _POLICY
            or resolved.randomness.native_version != _NATIVE_RNG_VERSION
            or resolved.parameters["rng_seed"] != resolved.randomness.effective_seed
        ):
            raise ValueError("MERO decoder is missing a resolved global-shot seed and identity")
        fields = {field.name: field for field in METADATA.fields}
        if set(resolved.metadata) - fields.keys():
            raise ValueError("mero_bp_matrix requested unsupported metadata")
        self._sample_set_id = resolved.sample_set_id
        self._randomness = resolved.randomness
        self._model = model
        self._descriptor = DecoderDescriptorV2(
            correction_weight=matrix_correction_weight(model.model_hash),
            metadata_schema=MetadataSchema(tuple(fields[name] for name in resolved.metadata)),
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=(("syndrome_consistent", CONVERGED),)
            if CONVERGED in resolved.metadata else (),
            iteration_units=((ITERATIONS, ITERATION_UNIT),)
            if ITERATIONS in resolved.metadata else (),
        )
        self._decoder = MeroBPDecoder(
            model.H,
            model.O,
            model.priors,
            parameters=resolved.parameters,
            get_detail=False,
            prior_format="probability",
            io_policy=IOPolicy(),
            max_workspace_bytes=resources.max_workspace_bytes,
        )
        estimate = estimate_mero(view, resolved)
        if self.working_memory_bytes() > estimate.retained_bytes:
            raise RuntimeError("MERO native workspace exceeds its conservative retention estimate")

    @property
    def descriptor(self) -> DecoderDescriptorV2:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict:
        return self._model.manifest()

    def working_memory_bytes(self) -> int:
        """Report the native decoder's owned buffers."""
        return self._decoder.working_memory_bytes()

    def decode_batch(self, detectors: NDArray, context: DecodeContext) -> DecoderBatch:
        if not isinstance(context, DecodeContext):
            raise TypeError("mero_bp_matrix requires a DecodeContext")
        if (
            context.sample_set_id != self._sample_set_id
            or context.randomness != self._randomness
        ):
            raise ValueError("MERO decode context differs from its resolved sample/RNG identity")
        syndromes = validate_detector_batch(detectors, self._model.num_detectors, context=context)
        native = self._decoder.decode_batch(syndromes, shot_ids=context.shot_ids.astype(np.uint64))
        columns = {ITERATIONS: native.iterations, CONVERGED: native.converged}
        return DecoderBatch(
            native.estimated_observables,
            native.correction_weight,
            {name: columns[name] for name in self.descriptor.metadata_schema.names},
        )


def create_mero(
    view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext | None
) -> MeroMatrixAdapter:
    return MeroMatrixAdapter(view, resolved, resources or ResourceContext())
