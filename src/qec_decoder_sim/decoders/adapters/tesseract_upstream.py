"""Public Tesseract on a prepared DEM or a verified shared-matrix transport."""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import stim

from ...decoder_api import (
    CorrectionWeightSpec,
    DecodeContext,
    DecoderBatch,
    DecoderDescriptorV2,
    MetadataSchema,
    ResourceContext,
    matrix_correction_weight,
    validate_detector_batch,
)
from ...decoder_api._parameters import _digest, _freeze, _mapping, _plain
from ...dem_manager.transport import serialize_matrix_dem
from . import _tesseract_upstream_process, tesseract
from ._matrix_score import MatrixCorrectionScorer
from ._tesseract_upstream_process import (
    PROCESS_BYTES,
    NativeProcess,
    distribution,
)
from ._tesseract_upstream_resources import (
    estimate_workspace,
    parent_workspace,
    with_workspace_limit,
    workspace_bytes,
)
from .tesseract import _RANDOMNESS, LOW_CONFIDENCE, SYNDROME_CONSISTENT

MATRIX_ADAPTER = "tesseract_upstream_matrix"
METADATA = tesseract.METADATA
implementation_origins = _tesseract_upstream_process.implementation_origins
_NATIVE_ORDER_KEYS = frozenset(("det_orders", "num_det_orders", "det_order_method", "seed"))
_LEGACY_ORDER_KEYS = frozenset(("det_order_policy", "det_order"))
_MATRIX_DEFAULTS = {
    "det_beam": 5,
    "pqlimit": 200_000,
    "no_revisit_dets": True,
    "beam_climbing": False,
    "det_penalty": 0.0,
    "merge_errors": False,
    "sparsify_errors": False,
}


def check_installation() -> None:
    """Check distribution metadata without loading Tesseract into the coordinator."""
    distribution()


def _options(parameters, randomness):
    settings = _plain(
        _freeze(_mapping(parameters, "Tesseract parameters", optional=None), "Tesseract parameters")
    )
    if "dem" in settings:
        raise ValueError("Tesseract dem is supplied by the prepared view")
    if randomness is not None and dict(randomness) not in ({}, {"policy": _RANDOMNESS.policy}):
        raise ValueError(
            "Tesseract uses deterministic-v1; set its order generation seed in parameters"
        )
    return settings


def resolve_tesseract_native(parameters, _point, randomness):
    """Pass omitted native options through to the selected binding's defaults."""
    settings = _options(parameters, randomness)
    if settings.keys() & _LEGACY_ORDER_KEYS:
        raise ValueError("Use TesseractConfig.det_orders with tesseract_upstream")
    return settings, _RANDOMNESS


def resolve_tesseract_upstream(parameters, _point, randomness):
    """Preserve the legacy matrix defaults unless native order options are used."""
    settings = _options(parameters, randomness)
    if settings.keys() & _NATIVE_ORDER_KEYS:
        if settings.keys() & _LEGACY_ORDER_KEYS:
            raise ValueError("Legacy det_order options conflict with native detector order options")
    else:
        policy = settings.get("det_order_policy", "index")
        order = settings.get("det_order")
        if policy not in ("index", "explicit"):
            raise ValueError("det_order_policy must be index or explicit")
        if policy == "explicit" and not isinstance(order, list):
            raise ValueError("det_order_policy=explicit requires a complete det_order sequence")
        if policy == "index" and order is not None:
            raise ValueError("det_order requires det_order_policy=explicit")
        settings.update(det_order_policy=policy, det_order=order)
    return {**_MATRIX_DEFAULTS, **settings}, _RANDOMNESS


def _input(view, resolved, transport_dem):
    settings = _plain(resolved.parameters)
    matrix = resolved.adapter == MATRIX_ADAPTER
    if resolved.randomness != _RANDOMNESS:
        raise ValueError("Tesseract uses the deterministic-v1 shot context")
    if not matrix:
        if view.matrix_model is not None or resolved.preprocessing is not None:
            raise ValueError("tesseract_upstream requires a raw DEM without matrix preprocessing")
        return view.raw_dem, None, settings, None
    model = view.matrix_model
    if (
        model is None
        or model.spec.input_dem != "raw"
        or model.spec.merge_policy != "detector_and_observable"
        or resolved.preprocessing != model.spec
    ):
        raise ValueError(
            "tesseract_upstream_matrix requires the prepared raw exact joint-support model"
        )
    if np.any(~np.isfinite(model.priors) | (model.priors <= 0) | (model.priors >= 0.5)):
        raise ValueError("tesseract_upstream_matrix requires finite priors in (0, 0.5)")
    policy = settings.pop("det_order_policy", None)
    order = settings.pop("det_order", None)
    if policy is not None:
        settings["det_orders"] = [list(range(view.num_detectors)) if policy == "index" else order]
    if settings.get("det_order_method") in ("Coordinate", "DetCoordinate"):
        raise ValueError(
            "Coordinate detector orders require the original coordinates. Use tesseract_upstream "
            "with the raw DEM view."
        )
    if transport_dem is None:
        raw_dem, transport = serialize_matrix_dem(model)
    else:
        raw_dem, transport = transport_dem, None
    return raw_dem, transport, settings, policy


def _available_address_space():
    from ...benchmark.runtime.resources import discover_resources

    snapshot = discover_resources()
    actual = [
        size for name, size in snapshot.memory_sources if name != "unknown_allocation_fallback"
    ]
    return min(actual, default=snapshot.memory_limit)


