"""Scientific parity and prepared-campaign checks using the actual IonQ binding."""

import json
import os
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import metadata, util
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.benchmark.runtime.resources import discover_resources
from qec_decoder_sim.campaign import (
    load_campaign_lock,
    load_runtime_profile,
    preflight_campaign,
    prepare_campaign,
    run_campaign,
)
from qec_decoder_sim.campaign.pbs import submit_campaign
from qec_decoder_sim.decoder_api import DecodeContext, PreparedView, ResourceContext
from qec_decoder_sim.decoders import DecoderSpec, ResolvedDecoderSpec, compile_decoder
from qec_decoder_sim.decoders.adapters import beamsearch_stock as stock
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

_SAMPLE = "61" * 32
_WITNESS = """error(0.11) D0 L0
error(0.13) D0 D1 L1
error(0.17) D0 D1 L2
detector D2
logical_observable L3"""
_SEARCH = {
    "initial_iters": 3,
    "iters_per_round": 2,
    "max_rounds": 2,
    "beam_width": 2,
    "num_results": 9,
}
_WIDE = {
    "initial_iters": 40,
    "iters_per_round": 30,
    "max_rounds": 20,
    "beam_width": 64,
    "num_results": 32,
}
_ORACLE = r"""
import json
import sys
import numpy as np
from scipy.sparse import csr_matrix
from beam_search_decoder import BeamSearchDecoder

raw = json.load(sys.stdin)
shape, data, indices, indptr = raw["matrix"]
checks = csr_matrix((np.asarray(data, dtype=np.uint8), indices, indptr), shape=shape)
priors = np.array(raw["priors"], dtype=np.float64)

def construct():
    return BeamSearchDecoder(pcm=checks.copy(), error_channel=priors.copy(), **raw["settings"])

engine = construct()
effective = {name: getattr(engine, name) for name in raw["setting_names"]}
rows = []
for syndrome in np.asarray(raw["syndromes"], dtype=np.uint8):
    if raw["policy"] == "fresh":
        engine = construct()
    rows.append([engine.decode(syndrome).tolist(), engine.converge])
json.dump({"effective": effective, "rows": rows}, sys.stdout)
"""


@pytest.fixture
def public_binding():
    if util.find_spec("beam_search_decoder") is None:
        pytest.skip("requires the official public BeamSearch in-place build")
    try:
        installed = metadata.version("beam-search-decoder")
    except metadata.PackageNotFoundError:
        installed = None
    if installed == "0.1.0+qec.1":
        pytest.skip("requires the public BeamSearch binding, independent of the patched wheel")


def _prepared(parameters, *, raw=_WITNESS, metadata_names=None, spec=None):
    model = build_dem_matrices(raw, spec=spec or DemMatrixSpec())
    view = PreparedView(
        "xyz",
        model.num_detectors,
        model.num_observables,
        model.detector_map,
        raw,
        None,
        sha256(raw.encode()).hexdigest(),
        matrix_model=model,
    )
    settings, rng = stock.resolve_beamsearch_stock(parameters, None, None)
    resolved = ResolvedDecoderSpec(
        "beamsearch_stock_matrix",
        settings,
        metadata_names,
        model.spec,
        "stock-native-test",
        rng,
        {},
        2,
        _SAMPLE,
    )
    return view, resolved


def _direct(model, syndromes, parameters, *, policy=None):
    checks = model.H
    envelope = {
        "matrix": [
            checks.shape,
            checks.data.tolist(),
            checks.indices.tolist(),
            checks.indptr.tolist(),
        ],
        "priors": model.priors.tolist(),
        "settings": parameters,
        "setting_names": [
            "max_rounds",
            "beam_width",
            "num_results",
            "initial_iters",
            "iters_per_round",
        ],
        "syndromes": syndromes.tolist(),
        "policy": policy or ("fresh" if parameters.get("initial_iters") == 0 else "reused"),
    }
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _ORACLE],
        input=json.dumps(envelope),
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    data = json.loads(result.stdout)
    rows, flags = zip(*data["rows"], strict=True)
    return np.asarray(rows, dtype=np.uint8), np.asarray(flags), data["effective"]


def _context(resolved, indices):
    return DecodeContext(_SAMPLE, np.asarray(indices, dtype=np.int64), resolved.randomness)


def _corrections(adapter, syndromes, resolved, monkeypatch):
    captured = []
    native = adapter._native.decode

    def capture(row):
        correct = native(row)
        captured.append(np.frombuffer(correct, dtype=np.uint8).copy())
        return correct

    with monkeypatch.context() as patch:
        patch.setattr(adapter._native, "decode", capture)
        results = adapter.decode_batch(syndromes, _context(resolved, range(len(syndromes))))
    return np.asarray(captured), results


