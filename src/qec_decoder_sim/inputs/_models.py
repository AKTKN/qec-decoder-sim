"""Owned source requests and immutable prepared Stim payloads."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal

import stim

_SCHEMA_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}")
CHROMOBIUS_COORDINATES = "chromobius-color-basis-coordinate-3/v1"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _checked_json_object(data: Mapping | None, name: str) -> bytes:
    if data is None:
        return b"{}"
    if not isinstance(data, Mapping) or any(type(key) is not str for key in data):
        raise ValueError(f"{name} must be a mapping with string keys")
    return _json(dict(data))


def _text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty text")


@dataclass(frozen=True, slots=True, init=False)
class SourceSpec:
    """A single builtin point, catalog request, or portable catalog lock."""

    kind: Literal["builtin", "catalog", "portable_bundle"]
    provider: str | None
    provider_version: int | None
    recipe: str | None
    snapshot: str | Path | None
    lock: Path | None
    lock_sha256: str | None
    _parameters_json: bytes = field(repr=False)

    def __init__(
        self,
        kind: Literal["builtin", "catalog", "portable_bundle"],
        *,
        provider: str | None = None,
        provider_version: int | None = None,
        recipe: str | None = None,
        snapshot: str | Path | None = None,
        lock: str | Path | None = None,
        lock_sha256: str | None = None,
        parameters: Mapping | None = None,
    ) -> None:
        if kind == "builtin":
            _text(provider, "builtin provider")
            if type(provider_version) is not int or provider_version < 1:
                raise ValueError("builtin provider_version must be a positive integer")
            if any(value is not None for value in (recipe, snapshot, lock, lock_sha256)):
                raise ValueError("builtin sources accept provider, provider_version and parameters")
        elif kind == "catalog":
            _text(recipe, "catalog recipe")
            if snapshot is not None and not isinstance(snapshot, Path):
                _text(snapshot, "catalog snapshot")
            if any(value is not None for value in (provider, provider_version, lock, lock_sha256)):
                raise ValueError("catalog sources accept recipe, snapshot and parameters")
        elif kind == "portable_bundle":
            if not isinstance(lock, Path):
                _text(lock, "portable catalog lock")
            if lock_sha256 is not None and (
                not isinstance(lock_sha256, str) or not _SHA256.fullmatch(lock_sha256)
            ):
                raise ValueError("lock_sha256 must be a lowercase SHA-256 digest")
            if any(value is not None for value in (provider, provider_version, recipe, snapshot)):
                raise ValueError("portable bundles accept lock and lock_sha256")
            if parameters is not None:
                raise ValueError("portable bundle parameters are fixed by its lock")
        else:
            raise ValueError(f"Unknown source kind {kind!r}")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "provider_version", provider_version)
        object.__setattr__(self, "recipe", recipe)
        object.__setattr__(self, "snapshot", snapshot)
        object.__setattr__(self, "lock", Path(lock) if lock is not None else None)
        object.__setattr__(self, "lock_sha256", lock_sha256)
        object.__setattr__(self, "_parameters_json", _checked_json_object(parameters, "parameters"))

    @property
    def parameters(self) -> dict:
        return json.loads(self._parameters_json)

    def to_dict(self) -> dict:
        if self.kind == "builtin":
            return {
                "kind": self.kind,
                "provider": self.provider,
                "provider_version": self.provider_version,
                "parameters": self.parameters,
            }
        if self.kind == "catalog":
            record = {"kind": self.kind, "recipe": self.recipe, "parameters": self.parameters}
            if self.snapshot is not None:
                record["snapshot"] = str(self.snapshot)
            return record
        record = {"kind": self.kind, "lock": str(self.lock)}
        if self.lock_sha256 is not None:
            record["lock_sha256"] = self.lock_sha256
        return record


@dataclass(frozen=True, slots=True)
class DetectorAnnotation:
    """Source-supplied semantics for one detector in input order."""

    detector_id: int
    basis: Literal["X", "Y", "Z"] | None = None
    check_id: str | None = None
    round: int | None = None
    boundary: str | None = None
    coordinates: tuple[float, ...] = ()
    color: str | None = None

    def __post_init__(self) -> None:
        if self.basis not in (None, "X", "Y", "Z"):
            raise ValueError(f"Unknown detector basis {self.basis!r}")
        coordinates = tuple(self.coordinates)
        if any(
            type(value) not in (int, float) or not math.isfinite(value) for value in coordinates
        ):
            raise ValueError("Detector coordinates must contain finite numbers")
        object.__setattr__(self, "coordinates", coordinates)


@dataclass(frozen=True, slots=True)
class ObservableAnnotation:
    """Source-supplied semantics for one observable in input order."""

    observable_id: int
    basis: Literal["X", "Y", "Z"] | None = None
    label: str | None = None
    support: tuple[int, ...] | None = None

    def __post_init__(self) -> None:
        if self.basis not in (None, "X", "Y", "Z"):
            raise ValueError(f"Unknown observable basis {self.basis!r}")
        if self.support is not None:
            support = tuple(self.support)
            if any(type(index) is not int or index < 0 for index in support):
                raise ValueError("Observable support IDs must be nonnegative integers")
            object.__setattr__(self, "support", support)


def _annotations(
    record: dict,
    model: stim.Circuit | stim.DetectorErrorModel,
) -> tuple[tuple[DetectorAnnotation, ...], tuple[ObservableAnnotation, ...]]:
    raw_detectors = record.get("detectors")
    if raw_detectors is None:
        coordinates = model.get_detector_coordinates()
        detectors = tuple(
            DetectorAnnotation(i, coordinates=coordinates.get(i, ()))
            for i in range(model.num_detectors)
        )
    else:
        detectors = tuple(DetectorAnnotation(**item) for item in raw_detectors)
    raw_observables = record.get("observables")
    if raw_observables is None:
        observables = tuple(ObservableAnnotation(i) for i in range(model.num_observables))
    else:
        observables = tuple(ObservableAnnotation(**item) for item in raw_observables)
    if len(detectors) != model.num_detectors or any(
        type(item.detector_id) is not int or item.detector_id != i
        for i, item in enumerate(detectors)
    ):
        raise ValueError("Detector annotations must match the ordered payload detectors")
    if len(observables) != model.num_observables or any(
        type(item.observable_id) is not int or item.observable_id != i
        for i, item in enumerate(observables)
    ):
        raise ValueError("Observable annotations must match the ordered payload observables")
    return detectors, observables


@dataclass(frozen=True, slots=True, init=False)
class _PreparedInput:
    input_kind: ClassVar[str]
    payload: bytes = field(repr=False)
    source_id: str
    num_detectors: int
    num_observables: int
    code_k: int | None
    detector_annotations: tuple[DetectorAnnotation, ...] = field(repr=False)
    observable_annotations: tuple[ObservableAnnotation, ...] = field(repr=False)
    _record_json: bytes = field(repr=False)
    _payload_file: str = field(repr=False)
    _assets: tuple[tuple[str, bytes], ...] = field(repr=False)

    def __init__(
        self,
        payload: bytes | stim.Circuit | stim.DetectorErrorModel,
        *,
        record: Mapping | None = None,
        _payload_file: str | None = None,
        _assets: tuple[tuple[str, bytes], ...] = (),
    ) -> None:
        values = json.loads(_checked_json_object(record, "prepared input record"))
        stored_id = values.pop("source_id", None)
        if type(values.get("schema_version", _SCHEMA_VERSION)) is not int or (
            values.get("schema_version", _SCHEMA_VERSION) != _SCHEMA_VERSION
        ):
            raise ValueError("Unsupported prepared input schema version")
        if values.get("input_kind", self.input_kind) != self.input_kind:
            raise ValueError("Prepared input kind does not match its payload")
        payload_type = stim.Circuit if self.input_kind == "circuit" else stim.DetectorErrorModel
        if isinstance(payload, payload_type):
            payload = str(payload).encode()
        if type(payload) is not bytes:
            raise TypeError(f"Expected exact {self.input_kind} bytes or a matching Stim object")
        model = payload_type(payload.decode("utf-8"))
        dimensions = {
            "num_detectors": model.num_detectors,
            "num_observables": model.num_observables,
        }
        if isinstance(model, stim.Circuit):
            dimensions.update(num_qubits=model.num_qubits, num_measurements=model.num_measurements)
        elif any(name in values for name in ("num_qubits", "num_measurements")):
            raise ValueError("A DEM-only input has no qubit or measurement count")
        for key, actual in dimensions.items():
            if key in values and (type(values[key]) is not int or values[key] != actual):
                raise ValueError(f"Prepared input {key} differs from the payload")
        payload_hash = _digest(payload)
        if values.get("payload_sha256", payload_hash) != payload_hash:
            raise ValueError("Prepared input payload SHA-256 differs from its source record")
        code_k = values.get("code_k")
        if code_k is not None and (type(code_k) is not int or code_k < 0):
            raise ValueError("code_k must be a nonnegative integer or null")
        detectors, observables = _annotations(values, model)
        values.update(
            dimensions,
            schema_version=_SCHEMA_VERSION,
            input_kind=self.input_kind,
            payload_sha256=payload_hash,
            code_k=code_k,
            detectors=[asdict(item) for item in detectors],
            observables=[asdict(item) for item in observables],
        )
        values.setdefault("provenance", {})
        values.setdefault("parameters", {})
        if any(not isinstance(values[key], dict) for key in ("parameters", "provenance")):
            raise ValueError("Prepared input parameters and provenance must be JSON objects")
        record_json = _json(values)
        source_id = _digest(b"qec-decoder-sim/prepared-source/v1\0" + record_json)
        if stored_id is not None and stored_id != source_id:
            raise ValueError("Prepared input source identity does not match its content")
        object.__setattr__(self, "payload", payload)
        object.__setattr__(self, "source_id", source_id)
        object.__setattr__(self, "num_detectors", model.num_detectors)
        object.__setattr__(self, "num_observables", model.num_observables)
        object.__setattr__(self, "code_k", code_k)
        object.__setattr__(self, "detector_annotations", detectors)
        object.__setattr__(self, "observable_annotations", observables)
        object.__setattr__(self, "_record_json", record_json)
        filename = "circuit.stim" if self.input_kind == "circuit" else "model.dem"
        object.__setattr__(self, "_payload_file", _payload_file or filename)
        object.__setattr__(self, "_assets", tuple(sorted(_assets)))

    @property
    def record(self) -> dict:
        return {**json.loads(self._record_json), "source_id": self.source_id}

    @property
    def parameters(self) -> dict:
        return json.loads(self._record_json)["parameters"]

    @property
    def provenance(self) -> dict:
        return json.loads(self._record_json)["provenance"]


@dataclass(frozen=True, slots=True, init=False)
class PreparedCircuitInput(_PreparedInput):
    """Physical circuit text and independently retained source metadata."""

    input_kind: ClassVar[Literal["circuit"]] = "circuit"

    @property
    def num_measurements(self) -> int:
        return json.loads(self._record_json)["num_measurements"]

    @property
    def num_qubits(self) -> int:
        return json.loads(self._record_json)["num_qubits"]

    def to_stim(self) -> stim.Circuit:
        """Return a new mutable circuit from the exact prepared bytes."""
        return stim.Circuit(self.payload.decode("utf-8"))


@dataclass(frozen=True, slots=True, init=False)
class PreparedDemInput(_PreparedInput):
    """A statistical detector error model delivered without a circuit."""

    input_kind: ClassVar[Literal["dem"]] = "dem"

    def to_stim(self) -> stim.DetectorErrorModel:
        """Return a new mutable DEM from the exact prepared bytes."""
        return stim.DetectorErrorModel(self.payload.decode("utf-8"))


PreparedInput = PreparedCircuitInput | PreparedDemInput
