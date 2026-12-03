"""Pinned Gong bivariate bicycle Z-memory circuits and detector semantics."""

from __future__ import annotations

import hashlib
from pathlib import Path

import stim

from ...circuits import _bbcode_circuit_builder as builder
from ...codes import code_factory, gf2
from ..config import BB_PROVIDER, CircuitSpec
from . import CircuitArtifact, DetectorInfo, ObservableInfo

GONG_SOURCE = "05d6b1f478f2b044effdc7477278647dfb99db07"


def _code_spec(spec: CircuitSpec) -> code_factory.BBCodeSpec:
    if spec.provider != BB_PROVIDER:
        raise ValueError("The Gong BB provider requires a Gong BB circuit spec")
    return code_factory.BBCodeSpec(spec.n // 12, 6, (3,), (1, 2), (1, 2), (3,))


def build(spec: CircuitSpec) -> CircuitArtifact:
    """Construct the full physical memory with both check sectors."""
    code = _code_spec(spec)
    n = spec.n
    half = n // 2
    circuit = builder.build_bb_ibm_noisy_stim_circuit(
        code, num_rounds=spec.rounds, basis="z", use_both=True, hzh=False, p=spec.p
    ).circuit

    blocks = [("Z", 0, "initial")]
    for round_index in range(1, spec.rounds):
        blocks.extend((("Z", round_index, "bulk"), ("X", round_index, "bulk")))
    blocks.append(("Z", spec.rounds, "final"))
    coordinates = circuit.get_detector_coordinates()
    if circuit.num_detectors != half * len(blocks):
        raise ValueError("Gong detector count differs from its extraction schedule")
    detectors = []
    for block, (basis, time, boundary) in enumerate(blocks):
        for check_index in range(half):
            coord = tuple(coordinates[half * block + check_index])
            ancilla = check_index + (3 * half if basis == "Z" else 0)
            if len(coord) != 3 or coord[:2] != (ancilla, time):
                raise ValueError("Gong detector annotations differ from the extraction schedule")
            detectors.append(DetectorInfo(basis, f"{basis}{check_index}", time, boundary, coord))

    # Each logical observable references the final n readouts in data-register order.
    observables = []
    for instruction in circuit:
        if not isinstance(instruction, stim.CircuitInstruction) or (
            instruction.name != "OBSERVABLE_INCLUDE"
        ):
            continue
        logical_id = int(instruction.gate_args_copy()[0])
        targets = instruction.targets_copy()
        if not all(target.is_measurement_record_target for target in targets):
            raise ValueError("Gong observables require measurement-record targets")
        support = tuple(target.value + n for target in targets)
        if logical_id != len(observables) or not support or any(not 0 <= q < n for q in support):
            raise ValueError("Gong observable must refer to the ordered final data readout")
        observables.append(ObservableInfo("Z", f"L{logical_id}", support))
    if len(observables) != spec.k:
        raise ValueError("Gong observable count differs from the registered logical dimension")

    provenance = {
        "repository": "gongaa/SlidingWindowDecoder",
        "source_commit": GONG_SOURCE,
        "source_sha256": {
            "src/build_circuit.py": "ba0e867dd6d59035fc41fc2e35b5158a69001c3616e4b62d8f86c4a5abacdb74",
            "src/codes_q.py": "7b201d6fb3d7337105406bf436f340bbf321b86d40d8341627121fa1fbf82166",
        },
        "source_license": "MIT",
        "license_notice": "qec_decoder_sim.benchmark.providers/GONG_LICENSE.txt",
        "local_modules_sha256": {
            __name__: hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            **{
                module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
                for module in (builder, code_factory, gf2)
            },
        },
        "recipe": {
            "l": code.l,
            "m": code.m,
            "ordered_a_blocks": ("x^3", "y", "y^2"),
            "ordered_b_blocks": ("y^3", "x", "x^2"),
            "noise_profile": spec.parameters["noise_profile"],
            "memory_basis": "Z",
            "hzh": False,
            "boundary": "first_encoding_extraction_included_then_ideal_data_readout",
            "view_policy": "annotation_projection_preserve_repeats.v1",
        },
    }
    return CircuitArtifact(spec, str(circuit), tuple(detectors), tuple(observables), provenance)