def _assert_scoring(model, corrected, syndromes, results):
    np.testing.assert_array_equal(results.estimated_obs_value, (model.O @ corrected.T).T % 2)
    expected = [
        sum(np.log1p(-model.priors[row == 1]) - np.log(model.priors[row == 1])) for row in corrected
    ]
    np.testing.assert_allclose(results.correction_weight, expected, rtol=1e-14, atol=1e-14)
    consistent = ((model.H @ corrected.T).T % 2 == syndromes).all(axis=1)
    np.testing.assert_array_equal(results.metadata[stock.SYNDROME_CONSISTENT], consistent)


@pytest.mark.parametrize(
    "settings",
    [
        {},
        _SEARCH,
        _WIDE,
        {"max_rounds": 0, "beam_width": 0, "num_results": 0},
        {"initial_iters": 0},
        {"initial_iters": 0, "iters_per_round": 0},
        {"iters_per_round": 0},
    ],
    ids=[
        "default",
        "multi-result",
        "wide",
        "normalized",
        "fresh",
        "zero-sweeps",
        "zero-branch-sweeps",
    ],
)
def test_public_stock_configuration_and_returned_correction(public_binding, settings, monkeypatch):
    raw = _WITNESS + "\nerror(0.5) L0\nerror(0.63) D1 L2"
    view, resolved = _prepared(settings, raw=raw)
    bits = np.asarray([[1, 1, 0], [0, 0, 0], [1, 0, 0], [0, 0, 1], [1, 1, 0]], dtype=np.bool_)
    direct, _, effective = _direct(view.matrix_model, bits, settings)
    assert dict(resolved.parameters["native_effective"]) == effective
    if settings == {"max_rounds": 0, "beam_width": 0, "num_results": 0}:
        assert (effective["max_rounds"], effective["beam_width"], effective["num_results"]) == (
            1,
            8,
            5,
        )
    adapter = stock.create_beamsearch_stock(view, resolved)
    try:
        corrected, results = _corrections(adapter, bits, resolved, monkeypatch)
        np.testing.assert_array_equal(corrected, direct)
        _assert_scoring(view.matrix_model, corrected, bits, results)
        assert adapter.descriptor.batch_invariant
        assert adapter.descriptor.iteration_units == ()
        assert adapter.descriptor.metadata_roles == (
            ("syndrome_consistent", stock.SYNDROME_CONSISTENT),
        )
    finally:
        adapter.close()


def test_native_convergence_disagreement_keeps_actual_correction(public_binding, monkeypatch):
    view, resolved = _prepared(_SEARCH)
    bits = np.array([[1, 1, 0], [0, 0, 0], [0, 0, 1]], dtype=bool)
    oracle, raw_flags, _ = _direct(view.matrix_model, bits, _SEARCH)
    assert oracle[0].tolist() == [0, 0, 1]
    assert not raw_flags[0]
    adapter = stock.create_beamsearch_stock(view, resolved)
    try:
        corrected, results = _corrections(adapter, bits, resolved, monkeypatch)
        np.testing.assert_array_equal(corrected, oracle)
        _assert_scoring(view.matrix_model, corrected, bits, results)
        assert results.metadata[stock.SYNDROME_CONSISTENT].tolist() == [True, True, False]
    finally:
        adapter.close()


def test_zero_initial_sweeps_avoid_the_upstream_stale_correction(public_binding, monkeypatch):
    options = {**_SEARCH, "initial_iters": 0, "num_results": 1}
    view, resolved = _prepared(options)
    bits = np.array([[1, 0, 0], [0, 0, 0], [1, 1, 0], [1, 0, 0]], dtype=bool)
    fresh, _, _ = _direct(view.matrix_model, bits, options, policy="fresh")
    reuse, _, _ = _direct(view.matrix_model, bits, options, policy="reused")
    assert fresh[2].tolist() == [0, 0, 0]
    assert reuse[2].tolist() == [1, 0, 0]
    adapter = stock.create_beamsearch_stock(view, resolved)
    try:
        corrected, results = _corrections(adapter, bits, resolved, monkeypatch)
        np.testing.assert_array_equal(corrected, fresh)
        _assert_scoring(view.matrix_model, corrected, bits, results)
        assert not results.metadata[stock.SYNDROME_CONSISTENT][2]
    finally:
        adapter.close()


