"""Native PyMatching contract fixtures, with independent edge and prior oracles."""

import json
from dataclasses import replace
from hashlib import sha256
from math import log

import numpy as np
import pymatching
import pytest
import stim

from qec_decoder_sim.benchmark.adapters.pymatching import create_pymatching
from qec_decoder_sim.benchmark.models import PreparedView


def prepared(dem: stim.DetectorErrorModel, mode: str, width: int | None = None) -> PreparedView:
    text = str(dem)
    return PreparedView(
        mode=mode,
        num_detectors=dem.num_detectors,
        num_observables=dem.num_observables if width is None else width,
        detector_map=tuple(range(dem.num_detectors)),
        raw_dem=text,
        decomposed_dem=text,
        model_hash=sha256(text.encode()).hexdigest(),
    )


def test_correlation_changes_the_selected_correction_and_native_objective():
    dem = stim.DetectorErrorModel(
        """
        error(0.02) D0 D1 L0 ^ D2 D3 L1
        error(0.1) D0 D1 L0
        error(0.001) D2 D3 L1
        error(0.2) D2
        error(0.2) D3
        """
    )
    syndrome = np.ones((1, 4), dtype=bool)
    correlated = pymatching.Matching.from_detector_error_model(dem, enable_correlations=True)
    estimates, native_objective = correlated.decode_batch(
        syndrome, return_weights=True, enable_correlations=True
    )
    edges = correlated.decode_to_edges_array(syndrome[0], enable_correlations=True)
    assert {frozenset(pair) for pair in edges} == {frozenset((0, 1)), frozenset((2, 3))}
    np.testing.assert_array_equal(estimates, [[1, 1]])

    decoded = create_pymatching(prepared(dem, "xyz"), {"enable_correlations": True})
    result = decoded.decode_batch(syndrome)
    np.testing.assert_array_equal(result.estimated_obs_value, estimates)
    # The decomposed joint event merges with each corresponding independent
    # mechanism by odd parity. Conditional reweighting never changes these priors.
    merged = (0.02 + 0.1 - 2 * 0.02 * 0.1, 0.02 + 0.001 - 2 * 0.02 * 0.001)
    expected_cost = sum(log((1 - p) / p) for p in merged)
    assert result.correction_weight[0] == pytest.approx(expected_cost, abs=1e-12, rel=0)
    assert abs(result.correction_weight[0] - native_objective[0]) > 2

    uncorrelated = pymatching.Matching.from_detector_error_model(dem, enable_correlations=False)
    edges = uncorrelated.decode_to_edges_array(syndrome[0], enable_correlations=False)
    assert {frozenset(pair) for pair in edges} == {
        frozenset((0, 1)),
        frozenset((2, -1)),
        frozenset((3, -1)),
    }
    z_result = create_pymatching(prepared(dem, "z_only"), {}).decode_batch(syndrome)
    np.testing.assert_array_equal(z_result.estimated_obs_value, [[True, False]])
    assert z_result.correction_weight[0] == pytest.approx(
        log((1 - merged[0]) / merged[0]) + 2 * log(0.8 / 0.2), abs=1e-12, rel=0
    )


def test_boundary_observable_xor_width_and_weight_artifact():
    dem = stim.DetectorErrorModel("error(.1) D0 L0 L1\nerror(.2) D1 L0\nerror(.3) L2\ndetector D2")
    decoder = create_pymatching(prepared(dem, "z_only", width=4), {})
    syndromes = np.array([[False, False, False], [True, False, False], [True, True, False]])
    result = decoder.decode_batch(syndromes)
    np.testing.assert_array_equal(
        result.estimated_obs_value,
        [[False, False, False, False], [True, True, False, False], [False, True, False, False]],
    )
    np.testing.assert_allclose(result.correction_weight, [0, log(9), log(9) + log(4)], rtol=1e-15)
    assert result.correction_weight.dtype == np.float64
    assert result.estimated_obs_value.dtype == np.bool_
    assert not result.metadata
    assert decoder.descriptor.batch_invariant
    assert decoder.descriptor.dem_kind == "decomposed"

    artifact = decoder.weight_artifact
    assert artifact["variable_domain"] == "matching_graph_edge"
    assert artifact["num_detectors"] == 3
    assert artifact["num_observables"] == 4
    assert [edge["endpoints"] for edge in artifact["edges"]] == [[-1, 0], [-1, 1]]
    assert [edge["fault_ids"] for edge in artifact["edges"]] == [[0, 1], [0]]
    assert [edge["error_probability"] for edge in artifact["edges"]] == [0.1, 0.2]
    text = json.dumps(artifact, sort_keys=True, separators=(",", ":"), allow_nan=False)
    weight = decoder.descriptor.correction_weight
    assert weight.model_hash == sha256(text.encode()).hexdigest()
    assert weight.probability_source == "pre_correlation_graph"
    artifact["edges"].clear()
    assert len(decoder.weight_artifact["edges"]) == 2

    split = [decoder.decode_batch(syndromes[indices]) for indices in ([2, 0], [1])]
    np.testing.assert_array_equal(
        np.concatenate([batch.estimated_obs_value for batch in split]),
        result.estimated_obs_value[[2, 0, 1]],
    )
    np.testing.assert_array_equal(
        np.concatenate([batch.correction_weight for batch in split]),
        result.correction_weight[[2, 0, 1]],
    )
    no_shots = decoder.decode_batch(np.empty((0, 3), dtype=bool))
    assert no_shots.estimated_obs_value.shape == (0, 4)
    assert no_shots.correction_weight.shape == (0,)


