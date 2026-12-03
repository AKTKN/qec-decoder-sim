"""Immutable surface and BB144 Z-memory circuits from the Relay artifact."""

from __future__ import annotations

import hashlib

import stim

from ..config import PAPER_PROFILE, PAPER_PROVIDER, CircuitSpec
from . import CircuitArtifact, DetectorInfo, ObservableInfo
from .stim_surface import detector_bases

RELAY_SOURCE = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
_REPOSITORY = "https://github.com/trmue/relay"
_ARTIFACT_DIGESTS = {
    "surface": {
        0.001: "fe326f1a2851e80bc8c4ac82a8a5337303cfa7fb9c15078029b00d13d0fdb366",
        0.002: "88207443d9198b2066f54b110f04a51775950c7e9c443e50ac99ed33c7b670d5",
        0.003: "82922cb40e1b1cf979e3a764a073aa0717d327e546479852a01c145635e36170",
        0.004: "c027bb42824b0a0e6fc2f07f92ab8774744869f72e7f9621c90a66e09d4c7162",
        0.005: "cb54f9f4e09bb9278c8e134f5f374f16ec7f36d6e1e7d38a5d3a110103840807",
    },
    "bb144": {
        0.001: "97ed68e3859e10ebdfd0a13c5c6abd623084ee1bd11d88287af6a67abfdd24f2",
        0.002: "d935f128b5ea8d225f7ba523f7dab4561580e2cc6ab95942c6d15245892f5cde",
        0.003: "839d2fa8ce95c62e32e2d465fb646a835e184be6ceca6e4b32f046f5c506cd20",
        0.004: "a4ad4c07875ff213ce2cd6dc978f9460f10783225e449f17c9039df0f1972e53",
        0.005: "a75a7c020ccc28ea83549b1d742410d08d22e603b126700cea098dd5965a5a21",
    },
}
_ARTIFACT_DIMENSIONS = {
    # File bytes, physical qubits, full detectors.
    "surface": (35_776, 274, 1320),
    "bb144": (511_669, 288, 1728),
}


def build(spec: CircuitSpec) -> CircuitArtifact:
    """Read and validate a local copy of a registered publication circuit."""
    if spec.provider != PAPER_PROVIDER or spec.artifact_path is None:
        raise ValueError("Relay paper circuits require a resolved local artifact")
    family = spec.parameters["family"]
    sha256 = spec.parameters["sha256"]
    expected = _ARTIFACT_DIGESTS[family].get(spec.p)
    if expected is None or sha256 != expected:
        raise ValueError(f"Unregistered Relay paper circuit SHA-256 for {family} at p={spec.p:g}")
    size, qubits, detector_count = _ARTIFACT_DIMENSIONS[family]
    with spec.artifact_path.open("rb") as source:
        raw = source.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError(f"Relay paper circuit size or checksum mismatch: {spec.artifact_path}")

    text = raw.decode("ascii")
    circuit = stim.Circuit(text)
    if (circuit.num_qubits, circuit.num_detectors, circuit.num_observables) != (
        qubits,
        detector_count,
        spec.k,
    ):
        raise ValueError("Unexpected Relay paper circuit dimensions")
    if family == "surface":
        detectors = _surface_detectors(circuit, spec.rounds)
        source_path = (
            "tests/testdata/surface/circuit=rotated_surface_code_memory_Z,"
            f"distance=11,rounds=11,error_rate={spec.p:g},noise_model=uniform_circuit,basis=CX.stim"
        )
    else:
        detectors = _bb_detectors(circuit, spec.rounds)
        source_path = (
            "tests/testdata/bicycle_bivariate/circuit=bicycle_bivariate_144_12_12_memory_Z,"
            f"distance=12,rounds=12,error_rate={spec.p:g},noise_model=uniform_circuit,basis=CX,"
            "A=x^3+y+y^2,B=y^3+x+x^2.stim"
        )
    observables = _terminal_observables(circuit, spec.n, spec.k)
    return CircuitArtifact(
        spec,
        text,
        detectors,
        observables,
        {
            "source_repository": _REPOSITORY,
            "source_commit": RELAY_SOURCE,
            "source_path": source_path,
            "source_license": "Apache-2.0",
            "source_license_path": "LICENSE.txt",
            "artifact_sha256": sha256,
            "artifact_bytes": size,
            "noise_profile": PAPER_PROFILE,
            "gate_basis": "CX",
            "final_data_readout": "ideal Z measurement",
            "detector_basis_reference": "tests/testdata/utils.py::filter_detectors_by_basis",
        },
    )


def _surface_detectors(circuit: stim.Circuit, rounds: int) -> tuple[DetectorInfo, ...]:
    coordinates = circuit.get_detector_coordinates()
    records = []
    for index, basis in enumerate(detector_bases(circuit)):
        x, y, time = coordinates[index]
        boundary = "initial" if time == 0 else "final" if time == rounds else "bulk"
        records.append(
            DetectorInfo(basis, f"{basis}:{x:g},{y:g}", int(time), boundary, (x, y, time))
        )
    return tuple(records)


def _bb_detectors(circuit: stim.Circuit, rounds: int) -> tuple[DetectorInfo, ...]:
    coordinates = circuit.get_detector_coordinates()
    records = []
    for index in range(circuit.num_detectors):
        # The pinned author filter keeps the first 72-check group and every odd
        # group. The one-dimensional coordinate is the original source's slot.
        group, check = divmod(index, 72)
        basis = "Z" if group == 0 or group % 2 else "X"
        time = (group + 1) // 2
        boundary = "initial" if time == 0 else "final" if time == rounds else "bulk"
        records.append(DetectorInfo(basis, f"{basis}:{check}", time, boundary, coordinates[index]))
    return tuple(records)


def _terminal_observables(
    circuit: stim.Circuit, data_qubits: int, num_observables: int
) -> tuple[ObservableInfo, ...]:
    # The checksum-pinned sources define each logical by record offsets into
    # their last ideal M instruction. Keep the author's logical index and qubits.
    instructions = list(circuit.flattened())
    last_m = next(
        index for index in reversed(range(len(instructions))) if instructions[index].name == "M"
    )
    measurement = instructions[last_m]
    measured = tuple(target.value for target in measurement.targets_copy())
    if len(measured) != data_qubits or measurement.gate_args_copy():
        raise ValueError("Relay paper circuit must end with ideal data-qubit measurements")
    observables = []
    for include in instructions[last_m + 1 :]:
        if include.name != "OBSERVABLE_INCLUDE":
            continue
        (logical_id,) = include.gate_args_copy()
        records = include.targets_copy()
        if any(
            not record.is_measurement_record_target or not -data_qubits <= record.value < 0
            for record in records
        ):
            raise ValueError("Relay paper observable must refer to terminal data measurements")
        # Logical IDs are ordered by the source, independent of intervening DETECTORs.
        if logical_id != len(observables):
            raise ValueError("Unexpected Relay paper observable ordering")
        support = tuple(sorted(measured[record.value] for record in records))
        observables.append(ObservableInfo("Z", f"L{int(logical_id)}", support))
    if len(observables) != num_observables:
        raise ValueError("Unexpected Relay paper terminal logical count")
    return tuple(observables)
