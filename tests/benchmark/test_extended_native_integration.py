"""Registry conformance across the five matrix engines in the historical release."""

import hashlib
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import numpy as np
import pytest
import stim
import yaml
from test_platform_campaign import _experiment

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.campaign import load_runtime_profile, prepare_campaign, run_campaign
from qec_decoder_sim.decoder_api import DecodeContext, DecoderPointContext, PreparedView
from qec_decoder_sim.decoders import (
    DecoderSpec,
    ResolvedDecoderSpec,
    compile_resolved_decoder,
    resolve_decoder,
)
from qec_decoder_sim.dem_manager import build_dem_matrices

_CASES = (
    ("mero_bp_matrix", "mero_bp", {"max_iterations": 12}),
    ("relay_bp_matrix", "relay_bp", {"pre_iter": 6, "num_sets": 2, "set_max_iter": 4}),
    ("priortilt_matrix", "priortilt_rs", {"initial_iters": 6, "max_rounds": 3, "round_len": 4}),
    (
        "beamsearch_matrix",
        "beam_search_decoder",
        {"initial_iters": 6, "max_rounds": 3, "iters_per_round": 4},
    ),
    ("tesseract_matrix", "tesseract_decoder", {"pqlimit": 2000}),
)
_HISTORICAL_WHEELS = {
    "beam_search_decoder": ("beam-search-decoder", "0.1.0+qec.1"),
    "tesseract_decoder": ("tesseract-decoder", "0.1.1.dev20261117025421+qec.1"),
}


def _require_engine(module):
    if module in _HISTORICAL_WHEELS:
        name, required = _HISTORICAL_WHEELS[module]
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            installed = None
        if installed != required:
            pytest.skip(f"requires the historical {name} {required} wheel")
        return
    pytest.importorskip(module)


def test_tesseract_import_preserves_peer_engines_floating_point_environment():
    _require_engine("tesseract_decoder")
    _require_engine("beam_search_decoder")
    code = """
import numpy as np
from beam_search_decoder import BeamSearchDecoder

prior = float.fromhex('0x0.0000000000001p-1022')
assert prior > 0
from tesseract_decoder import tesseract
assert tesseract.TesseractConfig
assert prior > 0, 'Loading Tesseract changed denormal handling for other engines'
decoder = BeamSearchDecoder(np.array([[1]], dtype=np.uint8), [prior], initial_iters=1)
assert decoder.decode(np.array([1], dtype=np.uint8)).tolist() == [1]
"""
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.parametrize("adapter, dependency, parameters", _CASES)
def test_five_native_adapters_preserve_model_and_exact_shot_replay(adapter, dependency, parameters):
    _require_engine(dependency)
    path = Path(__file__).with_name("extended_fixtures") / "aliases.dem"
    dem = str(stim.DetectorErrorModel(path.read_text()))
    model = build_dem_matrices(dem)
    view = PreparedView(
        "xyz",
        model.num_detectors,
        model.num_observables,
        model.detector_map,
        dem,
        None,
        hashlib.sha256(dem.encode()).hexdigest(),
        matrix_model=model,
    )
    point = DecoderPointContext("a4" * 32)
    spec = resolve_decoder(DecoderSpec(adapter, parameters), view, point=point)
    restored = ResolvedDecoderSpec.from_dict(spec.to_dict())
    assert restored.to_dict() == spec.to_dict()
    actual = compile_resolved_decoder(spec, view)
    assert actual.descriptor.correction_weight.model_hash == model.model_hash
    assert "syndrome_consistent" in dict(actual.descriptor.metadata_roles)
    syndromes = np.asarray(
        [[0, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 0], [0, 0, 0]],
        dtype=bool,
    )
    ids = np.asarray([1, 9, 11, 13, 17, 2**32 + 19], dtype=np.int64)
    order = np.asarray([3, 1, 5, 4, 0, 2])
    batch = actual.decode_batch(syndromes, DecodeContext(point.sample_set_id, ids, spec.randomness))
    fresh = compile_resolved_decoder(restored, view)
    fields = (
        ("estimated_obs_value", batch.estimated_obs_value),
        ("correction_weight", batch.correction_weight),
        *batch.metadata.items(),
    )
    for index in order:
        result = fresh.decode_batch(
            syndromes[index : index + 1],
            DecodeContext(point.sample_set_id, ids[index : index + 1], restored.randomness),
        )
        for name, expected in fields:
            received = getattr(result, name, result.metadata.get(name))
            np.testing.assert_array_equal(received[0], expected[index])


def test_tesseract_transport_is_committed_and_verified_with_the_matrix(tmp_path):
    _require_engine("tesseract_decoder")
    experiment = _experiment()
    experiment["decoders"] = [
        {
            "id": "tesseract",
            "adapter": "tesseract_matrix",
            "views": ["z_only"],
            "parameters": {"pqlimit": 2000},
        }
    ]
    experiment["sampling"]["max_shots"] = 2
    plan = prepare_campaign(experiment, output=tmp_path / "plan" / "lock.json", offline=True)
    runtime = tmp_path / "runtime.yaml"
    runtime.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "storage": {"path": str(tmp_path / "store")},
                "execution": {"cpus": 1},
            }
        )
    )
    result = run_campaign(plan, runtime=load_runtime_profile(runtime))
    assert result.complete and result.decoder_rows == 2
    dataset = open_dataset(result.path)
    assert dataset.verify().column("shots").to_pylist() == [2]
    [case] = dataset.iter_cases()
    manifest = case.state.record
    [transport] = result.path.rglob("transport.dem")
    assert (
        manifest["view"]["transport_dem_sha256"]
        == hashlib.sha256(transport.read_bytes()).hexdigest()
    )
    transport.write_bytes(transport.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="transport.dem"):
        open_dataset(result.path).verify()