def test_zero_detectors_with_logical_only_errors():
    dem = stim.DetectorErrorModel("error(.3) L0\nerror(.1) L2")
    decoder = create_pymatching(prepared(dem, "xyz"), {})
    result = decoder.decode_batch(np.empty((3, 0), dtype=bool))
    np.testing.assert_array_equal(result.estimated_obs_value, np.zeros((3, 3), dtype=bool))
    np.testing.assert_array_equal(result.correction_weight, np.zeros(3))
    assert not decoder.weight_artifact["edges"]


def test_correlated_matching_on_a_strict_stim_surface_model():
    circuit = stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=5,
        rounds=5,
        after_clifford_depolarization=0.003,
        before_round_data_depolarization=0.003,
        before_measure_flip_probability=0.003,
        after_reset_flip_probability=0.003,
    )
    dem = circuit.detector_error_model(
        decompose_errors=True,
        ignore_decomposition_failures=False,
        approximate_disjoint_errors=False,
        allow_gauge_detectors=False,
    )
    raw = circuit.detector_error_model(
        decompose_errors=False, approximate_disjoint_errors=False, allow_gauge_detectors=False
    )
    syndromes, _, _ = raw.compile_sampler(seed=751).sample(96)
    assert syndromes.any() and not syndromes.all()
    view = replace(prepared(dem, "xyz"), raw_dem=str(raw))
    result = create_pymatching(view, {}).decode_batch(syndromes)

    native = pymatching.Matching.from_detector_error_model(dem, enable_correlations=True)
    native_pred, native_cost = native.decode_batch(
        syndromes, return_weights=True, enable_correlations=True
    )
    np.testing.assert_array_equal(result.estimated_obs_value, native_pred)
    edges = {
        frozenset((a, -1 if b is None else b)): data["error_probability"]
        for a, b, data in native.edges()
    }
    expected = []
    for syndrome in syndromes:
        correction = native.decode_to_edges_array(syndrome, enable_correlations=True)
        priors = [edges[frozenset(pair)] for pair in correction]
        expected.append(sum(log((1 - p) / p) for p in priors))
    np.testing.assert_allclose(result.correction_weight, expected, rtol=0, atol=1e-11)
    assert np.max(np.abs(result.correction_weight - native_cost)) > 1e-3


@pytest.mark.parametrize("mode", ["xyz", "z_only"])
def test_rejects_unsupported_components(mode):
    dem = stim.DetectorErrorModel("error(.1) D0 D1 D2 L0")
    with pytest.raises(ValueError, match="graphlike DEM components"):
        create_pymatching(prepared(dem, mode), {})
    dem = stim.DetectorErrorModel("error(.1) D0 ^ L0")
    with pytest.raises(ValueError, match="undetectable component"):
        create_pymatching(prepared(dem, mode), {})
    dem = stim.DetectorErrorModel("error(.1) D0 D0 L0")
    with pytest.raises(ValueError, match="repeats a detector"):
        create_pymatching(prepared(dem, mode), {})


def test_rejects_mismatched_view_syndrome_or_correlation():
    dem = stim.DetectorErrorModel("error(.1) D0 L1")
    view = prepared(dem, "xyz")
    with pytest.raises(ValueError, match="enable_correlations"):
        create_pymatching(view, {"enable_correlations": False})
    with pytest.raises(ValueError, match="dimensions"):
        create_pymatching(replace(view, num_detectors=0, detector_map=()), {})
    with pytest.raises(ValueError, match="dimensions"):
        create_pymatching(replace(view, num_observables=1), {})
    decoder = create_pymatching(view, {})
    for array in (np.empty((2, 0), dtype=bool), np.empty((2, 1), dtype=np.uint8)):
        with pytest.raises(ValueError, match="requires a bool batch"):
            decoder.decode_batch(array)
