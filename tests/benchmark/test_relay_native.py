import hashlib
import json
import math
import struct

import numpy as np
import pytest
import stim
from relay_bp import RelayDecoderF64
from scipy.sparse import csr_matrix

from qec_decoder_sim.benchmark.adapters.relay import create_relay
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.models import PreparedView

_ITERATIONS = "relay_bp.iterations"
_CONVERGED = "relay_bp.converged"


def _view(model: stim.DetectorErrorModel, mode: str = "xyz") -> PreparedView:
    text = str(model)
    return PreparedView(
        mode,
        model.num_detectors,
        model.num_observables,
        tuple(range(model.num_detectors)),
        text,
        text,
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def test_native_correction_defines_cost_observables_and_nonconvergence():
    model = stim.DetectorErrorModel(
        """
        error(0.1) D0 L0
        error(0.1) D1 D2
        error(0.02) D1 D2 L1
        error(0.2) L0 L1
        """
    )
    checks = csr_matrix([[1, 0, 0, 0], [0, 1, 1, 0], [0, 1, 1, 0]], dtype=np.uint8)
    observables = np.array([[1, 0, 0, 1], [0, 0, 1, 1]], dtype=np.uint8)
    priors = np.array([0.1, 0.1, 0.02, 0.2], dtype=np.float64)
    parameters = {"pre_iter": 2, "num_sets": 2, "set_max_iter": 3}
    decoder = create_relay(_view(model, mode="z_only"), parameters)
    native = RelayDecoderF64(checks, priors, **parameters)
    syndromes = np.array([[1, 0, 1], [0, 1, 1], [0, 0, 0]], dtype=np.bool_)
    batch = decoder.decode_batch(syndromes)
    batch.validate(decoder.descriptor.metadata_schema, num_observables=2, count=3)

    for index, syndrome in enumerate(syndromes):
        oracle = native.decode_detailed(syndrome.astype(np.uint8))
        correction = oracle.decoding
        expected_weight = math.fsum(
            math.log((1 - prior) / prior)
            for selected, prior in zip(correction, priors, strict=True)
            if selected
        )
        np.testing.assert_array_equal(
            batch.estimated_obs_value[index], (observables @ correction) % 2
        )
        assert batch.correction_weight[index] == pytest.approx(expected_weight, abs=1e-14)
        assert batch.metadata[_ITERATIONS][index] == oracle.iterations
        assert batch.metadata[_CONVERGED][index] == oracle.success
        assert oracle.success == np.array_equal((checks @ correction) % 2, syndrome)

    # D1 and D2 are always flipped together, so the first syndrome is impossible.
    # Native Relay returns the initial BP correction after exhausting both relay legs.
    assert not batch.metadata[_CONVERGED][0]
    assert batch.metadata[_ITERATIONS][0] == 2 + 2 * 3
    np.testing.assert_array_equal(batch.estimated_obs_value[0], [True, True])
    assert batch.correction_weight[0] > 0
    assert batch.metadata[_CONVERGED][-1]
    assert batch.correction_weight[-1] == 0


def test_weight_artifact_identifies_the_raw_ordered_model():
    view = _view(stim.DetectorErrorModel("error(.01) D0 L0\nerror(.02) L0"))
    decoder = create_relay(view, {})
    artifact = decoder.weight_artifact
    # Canonical CSR bytes: shape, row pointers, column indices, binary entries.
    checks = struct.pack("<5q", 1, 2, 0, 1, 0) + bytes([1])
    observables = struct.pack("<6q", 1, 2, 0, 2, 0, 1) + bytes([1, 1])
    assert artifact == {
        "representation": "relay_bp.raw_dem_mechanisms.v1",
        "raw_dem_sha256": hashlib.sha256(view.raw_dem.encode("utf-8")).hexdigest(),
        "mechanism_order": "flattened_error_instruction_order",
        "num_mechanisms": 2,
        "check_matrix_csr_v1_sha256": hashlib.sha256(checks).hexdigest(),
        "observable_matrix_csr_v1_sha256": hashlib.sha256(observables).hexdigest(),
        "ordered_float64_le_priors_sha256": hashlib.sha256(
            struct.pack("<2d", 0.01, 0.02)
        ).hexdigest(),
    }
    serialized = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode("utf-8")
    descriptor = decoder.descriptor
    assert descriptor.batch_invariant and descriptor.dem_kind == "raw"
    assert descriptor.correction_weight.variable_domain == "dem_mechanism"
    assert descriptor.correction_weight.probability_source == "raw_dem"
    assert descriptor.correction_weight.model_hash == hashlib.sha256(serialized).hexdigest()
    artifact["raw_dem_sha256"] = "different"
    assert decoder.weight_artifact["raw_dem_sha256"] != "different"


def test_surface_relay_replays_across_native_microbatches_and_shot_order():
    circuit = stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=5,
        rounds=5,
        after_clifford_depolarization=0.003,
        before_round_data_depolarization=0.003,
        before_measure_flip_probability=0.003,
        after_reset_flip_probability=0.003,
    )
    raw = circuit.detector_error_model(
        decompose_errors=False, approximate_disjoint_errors=False, allow_gauge_detectors=False
    )
    view = _view(raw)
    detectors, _, _ = raw.compile_sampler(seed=27).sample(32, return_errors=False)
    decoder = create_relay(view, {})
    full = decoder.decode_batch(detectors)
    assert np.any(full.metadata[_ITERATIONS] > 80), "fixture must enter a randomized relay stage"
    matrices = dem_matrices(raw)
    native = RelayDecoderF64(matrices.H, matrices.priors)
    for index, syndrome in enumerate(detectors):
        result = native.decode_detailed(syndrome.astype(np.uint8))
        np.testing.assert_array_equal(
            full.estimated_obs_value[index], (matrices.O @ result.decoding) & 1
        )
        expected_weight = math.fsum(
            math.log((1 - p) / p) for p in matrices.priors[result.decoding != 0]
        )
        assert full.correction_weight[index] == pytest.approx(expected_weight, abs=1e-12)
        assert full.metadata[_ITERATIONS][index] == result.iterations
        assert full.metadata[_CONVERGED][index] == result.success
        assert result.success == np.array_equal((matrices.H @ result.decoding) & 1, syndrome)

    permutation = np.random.default_rng(41).permutation(len(detectors))
    replay = create_relay(view, {})
    for indices in np.array_split(permutation, [1, 3, 12, 19]):
        output = replay.decode_batch(detectors[indices])
        np.testing.assert_array_equal(output.estimated_obs_value, full.estimated_obs_value[indices])
        np.testing.assert_array_equal(output.correction_weight, full.correction_weight[indices])
        for column in full.metadata:
            np.testing.assert_array_equal(output.metadata[column], full.metadata[column][indices])


