"""Tesseract search on an exact matrix model, via an audited Stim transport."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from importlib import metadata
from typing import TYPE_CHECKING

import numpy as np
import stim

from ...decoder_api import (
    DecodeContext,
    DecoderBatch,
    DecoderDescriptorV2,
    MetadataField,
    MetadataSchema,
    PreparedView,
    ResourceContext,
    ResourceEstimate,
    RngIdentity,
    matrix_correction_weight,
    validate_detector_batch,
)
from ...dem_manager.transport import serialize_matrix_dem
from ._matrix_score import MatrixCorrectionScorer

if TYPE_CHECKING:
    from .. import ResolvedDecoderSpec

LOW_CONFIDENCE = "tesseract.low_confidence"
SYNDROME_CONSISTENT = "tesseract.syndrome_consistent"
METADATA = MetadataSchema(
    (
        MetadataField(LOW_CONFIDENCE, "bool", description="Native low_confidence_flag"),
        MetadataField(
            SYNDROME_CONSISTENT, "bool", description="Returned correction matches the syndrome"
        ),
    )
)

_NATIVE_VERSION = "0.1.1.dev20261117025421+qec.1"
_RANDOMNESS = RngIdentity("deterministic-v1")
_DEFAULTS = {
    "det_beam": 5,
    "pqlimit": 200_000,
    "no_revisit_dets": True,
    "beam_climbing": False,
    "det_penalty": 0.0,
    "merge_errors": False,
    "sparsify_errors": False,
    "det_order_policy": "index",
    "det_order": None,
}
_FIXED = {
    "verbose": False,
    "create_visualization": False,
    "sparsify_base_degree": -1,
    "sparsify_max_degree": -1,
    "sparsify_reactivate_limit": -1,
}
_INF_BEAM = (1 << 16) - 1
_MAX_SEARCH_INSERTIONS = 2_000_000
_MAX_PEAK_BYTES = 1 << 30
_MAX_NATIVE_INDEX = (1 << 31) - 1
_NEIGHBOR_COUNT_VISIT_LIMIT = 8_000_000


def _options(parameters: Mapping) -> dict:
    if not isinstance(parameters, Mapping):
        raise TypeError("Tesseract parameters must be a mapping")
    unknown = parameters.keys() - _DEFAULTS.keys()
    if unknown:
        raise ValueError(f"Unknown Tesseract parameters: {sorted(unknown)}")
    settings = {**_DEFAULTS, **parameters}
    beam, limit = settings["det_beam"], settings["pqlimit"]
    if type(beam) is not int or not 0 <= beam < _INF_BEAM:
        raise ValueError(f"det_beam must be an integer between 0 and {_INF_BEAM - 1}")
    if type(limit) is not int or not 1 <= limit < _MAX_SEARCH_INSERTIONS:
        raise ValueError(f"pqlimit must be an integer between 1 and {_MAX_SEARCH_INSERTIONS - 1}")
    for key in ("no_revisit_dets", "beam_climbing", "merge_errors", "sparsify_errors"):
        if type(settings[key]) is not bool:
            raise ValueError(f"{key} must be Boolean")
    if settings["merge_errors"] or settings["sparsify_errors"]:
        raise ValueError("tesseract_matrix requires merge_errors=False and sparsify_errors=False")
    runs = beam + 1 if settings["beam_climbing"] else 1
    if runs * (limit + 1) > _MAX_SEARCH_INSERTIONS:
        raise ValueError("Tesseract beam and queue imply too many total search insertions")
    penalty = settings["det_penalty"]
    if (
        type(penalty) not in (int, float)
        or (type(penalty) is int and abs(penalty) > 2**53)
        or not math.isfinite(penalty)
        or penalty < 0
    ):
        raise ValueError("det_penalty must be finite and nonnegative")
    settings["det_penalty"] = float(penalty)
    policy, order = settings["det_order_policy"], settings["det_order"]
    if policy not in ("index", "explicit"):
        raise ValueError("det_order_policy must be index or explicit")
    if policy == "explicit":
        if not isinstance(order, (list, tuple)) or any(type(index) is not int for index in order):
            raise ValueError("Explicit det_order must be a sequence of integer detector IDs")
        settings["det_order"] = tuple(order)
    elif order is not None:
        raise ValueError("det_order requires det_order_policy=explicit")
    return settings


def resolve_tesseract(parameters, _point, randomness):
    """Freeze scalar search options before resolving the view's literal order."""
    if randomness is not None and dict(randomness) not in ({}, {"policy": _RANDOMNESS.policy}):
        raise ValueError("tesseract_matrix accepts only deterministic-v1 randomness")
    return {**_options(parameters), **_FIXED}, _RANDOMNESS


