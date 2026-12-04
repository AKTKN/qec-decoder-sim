"""Decode the prepared matrix with the original IonQ BeamSearch public API."""

from __future__ import annotations

import platform
import struct
import sys
from collections.abc import Mapping

import numpy as np
from scipy.sparse import isspmatrix_csr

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
from ._beamsearch_upstream_process import BeamSearchProcess, dependency_origins
from ._matrix_score import MatrixCorrectionScorer

_POLICY = "deterministic-v1"
_LIFECYCLE = "isolated-fresh-instance-per-shot-v1"
_INT_MAX = 2**31 - 1
_PROCESS_ALLOWANCE = 256 * 1024**2
_BOUNDS = {
    "initial_iters": (30, 0, _INT_MAX - 1),
    "iters_per_round": (20, 1, _INT_MAX - 1),
    "max_rounds": (10, 1, _INT_MAX - 1),
    "beam_width": (8, 1, _INT_MAX // 4),
    "num_results": (1, 1, _INT_MAX),
}
SYNDROME_CONSISTENT = "beamsearch.syndrome_consistent"
METADATA = MetadataSchema((MetadataField(
    SYNDROME_CONSISTENT, "bool", description="Returned correction matches the original syndrome"
),))


def implementation_origins() -> dict[str, str]:
    """Fingerprint the public native extension and its actual LDPC helper out of process."""
    return dependency_origins(_PROCESS_ALLOWANCE)


def _parameters(parameters: Mapping) -> dict[str, int]:
    if not isinstance(parameters, Mapping):
        raise TypeError("upstream BeamSearch parameters must be a mapping")
    unknown = parameters.keys() - _BOUNDS.keys() - {"native_lifecycle"}
    if unknown:
        raise ValueError(f"Unsupported upstream BeamSearch parameters {sorted(unknown)}")
    if parameters.get("native_lifecycle", _LIFECYCLE) != _LIFECYCLE:
        raise ValueError(f"upstream BeamSearch requires native_lifecycle={_LIFECYCLE}")
    result = {}
    for name, (default, minimum, maximum) in _BOUNDS.items():
        value = parameters.get(name, default)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"upstream BeamSearch {name} must be an integer in [{minimum}, {maximum}]")
        result[name] = value
    return result


def resolve_beamsearch(parameters, _point, randomness):
    """Record the native work settings and the independently isolated lifecycle."""
    options = {} if randomness is None else randomness
    if (
        not isinstance(options, Mapping)
        or options.keys() - {"policy"}
        or options.get("policy", _POLICY) != _POLICY
    ):
        raise ValueError(f"upstream BeamSearch requires RNG policy {_POLICY}")
    return {**_parameters(parameters), "native_lifecycle": _LIFECYCLE}, RngIdentity(_POLICY)


def _model(view, resolved):
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or platform.libc_ver()[0] != "glibc"
        or struct.calcsize("P") != 8
        or np.dtype(np.intc).itemsize != 4
    ):
        raise ValueError("upstream BeamSearch allocation bounds require Linux x86-64 with glibc")
    model = view.matrix_model
    if model is None or model.spec.input_dem != "raw" or model.spec.merge_policy != "detector_and_observable":
        raise ValueError("upstream BeamSearch requires raw exact joint-support matrix preprocessing")
    if resolved.preprocessing is not None and resolved.preprocessing != model.spec:
        raise ValueError("upstream BeamSearch preprocessing differs from the prepared model")
    if not model.num_observables:
        raise ValueError("upstream BeamSearch requires a tracked observable")
    checks, variables = model.num_detectors, model.num_mechanisms
    for name, matrix, rows in (
        ("H", model.H, view.num_detectors), ("O", model.O, view.num_observables)
    ):
        if not isspmatrix_csr(matrix) or matrix.shape != (rows, variables):
            raise ValueError(f"upstream BeamSearch {name} has unexpected CSR dimensions")
        if matrix.indices.dtype.kind not in "iu" or matrix.indptr.dtype.kind not in "iu":
            raise ValueError(f"upstream BeamSearch {name} CSR offsets must be integers")
        matrix.check_format(full_check=True)
        if not matrix.has_canonical_format or matrix.dtype.kind not in "biu" or np.any(matrix.data != 1):
            raise ValueError(f"upstream BeamSearch {name} must contain distinct binary nonzeros")
    if checks + variables + model.H.nnz > _INT_MAX - 1:
        raise ValueError("upstream BeamSearch matrix exceeds the signed native index range")
    priors = model.priors
    if priors.shape != (variables,) or priors.dtype.kind != "f" or priors.dtype.itemsize != 8:
        raise ValueError("upstream BeamSearch requires one float64 prior per mechanism")
    if np.any(~np.isfinite(priors) | (priors <= 0.0) | (priors >= 0.5)):
        raise ValueError("upstream BeamSearch priors must be finite and in (0, 0.5)")
    with np.errstate(over="ignore", divide="ignore"):
        if np.any(~np.isfinite((1.0 - priors) / priors)):
            raise ValueError("upstream BeamSearch priors must have finite native odds (1 - p) / p")
    return model


