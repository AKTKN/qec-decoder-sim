"""PriorTilt F64 on the simulator's exact joint-support matrix model."""

from __future__ import annotations

import hashlib
import math
import sys
from collections.abc import Mapping
from itertools import pairwise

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
from ...decoder_api._context import _check_sample_set, _stream_bytes
from ...decoder_api._parameters import _int, _mapping, _number, _sequence
from ...dem_manager import DemMatrixSpec
from .._specs import ResolvedDecoderSpec
from ._matrix_score import MatrixCorrectionScorer

ITERATIONS = "priortilt.iterations"
ROUNDS = "priortilt.rounds"
NATIVE_CONVERGED = "priortilt.native_converged"
CONSISTENT = "priortilt.syndrome_consistent"
METADATA = MetadataSchema(
    (
        MetadataField(ITERATIONS, "uint64", unit="bp_iteration"),
        MetadataField(
            ROUNDS,
            "uint64",
            description="Modified rounds entered, including a partially executed final round",
            unit="modified_bp_round",
        ),
        MetadataField(NATIVE_CONVERGED, "bool", description="Native convergence flag"),
        MetadataField(CONSISTENT, "bool", description="Returned correction matches syndrome"),
    )
)
_ROLES = (("native_converged", NATIVE_CONVERGED), ("syndrome_consistent", CONSISTENT))
_UNITS = ((ITERATIONS, "bp_iteration"), (ROUNDS, "modified_bp_round"))
_POLICY = "priortilt-global-shot-v1"
_DOMAIN = b"qec-decoder-sim/priortilt-global-shot-v1"
_NATIVE_RNG = "rand-std-rng-0.8.8"
_INT64_MAX = (1 << 63) - 1
_UINT64_MAX = (1 << 64) - 1
_NATIVE_GRAPH_LIMIT = (1 << 32) - 1
_PHASE_KEYS = ("prob_positive", "pos_coef", "neg_coef", "threshold_factor")
_DEFAULT_SCHEDULE = {"ends": (), "phases": ((0.1, 0.5, 0.8, 2.0),)}
_DEFAULTS = {
    "initial_iters": 60,
    "round_len": 6,
    "max_rounds": 6000,
    "schedule": _DEFAULT_SCHEDULE,
    "precision": "float64",
    "seed": 0,
}


def _seed_digest(data: bytes) -> int:
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "little") & _INT64_MAX


def derive_priortilt_seed(requested: int, sample_set_id: str, stream_id: str) -> int:
    """Resolve an unsigned requested seed to this sample set's signed native seed."""
    _check_sample_set(sample_set_id)
    seed = _int(requested, "PriorTilt seed", low=0, high=_UINT64_MAX)
    stream = _stream_bytes(stream_id)
    return _seed_digest(
        _DOMAIN + b"\0" + seed.to_bytes(8, "little") + bytes.fromhex(sample_set_id)
        + len(stream).to_bytes(8, "little") + stream
    )


def derive_priortilt_shot_seed(effective: int, shot_id: int) -> int:
    """Key a single native decode by its absolute global shot ID."""
    seed = _int(effective, "PriorTilt effective seed", low=0, high=_INT64_MAX)
    shot = _int(shot_id, "global shot ID", low=0, high=_INT64_MAX)
    return _seed_digest(_DOMAIN + b"/shot\0" + seed.to_bytes(8, "little") + shot.to_bytes(8, "little"))


def _schedule(value: object) -> dict:
    settings = _mapping(value, "PriorTilt schedule", required=("ends", "phases"))
    ends = tuple(
        _int(boundary, "PriorTilt schedule end", high=_INT64_MAX)
        for boundary in _sequence(settings["ends"], "PriorTilt schedule ends", empty=True)
    )
    if any(right <= left for left, right in pairwise(ends)):
        raise ValueError("PriorTilt schedule ends must be strictly increasing")
    phases = _sequence(settings["phases"], "PriorTilt schedule phases")
    if len(phases) != len(ends) + 1:
        raise ValueError("PriorTilt schedule requires one more phase than end boundaries")
    normalized = []
    for phase in phases:
        values = _sequence(phase, "PriorTilt schedule phase")
        if len(values) != len(_PHASE_KEYS):
            raise ValueError("PriorTilt schedule phase requires four coefficients")
        priority, positive, negative, threshold = (
            _number(item, f"PriorTilt schedule {name}")
            for name, item in zip(_PHASE_KEYS, values, strict=True)
        )
        if not 0.0 <= priority <= 1.0:
            raise ValueError("PriorTilt schedule prob_positive must be in [0, 1]")
        if positive < 0.0 or negative < 0.0:
            raise ValueError("PriorTilt schedule pos_coef and neg_coef magnitudes must be nonnegative")
        normalized.append((priority, positive, negative, threshold))
    return {"ends": ends, "phases": tuple(normalized)}


