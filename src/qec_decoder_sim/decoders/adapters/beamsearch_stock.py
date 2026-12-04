"""The stock IonQ BeamSearch public binding on a prepared matrix model."""

from __future__ import annotations

import struct
import sys
from collections.abc import Mapping

import numpy as np
from scipy.sparse import csr_matrix

from ...decoder_api import (
    DecodeContext,
    DecoderBatch,
    DecoderDescriptorV2,
    MetadataField,
    MetadataSchema,
    ResourceContext,
    ResourceEstimate,
    RngIdentity,
    matrix_correction_weight,
    validate_detector_batch,
)
from ...decoder_api._parameters import _plain
from . import _beamsearch_stock_process

_INT_MAX = 2**31 - 1
_BOUNDS = {
    "max_rounds": (10, _INT_MAX - 1),
    "beam_width": (8, _INT_MAX // 4),
    "num_results": (1, _INT_MAX),
    "initial_iters": (30, _INT_MAX - 1),
    "iters_per_round": (20, _INT_MAX - 1),
}
_RANDOMNESS = RngIdentity("deterministic-v1")
SYNDROME_CONSISTENT = "beamsearch.syndrome_consistent"
METADATA = MetadataSchema(
    (
        MetadataField(
            SYNDROME_CONSISTENT,
            "bool",
            description="Returned correction matches the original syndrome",
        ),
    )
)
probe_dependencies = _beamsearch_stock_process.probe_dependencies


def _parameters(parameters):
    if not isinstance(parameters, Mapping):
        raise TypeError("BeamSearch stock parameters must be a mapping")
    unknown = parameters.keys() - _BOUNDS.keys()
    if unknown:
        raise ValueError(f"Unsupported BeamSearch stock parameters {sorted(unknown)}")
    settings = {}
    for name, (default, upper) in _BOUNDS.items():
        value = parameters.get(name, default)
        if type(value) is not int or not 0 <= value <= upper:
            raise ValueError(f"BeamSearch stock {name} must be an integer in [0, {upper}]")
        settings[name] = value
    return settings


def _effective(settings):
    return {
        **settings,
        "max_rounds": settings["max_rounds"] or 1,
        "beam_width": settings["beam_width"] or 8,
        "num_results": settings["num_results"] or 5,
    }


def resolve_beamsearch_stock(parameters, _point, randomness):
    """Record the request and the public binding's effective values."""
    if randomness is not None and dict(randomness) not in ({}, {"policy": _RANDOMNESS.policy}):
        raise ValueError("BeamSearch stock uses deterministic-v1 shot context")
    settings = _parameters(parameters)
    lifecycle = "reuse" if settings["initial_iters"] else "fresh-per-shot"
    return {
        **settings,
        "native_effective": _effective(settings),
        "native_lifecycle": lifecycle,
    }, _RANDOMNESS


def _resolved_settings(resolved):
    settings = _plain(resolved.parameters)
    effective = settings.pop("native_effective", None)
    lifecycle = settings.pop("native_lifecycle", None)
    settings = _parameters(settings)
    if (
        effective != _effective(settings)
        or resolved.randomness != _RANDOMNESS
        or lifecycle != ("reuse" if settings["initial_iters"] else "fresh-per-shot")
    ):
        raise ValueError("Missing or incompatible resolved BeamSearch stock settings")
    return settings, effective


def _prepared_model(view, resolved):
    if sys.platform != "linux" or struct.calcsize("P") != 8 or np.dtype(np.intc).itemsize != 4:
        raise ValueError("BeamSearch stock isolation requires a 64-bit Linux int32 native ABI")
    model = view.matrix_model
    if model is None or (
        resolved.preprocessing is not None and resolved.preprocessing != model.spec
    ):
        raise ValueError("BeamSearch stock requires the resolved prepared DEM matrix")
    if not model.num_mechanisms or not model.num_observables:
        raise ValueError(
            "BeamSearch stock requires at least one variable and one tracked observable"
        )
    checks = model.H
    if checks.shape != (view.num_detectors, model.num_mechanisms):
        raise ValueError("BeamSearch stock H dimensions differ from the selected detector view")
    if checks.shape[0] + checks.shape[1] + checks.nnz > _INT_MAX:
        raise ValueError(
            "BeamSearch stock H exceeds the signed native entry and header index range"
        )
    checks.check_format(full_check=True)
    if not checks.has_canonical_format or np.any(checks.data != 1):
        raise ValueError("BeamSearch stock H must have canonical binary entries")
    # The native linked-list header stores degrees as -(100 + degree) and
    # takes abs() when it reads them.
    if checks.nnz > _INT_MAX - 100 and (
        np.any(np.diff(checks.indptr) > _INT_MAX - 100)
        or np.any(np.bincount(checks.indices) > _INT_MAX - 100)
    ):
        raise ValueError("BeamSearch stock detector degree exceeds the native header index range")
    priors = model.priors
    if priors.shape != (model.num_mechanisms,) or np.any(
        ~np.isfinite(priors) | (priors <= 0.0) | (priors >= 1.0)
    ):
        raise ValueError("BeamSearch stock requires one finite prior in (0, 1) per variable")
    with np.errstate(over="ignore", divide="ignore"):
        if np.any(~np.isfinite((1.0 - priors) / priors)):
            raise ValueError("BeamSearch stock requires finite native odds (1 - p) / p")
    return model


def _schema(resolved):
    names = METADATA.names if resolved.metadata is None else resolved.metadata
    if names not in ((), METADATA.names):
        raise ValueError(
            f"BeamSearch stock does not provide metadata {sorted(set(names) - set(METADATA.names))}"
        )
    return METADATA if names else MetadataSchema(())


def _workspace(model, effective, schema):
    checks, variables, observables = (
        model.num_detectors,
        model.num_mechanisms,
        model.num_observables,
    )
    edges = model.H.nnz
    width = effective["beam_width"]
    rounds = effective["max_rounds"]
    slots = 4 * width

    # The linked graph includes linked entries, headers and vector capacities.
    # Each BpEntry has four pointers, two ints and two doubles on the LP64 ABI.
    graph = 64 * (checks + variables + edges) + 64 * (checks + variables) + 65536
    child = _beamsearch_stock_process.PROCESS_BYTES + graph
    # Sparse constructor input, LDPC nonzero conversion and the copied graph
    # entry block during upstream destruction.
    construction_extra = 96 * (checks + variables + edges + 1)
    # All slots own float64 edge messages and two int32 arrays of round
    # indices/values. Allow the fill vector, queue, branch scratch and overhead.
    search = (
        (slots + 1) * (8 * edges + 8 * (rounds + 1))
        + 160 * slots
        + 64 * (width + 1)
        + 64 * (checks + variables + 1)
    )
    # Writable host input and one scalar correction, including original
    # matrix scoring and syndrome parity buffers.
    host = 32 * (checks + variables + edges + 1) + 1024**2
    peak = child + max(construction_extra, search)
    if host + peak > sys.maxsize:
        raise ValueError("BeamSearch stock workspace exceeds the process address range")
    # Charge each live child at its full ceiling since its allocator can
    # retain freed search storage. Only the Python-side scratch is per batch
    # row. This also covers overlap among children for different cases.
    estimate = ResourceEstimate(
        retained_bytes=host + peak,
        construction_peak_bytes=host + peak,
        output_bytes_per_shot=observables + 8 + schema.bytes_per_shot,
        temporary_bytes_per_shot=32 * (checks + variables + observables + 1),
        kind="conservative",
    )
    return estimate, peak


def estimate_beamsearch_stock(view, resolved):
    """Size the stock public graph and scalar search without calling private APIs."""
    model = _prepared_model(view, resolved)
    _, effective = _resolved_settings(resolved)
    estimate, _ = _workspace(model, effective, _schema(resolved))
    return estimate


class BeamSearchStockAdapter:
    """Keep native state and failures inside one child owned by this worker."""

    def __init__(self, view, resolved, resources):
        model = _prepared_model(view, resolved)
        settings, effective = _resolved_settings(resolved)
        schema = _schema(resolved)
        estimate, peak = _workspace(model, effective, schema)
        required = estimate.retained_bytes
        limit = resources.max_workspace_bytes
        if limit is not None and required > limit:
            raise ValueError(
                f"BeamSearch stock needs {required} workspace bytes, with {limit} available"
            )
        # Copy only the sparse representation. The matrix scorer sees the
        # original H, O and priors, in the same column order as the binding.
        checks = csr_matrix(model.H, dtype=np.uint8, copy=True)
        priors = np.array(model.priors, dtype=np.float64, copy=True)
        expected = _plain(resolved.implementation.get("dependencies"))
        self._native = _beamsearch_stock_process.BeamSearchProcess(
            peak, (checks, priors, settings, effective, expected)
        )
        self._model = model
        self._checks = model.H
        self._sample_set_id = resolved.sample_set_id
        self.descriptor = DecoderDescriptorV2(
            matrix_correction_weight(model.model_hash),
            schema,
            dem_kind=model.spec.input_dem,
            batch_invariant=True,
            metadata_roles=(("syndrome_consistent", SYNDROME_CONSISTENT),) if schema.fields else (),
        )

    @property
    def weight_artifact(self):
        return self._model.manifest()

    def close(self):
        self._native.close()

    def decode_batch(self, detectors, context: DecodeContext):
        if (
            not isinstance(context, DecodeContext)
            or context.randomness != _RANDOMNESS
            or (self._sample_set_id is not None and context.sample_set_id != self._sample_set_id)
        ):
            raise ValueError("BeamSearch stock requires the resolved deterministic decode context")
        bits = validate_detector_batch(detectors, self._model.num_detectors, context=context)
        predictions = np.empty((len(bits), self._model.num_observables), dtype=np.bool_)
        weights = np.empty(len(bits), dtype=np.float64)
        consistent = np.empty(len(bits), dtype=np.bool_)
        checked = bool(self.descriptor.metadata_schema.fields)
        try:
            for row, syndrome in enumerate(bits):
                correction = np.frombuffer(self._native.decode(syndrome), dtype=np.uint8)
                observations, costs = self._model.evaluate_corrections(correction[None, :])
                predictions[row], weights[row] = observations[0], costs[0]
                if checked:
                    consistent[row] = np.array_equal((self._checks @ correction) & 1, syndrome)
        except BaseException:
            self.close()
            raise
        metadata = {SYNDROME_CONSISTENT: consistent} if checked else {}
        return DecoderBatch(predictions, weights, metadata)


def create_beamsearch_stock(view, resolved, resources=None):
    return BeamSearchStockAdapter(view, resolved, resources or ResourceContext())
