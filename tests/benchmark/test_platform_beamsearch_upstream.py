"""Installed public BeamSearch and its isolated fresh-shot adapter policy."""

import multiprocessing
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from qec_decoder_sim.decoder_api import DecodeContext, PreparedView, ResourceContext
from qec_decoder_sim.decoders import ResolvedDecoderSpec
from qec_decoder_sim.decoders.adapters import beamsearch_upstream as adapter
from qec_decoder_sim.dem_manager import build_dem_matrices

_SAMPLE = "31" * 32
_WITNESS = (
    "error(0.11) D0 L0\n"
    "error(0.13) D0 D1 L1\n"
    "error(0.17) D0 D1 L2\n"
    "detector D2\n"
    "logical_observable L3"
)
_SEARCH = {"initial_iters": 3, "iters_per_round": 2, "max_rounds": 2, "beam_width": 2, "num_results": 9}


@pytest.fixture
def public_native():
    native = pytest.importorskip("beam_search_decoder._beam_search_decoder")
    if hasattr(native, "NATIVE_CONTRACT_VERSION"):
        pytest.skip("requires the original public BeamSearch binding")
    return native


def _prepared(raw=_WITNESS, parameters=_SEARCH, metadata=None):
    model = build_dem_matrices(raw)
    view = PreparedView(
        "full", model.num_detectors, model.num_observables, tuple(range(model.num_detectors)),
        raw, None, "upstream-beamsearch-fixture", matrix_model=model,
    )
    settings, randomness = adapter.resolve_beamsearch(parameters, None, None)
    resolved = ResolvedDecoderSpec(
        "beamsearch_upstream_matrix", settings, metadata, model.spec, "fixture",
        randomness, {}, 2, _SAMPLE,
    )
    return model, view, resolved


def _context(resolved, ids):
    return DecodeContext(_SAMPLE, np.asarray(ids, dtype=np.int64), resolved.randomness)


def _public_outputs(native, model, bits, parameters):
    corrections = np.asarray([
        native.BeamSearchDecoder(model.H.copy(), error_channel=model.priors, **parameters).decode(row)
        for row in bits
    ])
    checks = np.asarray((model.H @ corrections.T).T % 2, dtype=np.bool_)
    observations = np.asarray((model.O @ corrections.T).T % 2, dtype=np.bool_)
    log_odds = np.log1p(-model.priors) - np.log(model.priors)
    costs = np.array([log_odds[np.flatnonzero(correction)].sum() for correction in corrections])
    return observations, costs, np.all(checks == bits, axis=1)


def _rows(batch):
    return (
        batch.estimated_obs_value.tolist(), batch.correction_weight.tolist(),
        batch.metadata[adapter.SYNDROME_CONSISTENT].tolist(),
    )


def _spawned_rows(bits, ids):
    _, view, resolved = _prepared()
    compiled = adapter.create_beamsearch(view, resolved, ResourceContext())
    return _rows(compiled.decode_batch(bits, _context(resolved, ids)))


def test_direct_returned_candidate_and_zero(public_native):
    model, view, resolved = _prepared()
    bits = np.array([[1, 1, 0], [0, 0, 0], [1, 0, 0]], dtype=np.bool_)
    direct = public_native.BeamSearchDecoder(model.H.copy(), error_channel=model.priors, **_SEARCH)
    assert direct.decode(bits[0]).tolist() == [False, False, True]
    assert direct.converge is False
    saved_iteration = direct.iter
    assert direct.decode(bits[1]).tolist() == [False] * 3
    assert direct.iter == saved_iteration

    estimate = adapter.estimate_beamsearch(view, resolved)
    compiled = adapter.create_beamsearch(view, resolved, ResourceContext(estimate.retained_bytes))
    actual = compiled.decode_batch(bits, _context(resolved, [30, 100, 8]))
    expected = _public_outputs(public_native, model, bits, _SEARCH)
    assert _rows(actual) == tuple(array.tolist() for array in expected)
    assert actual.metadata[adapter.SYNDROME_CONSISTENT][0]
    assert compiled.descriptor.metadata_roles == (("syndrome_consistent", adapter.SYNDROME_CONSISTENT),)
    assert compiled.descriptor.iteration_units == ()
    assert resolved.parameters["native_lifecycle"] == "isolated-fresh-instance-per-shot-v1"


def test_alias_logical_only_and_trailing_observable(public_native):
    raw = (Path(__file__).parent / "extended_fixtures" / "aliases.dem").read_text()
    model, view, resolved = _prepared(raw)
    bits = np.array([[1, 0, 1], [0, 0, 0], [0, 1, 0]], dtype=np.bool_)
    assert bits.shape[1] == model.num_detectors
    engine = adapter.create_beamsearch(view, resolved, None)
    result = engine.decode_batch(bits, _context(resolved, [0, 3, 16]))
    assert _rows(result) == tuple(array.tolist() for array in _public_outputs(public_native, model, bits, _SEARCH))