def test_native_relay_accepts_noiseless_view_and_empty_batch():
    raw = stim.DetectorErrorModel("detector(1, 1, 0) D0\nlogical_observable L0")
    decoder = create_relay(_view(raw), {})
    batch = decoder.decode_batch(np.zeros((3, 1), dtype=np.bool_))
    np.testing.assert_array_equal(batch.estimated_obs_value, [[False], [False], [False]])
    np.testing.assert_array_equal(batch.correction_weight, [0.0, 0.0, 0.0])
    np.testing.assert_array_equal(batch.metadata[_ITERATIONS], [1, 1, 1])
    np.testing.assert_array_equal(batch.metadata[_CONVERGED], [True, True, True])
    empty = decoder.decode_batch(np.empty((0, 1), dtype=np.bool_))
    empty.validate(decoder.descriptor.metadata_schema, num_observables=1, count=0)


@pytest.mark.parametrize("endpoint", [0, 1])
def test_relay_rejects_endpoint_priors(endpoint):
    raw = stim.DetectorErrorModel(f"error({endpoint}) D0 L0")
    with pytest.raises(ValueError, match="strictly between 0 and 1"):
        create_relay(_view(raw), {})


def test_relay_scores_a_selected_detectorless_logical_mechanism():
    raw = stim.DetectorErrorModel("error(.1) D0\nerror(.8) L0")
    decoder = create_relay(_view(raw), {})
    batch = decoder.decode_batch(np.array([[False], [True]], dtype=np.bool_))
    np.testing.assert_array_equal(batch.estimated_obs_value, [[True], [True]])
    np.testing.assert_allclose(
        batch.correction_weight,
        [math.log(0.2 / 0.8), math.log(0.9 / 0.1) + math.log(0.2 / 0.8)],
        rtol=0,
        atol=1e-14,
    )
    assert batch.metadata[_CONVERGED].all()


def test_relay_requires_bool_detector_rows_and_checked_parameters():
    view = _view(stim.DetectorErrorModel("error(.01) D0 L0"))
    with pytest.raises(ValueError, match="unknown keys"):
        create_relay(view, {"bad_parameter": True})
    decoder = create_relay(view, {})
    for bad in (np.zeros((2, 1), dtype=np.uint8), np.zeros((2, 2), dtype=bool), np.zeros(2, bool)):
        with pytest.raises(ValueError, match="bool array"):
            decoder.decode_batch(bad)
