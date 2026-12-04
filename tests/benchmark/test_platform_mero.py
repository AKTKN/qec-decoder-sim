"""Native conformance for the shared-model MERO v2 adapter."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import numpy as np
import pytest
from qec_decoder_sim.decoder_api import (
    DecodeContext,
    DecoderPointContext,
    PreparedView,
    ResourceContext,
    derive_mero_seed,
)

from qec_decoder_sim.decoders import (
    DecoderSpec,
    ResolvedDecoderSpec,
    compile_resolved_decoder,
    estimate_resources,
    resolve_decoder,
)
from qec_decoder_sim.decoders.adapters.mero import create_mero
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

mero = pytest.importorskip("mero_bp")

_SAMPLE_SET = "00" * 32
_TEXT = """\
error(0.11) D0 L0
error(0.21) D1 D2 L1
error(0.04) L1
"""
_ITERATIONS = "mero_bp.iterations"
_CONVERGED = "mero_bp.converged"
_SPEC = DemMatrixSpec()


def _view(text=_TEXT, *, spec=_SPEC):
    detector_map = (2, 6, 8)
    matrix = build_dem_matrices(text, detector_map=detector_map, spec=spec)
    return PreparedView(
        "z_only", 3, 2, detector_map, text, None, sha256(text.encode()).hexdigest(),
        matrix_model=matrix,
    )


def _resolve(view, parameters=None, *, metadata=None, randomness=None):
    return resolve_decoder(
        DecoderSpec("mero_bp_matrix", parameters or {}, metadata, view.matrix_model.spec),
        view, point=DecoderPointContext(_SAMPLE_SET), randomness=randomness,
    )


@pytest.mark.parametrize(
    ("seed", "sample_set_id", "stream", "effective"),
    [
        (0, "00" * 32, "mero", 4691206150900801915),
        (2**64 - 1, "ff" * 32, "🔬", 12120256067147895992),
        (42, "0123456789abcdef" * 4, "mero-platform-smoke-v1", 1557150922960248779),
    ],
)
def test_frozen_global_shot_seed(seed, sample_set_id, stream, effective):
    assert derive_mero_seed(seed, sample_set_id, stream) == effective


def test_mero_exact_native_results_and_independent_cost_and_consistency():
    view = _view()
    model = view.matrix_model
    parameter_overrides = {"max_iterations": 1, "rng_seed": 7, "memory": {"mean_window": 4}}
    resolved = _resolve(view, parameter_overrides)
    expected = mero.MeroBPParameters.from_mapping(parameter_overrides).to_dict()
    assert resolved.randomness.requested_seed == expected["rng_seed"]
    expected["rng_seed"] = resolved.randomness.effective_seed
    assert resolved.to_dict()["parameters"] == expected
    assert ResolvedDecoderSpec.from_dict(resolved.to_dict()).to_dict() == resolved.to_dict()

    adapter = compile_resolved_decoder(resolved, view)
    # Noncontiguous detector rows include zero immediately following nonzero,
    # an impossible syndrome, and a shot ID at the signed 64-bit limit.
    syndromes = np.array([
        [1, 1, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0], [0, 1, 1, 0, 0, 0],
        [1, 1, 0, 0, 0, 0], [0, 1, 1, 0, 1, 0],
    ], dtype=np.uint8)[:, ::2]
    ids = np.array([3, 200, 5, 9, 2**63 - 1], dtype=np.int64)
    result = adapter.decode_batch(syndromes, DecodeContext(_SAMPLE_SET, ids, resolved.randomness))
    native = mero.MeroBPDecoder(
        model.H, model.O, model.priors, parameters=expected, get_detail=True
    )
    direct = native.decode_batch(syndromes, shot_ids=ids.astype(np.uint64))
    np.testing.assert_array_equal(result.estimated_obs_value, direct.estimated_observables)
    np.testing.assert_array_equal(result.correction_weight, direct.correction_weight)
    np.testing.assert_array_equal(result.metadata[_ITERATIONS], direct.iterations)
    np.testing.assert_array_equal(result.metadata[_CONVERGED], direct.converged)
    np.testing.assert_array_equal(result.metadata[_CONVERGED], [True, True, False, True, True])
    hard = (direct.marginals <= 0.0).astype(np.uint8)
    estimated, costs = model.evaluate_corrections(hard)
    np.testing.assert_array_equal(result.estimated_obs_value, estimated)
    np.testing.assert_allclose(result.correction_weight, costs, rtol=1e-12, atol=1e-12)
    np.testing.assert_array_equal(
        result.metadata[_CONVERGED], np.all(((model.H @ hard.T).T & 1) == syndromes, axis=1),
    )
    descriptor = adapter.descriptor
    assert descriptor.metadata_roles == (("syndrome_consistent", _CONVERGED),)
    assert descriptor.iteration_units == ((_ITERATIONS, "bp_iteration"),)
    assert descriptor.correction_weight.model_hash == model.model_hash
    assert adapter.weight_artifact == model.manifest()
    assert model.H.data.flags.writeable is False
    assert model.priors.flags.writeable is False

    estimate = estimate_resources(resolved, view)
    assert create_mero(view, resolved, None).working_memory_bytes() <= estimate.retained_bytes
    assert estimate.construction_peak_bytes > estimate.retained_bytes
    assert estimate.output_bytes_per_shot == 2 + 8 + 4 + 1 and estimate.threads == 1
    with pytest.raises((ValueError, RuntimeError), match="workspace bytes"):
        compile_resolved_decoder(resolved, view, resources=ResourceContext(max_workspace_bytes=1))


def test_global_ids_active_under_native_offset_randomization():
    text = "error(0.11) D0 L0\nerror(0.21) D1 D2 L1\n"
    view = _view(text)
    # Force a stochastic offset on an impossible syndrome in two iterations.
    params = {
        "max_iterations": 2,
        "rng_seed": 0,
        "offset": {
            "first_iteration": 2, "period": 1, "window": 1,
            "phases": [{
                "through_iteration": None, "threshold": 100.0, "positive_probability": 0.5,
                "positive_scale": 2.0, "negative_scale": 2.0,
            }],
        },
    }
    resolved = _resolve(view, params)
    adapter = compile_resolved_decoder(resolved, view)
    second = compile_resolved_decoder(ResolvedDecoderSpec.from_dict(resolved.to_dict()), view)
    ids = np.array([0, 1, 2, 3], dtype=np.int64)
    syndromes = np.tile([False, True, False], (len(ids), 1))

    def decode(compiled, order):
        return compiled.decode_batch(
            syndromes[order], DecodeContext(_SAMPLE_SET, ids[order], resolved.randomness)
        )

    original = decode(adapter, np.arange(4))
    saved = original.estimated_obs_value.copy()
    assert len(np.unique(saved, axis=0)) > 1
    assert not original.metadata[_CONVERGED].any()
    permutation = [2, 0, 3, 1]
    permuted = decode(second, permutation)
    chosen = [decode(adapter, [i]) for i in range(len(ids))]
    for field in ("estimated_obs_value", "correction_weight"):
        values = getattr(original, field)
        np.testing.assert_array_equal(getattr(permuted, field), values[permutation])
        np.testing.assert_array_equal(
            np.concatenate([getattr(row, field) for row in chosen]), values
        )
    for name, values in original.metadata.items():
        np.testing.assert_array_equal(permuted.metadata[name], values[permutation])
        np.testing.assert_array_equal(
            np.concatenate([row.metadata[name] for row in chosen]), values
        )
    np.testing.assert_array_equal(original.estimated_obs_value, saved)
    assert original.estimated_obs_value.flags.writeable is False
    assert not np.shares_memory(original.estimated_obs_value, permuted.estimated_obs_value)

    independent = _resolve(view, params, randomness={"rng_stream_id": "independent"})
    assert independent.randomness.effective_seed != resolved.randomness.effective_seed


def test_mero_requires_matching_context_and_supports_empty_metadata_and_batch():
    view = _view()
    resolved = _resolve(view, metadata=())
    compiled = compile_resolved_decoder(resolved, view)
    assert compiled.descriptor.metadata_schema.names == ()
    assert compiled.descriptor.metadata_roles == ()
    assert compiled.descriptor.iteration_units == ()
    empty = DecodeContext(_SAMPLE_SET, np.empty(0, dtype=np.int64), resolved.randomness)
    output = compiled.decode_batch(np.empty((0, 3), dtype=bool), empty)
    assert output.estimated_obs_value.shape == (0, 2)
    ctx = DecodeContext(_SAMPLE_SET, np.array([0], dtype=np.int64), resolved.randomness)
    bad = np.array([[2, 0, 0]], dtype=np.uint8)
    with pytest.raises(ValueError, match="binary"):
        compiled.decode_batch(bad, ctx)
    wrong = replace(ctx, sample_set_id="01" * 32)
    with pytest.raises(ValueError, match="RNG identity"):
        compiled.decode_batch(np.zeros((1, 3), dtype=bool), wrong)
    with pytest.raises(ValueError, match="requested_seed"):
        _resolve(view, randomness={"requested_seed": 41})


@pytest.mark.parametrize("prior", ["0", "0.5", "0.9", "1e-310"])
def test_mero_rejects_unsupported_original_priors_before_native_construction(prior, monkeypatch):
    view = _view(_TEXT.replace("0.11", prior))

    def native_must_not_be_called(*_args, **_kwargs):
        pytest.fail("MERO native model built for an unsupported prior")

    monkeypatch.setattr(mero, "MeroBPDecoder", native_must_not_be_called)
    with pytest.raises(ValueError, match="prior range"):
        resolved = _resolve(view)
        estimate_resources(resolved, view)
