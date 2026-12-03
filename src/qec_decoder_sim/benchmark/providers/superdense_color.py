"""Pinned superdense planar color Z-memory circuit provider."""

from __future__ import annotations

import hashlib
from importlib.resources import files

from ..config import CircuitSpec
from . import CircuitArtifact, DetectorInfo, ObservableInfo

_PROVIDER = "builtin.superdense_color_memory"
_REPOSITORY = "https://github.com/quantumlib/chromobius"
_COMMIT = "c407dd3c8cbac1ace62dcf39d42b7df364461673"
_NOISE_PROFILE = "chromobius.uniform_depolarizing.v1"
_COLORS = ("red", "green", "blue")


def build(spec: CircuitSpec) -> CircuitArtifact:
    """Build the pinned CX circuit with the upstream uniform moment noise."""
    if spec.provider != _PROVIDER:
        raise ValueError(f"Invalid superdense color provider {spec.provider!r}")
    if (
        spec.parameters.get("memory_basis", "Z") != "Z"
        or spec.parameters.get("noise_profile", _NOISE_PROFILE) != _NOISE_PROFILE
        or spec.parameters.get("convert_to_cz", False) is not False
    ):
        raise ValueError("Superdense color supports Z memory and pinned uniform CX noise")
    distance = spec.distance

    from . import _color_vendor
    from ._color_vendor._superdense_planar_color_code_circuits import (
        make_superdense_color_code_circuit,
    )
    from ._color_vendor.gen import NoiseModel

    ideal = make_superdense_color_code_circuit(
        base_data_width=distance, basis="Z", rounds=spec.rounds
    )
    circuit = NoiseModel.uniform_depolarizing(spec.p).noisy_circuit(ideal)
    coordinates = circuit.get_detector_coordinates()
    detectors = tuple(
        _detector_info(tuple(coordinates[detector_id]), spec.rounds)
        for detector_id in range(circuit.num_detectors)
    )
    if circuit.num_observables != 1:
        raise ValueError("Superdense color Z memory requires one tracked upstream observable")
    manifest = files(_color_vendor).joinpath("SOURCES.json").read_bytes()
    provenance = {
        "source_repository": _REPOSITORY,
        "source_commit": _COMMIT,
        "source_manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "source_manifest": "qec_decoder_sim.benchmark.providers._color_vendor/SOURCES.json",
        "source_license": "Apache-2.0",
        "source_license_resource": "qec_decoder_sim.benchmark.providers._color_vendor/LICENSE",
        "upstream_construction": "superdense_color_code_Z",
        "gate_schedule": "superdense_cx.v1",
        "noise_profile": _NOISE_PROFILE,
        "p": spec.p,
        "convert_to_cz": False,
        "round_semantics": "first round, repeated middle rounds, and time-reversed final round",
        "detector_labels": "times 0 and rounds are Z boundaries; tags 0-2 X and 3-5 Z",
    }
    return CircuitArtifact(
        spec,
        str(circuit),
        detectors,
        (ObservableInfo(basis="Z", logical_id="superdense_color_code_Z:L0"),),
        provenance,
    )


def _detector_info(coordinates: tuple[float, ...], rounds: int) -> DetectorInfo:
    if len(coordinates) != 4:
        raise ValueError(f"Superdense detector must have four coordinates, got {coordinates!r}")
    x, y, time, tag = coordinates
    if tag not in range(6) or time not in range(rounds + 1):
        raise ValueError(f"Invalid superdense detector time or basis/color tag {coordinates!r}")
    basis = "X" if tag < 3 else "Z"
    boundary = {0: "initial", rounds: "final"}.get(int(time), "bulk")
    if basis == "X" and boundary != "bulk":
        raise ValueError(f"Superdense Z memory boundary must contain Z detectors: {coordinates!r}")
    return DetectorInfo(
        basis=basis,
        check_id=f"{basis}:{x:g},{y:g}",
        round=int(time),
        boundary=boundary,
        coordinates=coordinates,
        color=_COLORS[int(tag) % 3],
    )
