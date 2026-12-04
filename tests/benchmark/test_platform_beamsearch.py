"""Native BeamSearch safety, retained-candidate diagnostics and matrix-case behavior."""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from hashlib import sha256
from importlib import metadata
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pytest
import stim
from scipy import sparse

from qec_decoder_sim.decoder_api import DecodeContext, PreparedView, ResourceContext
from qec_decoder_sim.decoders import ResolvedDecoderSpec
from qec_decoder_sim.decoders.adapters import beamsearch
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

try:
    _VERSION = metadata.version("beam-search-decoder")
except metadata.PackageNotFoundError:
    _VERSION = None
if _VERSION != "0.1.0+qec.1":
    pytest.skip("requires the historical BeamSearch 0.1.0+qec.1 wheel", allow_module_level=True)
_NATIVE = pytest.importorskip("beam_search_decoder._beam_search_decoder")
_SAMPLE = "51" * 32
_MODEL = Path(__file__).parent / "extended_fixtures/aliases.dem"
_COUNTERS = ("total_bp_iterations", "branches_explored", "rounds_executed", "solutions_found")


def _view(text):
    dem = stim.DetectorErrorModel(text)
    raw = str(dem)
    detectors = tuple(range(dem.num_detectors))
    spec = DemMatrixSpec()
    model = build_dem_matrices(raw, spec=spec, detector_map=detectors)
    return PreparedView(
        "xyz",
        dem.num_detectors,
        dem.num_observables,
        detectors,
        raw,
        None,
        sha256(raw.encode()).hexdigest(),
        matrix_model=model,
    )


def _resolved(view, parameters=None, metadata=None):
    complete, randomness = beamsearch.resolve_beamsearch(parameters or {}, None, None)
    return ResolvedDecoderSpec(
        "beamsearch_matrix",
        complete,
        beamsearch.METADATA.names if metadata is None else tuple(metadata),
        view.matrix_model.spec,
        "beamsearch-defaults-v1",
        randomness,
        {},
        2,
        _SAMPLE,
    )


def _decode(view, resolved, bits, shot_ids):
    decoder = beamsearch.create_beamsearch(view, resolved, None)
    context = DecodeContext(_SAMPLE, shot_ids, resolved.randomness)
    return decoder.decode_batch(bits, context)


def _assert_equal(left, right):
    np.testing.assert_array_equal(left.estimated_obs_value, right.estimated_obs_value)
    np.testing.assert_array_equal(left.correction_weight, right.correction_weight)
    assert left.metadata.keys() == right.metadata.keys()
    for name in left.metadata:
        np.testing.assert_array_equal(left.metadata[name], right.metadata[name])


def test_native_selected_result_counters_and_zero_reset():
    pcm = sparse.csr_matrix(np.array([[1, 1, 1], [0, 1, 1], [0, 0, 0]], dtype=np.uint8))
    engine = _NATIVE.BeamSearchDecoder(
        pcm,
        [0.11, 0.13, 0.17],
        max_rounds=2,
        beam_width=2,
        num_results=9,
        initial_iters=3,
        iters_per_round=2,
    )
    syndrome = np.array([1, 9, 1, 9, 0, 9], dtype=np.int32)[::2]
    assert not syndrome.flags.c_contiguous
    first = engine.decode(syndrome)
    np.testing.assert_array_equal(first, [0, 0, 1])
    assert first.dtype == np.int32
    assert not engine.converge
    assert engine.selected_native_converged and engine.returned_consistent
    # An independent native trace captured 14 sweeps, six branches and two rounds.
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (14, 6, 2, 1)
    assert engine.termination_reason == _NATIVE.TerminationReason.BUDGET_WITH_SOLUTION
    zero = np.zeros(3, dtype=np.uint8)
    np.testing.assert_array_equal(engine.decode(zero), zero)
    np.testing.assert_array_equal(engine.decoding, zero)
    np.testing.assert_array_equal(engine.log_prob_ratios, zero)
    assert engine.iter == 0 and engine.converge
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (0, 0, 0, 1)
    assert engine.termination_reason == _NATIVE.TerminationReason.ZERO_SYNDROME
    np.testing.assert_array_equal(engine.decode(syndrome), first)
    np.testing.assert_array_equal(syndrome, [1, 1, 0])
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (14, 6, 2, 1)