def _settings(parameters: Mapping[str, object]) -> dict:
    checked = _mapping(parameters, "PriorTilt parameters", optional=tuple(_DEFAULTS))
    settings = {**_DEFAULTS, **checked}
    for name, minimum in (("initial_iters", 0), ("round_len", 1), ("max_rounds", 0)):
        settings[name] = _int(settings[name], f"PriorTilt {name}", low=minimum, high=sys.maxsize)
    if settings["initial_iters"] + settings["round_len"] * settings["max_rounds"] > sys.maxsize:
        raise ValueError("PriorTilt total iteration budget exceeds native bounds")
    if settings["precision"] != "float64":
        raise ValueError("PriorTilt precision must be float64")
    settings["seed"] = _int(settings["seed"], "PriorTilt seed", low=0, high=_UINT64_MAX)
    settings["schedule"] = _schedule(settings["schedule"])
    return settings


def resolve_priortilt(
    parameters: Mapping[str, object],
    point: DecoderPointContext | None,
    randomness: Mapping[str, object] | None,
) -> tuple[dict, RngIdentity]:
    """Resolve native defaults, a uniform or phased schedule, and the stream identity."""
    if point is None:
        raise ValueError("PriorTilt needs a point context with a sample_set_id")
    options = _mapping(
        {} if randomness is None else randomness,
        "PriorTilt randomness",
        optional=("policy", "rng_stream_id"),
    )
    if options.get("policy", _POLICY) != _POLICY:
        raise ValueError(f"PriorTilt randomness requires policy {_POLICY}")
    stream = options.get("rng_stream_id", "priortilt")
    settings = _settings(parameters)
    requested = settings["seed"]
    effective = derive_priortilt_seed(requested, point.sample_set_id, stream)
    settings["seed"] = effective
    return settings, RngIdentity(_POLICY, stream, requested, effective, _NATIVE_RNG)


def _case(view: PreparedView, resolved: ResolvedDecoderSpec):
    model = view.matrix_model
    if model is None:
        raise ValueError("PriorTilt requires a prepared DEM matrix model")
    if model.spec != DemMatrixSpec() or (
        resolved.preprocessing is not None and resolved.preprocessing != model.spec
    ):
        raise ValueError("PriorTilt requires raw exact joint-support DEM matrices")
    if max(model.num_detectors, model.num_mechanisms, model.H.nnz) >= _NATIVE_GRAPH_LIMIT:
        raise ValueError(f"PriorTilt model {model.model_hash} exceeds native graph dimensions")
    if model.num_mechanisms:
        priors = model.priors
        least, greatest = float(priors.min()), float(priors.max())
        if not 0.0 < least <= greatest < 0.5 or not math.isfinite((1.0 - least) / least):
            raise ValueError(
                f"PriorTilt model {model.model_hash} prior range [{least}, {greatest}] "
                "requires finite probabilities in (0, 0.5) with finite native log odds"
            )
    if resolved.parameters.keys() != _DEFAULTS.keys():
        raise ValueError("PriorTilt requires fully resolved parameters")
    settings = _settings(resolved.parameters)
    rng = resolved.randomness
    if (
        resolved.sample_set_id is None or rng.policy != _POLICY or rng.native_version != _NATIVE_RNG
        or rng.rng_stream_id is None or rng.requested_seed is None
        or settings["seed"] != rng.effective_seed or settings["seed"] > _INT64_MAX
    ):
        raise ValueError("PriorTilt requires the resolved global-shot RNG identity")
    if max(1, settings["max_rounds"]) * model.num_mechanisms > _UINT64_MAX:
        raise ValueError("PriorTilt offset statistics exceed native bounds")
    fields = {field.name: field for field in METADATA.fields}
    names = METADATA.names if resolved.metadata is None else resolved.metadata
    if set(names) - fields.keys():
        raise ValueError("PriorTilt requested unsupported metadata")
    return model, settings, MetadataSchema(tuple(fields[name] for name in names))


def _estimate(model, settings: Mapping, metadata: MetadataSchema) -> ResourceEstimate:
    checks, variables, observables = model.num_detectors, model.num_mechanisms, model.num_observables
    check_edges, observable_edges = model.H.nnz, model.O.nnz
    schedule = settings["schedule"]
    phases, ends = len(schedule["phases"]), len(schedule["ends"])
    # Rust u32 CSC/row topology, two F64 edge arrays and six F64 variable arrays.
    topology = 4 * (variables + checks + 2 + 2 * check_edges)
    workspace = 16 * check_edges + 49 * variables + checks + 32 * phases + 8 * ends
    # The scorer retains two CSC matrices and the original float64 prior log odds.
    scorer = 16 * (variables + 1) + 9 * (check_edges + observable_edges) + 8 * variables
    retained = topology + workspace + scorer + 64 * 1024
    # Allow simultaneous SciPy index copies, boxed Python lists and Rust usize vectors.
    conversion = 128 * (check_edges + variables + 1) + 64 * (observable_edges + checks + 1)
    conversion += 64 * phases + 8 * ends
    output = observables + 8 + metadata.bytes_per_shot
    # Score one selected native correction at a time, including its intp indices.
    scratch = 32 * variables + 6 * checks + 4 * observables + output + 64
    if max(retained + conversion, scratch) > sys.maxsize:
        raise ValueError("PriorTilt resource estimate exceeds native addressable size")
    return ResourceEstimate(retained, retained + conversion, output, scratch, "conservative", 1)


