"""Independent circuit construction and semantic annotation contracts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from importlib import import_module
from typing import Any, Protocol

import stim

from ..config import (
    BB_PROVIDER,
    COLOR_PROVIDER,
    PAPER_PROVIDER,
    CircuitSpec,
    PhysicalPoint,
    _freeze,
    _plain,
)

_PROVIDERS = {
    COLOR_PROVIDER: ".superdense_color",
    BB_PROVIDER: ".gong_bb",
    PAPER_PROVIDER: ".relay_paper",
}


@dataclass(frozen=True, slots=True)
class DetectorInfo:
    basis: str
    check_id: str
    round: int
    boundary: str
    coordinates: tuple[float, ...] = ()
    color: str | None = None

    def __post_init__(self) -> None:
        if self.basis not in ("X", "Z") or not self.check_id:
            raise ValueError("Every detector requires a semantic X/Z basis and check identity")
        object.__setattr__(self, "coordinates", tuple(self.coordinates))


@dataclass(frozen=True, slots=True)
class ObservableInfo:
    basis: str
    logical_id: str
    support: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.basis not in ("X", "Z") or not self.logical_id:
            raise ValueError("Every observable requires a logical basis and identity")
        object.__setattr__(self, "support", tuple(self.support))


@dataclass(frozen=True, slots=True)
class CircuitArtifact:
    """Immutable physical circuit text and ordered detector/observable tables."""

    spec: CircuitSpec | PhysicalPoint
    circuit: str
    detectors: tuple[DetectorInfo, ...]
    observables: tuple[ObservableInfo, ...]
    provenance: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "detectors", tuple(self.detectors))
        object.__setattr__(self, "observables", tuple(self.observables))
        object.__setattr__(self, "provenance", _freeze(self.provenance, "provenance"))
        parsed = self.to_stim()
        if parsed.num_detectors != len(self.detectors) or parsed.num_observables != len(
            self.observables
        ):
            raise ValueError("Provider detector and observable tables must match the circuit")
        if isinstance(self.spec, CircuitSpec) and parsed.num_observables != self.spec.k:
            raise ValueError("Circuit observable count differs from the registered logical count")
        if any(not isinstance(item, DetectorInfo) for item in self.detectors):
            raise TypeError("Expected DetectorInfo records")
        if any(not isinstance(item, ObservableInfo) for item in self.observables):
            raise TypeError("Expected ObservableInfo records")
        if len({item.logical_id for item in self.observables}) != len(self.observables):
            raise ValueError("Observable identities must be distinct")

    def to_stim(self) -> stim.Circuit:
        """Return a separately owned Stim circuit."""
        return stim.Circuit(self.circuit)

    def metadata(self) -> dict[str, Any]:
        return {
            "spec": self.spec.to_dict(),
            "provenance": _plain(self.provenance),
            "detectors": [
                {"detector_id": index, **asdict(item)} for index, item in enumerate(self.detectors)
            ],
            "observables": [
                {"observable_id": index, **asdict(item)}
                for index, item in enumerate(self.observables)
            ],
        }


class CircuitProvider(Protocol):
    def __call__(self, spec: CircuitSpec) -> CircuitArtifact: ...


def build_circuit(spec: CircuitSpec | PhysicalPoint) -> CircuitArtifact:
    """Construct physical circuit artifacts without selecting a decoder."""
    if isinstance(spec, PhysicalPoint):
        from .stim_surface import detector_bases, generate_circuit

        circuit = generate_circuit(spec)
        coordinates = circuit.get_detector_coordinates()
        detectors = tuple(
            DetectorInfo(
                basis,
                f"{basis}:{x:g},{y:g}",
                int(t),
                "initial" if t == 0 else "final" if t == spec.rounds else "bulk",
                (x, y, t),
            )
            for index, basis in enumerate(detector_bases(circuit))
            for x, y, t in (coordinates[index],)
        )
        return CircuitArtifact(
            spec,
            str(circuit),
            detectors,
            (ObservableInfo("Z", "surface-logical-z:0"),),
            {"provider": "stim.surface_code.rotated_memory_z", "stim_version": stim.__version__},
        )
    provider: CircuitProvider = import_module(_PROVIDERS[spec.provider], __name__).build
    artifact = provider(spec)
    if artifact.spec != spec:
        raise ValueError("Provider returned an artifact for a different physical spec")
    return artifact
