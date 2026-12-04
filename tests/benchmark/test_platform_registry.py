"""Standalone API and registry checks with real standard native engines."""

import json
import os
import subprocess
import sys
from dataclasses import replace

import numpy as np
import pytest

from qec_decoder_sim.decoder_api import (
    DecodeContext,
    DecoderDescriptorV2,
    DecoderPointContext,
    PreparedView,
)
from qec_decoder_sim.decoders import (
    DecoderSpec,
    ResolvedDecoderSpec,
    compile_resolved_decoder,
    decoder_requirements,
    estimate_resources,
    resolve_decoder,
    verify_implementation,
)
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

_ID = "67" * 32
_POINT = DecoderPointContext(_ID)


def test_registry_listing_in_fresh_process_loads_only_the_public_layer():
    code = """
import sys
from qec_decoder_sim.decoders import adapter_ids
assert set(adapter_ids()) == {
    "pymatching", "relay_bp", "relay_bp_matrix", "paper_relay_check_matrices",
    "chromobius", "chromobius_stock", "mero_bp_matrix",
    "priortilt_matrix", "beamsearch_matrix", "beamsearch_stock_matrix", "tesseract_matrix",
    "tesseract_upstream_matrix", "tesseract_upstream",
}
blocked = (
    "pymatching", "relay_bp", "chromobius", "mero_bp", "yaml", "pyarrow",
    "priortilt_rs", "beam_search_decoder", "tesseract_decoder", "ldpc",
    "qec_decoder_sim.benchmark",
)
assert not {key for key in sys.modules if key.split(".", 1)[0] in blocked}
assert "qec_decoder_sim.benchmark" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], env=os.environ, check=True)
    assert decoder_requirements(DecoderSpec("pymatching")).decomposed
    assert decoder_requirements(DecoderSpec("chromobius_stock")).color_coordinates
    assert decoder_requirements(DecoderSpec("mero_bp_matrix")).matrix_input
    assert decoder_requirements(DecoderSpec("beamsearch_matrix")).matrix_input
    assert decoder_requirements(DecoderSpec("beamsearch_stock_matrix")).matrix_input
    native = decoder_requirements(DecoderSpec("tesseract_upstream"))
    assert native.preserve_full_dem and not native.matrix_input
    assert decoder_requirements(DecoderSpec("tesseract_upstream_matrix")).matrix_input


def test_retired_upstream_beamsearch_case_requires_its_original_environment():
    with pytest.raises(ValueError, match=r"beamsearch_upstream_matrix was retired.*resume"):
        decoder_requirements(DecoderSpec("beamsearch_upstream_matrix"))


def _view():
    text = """error(0.07) D0 D1 L0
