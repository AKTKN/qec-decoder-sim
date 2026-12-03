import hashlib
import json
import math
import pickle
from collections import defaultdict
from itertools import product

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark.config import PhysicalPoint
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.providers.stim_surface import detector_bases

COUNTS = {5: (120, 72), 7: (336, 192), 9: (720, 400)}


@pytest.fixture(scope="module", params=list(product(COUNTS, [0.0008, 0.001, 0.002, 0.003])))
def prepared(request):
    distance, probability = request.param
    point = PhysicalPoint(
        distance,
        probability,
        distance,
        {
            "after_clifford_depolarization": probability,
            "before_round_data_depolarization": probability,
            "before_measure_flip_probability": probability,
            "after_reset_flip_probability": probability,
        },
    )
    return prepare_point(point)


def test_strict_models_for_all_physical_points(prepared):
    distance, p = prepared.point.distance, prepared.point.p
    circuit = stim.Circuit(prepared.circuit)
    assert circuit == stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=distance,
        rounds=distance,
        after_clifford_depolarization=p,
        before_round_data_depolarization=p,
        before_measure_flip_probability=p,
        after_reset_flip_probability=p,
    )
    full_count, z_count = COUNTS[distance]
    bases = detector_bases(circuit)
    assert len(bases) == full_count
    assert bases.count("Z") == z_count
    assert bases.count("X") == full_count - z_count
    full_view = prepared.views["xyz"]
    z_view = prepared.views["z_only"]
    assert full_view.detector_map == tuple(range(full_count))
    assert z_view.detector_map == tuple(i for i, basis in enumerate(bases) if basis == "Z")
    for view, analyzed_circuit, count in (
        (full_view, circuit, full_count),
        (z_view, stim.Circuit(prepared.z_circuit), z_count),
    ):
        assert view.num_detectors == count
        assert view.num_observables == 1
        for decompose, text in ((False, view.raw_dem), (True, view.decomposed_dem)):
            model = stim.DetectorErrorModel(text)
            assert model.num_detectors == count
            assert model.num_observables == 1
            assert model == analyzed_circuit.detector_error_model(
                decompose_errors=decompose,
                approximate_disjoint_errors=False,
                allow_gauge_detectors=False,
                ignore_decomposition_failures=False,
            )
        assert "^" not in view.raw_dem
        assert "^" in view.decomposed_dem
    if distance >= 7:
        assert "repeat" in full_view.raw_dem  # Preserve the normal Stim sampler model.


def test_z_only_retains_physics_and_replays_shared_measurements(prepared):
    full = stim.Circuit(prepared.circuit)
    z_only = stim.Circuit(prepared.z_circuit)
    projection = prepared.views["z_only"].detector_map
    full_ops = list(full.flattened())
    z_ops = list(z_only)
    assert [op for op in z_ops if op.name != "DETECTOR"] == [
        op for op in full_ops if op.name != "DETECTOR"
    ]
    full_annotations = [op for op in full_ops if op.name == "DETECTOR"]
    assert [op for op in z_ops if op.name == "DETECTOR"] == [
        full_annotations[index] for index in projection
    ]
    records = full.compile_sampler(seed=42).sample(shots=64)
    full_detectors, full_obs = full.compile_m2d_converter().convert(
        measurements=records, separate_observables=True
    )
    z_detectors, z_obs = z_only.compile_m2d_converter().convert(
        measurements=records, separate_observables=True
    )
    assert z_detectors.any()
    np.testing.assert_array_equal(full_detectors[:, projection], z_detectors)
    np.testing.assert_array_equal(full_obs, z_obs)


def _marginal_probabilities(dem_text, detector_map):
    """Independent Bernoulli parity oracle in projected detector and logical coordinates."""
    groups = defaultdict(list)
    for instruction in stim.DetectorErrorModel(dem_text).flattened():
        if instruction.type != "error":
            continue
        targets = instruction.targets_copy()
        detectors = tuple(
            sorted(
                detector_map[t.val]
                for t in targets
                if t.is_relative_detector_id() and t.val in detector_map
            )
        )
        logicals = tuple(sorted(t.val for t in targets if t.is_logical_observable_id()))
        if detectors or logicals:
            groups[(detectors, logicals)].append(instruction.args_copy()[0])
    return {
        signature: (1 - math.prod(1 - 2 * p for p in probabilities)) / 2
        for signature, probabilities in groups.items()
    }


def test_z_raw_model_is_the_full_raw_bernoulli_marginal(prepared):
    xyz, z_only = prepared.views["xyz"], prepared.views["z_only"]
    projected = _marginal_probabilities(
        xyz.raw_dem, {index: position for position, index in enumerate(z_only.detector_map)}
    )
    z_terms = _marginal_probabilities(
        z_only.raw_dem, {index: index for index in range(z_only.num_detectors)}
    )
    assert projected.keys() == z_terms.keys()
    assert all(len(detectors) <= 2 for detectors, _ in z_terms)
    np.testing.assert_allclose(
        [projected[key] for key in z_terms], list(z_terms.values()), rtol=0, atol=1e-15
    )


def test_prepared_artifacts_are_stable_and_picklable():
    point = PhysicalPoint(
        3,
        0,
        3,
        dict.fromkeys(
            (
                "after_clifford_depolarization",
                "before_round_data_depolarization",
                "before_measure_flip_probability",
                "after_reset_flip_probability",
            ),
            0.0,
        ),
    )
    prepared = prepare_point(point)
    restored = pickle.loads(pickle.dumps(prepared))
    assert restored.sample_model_hash == prepare_point(point).sample_model_hash
    assert restored.artifact_text() == prepared.artifact_text()
    assert restored.artifact_hashes() == {
        name: hashlib.sha256(text.encode()).hexdigest()
        for name, text in prepared.artifact_text().items()
    }
    assert json.loads(restored.artifact_text()["z_only.detector_map.json"]) == list(
        prepared.views["z_only"].detector_map
    )
    with pytest.raises(TypeError):
        restored.views["xyz"] = restored.views["z_only"]


def test_detector_basis_fails_on_mixed_data_support():
    circuit = stim.Circuit("R 0\nTICK\nH 0\nTICK\nH 0\nTICK\nM 0\nDETECTOR rec[-1]")
    with pytest.raises(ValueError, match="empty or mixed X/Z support"):
        detector_bases(circuit)