def test_failed_native_shot_reuse_matches_fresh_engine():
    pcm = np.array([[1, 1], [0, 0]], dtype=np.uint8)

    def fresh():
        return _NATIVE.BeamSearchDecoder(pcm, [0.11, 0.13], 2, 2, 1, 0, 2)

    engine = fresh()
    success = np.array([1, 0], dtype=np.uint8)
    failure = np.array([0, 1], dtype=np.uint8)
    np.testing.assert_array_equal(engine.decode(success), [0, 1])
    assert engine.termination_reason == _NATIVE.TerminationReason.REQUESTED_SOLUTIONS
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (1, 1, 1, 1)
    np.testing.assert_array_equal(engine.decode(failure), fresh().decode(failure))
    np.testing.assert_array_equal(engine.decoding, [0, 0])
    assert not engine.selected_native_converged and not engine.returned_consistent
    assert engine.termination_reason == _NATIVE.TerminationReason.BUDGET_WITHOUT_SOLUTION
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (12, 6, 2, 0)
    np.testing.assert_array_equal(engine.decode(success), [0, 1])


def test_native_multiple_results_keep_internal_convergence_and_parity_distinct():
    # Repeated fixed-variable decisions can make the legacy reduced syndrome
    # predicate succeed even though the retained full correction fails parity.
    view = _view("error(0.1) D0 L0")
    parameters = {
        "num_results": 3,
        "initial_iters": 1,
        "iters_per_round": 1,
        "max_rounds": 2,
        "beam_width": 2,
    }
    resolved = _resolved(view, parameters)
    result = _decode(view, resolved, np.ones((1, 1), dtype=bool), np.array([5], dtype=np.int64))
    assert result.estimated_obs_value.tolist() == [[False]]
    assert result.correction_weight.tolist() == [0.0]
    assert result.metadata["beamsearch.native_converged"].tolist() == [True]
    assert result.metadata["beamsearch.syndrome_consistent"].tolist() == [False]
    assert result.metadata["beamsearch.solutions_found"].tolist() == [3]
    assert result.metadata["beamsearch.termination_reason"].tolist() == [2]


def test_native_subnormal_prior_retains_finite_initial_log_odds():
    decoder = _NATIVE.BeamSearchDecoder(
        np.array([[1]], dtype=np.uint8), [np.nextafter(0.0, 1.0)], initial_iters=1
    )
    np.testing.assert_array_equal(decoder.decode(np.array([1], dtype=np.uint8)), [1])
    assert decoder.total_bp_iterations == 1 and decoder.returned_consistent


