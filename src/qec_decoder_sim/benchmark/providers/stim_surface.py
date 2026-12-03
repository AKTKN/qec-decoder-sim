"""The Stim rotated Z-memory circuit and its X/Z detector bases."""

from __future__ import annotations

from typing import Literal

import stim

from ..config import NOISE_KNOBS, PhysicalPoint

STIM_TASK = "surface_code:rotated_memory_z"
DetectorBasis = Literal["X", "Z"]


def generate_circuit(point: PhysicalPoint) -> stim.Circuit:
    """Generate a rotated Z memory with the four resolved Stim noise knobs."""
    if set(point.noise) != set(NOISE_KNOBS):
        raise ValueError(
            f"Stim circuit requires exactly these noise knobs: {', '.join(NOISE_KNOBS)}"
        )
    return stim.Circuit.generated(
        STIM_TASK, distance=point.distance, rounds=point.rounds, **point.noise
    )


def detector_bases(circuit: stim.Circuit) -> tuple[DetectorBasis, ...]:
    """Classify each detector by its noiseless detecting regions on data qubits."""
    flat = circuit.flattened()
    terminal_measurement = next(
        (instruction for instruction in reversed(flat) if instruction.name == "M"), None
    )
    if terminal_measurement is None:
        raise ValueError("rotated Z memory has no terminal data measurement")
    data_qubits = [target.value for target in terminal_measurement.targets_copy()]
    regions = circuit.without_noise().detecting_regions(targets=["D"])
    bases: list[DetectorBasis] = []
    for index in range(circuit.num_detectors):
        detector = stim.target_relative_detector_id(index)
        frames = regions.get(detector, {})
        paulis = {pauli[qubit] for pauli in frames.values() for qubit in data_qubits}
        paulis.discard(0)  # Identity on a data qubit carries no basis information.
        if paulis == {1}:
            bases.append("X")
        elif paulis == {3}:
            bases.append("Z")
        else:
            raise ValueError(f"{detector} has empty or mixed X/Z support on data qubits")
    return tuple(bases)


def z_only_view(
    circuit: stim.Circuit, bases: tuple[DetectorBasis, ...]
) -> tuple[stim.Circuit, tuple[int, ...]]:
    """Keep Z detector annotations and map each retained ID to its full-circuit ID."""
    if len(bases) != circuit.num_detectors or any(basis not in ("X", "Z") for basis in bases):
        raise ValueError("exactly one X or Z basis is required per detector")
    result = stim.Circuit()
    detector_map = []
    full_id = 0
    for instruction in circuit.flattened():
        if instruction.name == "DETECTOR":
            basis = bases[full_id]
            if basis == "Z":
                detector_map.append(full_id)
            full_id += 1
            if basis == "X":
                continue
        result.append(instruction)
    return result, tuple(detector_map)
