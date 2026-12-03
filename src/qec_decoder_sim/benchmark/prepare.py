"""Prepare serialized sampling and decoder artifacts for a physical point."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

import stim

from .config import PhysicalPoint
from .dem import strict_dem
from .models import PreparedView
from .providers.stim_surface import detector_bases, generate_circuit, z_only_view


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PreparedPoint:
    """One full physical model and fixed views, suitable for worker transfer."""

    point: PhysicalPoint
    circuit: str
    z_circuit: str
    views: Mapping[str, PreparedView]
    sample_model_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "views", MappingProxyType(dict(self.views)))

    def __reduce__(self) -> tuple:
        return type(self), (
            self.point,
            self.circuit,
            self.z_circuit,
            dict(self.views),
            self.sample_model_hash,
        )

    def artifact_text(self) -> dict[str, str]:
        artifacts = {"circuit.stim": self.circuit, "z_circuit.stim": self.z_circuit}
        for mode, view in self.views.items():
            artifacts[f"{mode}.raw.dem"] = view.raw_dem
            artifacts[f"{mode}.decomposed.dem"] = view.decomposed_dem
            artifacts[f"{mode}.detector_map.json"] = json.dumps(view.detector_map)
        return artifacts

    def artifact_hashes(self) -> dict[str, str]:
        return {name: _sha256(text) for name, text in self.artifact_text().items()}


def _prepare_view(mode: str, circuit: stim.Circuit, detector_map: tuple[int, ...]) -> PreparedView:
    raw = str(strict_dem(circuit, decompose_errors=False))
    decomposed = str(strict_dem(circuit, decompose_errors=True))
    identity = json.dumps(
        ["stim-dem-view/v1", mode, detector_map, _sha256(raw), _sha256(decomposed)]
    )
    return PreparedView(
        mode,
        circuit.num_detectors,
        circuit.num_observables,
        detector_map,
        raw,
        decomposed,
        _sha256(identity),
    )


def prepare_point(point: PhysicalPoint) -> PreparedPoint:
    """Generate the full circuit and strict raw/decomposed DEMs for both views."""
    circuit = generate_circuit(point)
    z_circuit, z_detector_map = z_only_view(circuit, detector_bases(circuit))
    xyz = _prepare_view("xyz", circuit, tuple(range(circuit.num_detectors)))
    z_only = _prepare_view("z_only", z_circuit, z_detector_map)
    circuit_text = str(circuit)
    model_identity = json.dumps(
        ["stim-dem-sampling/v1", point.id, _sha256(circuit_text), _sha256(xyz.raw_dem)]
    )
    return PreparedPoint(
        point,
        circuit_text,
        str(z_circuit),
        {"xyz": xyz, "z_only": z_only},
        _sha256(model_identity),
    )