@pytest.mark.parametrize(
    "invalid",
    [
        np.array([], dtype=np.uint8),
        np.array([1], dtype=np.uint8),
        np.array([1, 1, 1], dtype=np.uint8),
        np.array([[1, 1]], dtype=np.uint8),
        np.array([1, 2], dtype=np.uint8),
        np.array([1, -1], dtype=np.int16),
        np.array([1.0, 0.0]),
        np.array([1, 0], dtype=object),
        [1, 0],
    ],
)
def test_native_rejects_unsafe_syndromes(invalid):
    engine = _NATIVE.BeamSearchDecoder(np.eye(2, dtype=np.uint8), [0.12, 0.18])
    engine.decode(np.array([1, 0], dtype=np.uint8))
    with pytest.raises((ValueError, TypeError), match="syndrome"):
        engine.decode(invalid)
    assert engine.termination_reason == _NATIVE.TerminationReason.NOT_RUN
    assert tuple(getattr(engine, name) for name in _COUNTERS) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    "pcm,priors,params",
    [
        (np.zeros((2, 3, 1)), [0.1] * 3, {}),
        (np.array([[1, -1]]), [0.1, 0.1], {}),
        (sparse.coo_matrix(([1, 1], ([0, 0], [0, 0])), shape=(1, 1)), [0.1], {}),
        (np.eye(2), [0.1], {}),
        (np.eye(2), [[0.1, 0.2]], {}),
        (np.eye(2), [0.1, np.nan], {}),
        (np.eye(2), [0, 0.1], {}),
        (np.eye(2), [1, 0.1], {}),
        (np.eye(2), [0.5, 0.1], {}),
        (np.eye(2), [0.1, 0.1], {"beam_width": True}),
        (np.eye(2), [0.1, 0.1], {"max_rounds": 0}),
        (np.eye(2), [0.1, 0.1], {"iters_per_round": 0}),
        (np.eye(2), [0.1, 0.1], {"num_results": 0}),
        (np.eye(2), [0.1, 0.1], {"initial_iters": 2**31 - 1}),
        (np.eye(2), [0.1, 0.1], {"beam_width": 2**29}),
        (
            np.eye(2),
            [0.1, 0.1],
            {
                "beam_width": (2**31 - 1) // 4,
                "max_rounds": 2**31 - 2,
                "iters_per_round": 2**31 - 2,
            },
        ),
    ],
)
def test_native_rejects_invalid_construction(pcm, priors, params):
    with pytest.raises((TypeError, ValueError)):
        _NATIVE.BeamSearchDecoder(pcm, priors, **params)


def test_matrix_adapter_matches_native_correction_and_independent_science():
    view = _view(_MODEL.read_text())
    model = view.matrix_model
    # One duplicate pair becomes one column, and equal checks with different logical support survive.
    assert (model.num_detectors, model.num_observables, model.num_mechanisms) == (3, 3, 6)
    assert model.H[:, 0].toarray().tolist() == model.H[:, 1].toarray().tolist()
    assert not np.array_equal(model.O[:, 0].toarray(), model.O[:, 1].toarray())
    assert model.H[:, -1].nnz == 0 and model.O[:, -1].nnz == 1
    resolved = _resolved(view)
    bits = np.array([[x & 1, (x >> 1) & 1, (x >> 2) & 1] for x in range(8)], dtype=bool)
    context = DecodeContext(_SAMPLE, np.arange(100, 108, dtype=np.int64), resolved.randomness)
    engine = _NATIVE.BeamSearchDecoder(model.H, model.priors, **resolved.parameters)
    test = beamsearch.create_beamsearch(view, resolved, None)
    assert test.descriptor.correction_weight.model_hash == model.model_hash
    assert test.descriptor.metadata_roles == (
        ("syndrome_consistent", "beamsearch.syndrome_consistent"),
        ("native_converged", "beamsearch.native_converged"),
    )
    np.testing.assert_array_equal(_NATIVE.io_test(model.H).toarray(), model.H.toarray())
    result = test.decode_batch(bits, context)
    for row, syndrome in enumerate(bits):
        correction = engine.decode(syndrome)
        expected_o = (model.O.toarray() @ correction) % 2
        expected_h = (model.H.toarray() @ correction) % 2
        log_odds = np.log1p(-model.priors) - np.log(model.priors)
        weights = np.sum(log_odds[correction.astype(bool)], dtype=np.float64)
        np.testing.assert_array_equal(result.estimated_obs_value[row], expected_o)
        assert result.correction_weight[row] == pytest.approx(weights, rel=2e-15, abs=2e-15)
        assert result.metadata["beamsearch.syndrome_consistent"][row] == np.array_equal(
            expected_h, syndrome
        )
        assert (
            result.metadata["beamsearch.native_converged"][row] == engine.selected_native_converged
        )
        assert result.metadata["beamsearch.termination_reason"][row] == engine.termination_reason
        for field in _COUNTERS:
            assert result.metadata[f"beamsearch.{field}"][row] == getattr(engine, field)
    for item in test.descriptor.metadata_schema.fields:
        assert result.metadata[item.name].dtype == np.dtype(item.dtype)