error(0.09) D0
error(0.08) D1
"""
    return PreparedView("xyz", 2, 1, (0, 1), text, text, "source-view")


@pytest.mark.parametrize(
    "name, params",
    [
        ("pymatching", {"enable_correlations": True}),
        ("relay_bp", {}),
        ("relay_bp_matrix", {}),
        ("paper_relay_check_matrices", {"input_dem": "raw"}),
    ],
)
def test_standard_native_api2_matches_legacy(name, params):
    from qec_decoder_sim.benchmark import PreparedView as HistoricalView
    from qec_decoder_sim.benchmark import compile_decoder as legacy_compile

    assert HistoricalView is PreparedView
    view = _view()
    preprocessing = None
    if name == "relay_bp_matrix":
        preprocessing = DemMatrixSpec()
        model = build_dem_matrices(view.raw_dem, spec=preprocessing, detector_map=view.detector_map)
        view = replace(view, matrix_model=model)
    spec = DecoderSpec(name, params, preprocessing=preprocessing)
    resolved = resolve_decoder(spec, view, point=_POINT)
    assert resolved == ResolvedDecoderSpec.from_dict(json.loads(json.dumps(resolved.to_dict())))
    assert resolved.protocol_version == 2
    native = compile_resolved_decoder(resolved, view)
    assert isinstance(native.descriptor, DecoderDescriptorV2)
    legacy = legacy_compile(spec, view)
    syndrome = np.asarray([[False, False], [True, True], [True, False], [False, True]])
    ids = np.arange(15, 19, dtype=np.int64)
    expected = legacy.decode_batch(syndrome)
    result = native.decode_batch(syndrome, DecodeContext(_ID, ids, resolved.randomness))
    np.testing.assert_array_equal(result.estimated_obs_value, expected.estimated_obs_value)
    np.testing.assert_array_equal(result.correction_weight, expected.correction_weight)
    for field in expected.metadata:
        np.testing.assert_array_equal(result.metadata[field], expected.metadata[field])
    assert native.descriptor.correction_weight == legacy.descriptor.correction_weight
    assert estimate_resources(resolved, view).retained_bytes > 0
    if name.startswith("relay_bp"):
        assert native.descriptor.metadata_roles == (("syndrome_consistent", "relay_bp.converged"),)
        assert native.descriptor.iteration_units == (("relay_bp.iterations", "bp_iteration"),)
        assert resolved.randomness.policy == "relay-fixed-per-shot-v1"
        assert resolved.parameters["num_sets"] == 300
        assert result.metadata["relay_bp.converged"].all()
    if name == "relay_bp_matrix":
        assert native.descriptor.correction_weight.model_hash == view.matrix_model.model_hash


def test_stock_chromobius_declares_native_cost_and_matches_native_batch():
    import chromobius
    import stim

    from qec_decoder_sim.benchmark import CircuitSpec, build_circuit, prepare_circuit

    if getattr(chromobius, "__version__", None) != "1.1.1" or hasattr(
        chromobius,
        "original_prior_api_version",
    ):
        pytest.skip("This test requires the official Chromobius 1.1.1 wheel")
    point = CircuitSpec(
        "builtin.superdense_color_memory",
        {"distance": 3, "p": 0.002, "rounds": 3},
    )
    view = prepare_circuit(build_circuit(point)).views["xyz"]
    spec = resolve_decoder(DecoderSpec("chromobius_stock"), view, point=_POINT)
    adapter = compile_resolved_decoder(spec, view)
    dem = stim.DetectorErrorModel(view.raw_dem)
    detectors, _, _ = dem.compile_sampler(seed=19).sample(shots=16, bit_packed=False)
    predicted, native_weight = chromobius.compile_decoder_for_dem(
        dem
    ).predict_weighted_obs_flips_from_dets_bit_packed(
        np.packbits(detectors, axis=1, bitorder="little")
    )
    result = adapter.decode_batch(
        detectors, DecodeContext(_ID, np.arange(16, dtype=np.int64), spec.randomness)
    )
    expected = np.unpackbits(predicted, axis=1, bitorder="little", count=1).astype(bool)
    np.testing.assert_array_equal(result.estimated_obs_value, expected)
    np.testing.assert_array_equal(result.correction_weight, native_weight.astype(np.float64))
    weight = adapter.descriptor.correction_weight
    assert (weight.formula, weight.variable_domain, weight.probability_source) == (
        "native_matching_weight",
        "chromobius_mobius_graph_edge",
        "quantized_mobius_graph",
    )


def test_metadata_selection_and_invalid_requested_options_fail_early():
    view = _view()
    with pytest.raises(ValueError, match="does not support metadata"):
        resolve_decoder(DecoderSpec("relay_bp", metadata=["not.available"]), view)
    with pytest.raises(ValueError, match="unknown keys"):
        resolve_decoder(DecoderSpec("pymatching", {"not_a_parameter": True}), view)
    with pytest.raises(ValueError, match="requires at least one tracked observable"):
        resolve_decoder(DecoderSpec("pymatching"), replace(view, num_observables=0))
    spec = resolve_decoder(DecoderSpec("relay_bp", metadata=[]), view)
    adapter = compile_resolved_decoder(spec, view)
    bits = np.zeros((2, view.num_detectors), dtype=bool)
    out = adapter.decode_batch(bits, DecodeContext(_ID, np.array([77, 81]), spec.randomness))
    assert out.count == 2 and not out.metadata
    assert adapter.descriptor.metadata_schema.names == ()
    assert adapter.descriptor.metadata_roles == ()


def test_external_factory_scoped_dependency_and_context(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(tmp_path))
    dist = tmp_path / "test_impl_dependency-0.1.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: test-impl-dependency\nVersion: 0.1\n")
    dep = tmp_path / "test_impl_dependency.py"
    dep.write_text("STATE = 1\n")
    unrelated = tmp_path / "test_unrelated_random_fixture.py"
    unrelated.write_text("STATE = 1\n")
    (tmp_path / "test_portable_decoder.py").write_text(
        """
import numpy as np
import test_impl_dependency
from qec_decoder_sim.decoder_api import (
    CorrectionWeightSpec, DecoderBatch, DecoderDescriptorV2, ImplementationDependency,
)
from qec_decoder_sim.decoders import DecoderRequirements

class Adapter:
    def __init__(self, view):
        self.descriptor = DecoderDescriptorV2(
            CorrectionWeightSpec("prior_log_odds_sum", "fixture", "fixture", view.model_hash),
            batch_invariant=True,
        )

    def decode_batch(self, bits, context):
        return DecoderBatch(
            ((context.shot_ids % 2) == test_impl_dependency.STATE)[:, None],
            np.zeros(len(bits), dtype=np.float64),
        )

def factory(view, resolved, resources):
    return Adapter(view)

factory.requirements = DecoderRequirements()
factory.protocol_version = 2
factory.implementation_dependencies = (
    ImplementationDependency("test-impl-dependency", "test_impl_dependency"),
)
"""
    )
    view = _view()
    spec = resolve_decoder(DecoderSpec("test_portable_decoder:factory"), view, point=_POINT)
    wrapped = compile_resolved_decoder(spec, view)
    result = wrapped.decode_batch(
        np.zeros((2, 2), dtype=bool), DecodeContext(_ID, np.array([1, 2]), spec.randomness)
    )
    assert result.estimated_obs_value[:, 0].tolist() == [True, False]
    origins = verify_implementation(spec)
    assert origins["test_impl_dependency"] == str(dep)
    assert str(tmp_path) not in json.dumps(spec.to_dict())
    unrelated.write_text("STATE = 2\n")
    assert verify_implementation(spec) == origins
    dep.write_text("STATE = 2\n")
    with pytest.raises(ValueError, match="implementation differs"):
        verify_implementation(spec)
