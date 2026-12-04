"""Tesseract's matrix transport, native mapping and bounded search contract."""

from dataclasses import replace
from importlib import metadata
from itertools import product
from pathlib import Path

import numpy as np
import pytest
import stim

from qec_decoder_sim.decoder_api import DecodeContext, PreparedView, ResourceContext
from qec_decoder_sim.decoders import ResolvedDecoderSpec
from qec_decoder_sim.decoders.adapters.tesseract import (
    LOW_CONFIDENCE,
    SYNDROME_CONSISTENT,
    create_tesseract,
    estimate_tesseract,
    resolve_tesseract,
)
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices
from qec_decoder_sim.dem_manager.transport import serialize_matrix_dem

_SAMPLE = "c9" * 32
_ALIASES = Path(__file__).parent / "extended_fixtures" / "aliases.dem"


@pytest.fixture
def tesseract():
    try:
        version = metadata.version("tesseract-decoder")
    except metadata.PackageNotFoundError:
        version = None
    if version != "0.1.1.dev20261117025421+qec.1":
        pytest.skip("requires the historical Tesseract 0.1.1.dev20261117025421+qec.1 wheel")
    distribution = pytest.importorskip("tesseract_decoder")
    assert distribution.tesseract.__file__ == distribution.__file__
    return distribution.tesseract


def _view(raw: str) -> PreparedView:
    model = build_dem_matrices(raw)
    return PreparedView(
        "xyz",
        model.num_detectors,
        model.num_observables,
        model.detector_map,
        raw,
        None,
        "tesseract-test-view",
        matrix_model=model,
    )


def _spec(view, options=None, metadata=None):
    settings, randomness = resolve_tesseract(options or {}, None, None)
    return ResolvedDecoderSpec(
        "tesseract_matrix",
        settings,
        metadata,
        view.matrix_model.spec,
        "tesseract-test-profile",
        randomness,
        {},
        2,
        _SAMPLE,
    )


def _context(spec, ids):
    return DecodeContext(spec.sample_set_id, np.asarray(ids, dtype=np.int64), spec.randomness)


def _native(tesseract, decoder, spec):
    params = dict(spec.parameters)
    params.pop("det_order")
    params.pop("det_order_policy")
    return tesseract.TesseractConfig(
        dem=stim.DetectorErrorModel(decoder.transport_dem),
        det_orders=[decoder.transport_artifact["detector_order"]],
        **params,
    ).compile_decoder()


def test_transport_keeps_duplicate_ordinals_correlated_separators_and_trailing_ids():
    # The repeated D1 cancels within one correlated event. The equal physical
    # errors remain separate when the source's policy deliberately kept them.
    source = """error(0.1) D0 D1 L0 ^ D1 L1
error(0.1) D0 L0 L1
error(0.03) L1
error(0.02) D2 D2
detector(1, 2) D6
logical_observable L3"""
    preprocessing = DemMatrixSpec(input_dem="decomposed", merge_policy="none")
    original = build_dem_matrices(source, spec=preprocessing)
    text, receipt = serialize_matrix_dem(original)
    dem = stim.DetectorErrorModel(text)
    transported = build_dem_matrices(text, spec=DemMatrixSpec(merge_policy="none"))
    assert receipt["model_hash"] == original.model_hash
    assert receipt["dem_sha256"] == transported.input_dem_sha256
    assert receipt["transport_error_to_model_column"] == "ordinal-identity/v1"
    assert receipt["coordinate_policy"] == "index-only/v1"
    assert "^" not in text
    assert all(not coordinates for coordinates in dem.get_detector_coordinates().values())
    assert (dem.num_detectors, dem.num_observables, dem.num_errors) == (7, 4, 4)
    assert (transported.H != original.H).nnz == (transported.O != original.O).nnz == 0
    np.testing.assert_array_equal(transported.priors, original.priors)
    np.testing.assert_array_equal(transported.source_to_column, [0, 1, 2, 3])