def test_shuffled_batches_and_spawned_workers(public_native):
    model, view, resolved = _prepared()
    order = np.array([3, 0, 2, 1])
    bits = np.array([[1, 1, 0], [0, 0, 1], [0, 0, 0], [1, 0, 0]], dtype=np.bool_)
    ids = np.array([42, 10, 4, 100])
    expected = _public_outputs(public_native, model, bits, _SEARCH)
    engine = adapter.create_beamsearch(view, resolved, None)
    original = engine.decode_batch(bits, _context(resolved, ids))
    shuffled = engine.decode_batch(bits[order], _context(resolved, ids[order]))
    assert _rows(original) == tuple(array.tolist() for array in expected)
    assert _rows(shuffled) == tuple(array[order].tolist() for array in expected)

    with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
        prefix = pool.submit(_spawned_rows, bits[:2], ids[:2])
        suffix = pool.submit(_spawned_rows, bits[2:], ids[2:])
        assert tuple(a + b for a, b in zip(prefix.result(), suffix.result(), strict=True)) == _rows(original)


def test_isolated_real_origins_leave_coordinator_unloaded(public_native):
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from qec_decoder_sim.decoders.adapters.beamsearch_upstream import implementation_origins
paths = implementation_origins()
assert set(paths) == {
    'beam_search_decoder', 'beam_search_decoder._beam_search_decoder', 'ldpc.helpers.scipy_helpers'
}
assert all(Path(path).is_file() for path in paths.values())
assert 'beam_search_decoder' not in sys.modules and 'ldpc' not in sys.modules
"""
    source = Path(adapter.__file__).resolve().parents[3]
    subprocess.run([sys.executable, "-I", "-B", "-c", script, str(source)], check=True)


@pytest.mark.parametrize("metadata", [("beamsearch.native_converged",), ("beamsearch.total_bp_iterations",)])
def test_unsupported_metadata_rejected(metadata):
    _, view, resolved = _prepared(metadata=metadata)
    with pytest.raises(ValueError, match="does not provide metadata"):
        adapter.estimate_beamsearch(view, resolved)


@pytest.mark.parametrize("parameters", [
    {"beam_width": 0}, {"beam_width": 2**29}, {"max_rounds": 2**31 - 1},
    {"num_results": True}, {"initial_iters": -1}, {"iters_per_round": 0},
    {"native_lifecycle": "reuse"}, {"seed": 4},
])
def test_native_parameter_domains(parameters):
    with pytest.raises(ValueError):
        adapter.resolve_beamsearch(parameters, None, None)


def test_invalid_native_priors_rejected_before_allocation():
    _, view, resolved = _prepared("error(5e-324) D0 L0")
    with pytest.raises(ValueError, match="finite native odds"):
        adapter.estimate_beamsearch(view, resolved)


def test_resource_admission_precedes_process_creation(monkeypatch):
    _, view, resolved = _prepared()
    estimate = adapter.estimate_beamsearch(view, resolved)

    def reject_process(*args):
        pytest.fail("an unadmitted model started the native subprocess")

    monkeypatch.setattr(adapter, "BeamSearchProcess", reject_process)
    with pytest.raises(ValueError, match="retained workspace"):
        adapter.create_beamsearch(view, resolved, ResourceContext(estimate.retained_bytes - 1))


@pytest.mark.parametrize("detectors", [
    [[1, 0]], [[0, 1, 0, 0]], [[0, 2, 0]], [[0.0, 1.0, 0.0]], [0, 1, 0],
])
def test_bad_syndrome_rejected_without_disturbing_worker(detectors, public_native):
    _, view, resolved = _prepared()
    engine = adapter.create_beamsearch(view, resolved, None)
    context = _context(resolved, [14])
    with pytest.raises(ValueError, match="detectors must"):
        engine.decode_batch(detectors, context)
    result = engine.decode_batch([[1, 1, 0]], context)
    assert result.estimated_obs_value.tolist() == [[False, False, True, False]]


def test_empty_mechanisms_and_metadata_subset():
    _, view, resolved = _prepared("detector D0\nlogical_observable L0", metadata=())
    result = adapter.create_beamsearch(view, resolved, None).decode_batch(
        np.array([[0], [1]], dtype=np.uint8), _context(resolved, [0, 1])
    )
    assert result.estimated_obs_value.tolist() == [[False], [False]]
    assert result.correction_weight.tolist() == [0.0, 0.0]
    assert result.metadata == {}
