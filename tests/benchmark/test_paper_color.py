"""Pinned superdense publication circuits and upstream Chromobius decoding."""

import hashlib

import chromobius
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
from qec_decoder_sim.benchmark.config import CHROMOBIUS_STOCK, COLOR_PROVIDER
from qec_decoder_sim.benchmark.models import CHROMOBIUS_STOCK_WEIGHT

# Circuit-text hashes from the pinned upstream gen_circuits construction
# with its uniform CX settings and the source sweep's rounds=4*d.
SOURCE_CIRCUIT_HASHES = [
    (3, 0.001, "392cf2c50c680a37debf7b21be4aeafa50bb7dcb636dc799df9f09ace54422a7"),
    (3, 0.002, "b3ecb29484b7b13830779f9ac0dfaf93e6d27f9d671f176fbb6716cf42d50074"),
    (3, 0.003, "02f31be31870363f1324f65fa0b5ed9ce845f852c4771bc146630304a2f5849e"),
    (5, 0.001, "97ae3c10134413f72e4c2cdae393c59b8e044bb369366938e3a92d30b13f62c7"),
    (5, 0.002, "ac2cfb4c6d25abc0a7bb83b1edeb02c2e9e67c8ec6efd47635e17552b7b49347"),
    (5, 0.003, "3bbbafd3fefef69c141da50098660ff1b60be7f4e98bd361be5a76ffebafb2f7"),
    (7, 0.001, "a506d4758c22c7e0145d00d1f3195f308ae44bbfb8643ff059871aafacc8afb5"),
    (7, 0.002, "1b1c2ea00768490bab26536fba26213c205c9599808979faaa68fc5941280de9"),
    (7, 0.003, "e755d3b5aa0967f8cb717f314dacaf06d1fede9b4e1624f2c86e0b0fb395cda9"),
    (9, 0.001, "9d842e4a11142dbfe98c999b2cd9edde64769d295a74361fc54fe3bce01ce3b7"),
    (9, 0.002, "d0f027d61fc7b33fbe2cc19b6b1bf60ced4d20e9f6ebcb9148ab84846bd94669"),
    (9, 0.003, "3be105a5cca0602442bcd2f8fe8c4de22de9c7472ba7892fdf610aa821840fe9"),
]


@pytest.mark.parametrize(("distance", "p", "expected_sha256"), SOURCE_CIRCUIT_HASHES)
def test_superdense_reference_4d_full_native(distance, p, expected_sha256):
    point = CircuitSpec(COLOR_PROVIDER, {"distance": distance, "rounds": 4 * distance, "p": p})
    artifact = build_circuit(point)
    assert hashlib.sha256(artifact.circuit.encode()).hexdigest() == expected_sha256
    assert artifact.provenance["convert_to_cz"] is False
    assert {record.basis for record in artifact.detectors} == {"X", "Z"}
    assert len(artifact.observables) == 1 and artifact.observables[0].basis == "Z"
    spec = DecoderSpec(CHROMOBIUS_STOCK)
    prepared = prepare_circuit(artifact, (ViewSpec("xyz"),), decoder_requirements(spec))
    full = prepared.views["xyz"]
    assert full.decomposed_dem is None
    assert full.detector_map == tuple(range(len(artifact.detectors)))
    raw = artifact.to_stim().detector_error_model()
    assert full.raw_dem == str(raw) == prepared.sampling_model.raw_dem

    detector_values, _, _ = raw.compile_sampler(seed=20261203).sample(shots=32, bit_packed=False)
    assert np.any(detector_values)
    packed = np.ascontiguousarray(np.packbits(detector_values, bitorder="little", axis=1))
    native = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(full.raw_dem))
    expected_obs, expected_weight = native.predict_weighted_obs_flips_from_dets_bit_packed(packed)
    np.testing.assert_array_equal(
        expected_obs, native.predict_obs_flips_from_dets_bit_packed(packed)
    )
    decoder = compile_decoder(spec, full)
    weight = decoder.descriptor.correction_weight
    assert (
        weight.formula,
        weight.variable_domain,
        weight.probability_source,
    ) == CHROMOBIUS_STOCK_WEIGHT
    assert (
        decoder.weight_artifact["raw_dem_sha256"]
        == hashlib.sha256(full.raw_dem.encode()).hexdigest()
    )
    result = decoder.decode_batch(detector_values)
    np.testing.assert_array_equal(result.estimated_obs_value, expected_obs.astype(bool))
    assert result.correction_weight.dtype == np.float64
    np.testing.assert_array_equal(result.correction_weight, expected_weight)
    empty = decoder.decode_batch(detector_values[:0])
    assert empty.estimated_obs_value.shape == (0, 1)
    assert empty.correction_weight.shape == (0,)
    reversed_batch = decoder.decode_batch(detector_values[::-1])
    np.testing.assert_array_equal(
        reversed_batch.estimated_obs_value, result.estimated_obs_value[::-1]
    )
    np.testing.assert_array_equal(reversed_batch.correction_weight, result.correction_weight[::-1])