def test_actual_native_return_indices_reference_flattened_dem(tesseract):
    # A leading p=0 column is directly compiled only for this native probe.
    # Its removal distinguishes retained error indices from returned indices.
    raw = stim.DetectorErrorModel(
        "error(0) D0\nerror(0.1) D0 L0\nerror(0.05) D0 L1\nerror(0.15) L1\n"
        "detector D2\nlogical_observable L3"
    )
    native = tesseract.TesseractConfig(
        dem=raw,
        det_orders=[[2, 0, 1]],
        merge_errors=False,
        sparsify_errors=False,
        pqlimit=10,
    ).compile_decoder()
    assert native.config.det_orders == [[2, 0, 1]]
    assert (native.num_detectors, native.num_observables) == (3, 4)
    assert [(entry.symptom.detectors, entry.symptom.observables) for entry in native.errors] == [
        ([0], [0]),
        ([0], [1]),
        ([], [1]),
    ]
    indices = native.decode_to_errors(np.array([1, 0, 0], dtype=bool))
    assert indices == native.predicted_errors_buffer == [1]
    assert native.get_observables_from_errors(indices) == [True, False, False, False]
    assert native.cost_from_errors(indices) == pytest.approx(native.errors[0].likelihood_cost)
    assert not native.low_confidence_flag


@pytest.mark.parametrize("reorder_columns", (False, True))
def test_aliases_compare_native_and_exhaustive_oracle(tesseract, reorder_columns):
    lines = _ALIASES.read_text().strip().splitlines()
    if reorder_columns:
        lines = [*reversed(lines[:-1]), lines[-1]]
    view = _view("\n".join(lines) + "\ndetector D3")
    model = view.matrix_model
    spec = _spec(
        view, {"no_revisit_dets": False, "det_order_policy": "explicit", "det_order": [3, 1, 2, 0]}
    )
    decoder = create_tesseract(view, spec, ResourceContext())
    native = _native(tesseract, decoder, spec)
    assert decoder.transport_artifact["detector_order"] == [3, 1, 2, 0]
    assert decoder.transport_artifact["native_mapping"]["omitted_model_columns"] == []
    assert decoder.descriptor.correction_weight.model_hash == model.model_hash
    assert dict(decoder.descriptor.metadata_roles) == {"syndrome_consistent": SYNDROME_CONSISTENT}
    assert len(native.errors) == model.num_mechanisms == 6
    assert any(not error.symptom.detectors and error.symptom.observables for error in native.errors)
    core_bits = np.asarray(list(product((False, True), repeat=3)))
    bits = np.pad(core_bits, ((0, 0), (0, 1)))
    shot_ids = np.arange(72, 72 + len(bits), dtype=np.int64)
    output = decoder.decode_batch(bits, _context(spec, shot_ids))
    all_corrections = np.asarray(list(product((False, True), repeat=model.num_mechanisms)))
    checks = ((model.H @ all_corrections.T).T & 1).astype(bool)
    opts_obs, opts_cost = model.evaluate_corrections(all_corrections)
    for row, syndrome in enumerate(bits):
        indices = native.decode_to_errors(syndrome)
        assert indices == native.predicted_errors_buffer
        assert not native.low_confidence_flag
        score = native.cost_from_errors(indices)
        assert score == pytest.approx(output.correction_weight[row], rel=1e-14, abs=1e-14)
        assert (
            native.get_observables_from_errors(indices) == output.estimated_obs_value[row].tolist()
        )
        valid = np.all(checks == syndrome, axis=1)
        minimum = opts_cost[valid].min()
        assert score == pytest.approx(minimum, rel=1e-14, abs=1e-14)
        best = opts_obs[valid & np.isclose(opts_cost, minimum, rtol=1e-14, atol=1e-14)]
        assert any(np.array_equal(candidate, output.estimated_obs_value[row]) for candidate in best)
    assert output.estimated_obs_value.shape == (len(bits), 3)
    assert not output.estimated_obs_value[:, 2].any()
    assert output.metadata[SYNDROME_CONSISTENT].all()
    assert not output.metadata[LOW_CONFIDENCE].any()

    fresh = create_tesseract(view, spec, ResourceContext())
    permuted = [4, 7, 1, 0, 4, 6]
    for indices in (permuted[:2], permuted[2:]):
        other = fresh.decode_batch(bits[indices], _context(spec, shot_ids[indices]))
        np.testing.assert_array_equal(
            other.estimated_obs_value, output.estimated_obs_value[indices]
        )
        np.testing.assert_array_equal(other.correction_weight, output.correction_weight[indices])
        for key in output.metadata:
            np.testing.assert_array_equal(other.metadata[key], output.metadata[key][indices])