def _schema(resolved) -> MetadataSchema:
    names = METADATA.names if resolved.metadata is None else resolved.metadata
    unknown = set(names) - set(METADATA.names)
    if unknown:
        raise ValueError(f"upstream BeamSearch does not provide metadata {sorted(unknown)}")
    return METADATA if names else MetadataSchema(())


def _child_limit(model, parameters) -> int:
    checks, variables, edges = model.num_detectors, model.num_mechanisms, model.H.nnz
    width, rounds = parameters["beam_width"], parameters["max_rounds"]
    slots = 4 * width
    entry_block = 64 * (checks + variables + edges)
    graph = entry_block + 48 * variables + 16 * checks + 64 * 1024
    # ldpc SciPy conversion and the destructor's full copy of the entry block.
    copy = max(64 * (edges + checks + variables + 1), entry_block)
    # Source layout is LP64 with float64 messages, int32 indices, 24-byte
    # vectors and 16-byte queue pairs. Include extra capacities and temporaries.
    search = (
        (slots + 1) * (8 * edges + 8 * (rounds + 1))
        + (3 * 32 + 4 + 3 * 64) * slots
        + 2 * (width + 1) * (16 + 4)
        + 13 * variables + checks + 64 * 1024
    )
    transport = 32 * (edges + checks + variables + 1)
    return _PROCESS_ALLOWANCE + transport + graph + max(copy, search)


def _estimate(model, parameters, schema) -> ResourceEstimate:
    checks, variables = model.num_detectors, model.num_mechanisms
    edges = model.H.nnz + model.O.nnz
    scorer = 9 * edges + 24 * (variables + 1) + 32 * 1024
    # Reserve the hard child address ceiling once per worker. Its native
    # allocation is scalar and remains inside that ceiling throughout a batch.
    if checks and variables:
        retained = scorer + _child_limit(model, parameters)
        construction = retained + 64 * (edges + checks + variables + 1)
    else:
        retained = scorer
        construction = retained
    scratch = 48 * variables + 4 * checks + model.num_observables
    if construction + scratch > sys.maxsize:
        raise ValueError("upstream BeamSearch workspace exceeds the process address range")
    output = model.num_observables + 8 + len(schema.fields)
    return ResourceEstimate(retained, construction, output, scratch, "conservative", threads=1)


def estimate_beamsearch(view, resolved) -> ResourceEstimate:
    return _estimate(_model(view, resolved), _parameters(resolved.parameters), _schema(resolved))


class BeamSearchUpstreamAdapter:
    def __init__(self, view, resolved, resources: ResourceContext) -> None:
        if resolved.randomness != RngIdentity(_POLICY):
            raise ValueError("upstream BeamSearch requires the resolved deterministic RNG policy")
        self._model = model = _model(view, resolved)
        parameters = _parameters(resolved.parameters)
        schema = _schema(resolved)
        estimate = _estimate(model, parameters, schema)
        limit = resources.max_workspace_bytes
        if limit is not None and estimate.retained_bytes > limit:
            raise ValueError(
                f"upstream BeamSearch retained workspace {estimate.retained_bytes} exceeds {limit}"
            )
        self._sample_set_id = resolved.sample_set_id
        self._scorer = MatrixCorrectionScorer(model)
        self._worker = None
        if model.num_detectors and model.num_mechanisms:
            self._worker = BeamSearchProcess(
                model.H, model.priors, parameters, _child_limit(model, parameters)
            )
        self.descriptor = DecoderDescriptorV2(
            correction_weight=matrix_correction_weight(model.model_hash),
            metadata_schema=schema,
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=(("syndrome_consistent", SYNDROME_CONSISTENT),) if schema.fields else (),
        )

    @property
    def weight_artifact(self):
        return self._model.manifest()

    def decode_batch(self, detectors, context: DecodeContext) -> DecoderBatch:
        if not isinstance(context, DecodeContext):
            raise TypeError("upstream BeamSearch requires a DecodeContext")
        if context.randomness != RngIdentity(_POLICY) or (
            self._sample_set_id is not None and context.sample_set_id != self._sample_set_id
        ):
            raise ValueError("upstream BeamSearch context differs from the resolved sample/RNG identity")
        model = self._model
        bits = validate_detector_batch(detectors, model.num_detectors, context=context)
        predictions = np.empty((len(bits), model.num_observables), dtype=np.bool_)
        weights = np.empty(len(bits), dtype=np.float64)
        consistency = np.empty(len(bits), dtype=np.bool_)
        zero = np.zeros(model.num_mechanisms, dtype=np.uint8)
        for row, syndrome in enumerate(bits):
            # The upstream Python binding returns the zero correction without
            # running the search on zero input. An empty model has no columns.
            correction = zero
            if self._worker is not None and syndrome.any():
                correction = np.frombuffer(self._worker.decode(syndrome), dtype=np.uint8)
            predictions[row], weights[row], consistency[row] = self._scorer.dense(correction, syndrome)
        metadata = {SYNDROME_CONSISTENT: consistency} if self.descriptor.metadata_schema.fields else {}
        return DecoderBatch(predictions, weights, metadata)


def create_beamsearch(view, resolved, resources) -> BeamSearchUpstreamAdapter:
    return BeamSearchUpstreamAdapter(view, resolved, resources or ResourceContext())
