"""Protocol 2 shot context, resource contracts and scientific role bindings."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from numpy.typing import ArrayLike, NDArray

from ._parameters import _freeze
from ._types import DecoderBatch, DecoderDescriptor, _identity, _integer

_DIGEST = re.compile(r"[0-9a-fA-F]{64}")
_MERO_POLICY = "mero-global-shot-v1"
_ROLES = frozenset(("syndrome_consistent", "native_converged"))


def _check_sample_set(value: str) -> None:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError("sample_set_id must be a full hexadecimal SHA-256 digest")


def _seed(value: int, name: str) -> int:
    seed = _integer(value, name=name)
    if seed >= 2**64:
        raise ValueError(f"{name} must be an unsigned 64-bit integer")
    return seed


def _stream_bytes(value: str) -> bytes:
    if not isinstance(value, str):
        raise ValueError("rng_stream_id must be a nonempty UTF-8 string")
    try:
        result = value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("rng_stream_id must be valid UTF-8") from error
    if not 1 <= len(result) <= 4096:
        raise ValueError("rng_stream_id must contain between 1 and 4096 UTF-8 bytes")
    return result


def derive_mero_seed(requested_seed: int, sample_set_id: str, rng_stream_id: str) -> int:
    """Derive MERO's native seed for this sample set and explicitly named stream."""
    _check_sample_set(sample_set_id)
    seed = _seed(requested_seed, "requested_seed")
    stream = _stream_bytes(rng_stream_id)
    digest = hashlib.sha256(
        b"qec-decoder-sim/mero-global-shot-v1\0"
        + seed.to_bytes(8, "little")
        + bytes.fromhex(sample_set_id)
        + len(stream).to_bytes(8, "little")
        + stream
    ).digest()
    return int.from_bytes(digest[:8], "little")


@dataclass(frozen=True, slots=True)
class RngIdentity:
    """Versioned decoder randomness independent of process and execution topology."""

    policy: str
    rng_stream_id: str | None = None
    requested_seed: int | None = None
    effective_seed: int | None = None
    native_version: str | None = None

    def __post_init__(self) -> None:
        _identity(self.policy, "RNG policy")
        if self.rng_stream_id is not None:
            _stream_bytes(self.rng_stream_id)
        for name in ("requested_seed", "effective_seed"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _seed(value, name))
        if self.native_version is not None:
            _identity(self.native_version, "native_version")
        if self.policy == _MERO_POLICY and None in (
            self.rng_stream_id,
            self.requested_seed,
            self.effective_seed,
            self.native_version,
        ):
            raise ValueError(f"{_MERO_POLICY} requires stream, seed and native RNG identities")


@dataclass(frozen=True, slots=True, eq=False)
class DecodeContext:
    """Exact per-row global shot IDs. Evaluator truth stays outside this object."""

    sample_set_id: str
    shot_ids: NDArray[np.int64]
    randomness: RngIdentity

    def __post_init__(self) -> None:
        _check_sample_set(self.sample_set_id)
        ids = self.shot_ids
        if not isinstance(ids, np.ndarray) or ids.dtype != np.int64 or ids.ndim != 1:
            raise ValueError("shot_ids must be a one-dimensional signed int64 array")
        if np.any(ids < 0):
            raise ValueError("shot_ids must be nonnegative")
        if not isinstance(self.randomness, RngIdentity):
            raise TypeError("randomness must be an RngIdentity")
        object.__setattr__(self, "shot_ids", np.frombuffer(ids.tobytes(), dtype=np.int64))

    def __reduce__(self) -> tuple:
        return type(self), (self.sample_set_id, self.shot_ids, self.randomness)


def validate_detector_batch(
    detectors: ArrayLike, num_detectors: int, *, context: DecodeContext | None = None
) -> NDArray[np.bool_]:
    """Validate the dimensions and all values before converting binary integer input."""
    width = _integer(num_detectors, name="num_detectors")
    detectors = np.asarray(detectors)
    if detectors.ndim != 2 or detectors.shape[1] != width or detectors.dtype.kind not in "biu":
        raise ValueError(
            f"detectors must be a Boolean or binary integer array of shape (B, {width})"
        )
    if detectors.dtype != np.bool_ and np.any((detectors != 0) & (detectors != 1)):
        raise ValueError("detectors must contain only binary values")
    if context is not None:
        if not isinstance(context, DecodeContext):
            raise TypeError("context must be a DecodeContext")
        if len(context.shot_ids) != len(detectors):
            raise ValueError("shot_ids and detectors must have one entry per row")
    return np.ascontiguousarray(detectors, dtype=np.bool_)


