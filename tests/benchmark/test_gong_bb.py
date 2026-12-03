"""Gong source equivalence and K=12 detector-view contracts."""

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark import (
    CircuitSpec,
    DecoderSpec,
    ViewSpec,
    build_circuit,
    compile_decoder,
    decoder_requirements,
    prepare_circuit,
)
from qec_decoder_sim.benchmark.config import BB_PROVIDER
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.providers.gong_bb import GONG_SOURCE, _code_spec
from qec_decoder_sim.codes import code_factory, gf2

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = json.loads(
    (
        ROOT
        / "docs/development/code_family_extension/evidence/bb/normalized_gong_circuit_sha256.json"
    ).read_text(encoding="utf-8")
)
DISTANCE = {72: 6, 144: 12}
VIEWS = (ViewSpec("xyz"), ViewSpec("z_only"))

# The checks, observable order and individual A/B shift blocks were hashed
# from the pinned upstream constructors, in row-major uint8 representation.
ALGEBRA_REFERENCE = {
    72: (
        "7ab0973bfd02e399d69728d26e67dbfa0e95bbc6ad2c5cf8bf309d667244a5a8",
        "267f345c09710ec0cfad1e49e0786b2636ab052fbfb660e5a76ae9919ba22614",
        "842be1023c015878069483edf7ba2834786d94cf3168968c4c701d228ca50aaa",
        "1a064c87149b41147ece529b00a0a46f671a2d9060abfc6bef7bdb5ce8eb3ee2",
        "6aca3be439541c17b9c773c26d66b744549111a59932d7518f0154737cb7aa78",
        "a3274ab3070250c4c840f7f1c26949ccb64267b702a7db595e3d6868d8857833",
        "fd1f751fa059550d70be1441b845df7c3a11d07725796006e2eeb29c03004c97",
        "bf36ce9dd11e83ea127396f531610ee38a89a424bbd009b5861c574d7f15ccee",
        "df21c1b50f9e935fdd72303f3ee0792640d0a9d4b95291fa687923801feef0b7",
        "d76a9ac0a25950d4c9bda1c88e6d9074815740a54984cc79a65ed719570daf70",
    ),
    144: (
        "195d5586a406f0194b89649b6a2499ec2b481edb81c91293daf1745d8b806641",
        "72dc3b9cefec7d45c99325c8f8d0787174e3cea207a41cd5b740a8b05f263918",
        "b0bb05805ccb41b0ae495d899a7ffdea43f5f5b8f00b318bf995dfbfca32415e",
        "0ee7c5e1c0a443b3696d52e5d52ffe7bd468b1ab33974ee94dbf60ae6e26257f",
        "29755bb7a0f98264245630a4cd64568f13b29e066b636533b7d62393a0c9b84e",
        "cbcbbd1a38537e1c74828e1a7f797304e210cfd4dd99b4bbd2a611f10984633a",
        "67fb0ffc8bde29e6bd2ca364eb109a11396a27fe448c2c3621610b9b0f83f581",
        "598846361a44eba9be286bcdf8d7acb390f3a26a79ee1c0a6b2d89c8779debdf",
        "6be3f9e3a484a35012abd0aab57d6c2409ee4e950b18a67fda7a44ef8f1ba868",
        "0f8b92e36b7b5a8cd82c5eb56ae83a4fee8a218d36a6575b4128819621784cdb",
    ),
}


def _spec(n, rounds, p):
    return CircuitSpec(BB_PROVIDER, {"code": f"bb{n}", "rounds": rounds, "p": p})


def _normalized_circuit_hash(circuit):
    # Keep measurement and observable record references in instruction order.
    result = stim.Circuit()
    for instruction in circuit.flattened():
        if instruction.name in {"QUBIT_COORDS", "SHIFT_COORDS"}:
            continue
        if instruction.name == "DETECTOR":
            result.append("DETECTOR", instruction.targets_copy())
        else:
            result.append(instruction)
    return hashlib.sha256(str(result).encode()).hexdigest()


@pytest.mark.parametrize("n", DISTANCE)
def test_ordered_blocks_checks_and_logical_basis_match_gong(n):
    spec = _spec(n, DISTANCE[n], 0.001)
    assert (spec.n, spec.k, spec.distance, spec.rounds) == (n, 12, DISTANCE[n], DISTANCE[n])
    block_code = code_factory.build_bb_block_code(_code_spec(spec))
    hx, hz = block_code.code.hx, block_code.code.hz
    lx, lz = block_code.code.logicals.lx, block_code.code.logicals.lz
    assert gf2.rank(hx) == gf2.rank(hz) == n // 2 - 6
    assert not ((hx @ hz.T) % 2).any()
    assert not ((hz @ lx.T) % 2).any()
    assert not ((hx @ lz.T) % 2).any()
    assert lx.shape == lz.shape == (12, n)
    assert gf2.rank((lx @ lz.T) % 2) == 12
    ordered = [block.toarray() for block in (*block_code.a_blocks, *block_code.b_blocks)]
    actual = tuple(
        hashlib.sha256(np.ascontiguousarray(matrix, dtype=np.uint8).tobytes()).hexdigest()
        for matrix in (hx, hz, lx, lz, *ordered)
    )
    assert actual == ALGEBRA_REFERENCE[n]
    artifact = build_circuit(spec)
    assert artifact.provenance["source_commit"] == GONG_SOURCE
    assert [item.logical_id for item in artifact.observables] == [f"L{i}" for i in range(12)]
    assert [item.support for item in artifact.observables] == [
        tuple(np.flatnonzero(row)) for row in lz
    ]