def test_tied_priors_and_selected_metadata(public_binding):
    view, resolved = _prepared(
        {},
        raw="error(0.13) D0 L0\nerror(0.13) D0 L1",
        metadata_names=(),
        spec=DemMatrixSpec(merge_policy="none"),
    )
    bits = np.asarray([[True], [False], [True]])
    expected, _, _ = _direct(view.matrix_model, bits, {})
    adapter = stock.create_beamsearch_stock(view, resolved)
    try:
        actual = adapter.decode_batch(bits, _context(resolved, range(len(bits))))
        assert actual.metadata == {}
        np.testing.assert_array_equal(
            actual.estimated_obs_value, (view.matrix_model.O @ expected.T).T % 2
        )
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "parameters",
    [
        {"pcm": None},
        {"error_channel": [0.1]},
        {"max_iterations": 5},
        {"beam_width": 2**29},
        {"max_rounds": 2**31 - 1},
        {"num_results": True},
        {"initial_iters": -1},
        {"iters_per_round": 2**31 - 1},
    ],
)
def test_reject_parameter_typos_and_native_size_overflow(parameters):
    with pytest.raises(ValueError, match=r"BeamSearch stock"):
        stock.resolve_beamsearch_stock(parameters, None, None)


@pytest.mark.parametrize(
    "raw", ["detector D0\nlogical_observable L0", "error(1) D0 L0", "error(5e-324) D0 L0"]
)
def test_reject_invalid_models_before_native_calls(raw):
    view, resolved = _prepared({}, raw=raw)
    with pytest.raises(ValueError, match=r"variable|prior|odds"):
        stock.estimate_beamsearch_stock(view, resolved)


def test_workspace_and_shape_errors_are_bounded(public_binding):
    view, resolved = _prepared({})
    _, wide = _prepared(_WIDE)
    one = stock.estimate_beamsearch_stock(view, resolved)
    assert stock.estimate_beamsearch_stock(view, wide).retained_bytes > one.retained_bytes
    with pytest.raises(ValueError, match=r"workspace bytes"):
        stock.create_beamsearch_stock(view, resolved, ResourceContext(max_workspace_bytes=1))
    adapter = stock.create_beamsearch_stock(view, resolved)
    context = _context(resolved, [101])
    try:
        for invalid in ([[1, 1]], [[1, 1, 0, 0]], [[2, 1, 0]], [[1.0, 1.0, 0.0]], [1, 1, 0]):
            with pytest.raises(ValueError, match="detectors must"):
                adapter.decode_batch(invalid, context)
        assert adapter.decode_batch([[1, 1, 0]], context).count == 1
        adapter._native._process.kill()
        adapter._native._process.wait()
        with pytest.raises(RuntimeError, match="BeamSearch stock process stopped"):
            adapter.decode_batch([[1, 1, 0]], context)
    finally:
        adapter.close()


def test_registry_rejects_patched_metadata(public_binding):
    view, _ = _prepared({})
    with pytest.raises(ValueError, match="does not support metadata"):
        compile_decoder(
            DecoderSpec("beamsearch_stock_matrix", metadata=("beamsearch.native_converged",)), view
        )


def _spawn_stock_origins():
    view, _ = _prepared({})
    compiled = compile_decoder(DecoderSpec("beamsearch_stock_matrix"), view)
    try:
        bits = np.asarray([[True, True, False]])
        context = DecodeContext(_SAMPLE, np.array([11], dtype=np.int64), stock._RANDOMNESS)
        return (
            os.getpid(),
            compiled._decoder._native.startup,
            compiled.decode_batch(bits, context).count,
        )
    finally:
        compiled.close()


def test_spawned_worker_reads_path_only_registration(public_binding, monkeypatch):
    monkeypatch.delenv("PYTHONPATH", raising=False)
    _, origins, _ = stock.probe_dependencies()
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        pid, observed, rows = pool.submit(_spawn_stock_origins).result(timeout=30)
    assert pid != os.getpid()
    assert observed == origins
    assert rows == 1


def _campaign():
    return {
        "schema_version": 4,
        "experiment": {"name": "beamsearch_stock_bb72"},
        "sources": [
            {
                "id": "bb",
                "kind": "builtin",
                "provider": "builtin.gong_bb_memory",
                "provider_version": 1,
                "parameters": {
                    "code": "bb72",
                    "rounds": 6,
                    "p": 0.003,
                    "memory_basis": "Z",
                    "noise_profile": "gong.ibm_circuit_noise.v1",
                    "hzh": False,
                },
            }
        ],
        "decoders": [
            {"id": "stock", "adapter": "beamsearch_stock_matrix", "views": ["z_only"]},
            {
                "id": "peer",
                "adapter": "relay_bp_matrix",
                "views": ["z_only"],
                "parameters": {"pre_iter": 1, "num_sets": 0, "set_max_iter": 0},
            },
        ],
        "sampling": {"root_seed": 410215, "max_shots": 128},
        "analysis": {"metrics": {"bb": "logical_endpoint"}},
    }