@dataclass(frozen=True, slots=True)
class DecoderPointContext:
    """Input provenance available to a resolver before any shots are sampled."""

    sample_set_id: str
    source_id: str = ""
    point_id: str = ""
    view_id: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_sample_set(self.sample_set_id)
        for name in ("source_id", "point_id", "view_id"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"{name} must be a string")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("point parameters must be a mapping")
        object.__setattr__(self, "parameters", _freeze(self.parameters, "point parameters"))


@dataclass(frozen=True, slots=True)
class DecoderDescriptorV2(DecoderDescriptor):
    """A decoder descriptor with namespaced fields and scientific role bindings."""

    protocol_version: int = 2
    metadata_roles: tuple[tuple[str, str], ...] = ()
    iteration_units: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        DecoderDescriptor.__post_init__(self)
        if type(self.protocol_version) is not int or self.protocol_version != 2:
            raise ValueError("DecoderDescriptorV2 requires protocol 2")
        fields = {item.name: item for item in self.metadata_schema.fields}
        roles = tuple(tuple(pair) for pair in self.metadata_roles)
        if len({role for role, _ in roles}) != len(roles):
            raise ValueError("Each metadata role may only be bound once")
        for role, name in roles:
            item = fields.get(name)
            if role not in _ROLES or item is None or item.dtype != "bool" or item.trailing_shape:
                raise ValueError(f"{role} must bind a declared Boolean scalar field")
        units = tuple(tuple(pair) for pair in self.iteration_units)
        if len({name for name, _ in units}) != len(units):
            raise ValueError("Each iteration field may only declare one unit")
        for name, unit in units:
            item = fields.get(name)
            if (
                item is None
                or not isinstance(unit, str)
                or not unit
                or unit != item.unit
                or np.dtype(item.dtype).kind not in "iu"
                or item.trailing_shape
            ):
                raise ValueError(
                    f"Iteration unit for {name} must match its declared scalar counter"
                )
        object.__setattr__(self, "metadata_roles", roles)
        object.__setattr__(self, "iteration_units", units)


class DecoderV2(Protocol):
    """Reusable decoder that receives actual global shot IDs."""

    @property
    def descriptor(self) -> DecoderDescriptorV2: ...

    def decode_batch(
        self, detectors: NDArray[np.bool_], context: DecodeContext
    ) -> DecoderBatch: ...


@dataclass(frozen=True, slots=True)
class ImplementationDependency:
    """Distribution and loaded module whose contents participate in case identity."""

    distribution: str
    module: str

    def __post_init__(self) -> None:
        _identity(self.distribution, "distribution")
        _identity(self.module, "module")


@dataclass(frozen=True, slots=True)
class ResourceContext:
    """Operational limits supplied separately from scientific parameters."""

    max_workspace_bytes: int | None = None

    def __post_init__(self) -> None:
        if self.max_workspace_bytes is not None:
            value = _integer(self.max_workspace_bytes, name="max_workspace_bytes", minimum=1)
            object.__setattr__(self, "max_workspace_bytes", value)


@dataclass(frozen=True, slots=True)
class ResourceEstimate:
    """Owned allocations, conservative bounds or measured hints for one engine."""

    retained_bytes: int | None
    construction_peak_bytes: int | None
    output_bytes_per_shot: int | None
    temporary_bytes_per_shot: int | None
    kind: str
    threads: int = 1

    def __post_init__(self) -> None:
        if self.kind not in ("exact_owned", "conservative", "measured", "unavailable"):
            raise ValueError("Unknown resource estimate kind")
        for name in (
            "retained_bytes",
            "construction_peak_bytes",
            "output_bytes_per_shot",
            "temporary_bytes_per_shot",
        ):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _integer(value, name=name))
        threads = _integer(self.threads, name="threads", minimum=1)
        object.__setattr__(self, "threads", threads)
        if (
            self.retained_bytes is not None
            and self.construction_peak_bytes is not None
            and self.construction_peak_bytes < self.retained_bytes
        ):
            raise ValueError("construction peak must include the retained allocation")