def _prepared(view: PreparedView, resolved: ResolvedDecoderSpec):
    model = view.matrix_model
    if (
        model is None
        or model.spec.input_dem != "raw"
        or model.spec.merge_policy != "detector_and_observable"
        or resolved.preprocessing != model.spec
    ):
        raise ValueError("tesseract_matrix requires the prepared raw exact joint-support model")
    if max(model.num_detectors, model.num_observables, model.num_mechanisms) > _MAX_NATIVE_INDEX:
        raise ValueError(
            "Tesseract model exceeds the native detector, observable or error index range"
        )
    if not model.num_observables:
        raise ValueError("Tesseract decoding requires at least one tracked observable")
    priors = model.priors
    if np.any(~np.isfinite(priors) | (priors <= 0) | (priors >= 0.5)):
        raise ValueError("tesseract_matrix requires finite priors in (0, 0.5)")
    params = resolved.parameters
    if (
        params.keys() != _DEFAULTS.keys() | _FIXED.keys()
        or any(
            type(params[key]) is not type(value) or params[key] != value
            for key, value in _FIXED.items()
        )
        or resolved.randomness != _RANDOMNESS
    ):
        raise ValueError("Missing or incompatible resolved Tesseract settings")
    settings = _options({key: params[key] for key in _DEFAULTS})
    supplied = settings.pop("det_order")
    policy = settings.pop("det_order_policy")
    width = model.num_detectors
    if supplied is not None and (len(supplied) != width or set(supplied) != set(range(width))):
        raise ValueError("Explicit det_order must be a complete permutation of prepared detectors")
    if not math.isfinite(settings["det_penalty"] * (width + 1) * (model.num_mechanisms + 1)):
        raise ValueError("det_penalty overflows bounds for this Tesseract graph")
    return model, {**settings, **_FIXED}, policy, supplied


def _neighbor_upper_bound(checks) -> int:
    """Bound retained neighbor adjacency without materializing a dense graph."""
    detectors, mechanisms = checks.shape
    degree = np.bincount(checks.indices, minlength=mechanisms)
    if int(degree @ degree) <= _NEIGHBOR_COUNT_VISIT_LIMIT:
        # Deduplicate neighbors of each detector before bounding the union
        # for a whole error. Only one detector's temporary set is live.
        columns = checks.tocsc()
        detector_reach = np.empty(detectors, dtype=np.int64)
        for detector, (start, stop) in enumerate(zip(checks.indptr[:-1], checks.indptr[1:])):
            neighbors = set()
            for column in checks.indices[start:stop]:
                begin, end = columns.indptr[column : column + 2]
                neighbors.update(columns.indices[begin:end])
            detector_reach[detector] = len(neighbors)
    else:
        # For high-degree inputs, count incidences with multiplicity to
        # bound the same union without traversing the Cartesian products.
        detector_reach = checks @ degree
    reachable = checks.T @ detector_reach - degree
    return int(np.minimum(reachable, detectors - degree).sum())