@pytest.mark.parametrize(
    ("n", "rounds", "p"),
    sorted(
        {
            (int(n), int(rounds), float(p))
            for n, rounds, p, _ in (key.split("/") for key in REFERENCE)
        }
    ),
)
def test_both_repeat_preserving_circuits_match_pinned_oracle(n, rounds, p):
    spec = _spec(n, rounds, p)
    prepared = prepare_circuit(build_circuit(spec), VIEWS)
    full = stim.Circuit(prepared.circuit)
    z_only = stim.Circuit(prepared.z_circuit)
    half = n // 2
    assert full.num_qubits == 2 * n
    assert full.num_measurements == z_only.num_measurements == n * (rounds + 1)
    for circuit, mode, count in (
        (full, "xyz", n * rounds),
        (z_only, "z_only", half * (rounds + 1)),
    ):
        assert _normalized_circuit_hash(circuit) == REFERENCE[f"{n}/{rounds}/{p:g}/{mode}"]
        repeats = [
            inst.repeat_count for inst in circuit if isinstance(inst, stim.CircuitRepeatBlock)
        ]
        assert repeats == ([rounds - 1] if rounds > 2 else [])
        view = prepared.views[mode]
        dem = stim.DetectorErrorModel(view.raw_dem)
        assert dem.num_detectors == count
        assert dem.num_observables == 12
        assert view.decomposed_dem is None
        if p == 0:
            assert dem.num_errors == 0
        else:
            assert dem.num_errors > 0


@pytest.mark.parametrize(("n", "rounds"), [(n, r) for n, d in DISTANCE.items() for r in (1, 2, d)])
def test_gong_boundaries_and_common_record_projection(n, rounds):
    spec = _spec(n, rounds, 0.001)
    artifact = build_circuit(spec)
    prepared = prepare_circuit(artifact, VIEWS)
    half = n // 2
    times = artifact.detectors
    expected = [("Z", 0, "initial")] * half
    for time in range(1, rounds):
        expected.extend([("Z", time, "bulk")] * half)
        expected.extend([("X", time, "bulk")] * half)
    expected.extend([("Z", rounds, "final")] * half)
    assert [(d.basis, d.round, d.boundary) for d in times] == expected
    assert all(d.coordinates[1] == d.round and d.color is None for d in times)
    selected = tuple(index for index, (basis, _, _) in enumerate(expected) if basis == "Z")
    assert prepared.views["z_only"].detector_map == selected
    full = artifact.to_stim()
    z_only = stim.Circuit(prepared.z_circuit)
    coords = z_only.get_detector_coordinates()
    assert [tuple(coords[i]) for i in range(len(coords))] == [
        times[i].coordinates for i in selected
    ]
    records = full.compile_sampler(seed=31).sample(shots=32)
    full_detectors, full_truth = full.compile_m2d_converter().convert(
        measurements=records, separate_observables=True
    )
    view_detectors, view_truth = z_only.compile_m2d_converter().convert(
        measurements=records, separate_observables=True
    )
    assert full_truth.shape == (32, 12)
    np.testing.assert_array_equal(view_detectors, full_detectors[:, selected])
    np.testing.assert_array_equal(view_truth, full_truth)


def _marginal(raw_dem, detector_map):
    groups = defaultdict(list)
    for term in stim.DetectorErrorModel(raw_dem).flattened():
        if term.type != "error":
            continue
        support = set()
        for target in term.targets_copy():
            if target.is_relative_detector_id():
                if target.val not in detector_map:
                    continue
                token = ("D", detector_map[target.val])
            else:
                assert target.is_logical_observable_id()
                token = ("L", target.val)
            support.symmetric_difference_update([token])
        if support:
            groups[frozenset(support)].append(term.args_copy()[0])
    return {
        signature: -math.expm1(sum(math.log1p(-2 * p) for p in probabilities)) / 2
        for signature, probabilities in groups.items()
    }


@pytest.mark.parametrize("n", DISTANCE)
def test_raw_factor_graph_projection_and_optional_decomposition(n):
    spec = _spec(n, DISTANCE[n], 0.001)
    artifact = build_circuit(spec)
    decoder = DecoderSpec("relay_bp")
    prepared = prepare_circuit(artifact, VIEWS, decoder_requirements(decoder))
    view = prepared.views["z_only"]
    full = prepared.sampling_model.raw_dem
    original = _marginal(full, {index: i for i, index in enumerate(view.detector_map)})
    regenerated = _marginal(view.raw_dem, {i: i for i in range(view.num_detectors)})
    assert original.keys() == regenerated.keys()
    np.testing.assert_allclose(
        [original[key] for key in regenerated],
        list(regenerated.values()),
        rtol=0,
        atol=2e-14,
    )
    full_columns, z_columns = (16164, 2592) if n == 72 else (69912, 10368)
    assert stim.DetectorErrorModel(full).num_errors == full_columns
    assert stim.DetectorErrorModel(view.raw_dem).num_errors == z_columns
    assert view.decomposed_dem is None
    native = compile_decoder(decoder, view)
    results = native.decode_batch(np.zeros((2, view.num_detectors), dtype=np.bool_))
    assert results.estimated_obs_value.shape == (2, 12)
    with pytest.raises(ValueError, match="Failed to decompose"):
        prepare_circuit(artifact, requirements=decoder_requirements(DecoderSpec("pymatching")))


def test_raw_logical_only_column_keeps_all_twelve_slots():
    matrices = dem_matrices("error(0.1) D0 L0\nerror(0.2) D0 L1\nerror(0.05) D0 D0 L11")
    np.testing.assert_array_equal(matrices.H.toarray(), [[1, 1, 0]])
    np.testing.assert_array_equal(matrices.priors, [0.1, 0.2, 0.05])
    assert matrices.O.shape == (12, 3)
    np.testing.assert_array_equal(matrices.O.nonzero(), ([0, 1, 11], [0, 1, 2]))