def _runtime(path, store, *, cpus, task, microbatch, pbs=False):
    scheduler = {"kind": "local"}
    if pbs:
        scheduler = {
            "kind": "pbs",
            "cpus_per_node": 3,
            "memory": "4gb",
            "walltime": "00:10:00",
            "environment": {"kind": "python", "executable": sys.executable},
        }
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "execution": {
                    "cpus": cpus,
                    "tuning": {"task_shots": task, "decoder_microbatch_shots": microbatch},
                },
                "storage": {"path": str(store), "compaction": False},
                "scheduler": scheduler,
            }
        )
    )
    return load_runtime_profile(path)


def _rows(path):
    results = defaultdict(list)
    for batch in open_dataset(path).iter_batches(rows_per_batch=23):
        results[batch.decoder_case_id, batch.sample_set_id].append(
            (
                batch.shot_id,
                batch.actual_obs_value,
                batch.decoder.estimated_obs_value,
                batch.decoder.correction_weight,
                batch.logical_mismatch,
                *batch.decoder.metadata.values(),
            )
        )
    return {
        key: tuple(np.concatenate(column) for column in zip(*batches, strict=True))
        for key, batches in results.items()
    }


def test_bb72_stock_campaign_continues_from_installed_binding(
    public_binding, tmp_path, monkeypatch
):
    cpus = min(3, discover_resources().cpu_limit)
    if cpus < 2:
        pytest.skip("requires two available CPUs for the spawned worker path")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    lock = prepare_campaign(
        _campaign(), output=tmp_path / "ready/benchmark.lock.json", offline=True
    )
    [point] = lock.points
    selected, peer = point["cases"]
    assert "source_provenance" in selected["installation_witness"]
    assert "installation_witness" not in peer
    released = load_campaign_lock(lock.path)
    installed = next(
        item
        for item in released.installation["decoders"]
        if item["adapter"] == "beamsearch_stock_matrix"
    )
    assert Path(installed["module_origins"]["beam_search_decoder._beam_search_decoder"]).is_file()
    assert "beam_search_decoder" not in sys.modules

    data = tmp_path / "continued"
    prefix = _runtime(tmp_path / "serial.yaml", data, cpus=1, task=19, microbatch=1)
    assert run_campaign(released, runtime=prefix, max_shots=64).decoder_rows == 128
    before = _rows(data)
    old_segments = {
        p: sha256(p.read_bytes()).hexdigest() for p in data.glob("points/*/segments/*.parquet")
    }
    assert old_segments

    resumed = _runtime(tmp_path / "parallel.yaml", data, cpus=cpus, task=13, microbatch=4)
    [capacity] = preflight_campaign(released, runtime=resumed)["points"]
    assert capacity["runtime_plan"]["workers"] == cpus - 1
    assert run_campaign(released, runtime=resumed).decoder_rows == 256
    continued = _rows(data)
    assert set(continued) == set(before)
    assert all(sha256(p.read_bytes()).hexdigest() == digest for p, digest in old_segments.items())
    assert open_dataset(data).verify().column("shots").to_pylist() == [128, 128]

    fresh = tmp_path / "fresh"
    actual = _runtime(tmp_path / "fresh.yaml", fresh, cpus=1, task=31, microbatch=8)
    assert run_campaign(released, runtime=actual).decoder_rows == 256
    independent = _rows(fresh)
    assert continued.keys() == independent.keys()
    for key, columns in continued.items():
        assert key[1] == point["sample_set_id"]
        np.testing.assert_array_equal(columns[0], np.arange(128))
        for index, column in enumerate(columns):
            np.testing.assert_array_equal(column[:64], before[key][index])
            np.testing.assert_array_equal(column, independent[key][index])

    pbs = _runtime(
        tmp_path / "pbs.yaml", tmp_path / "pbs", cpus=cpus, task=19, microbatch=4, pbs=True
    )
    result = submit_campaign(released, runtime=pbs, output=tmp_path / "jobs", dry_run=True)
    [job] = result["jobs"]
    subprocess.run(["sh", "-n", job["script"]], check=True)
    assert str(sys.executable) in Path(job["script"]).read_text()

    changed = _campaign()
    changed["decoders"][0]["parameters"] = {"beam_width": 10}
    new = prepare_campaign(changed, output=tmp_path / "changed/benchmark.lock.json", offline=True)
    [next_point] = new.points
    next_selected, next_peer = next_point["cases"]
    assert next_point["sample_set_id"] == point["sample_set_id"]
    assert next_selected["record"]["decoder_case_id"] != selected["record"]["decoder_case_id"]
    assert next_peer["record"]["decoder_case_id"] == peer["record"]["decoder_case_id"]