def test_queue_exhaustion_and_infeasible_syndrome_keep_native_result(tesseract):
    view = _view("error(0.08) D0 L0\nerror(0.09) D1\nerror(0.07) D1 L1\ndetector D2")
    spec = _spec(view, {"pqlimit": 2})
    decoder = create_tesseract(view, spec, ResourceContext())
    native = _native(tesseract, decoder, spec)
    bits = np.asarray(
        [
            [True, False, False],
            [False, True, False],
            [False, False, True],
            [False, False, False],
            [True, False, False],
        ]
    )
    output = decoder.decode_batch(bits, _context(spec, range(len(bits))))
    assert output.metadata[LOW_CONFIDENCE].tolist() == [False, True, True, False, False]
    assert output.metadata[SYNDROME_CONSISTENT].tolist() == [True, False, False, True, True]
    for row, syndrome in enumerate(bits):
        picks = native.decode_to_errors(syndrome)
        assert output.metadata[LOW_CONFIDENCE][row] == native.low_confidence_flag
        assert output.estimated_obs_value[row].tolist() == native.get_observables_from_errors(picks)
        assert output.correction_weight[row] == pytest.approx(native.cost_from_errors(picks))
        if row in (1, 2, 3):
            assert not picks and output.correction_weight[row] == 0.0
    only_cost = create_tesseract(view, replace(spec, metadata=()), ResourceContext())
    selected = only_cost.decode_batch(bits, _context(spec, range(len(bits))))
    assert not selected.metadata and not only_cost.descriptor.metadata_roles
    np.testing.assert_array_equal(selected.correction_weight, output.correction_weight)


@pytest.mark.parametrize("raw", ("error(0.1) L0\nlogical_observable L2", "logical_observable L2"))
def test_empty_detector_and_error_models_keep_observable_dimension(tesseract, raw):
    view = _view(raw)
    spec = _spec(view, {"pqlimit": 4})
    decoder = create_tesseract(view, spec, ResourceContext())
    result = decoder.decode_batch(np.empty((2, 0), dtype=bool), _context(spec, [0, 1]))
    assert result.estimated_obs_value.shape == (2, 3)
    assert not result.estimated_obs_value.any()
    assert not result.correction_weight.any()
    assert not result.metadata[LOW_CONFIDENCE].any()
    assert result.metadata[SYNDROME_CONSISTENT].all()


@pytest.mark.parametrize(
    "invalid",
    (
        {"det_beam": 65_535},
        {"det_beam": True},
        {"pqlimit": 0},
        {"det_penalty": float("inf")},
        {"beam_climbing": True, "pqlimit": 1_000_000},
        {"merge_errors": True},
        {"sparsify_errors": True},
        {"det_order": [0, 1]},
        {"pqlimit": 2.0},
    ),
)
def test_invalid_search_options_are_rejected(invalid):
    with pytest.raises(ValueError):
        resolve_tesseract(invalid, None, None)


def test_admission_rejects_invalid_order_prior_and_excessive_native_peak():
    view = _view("error(0.1) D0 L0\ndetector D8191")
    bad_order = _spec(view, {"det_order_policy": "explicit", "det_order": [0, 1]})
    with pytest.raises(ValueError, match="complete permutation"):
        estimate_tesseract(view, bad_order)
    with pytest.raises(ValueError, match="native search envelope"):
        estimate_tesseract(view, _spec(view, {"pqlimit": 1_000_000}))
    with pytest.raises(ValueError, match="admitted workspace"):
        create_tesseract(view, _spec(view, {"pqlimit": 4}), ResourceContext(max_workspace_bytes=1))
    for unsupported in (0.0, 0.5, 1.0):
        wrong = _view(f"error({unsupported}) D0 L0")
        with pytest.raises(ValueError, match=r"priors in \(0, 0.5\)"):
            estimate_tesseract(wrong, _spec(wrong))
    small = _view("error(.1) D0 L0\nerror(.2) D0 D1")
    with_revisit = estimate_tesseract(small, _spec(small, {"pqlimit": 200}))
    without_revisit = estimate_tesseract(
        small, _spec(small, {"pqlimit": 200, "no_revisit_dets": False})
    )
    assert with_revisit.kind == "conservative" and with_revisit.threads == 1
    assert with_revisit.construction_peak_bytes >= with_revisit.retained_bytes
    assert with_revisit.temporary_bytes_per_shot > without_revisit.temporary_bytes_per_shot