class TesseractUpstreamAdapter:
    """Own one native ensemble and score its single selected correction per shot."""

    def __init__(self, view, resolved, resources, *, prepared_native=None):
        expected, saved_transport = prepared_native or (None, None)
        raw_dem, transport, settings, legacy_policy = _input(view, resolved, saved_transport)
        dem = stim.DetectorErrorModel(raw_dem)
        if (dem.num_detectors, dem.num_observables) != (view.num_detectors, view.num_observables):
            raise ValueError(
                "Tesseract input DEM dimensions do not match the selected detector view"
            )
        names = METADATA.names if resolved.metadata is None else resolved.metadata
        fields = {item.name: item for item in METADATA.fields}
        self._selected = tuple(fields[name] for name in names)
        limit = resources.max_workspace_bytes
        if limit is not None and limit <= PROCESS_BYTES:
            raise ValueError(
                f"Official Tesseract requires at least {PROCESS_BYTES} bytes for the isolated "
                f"process, with {limit} bytes available"
            )

        self._width = view.num_detectors
        self._num_observables = view.num_observables
        self._sample_id = resolved.sample_set_id
        model = view.matrix_model
        self._scorer = MatrixCorrectionScorer(model) if model is not None else None
        self._transport_dem = raw_dem if model is not None else None
        self._transport_artifact = None
        available = _available_address_space()
        self._native = NativeProcess(
            min(available, limit) if limit is not None else available,
            (raw_dem, settings, model is not None),
            expected_receipt_sha256=expected,
        )
        try:
            self._native_artifact = self._native.receipt
            self._weight_artifact = self._native.weight_artifact
            self.resource_estimate = estimate_workspace(
                view, raw_dem, self._native_artifact, len(names)
            )
            required = workspace_bytes(with_workspace_limit(self.resource_estimate, limit))
            parent = parent_workspace(
                view, len(raw_dem.encode()), self._native_artifact["num_detector_orders"]
            )
            self._native.admit(min(available, required - parent))
            weight = (
                matrix_correction_weight(model.model_hash)
                if model is not None
                else CorrectionWeightSpec(
                    "prior_log_odds_sum",
                    "tesseract_retained_error",
                    "tesseract_retained_dem",
                    _digest(self._weight_artifact),
                )
            )
            if transport is not None:
                self._transport_artifact = {
                    **transport,
                    "native_version": self._native.version,
                    "native_mapping": {
                        "retained_error_to_model_column": "verified-ordinal-identity/v1",
                        "returned_index_domain": "flattened-transport-dem",
                        "omitted_model_columns": [],
                    },
                    "detector_order_policy": legacy_policy or "native",
                    "execution_policy": "isolated-scalar-process/v2",
                }
                if legacy_policy is not None:
                    self._transport_artifact["detector_order"] = settings["det_orders"][0]
            self.descriptor = DecoderDescriptorV2(
                weight,
                MetadataSchema(self._selected),
                dem_kind="raw",
                batch_invariant=True,
                metadata_roles=(("syndrome_consistent", SYNDROME_CONSISTENT),)
                if SYNDROME_CONSISTENT in names
                else (),
            )
        except BaseException:
            self.close()
            raise

    @property
    def transport_dem(self) -> str | None:
        return self._transport_dem

    @property
    def transport_artifact(self) -> dict | None:
        return deepcopy(self._transport_artifact)

    @property
    def native_artifact(self) -> dict:
        return deepcopy(self._native_artifact)

    @property
    def weight_artifact(self) -> dict | None:
        return deepcopy(self._weight_artifact)

    def close(self) -> None:
        self._native.close()

    def decode_batch(self, detectors, context: DecodeContext) -> DecoderBatch:
        if (
            not isinstance(context, DecodeContext)
            or context.randomness != _RANDOMNESS
            or (self._sample_id is not None and context.sample_set_id != self._sample_id)
        ):
            raise ValueError(
                "Official Tesseract requires the resolved deterministic decode context"
            )
        bits = validate_detector_batch(detectors, self._width, context=context)
        observations = np.empty((len(bits), self._num_observables), dtype=np.bool_)
        weights = np.empty(len(bits), dtype=np.float64)
        columns = {item.name: np.empty(len(bits), dtype=np.bool_) for item in self._selected}
        try:
            for row, syndrome in enumerate(bits):
                indices, low_confidence, predicted, cost, consistent = self._native.decode(syndrome)
                if self._scorer is not None:
                    predicted, cost, consistent = self._scorer.indices(indices, syndrome)
                observations[row] = predicted
                weights[row] = cost
                if LOW_CONFIDENCE in columns:
                    columns[LOW_CONFIDENCE][row] = low_confidence
                if SYNDROME_CONSISTENT in columns:
                    columns[SYNDROME_CONSISTENT][row] = consistent
        except BaseException:
            self.close()
            raise
        return DecoderBatch(observations, weights, columns)


def create_tesseract_upstream(view, resolved, resources, *, prepared_native=None):
    """Compile the public binding on the immutable matrix transport."""
    return TesseractUpstreamAdapter(view, resolved, resources, prepared_native=prepared_native)


def create_tesseract_native(view, resolved, resources, *, prepared_native=None):
    """Compile the public binding on the selected raw DEM."""
    return TesseractUpstreamAdapter(view, resolved, resources, prepared_native=prepared_native)


def estimate_tesseract_upstream(view, resolved):
    """Inspect the effective compiled settings for a standalone resource estimate."""
    adapter = TesseractUpstreamAdapter(view, resolved, ResourceContext())
    try:
        return adapter.resource_estimate
    finally:
        adapter.close()


estimate_tesseract_native = estimate_tesseract_upstream