def test_matrix_adapter_preserves_counters_across_spawn_and_order():
    view = _view(_MODEL.read_text())
    resolved = _resolved(view)
    bits = np.array([[1, 1, 1], [0, 0, 0], [1, 1, 0], [1, 1, 1]], dtype=bool)
    ids = np.array([38, 77, 81, 102], dtype=np.int64)
    expected = _decode(view, resolved, bits, ids)
    with ProcessPoolExecutor(mp_context=get_context("spawn"), max_workers=1) as workers:
        shifted = workers.submit(_decode, view, resolved, bits[::-1], ids[::-1]).result()
    np.testing.assert_array_equal(shifted.estimated_obs_value[::-1], expected.estimated_obs_value)
    np.testing.assert_array_equal(shifted.correction_weight[::-1], expected.correction_weight)
    for name in shifted.metadata:
        np.testing.assert_array_equal(shifted.metadata[name][::-1], expected.metadata[name])
    again = _decode(view, resolved, bits, ids)
    _assert_equal(again, expected)
    for row, (syndrome, shot) in enumerate(zip(bits, ids, strict=True)):
        singleton = _decode(view, resolved, syndrome[None, :], np.asarray([shot]))
        np.testing.assert_array_equal(
            singleton.estimated_obs_value[0], expected.estimated_obs_value[row]
        )
        assert singleton.correction_weight[0] == expected.correction_weight[row]
        for name in singleton.metadata:
            assert singleton.metadata[name][0] == expected.metadata[name][row]


@pytest.mark.parametrize(
    "text,syndrome,consistent",
    [
        ("error(0.01) L0\nlogical_observable L1", np.zeros((1, 0), dtype=bool), True),
        ("detector D0\nlogical_observable L0", np.ones((1, 1), dtype=bool), False),
    ],
)
def test_empty_native_dimensions_preserve_observables(text, syndrome, consistent):
    view = _view(text)
    resolved = _resolved(view)
    output = _decode(view, resolved, syndrome, np.array([11], dtype=np.int64))
    assert output.estimated_obs_value.shape == (1, view.num_observables)
    assert not output.estimated_obs_value.any()
    assert output.correction_weight.tolist() == [0.0]
    assert output.metadata["beamsearch.syndrome_consistent"].tolist() == [consistent]


def test_resources_and_selected_metadata(monkeypatch):
    view = _view(_MODEL.read_text())
    selected = ("beamsearch.syndrome_consistent",)
    one = _resolved(view, {"beam_width": 1}, metadata=selected)
    many = _resolved(view, {"beam_width": 15}, metadata=selected)
    estimate_one = beamsearch.estimate_beamsearch(view, one)
    estimate_many = beamsearch.estimate_beamsearch(view, many)
    assert estimate_one.kind == estimate_many.kind == "conservative"
    assert estimate_one.retained_bytes == estimate_many.retained_bytes
    assert estimate_one.construction_peak_bytes > estimate_one.retained_bytes
    assert estimate_one.temporary_bytes_per_shot < estimate_many.temporary_bytes_per_shot
    assert estimate_one.output_bytes_per_shot == view.num_observables + 9
    decoder = beamsearch.create_beamsearch(view, one, None)
    assert decoder.working_memory_bytes() <= estimate_one.retained_bytes
    bits = np.zeros((2, view.num_detectors), dtype=bool)
    context = DecodeContext(_SAMPLE, np.array([1, 2], dtype=np.int64), one.randomness)
    assert decoder.decode_batch(bits, context).metadata.keys() == set(selected)
    empty = DecodeContext(_SAMPLE, np.empty(0, dtype=np.int64), one.randomness)
    assert decoder.decode_batch(bits[:0], empty).estimated_obs_value.shape == (
        0,
        view.num_observables,
    )
    other = replace(context, sample_set_id="aa" * 32)
    with pytest.raises(ValueError, match="context"):
        decoder.decode_batch(bits, other)

    def unexpected(*_, **__):
        raise AssertionError("unsafe constructor must not run")

    monkeypatch.setattr(_NATIVE, "BeamSearchDecoder", unexpected)
    with pytest.raises(ValueError, match="exceeds"):
        beamsearch.create_beamsearch(view, many, ResourceContext(max_workspace_bytes=1))
