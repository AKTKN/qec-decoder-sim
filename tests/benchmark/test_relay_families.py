"""Independent native Relay oracles on the pinned physical providers."""

import math

import numpy as np
import pytest
import stim
from relay_bp import RelayDecoderF64

from qec_decoder_sim.benchmark import (
    CircuitSpec,
    DecoderSpec,
    ViewSpec,
    build_circuit,
    compile_decoder,
    decoder_requirements,
    prepare_circuit,
)
from qec_decoder_sim.benchmark.config import BB_PROVIDER, COLOR_PROVIDER
from qec_decoder_sim.benchmark.dem import dem_matrices


@pytest.mark.parametrize(
    "spec",
    [
        CircuitSpec(COLOR_PROVIDER, {"distance": 5, "rounds": 5, "p": 0.001}),
        CircuitSpec(BB_PROVIDER, {"code": "bb72", "rounds": 6, "p": 0.003}),
        CircuitSpec(BB_PROVIDER, {"code": "bb144", "rounds": 12, "p": 0.002}),
    ],
)
def test_relay_on_independent_standard_circuit_views(spec):
    relay = DecoderSpec("relay_bp")
    prepared = prepare_circuit(
        build_circuit(spec), (ViewSpec("xyz"), ViewSpec("z_only")), decoder_requirements(relay)
    )
    sampler = stim.DetectorErrorModel(prepared.sampling_model.raw_dem).compile_sampler(seed=121)
    detector_bits, truth, _ = sampler.sample(4)
    assert truth.shape == (4, spec.k)
    for view in prepared.views.values():
        syndromes = detector_bits[:, view.detector_map]
        decoder = compile_decoder(relay, view)
        batch = decoder.decode_batch(syndromes)
        model = dem_matrices(view.raw_dem)
        native = RelayDecoderF64(model.H, model.priors)
        assert batch.estimated_obs_value.shape == (4, spec.k)
        for index, row in enumerate(syndromes):
            result = native.decode_detailed(row.astype(np.uint8))
            correction = result.decoding
            cost = math.fsum(math.log((1 - p) / p) for p in model.priors[correction != 0])
            np.testing.assert_array_equal(
                batch.estimated_obs_value[index], (model.O @ correction) & 1
            )
            assert batch.correction_weight[index] == pytest.approx(cost, rel=1e-14, abs=1e-14)
            assert batch.metadata["relay_bp.iterations"][index] == result.iterations
            assert batch.metadata["relay_bp.converged"][index] == result.success
            assert result.success == np.array_equal((model.H @ correction) & 1, row)