def estimate_priortilt(view: PreparedView, resolved: ResolvedDecoderSpec) -> ResourceEstimate:
    """Validate native capabilities and estimate allocations without entering native code."""
    return _estimate(*_case(view, resolved))


class PriorTiltMatrixAdapter:
    """One worker-local native decoder with absolute-shot reseeding and scalar scoring."""

    def __init__(
        self, view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext
    ) -> None:
        model, settings, schema = _case(view, resolved)
        estimate = _estimate(model, settings, schema)
        cap = resources.max_workspace_bytes
        if cap is not None and estimate.retained_bytes > cap:
            raise ValueError(
                f"PriorTilt estimated retained workspace {estimate.retained_bytes} exceeds "
                f"the admitted workspace {cap}"
            )
        from priortilt_rs import PriorTiltDecoder

        self._model = model
        self._sample_set_id = resolved.sample_set_id
        self._randomness = resolved.randomness
        self._effective_seed = settings["seed"]
        self._max_rounds = settings["max_rounds"]
        self._max_iterations = (
            settings["initial_iters"] + settings["round_len"] * self._max_rounds
        )
        self._scorer = MatrixCorrectionScorer(model)
        self._descriptor = DecoderDescriptorV2(
            matrix_correction_weight(model.model_hash),
            schema,
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=tuple((role, name) for role, name in _ROLES if name in schema.names),
            iteration_units=tuple((name, unit) for name, unit in _UNITS if name in schema.names),
        )
        schedule = settings["schedule"]
        first = dict(zip(_PHASE_KEYS, schedule["phases"][0], strict=True))
        self._native = PriorTiltDecoder(
            self._scorer.checks,
            np.ascontiguousarray(model.priors, dtype=np.float64),
            initial_iters=settings["initial_iters"],
            round_len=settings["round_len"],
            max_rounds=self._max_rounds,
            seed=self._effective_seed,
            **first,
        )
        phases = np.asarray(schedule["phases"], dtype=np.float64)
        self._native.set_round_schedule(
            np.asarray(schedule["ends"], dtype=np.int64),
            *(np.ascontiguousarray(column) for column in phases.T),
        )
        if (self._native.check_count, self._native.bit_count) != (
            model.num_detectors, model.num_mechanisms,
        ):
            raise RuntimeError("PriorTilt native graph dimensions differ from the prepared model")

    @property
    def descriptor(self) -> DecoderDescriptorV2:
        return self._descriptor

    @property
    def weight_artifact(self) -> dict:
        return self._model.manifest()

    def decode_batch(self, detectors: np.ndarray, context: DecodeContext) -> DecoderBatch:
        if not isinstance(context, DecodeContext):
            raise TypeError("PriorTilt requires a DecodeContext")
        if (
            context.sample_set_id != self._sample_set_id or context.randomness != self._randomness
        ):
            raise ValueError("PriorTilt decode context differs from the resolved sample/RNG identity")
        syndromes = validate_detector_batch(detectors, self._model.num_detectors, context=context)
        result = np.empty((len(syndromes), self._model.num_observables), dtype=np.bool_)
        weights = np.empty(len(syndromes), dtype=np.float64)
        metadata = {
            field.name: np.empty(len(syndromes), dtype=field.dtype)
            for field in self.descriptor.metadata_schema.fields
        }
        for row, (syndrome, shot_id) in enumerate(zip(syndromes, context.shot_ids, strict=True)):
            single = syndrome.astype(np.uint8)
            # These native statistics are cumulative and independent of decoding.
            self._native.reset_offset_statistics()
            self._native.seed = derive_priortilt_shot_seed(self._effective_seed, int(shot_id))
            correction = self._native.decode(single)
            iterations, rounds, converged = (
                self._native.iterations, self._native.rounds, self._native.converge,
            )
            if not (
                type(iterations) is int and 0 <= iterations <= self._max_iterations
                and type(rounds) is int and 0 <= rounds <= self._max_rounds
                and type(converged) is bool
            ):
                raise RuntimeError("PriorTilt returned invalid native counters or convergence")
            result[row], weights[row], consistent = self._scorer.dense(correction, syndrome)
            values = {
                ITERATIONS: iterations, ROUNDS: rounds, NATIVE_CONVERGED: converged,
                CONSISTENT: consistent,
            }
            for name, column in metadata.items():
                column[row] = values[name]
        return DecoderBatch(result, weights, metadata)


def create_priortilt(
    view: PreparedView, resolved: ResolvedDecoderSpec, resources: ResourceContext | None
) -> PriorTiltMatrixAdapter:
    """Compile the audited F64 native class with the exact resolved settings."""
    return PriorTiltMatrixAdapter(view, resolved, resources or ResourceContext())