def _estimate(model, settings, selected: tuple[str, ...]) -> ResourceEstimate:
    detectors, mechanisms, observables = (
        model.num_detectors,
        model.num_mechanisms,
        model.num_observables,
    )
    checks = model.H
    edges = checks.nnz + model.O.nnz
    model_bytes = (1 << 20) + 512 * (detectors + mechanisms + observables) + 128 * edges
    if model_bytes > _MAX_PEAK_BYTES:
        raise ValueError("Tesseract matrix dimensions exceed the supported native search envelope")
    neighbor_bound = _neighbor_upper_bound(checks)
    bitset_bytes = 8 * ((detectors + 63) // 64)

    pushes = settings["pqlimit"] + 1
    # Each insertion appends at most one ErrorChainNode. The libstdc++ vector
    # can double its capacity when a run crosses its initial reservation.
    arena = 64 * pushes
    retained = model_bytes + 8 * neighbor_bound + arena
    # Include transient M packed D-bit sets and compilation copies across
    # the Python binding, Stim, and the native adjacency constructor.
    construction = retained + (
        (1 << 20)
        + mechanisms * (1024 + bitset_bytes)
        + 256 * edges
        + 128 * (detectors + observables)
    )
    # The priority queue and visited sets belong to one scalar search.
    # Every pop can insert at most one bitset. Beam climbing repeats the
    # search serially and does not retain old queues or visited sets.
    queue = 128 * pushes
    visited = 0
    if settings["no_revisit_dets"]:
        visited = pushes * (256 + bitset_bytes) + 256 * (detectors + settings["det_beam"] + 1)
    # Old and new error chain arenas can coexist briefly at capacity growth.
    scratch = (
        queue + visited + 32 * pushes + 64 * (mechanisms + detectors + observables) + (1 << 18)
    )
    peak = max(construction, retained + scratch)
    if peak > _MAX_PEAK_BYTES:
        raise ValueError(
            f"Tesseract estimated per-instance peak {peak} bytes exceeds the "
            f"supported {_MAX_PEAK_BYTES}-byte native search envelope"
        )
    return ResourceEstimate(
        retained, construction, observables + 8 + len(selected), scratch, "conservative", threads=1
    )


def estimate_tesseract(view: PreparedView, resolved: ResolvedDecoderSpec) -> ResourceEstimate:
    """Admit a model using bounded native construction and search reservations."""
    model, settings, _, _ = _prepared(view, resolved)
    return _estimate(model, settings, _selected(resolved))


def _selected(resolved: ResolvedDecoderSpec) -> tuple[str, ...]:
    selected = METADATA.names if resolved.metadata is None else resolved.metadata
    if set(selected) - set(METADATA.names):
        raise ValueError("tesseract_matrix requested unsupported metadata")
    return selected


def check_installation() -> None:
    """Check the wheel before loading its platform-specific shared library."""
    try:
        actual = metadata.version("tesseract-decoder")
    except metadata.PackageNotFoundError as error:
        raise ImportError(
            f"Install the audited tesseract-decoder=={_NATIVE_VERSION} wheel"
        ) from error
    if actual != _NATIVE_VERSION:
        raise ImportError(
            f"Install the audited tesseract-decoder=={_NATIVE_VERSION} wheel (found {actual})"
        )


def _binding():
    check_installation()
    from tesseract_decoder import tesseract

    return tesseract


def _verify_mapping(native, transported: stim.DetectorErrorModel, order: list[int]) -> None:
    config = native.config
    if (
        (native.num_detectors, native.num_observables)
        != (transported.num_detectors, transported.num_observables)
        or config.dem != transported
        or config.det_orders != [order]
        or config.merge_errors
        or config.sparsify_errors
    ):
        raise ValueError(
            "Native Tesseract changed its transported model, dimensions or traversal order"
        )
    entries = native.errors
    if len(entries) != transported.num_errors:
        raise ValueError("Native Tesseract changed the number of transported matrix variables")
    errors = (instruction for instruction in transported if instruction.type == "error")
    for column, (error, instruction) in enumerate(zip(entries, errors, strict=True)):
        targets = instruction.targets_copy()
        detectors = [target.val for target in targets if target.is_relative_detector_id()]
        observables = [target.val for target in targets if target.is_logical_observable_id()]
        (prior,) = instruction.args_copy()
        cost = math.log1p(-prior) - math.log(prior)
        reported = error.likelihood_cost
        if (
            error.symptom.detectors != detectors
            or error.symptom.observables != observables
            or not (reported > 0 and math.isclose(reported, cost, rel_tol=4e-15, abs_tol=4e-15))
        ):
            raise ValueError(f"Native Tesseract error {column} differs from its model column")


class TesseractMatrixAdapter:
    """A reusable scalar native search and shared sparse correction scorer."""

    def __init__(
        self, view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext
    ):
        model, settings, policy, supplied_order = _prepared(view, resolved)
        selected = _selected(resolved)
        estimate = _estimate(model, settings, selected)
        if (
            resources.max_workspace_bytes is not None
            and estimate.retained_bytes > resources.max_workspace_bytes
        ):
            raise ValueError("Tesseract retained search allocation exceeds the admitted workspace")
        binding = _binding()
        self._transport_dem, artifact = serialize_matrix_dem(model)
        transported = stim.DetectorErrorModel(self._transport_dem)
        order = list(range(model.num_detectors) if supplied_order is None else supplied_order)
        self._native = binding.TesseractConfig(
            dem=transported, det_orders=[order], **settings
        ).compile_decoder()
        _verify_mapping(self._native, transported, order)
        self._transport_json = json.dumps(
            {
                **artifact,
                "native_version": _NATIVE_VERSION,
                "native_mapping": {
                    "retained_error_to_model_column": "verified-ordinal-identity/v1",
                    "returned_index_domain": "flattened-transport-dem",
                    "omitted_model_columns": [],
                },
                "detector_order_policy": policy,
                "detector_order": order,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        fields = {item.name: item for item in METADATA.fields}
        self.descriptor = DecoderDescriptorV2(
            matrix_correction_weight(model.model_hash),
            MetadataSchema(tuple(fields[name] for name in selected)),
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=(("syndrome_consistent", SYNDROME_CONSISTENT),)
            if SYNDROME_CONSISTENT in selected
            else (),
        )
        self._selected = selected
        self._width = model.num_detectors
        self._num_observables = model.num_observables
        self._sample_id = resolved.sample_set_id
        self._scorer = MatrixCorrectionScorer(model)

    @property
    def transport_dem(self) -> str:
        return self._transport_dem

    @property
    def transport_artifact(self) -> dict:
        return json.loads(self._transport_json)

    def decode_batch(self, detectors, context: DecodeContext) -> DecoderBatch:
        if (
            not isinstance(context, DecodeContext)
            or context.randomness != _RANDOMNESS
            or (self._sample_id is not None and context.sample_set_id != self._sample_id)
        ):
            raise ValueError(
                "Tesseract requires the resolved sample and deterministic decode context"
            )
        bits = validate_detector_batch(detectors, self._width, context=context)
        observations = np.empty((len(bits), self._num_observables), dtype=np.bool_)
        weights = np.empty(len(bits), dtype=np.float64)
        columns = {name: np.empty(len(bits), dtype=np.bool_) for name in self._selected}
        for row, syndrome in enumerate(bits):
            # The binding returns a copied list in original flattened DEM order.
            # The checked transport uses that exact ordinal for each model column.
            indices = tuple(self._native.decode_to_errors(syndrome))
            low_confidence = self._native.low_confidence_flag
            observations[row], weights[row], consistent = self._scorer.indices(indices, syndrome)
            if LOW_CONFIDENCE in columns:
                columns[LOW_CONFIDENCE][row] = low_confidence
            if SYNDROME_CONSISTENT in columns:
                columns[SYNDROME_CONSISTENT][row] = consistent
        return DecoderBatch(observations, weights, columns)


def create_tesseract(view, resolved, resources):
    """Compile one bounded native Tesseract instance for the prepared view."""
    return TesseractMatrixAdapter(view, resolved, resources)
