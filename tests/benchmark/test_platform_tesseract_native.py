"""Scientific conformance against an independently invoked public binding."""

from hashlib import sha256
from itertools import product
from pathlib import Path

import numpy as np
import pytest
import stim
from test_platform_tesseract_upstream import (
    _SAMPLE,
    _case,
    _context,
    _direct,
    upstream_version,
)

from qec_decoder_sim.benchmark.dataset.identity import canonical_json
from qec_decoder_sim.decoder_api import PreparedView, ResourceContext
from qec_decoder_sim.decoders import ResolvedDecoderSpec
from qec_decoder_sim.decoders.adapters.tesseract_upstream import (
    LOW_CONFIDENCE,
    SYNDROME_CONSISTENT,
    create_tesseract_native,
    create_tesseract_upstream,
    resolve_tesseract_native,
)
from qec_decoder_sim.inputs import PreparedDemInput, prepare_view

pytestmark = pytest.mark.usefixtures(upstream_version.__name__)

_FIXTURES = Path(__file__).parent / "extended_fixtures"
_FIRST_ORDER = [2, 0, 3, 1, 5, 4]
_SECOND_ORDER = [5, 3, 0, 4, 2, 1]
_COORDINATE_DEM = """\
error(0.1) D0 D3 L0
error(0.07) D3 D4 L1
error(0.03) D1 D2 L1
error(0.12) D2 D4 L0 L1
detector(8, 0, 3) D0
detector(-4, 9, 0) D1
detector(7, -2, 1) D2
detector(0, 0, 2) D3
detector(3, 4, -1) D4
detector(0, -7, 3) D5
logical_observable L2
"""


def _raw_view(text):
    dem = stim.DetectorErrorModel(text)
    return PreparedView(
        "xyz",
        dem.num_detectors,
        dem.num_observables,
        tuple(range(dem.num_detectors)),
        text,
        None,
        sha256(text.encode()).hexdigest(),
    )


def _projected_view():
    source = PreparedDemInput(_COORDINATE_DEM.encode())
    view = prepare_view(source, "explicit", detector_map=(4, 0, 3, 5))
    full_coordinates = source.to_stim().get_detector_coordinates()
    assert stim.DetectorErrorModel(view.raw_dem).get_detector_coordinates() == {
        local: full_coordinates[full] for local, full in enumerate(view.detector_map)
    }
    return view


def _resolve(settings):
    parameters, randomness = resolve_tesseract_native(settings, None, None)
    return ResolvedDecoderSpec(
        "tesseract_upstream",
        parameters,
        None,
        None,
        "official-native-test",
        randomness,
        {},
        2,
        _SAMPLE,
    )


def _run(adapter, resolved, bits, monkeypatch):
    """Capture the native ordinals without issuing a second invocation."""
    called = []
    decode = adapter._native.decode

    def recording(syndrome):
        reply = decode(syndrome)
        called.append(list(reply[0]))
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(adapter._native, "decode", recording)
        result = adapter.decode_batch(bits, _context(resolved, range(len(bits))))
    assert len(called) == len(bits)
    return result, called


def _assert_rows(actual, ordinals, direct):
    rows = direct["rows"]
    assert ordinals == [row["indices"] for row in rows]
    assert actual.estimated_obs_value.dtype == np.dtype(bool)
    assert actual.estimated_obs_value.tolist() == [row["observables"] for row in rows]
    assert actual.correction_weight.dtype == np.dtype("float64")
    np.testing.assert_allclose(
        actual.correction_weight, [row["weight"] for row in rows], rtol=1e-14, atol=1e-14
    )
    assert actual.metadata[LOW_CONFIDENCE].dtype == np.dtype(bool)
    assert actual.metadata[LOW_CONFIDENCE].tolist() == [row["low_confidence"] for row in rows]
    assert actual.metadata[SYNDROME_CONSISTENT].dtype == np.dtype(bool)
    assert actual.metadata[SYNDROME_CONSISTENT].tolist() == [row["consistent"] for row in rows]


def _assert_config(adapter, direct, dem):
    artifact = adapter.native_artifact
    assert artifact["input_dem_sha256"] == sha256(dem.encode()).hexdigest()
    assert artifact["detector_orders"] == direct["det_orders"]
    for key, value in direct["settings"].items():
        assert artifact["effective_settings"][key] == value


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"det_orders": []},
        {"det_orders": None, "num_det_orders": None, "det_order_method": None, "seed": None},
        {"num_det_orders": 21, "det_order_method": "Index", "seed": 789},
        {"det_orders": [], "num_det_orders": 21, "det_order_method": "BFS", "seed": 789},
        {"num_det_orders": 21, "det_order_method": "Coordinate", "seed": 789},
        {"num_det_orders": 25, "det_order_method": "Index", "seed": 789},
        {"det_orders": [_SECOND_ORDER, _FIRST_ORDER], "seed": None},
        {"det_orders": [_SECOND_ORDER, _FIRST_ORDER, _SECOND_ORDER] * 7},
    ],
    ids=["default", "empty", "nulls", "index", "bfs", "coordinate", "larger", "two", "literal-21"],
)
def test_native_configuration_and_realized_order_sequence(settings):
    view = _raw_view(_COORDINATE_DEM)
    resolved = _resolve(settings)
    direct = _direct(view.raw_dem, settings, np.zeros((0, view.num_detectors), dtype=bool))
    adapter = create_tesseract_native(view, resolved, ResourceContext())
    try:
        _assert_config(adapter, direct, view.raw_dem)
        expected_count = len(settings.get("det_orders") or ()) or settings.get("num_det_orders")
        assert len(direct["det_orders"]) == (expected_count or 20)
        generation = adapter.native_artifact["order_generation"]
        if settings.get("det_orders"):
            assert direct["det_orders"] == settings["det_orders"]
            assert generation is None
        else:
            assert generation == {
                "num_det_orders": len(direct["det_orders"]),
                "det_order_method": settings.get("det_order_method") or "Index",
                "seed": settings.get("seed") or 2384753,
            }
    finally:
        adapter.close()


@pytest.mark.parametrize("method", ["Index", "BFS", "Coordinate"])
def test_generated_orders_and_output_for_actual_projected_coordinates(method, monkeypatch):
    view = _projected_view()
    settings = {"num_det_orders": 21, "det_order_method": method, "seed": 789}
    resolved = _resolve(settings)
    full_bits = np.asarray(list(product((False, True), repeat=6)))
    bits = full_bits[::5, view.detector_map]
    direct = _direct(view.raw_dem, settings, bits)
    adapter = create_tesseract_native(view, resolved, ResourceContext())
    try:
        _assert_config(adapter, direct, view.raw_dem)
        assert all(sorted(order) == [0, 1, 2, 3] for order in direct["det_orders"])
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
        if method == "Coordinate":
            index = _direct(view.raw_dem, {**settings, "det_order_method": "Index"}, bits[:0])
            assert direct["det_orders"] != index["det_orders"]
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "settings, matched",
    [
        ({"dem": "error(0.1) D0 L0"}, "dem"),
        ({"det_orders": [[0, 1]]}, "permutation|has size"),
        ({"det_orders": [[0, 1, 2, 3, 4, 4]]}, "permutation|more than once"),
        ({"det_orders": [[0, 1, 2, 3, 4, 6]]}, "permutation|out-of-range"),
        ({"det_orders": [_FIRST_ORDER], "seed": 0}, "conflict|cannot be combined"),
        ({"det_order_method": "Literal"}, "Literal"),
        ({"det_order_method": "not_a_method"}, "det_order_method|not_a_method"),
        ({"num_det_orders": 0}, "num_det_orders"),
        ({"num_det_orders": 1.5}, "num_det_orders"),
        ({"seed": -1}, "seed"),
        ({"det_beam": 1 << 32}, "det_beam"),
        ({"pqlimit": -1}, "pqlimit"),
        ({"sparsify_errors": True}, "sparsify_base_degree"),
        ({"unknown_native_keyword": 7}, "unknown_native_keyword"),
    ],
)
def test_invalid_native_configuration_is_not_ignored(settings, matched):
    view = _raw_view(_COORDINATE_DEM)
    with pytest.raises((TypeError, ValueError), match=matched):
        resolved = _resolve(settings)
        adapter = create_tesseract_native(view, resolved, ResourceContext())
        adapter.close()


def test_full_detector_permutation_is_rejected_on_projected_view():
    view = _projected_view()
    with pytest.raises(ValueError, match="permutation|has size"):
        resolved = _resolve({"det_orders": [_FIRST_ORDER]})
        adapter = create_tesseract_native(view, resolved, ResourceContext())
        adapter.close()


@pytest.mark.parametrize(
    "settings, first_ordinal, sparsify_limit",
    [
        ({}, [1], -1),
        ({"merge_errors": False}, [2], -1),
        (
            {
                "merge_errors": True,
                "sparsify_errors": True,
                "sparsify_base_degree": 1,
                "sparsify_max_degree": 3,
                "sparsify_reactivate_limit": -1,
            },
            [1],
            1,
        ),
        (
            {
                "merge_errors": False,
                "sparsify_errors": True,
                "sparsify_base_degree": 1,
                "sparsify_max_degree": 3,
                "sparsify_reactivate_limit": 0,
            },
            [2],
            0,
        ),
        ({"pqlimit": 2}, [], -1),
    ],
    ids=["default-merged", "unmerged", "sparse-auto", "sparse-explicit", "queue-exhausted"],
)
def test_native_scoring_and_original_ordinals_for_transformed_dem(
    settings, first_ordinal, sparsify_limit, monkeypatch
):
    view = _raw_view((_FIXTURES / "tesseract_native_edges.dem").read_text())
    resolved = _resolve(settings)
    detectors = ([0], [0, 1], [2], [2, 3, 4], [4], [7], [5], [], [0])
    bits = np.zeros((len(detectors), view.num_detectors), dtype=bool)
    for row, fired in enumerate(detectors):
        bits[row, fired] = True
    direct = _direct(view.raw_dem, settings, bits)
    adapter = create_tesseract_native(view, resolved, ResourceContext())
    try:
        _assert_config(adapter, direct, view.raw_dem)
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
        assert direct["dimensions"] == [8, 4]
        assert direct["settings"]["sparsify_reactivate_limit"] == sparsify_limit
        assert ordinals[0] == first_ordinal
        if first_ordinal == [1]:
            # The first-seen representative is an original *zero-prior* error.
            # The score comes from its merged positive-prior native variable.
            assert actual.correction_weight[0] == pytest.approx(1.3565597621770114)
        assert not actual.estimated_obs_value[:, 2:].any()
        assert actual.metadata[LOW_CONFIDENCE][5]
        assert not actual.metadata[SYNDROME_CONSISTENT][5]
        assert not actual.metadata[LOW_CONFIDENCE][-2]
        assert actual.metadata[SYNDROME_CONSISTENT][-2]
        weight = adapter.descriptor.correction_weight
        assert weight.variable_domain != "dem_matrix_variable"
        assert weight.probability_source != "dem_matrix_original_priors"
        assert weight.model_hash == sha256(canonical_json(adapter.weight_artifact)).hexdigest()

        selection = [3, 8, 5, 2, 7, 0, 0, 4]
        for chunk in (selection[:3], selection[3:4], selection[4:]):
            reused, reused_indices = _run(adapter, resolved, bits[chunk], monkeypatch)
            _assert_rows(reused, reused_indices, {"rows": [direct["rows"][r] for r in chunk]})
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "fixture, beam, syndrome, base_options, ensemble_options, before, after",
    [
        (
            "ensemble",
            0,
            [1, 1, 0, 0, 1, 1],
            {"det_orders": [_FIRST_ORDER]},
            {"det_orders": [_FIRST_ORDER, _SECOND_ORDER]},
            [False, True],
            [True, False],
        ),
        (
            "climbing",
            2,
            [0, 1, 0, 0, 0, 1],
            {"det_orders": [_FIRST_ORDER, _SECOND_ORDER]},
            {"det_orders": [_FIRST_ORDER, _SECOND_ORDER], "beam_climbing": True},
            [True, True],
            [True, False],
        ),
    ],
)
def test_native_trials_change_the_selected_correction(
    fixture,
    beam,
    syndrome,
    base_options,
    ensemble_options,
    before,
    after,
    monkeypatch,
):
    view = _raw_view((_FIXTURES / f"tesseract_{fixture}_witness.dem").read_text())
    bits = np.array([syndrome, [0] * len(syndrome), syndrome], dtype=bool)
    actual_observables = []
    for overrides in (base_options, ensemble_options):
        settings = {"det_beam": beam, "pqlimit": 80, "merge_errors": False, **overrides}
        resolved = _resolve(settings)
        direct = _direct(view.raw_dem, settings, bits)
        adapter = create_tesseract_native(view, resolved, ResourceContext())
        try:
            _assert_config(adapter, direct, view.raw_dem)
            actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
            _assert_rows(actual, ordinals, direct)
            assert not actual.metadata[LOW_CONFIDENCE].any()
            assert actual.metadata[SYNDROME_CONSISTENT].all()
            actual_observables.append(actual.estimated_obs_value[0].tolist())
        finally:
            adapter.close()
    assert actual_observables == [before, after]


@pytest.mark.parametrize("matrix", [False, True], ids=["native", "shared-matrix"])
def test_long_beam_and_queue_beyond_historical_caps(matrix, monkeypatch):
    dem = "error(0.08) D0 L0\nerror(0.04) D1 L1\ndetector D2"
    options = {
        "det_beam": 70_000,
        "pqlimit": 2_000_001,
        "num_det_orders": 21,
        "det_order_method": "BFS",
        "seed": 30,
        "beam_climbing": False,
        "merge_errors": False,
        "no_revisit_dets": True,
        "det_penalty": 0.01,
    }
    if matrix:
        view, resolved = _case(dem, **options)
        adapter = create_tesseract_upstream(view, resolved, ResourceContext())
        dem = adapter.transport_dem
    else:
        view = _raw_view(dem)
        resolved = _resolve(options)
        adapter = create_tesseract_native(view, resolved, ResourceContext())
    try:
        bits = np.array([[False, False, False], [True, True, False]])
        direct = _direct(dem, options, bits)
        _assert_config(adapter, direct, dem)
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "options, direct_options",
    [
        ({}, {"det_orders": [list(range(6))]}),
        (
            {"det_order_policy": "explicit", "det_order": _SECOND_ORDER},
            {"det_orders": [_SECOND_ORDER]},
        ),
        (
            {"det_orders": [_FIRST_ORDER, _SECOND_ORDER]},
            {"det_orders": [_FIRST_ORDER, _SECOND_ORDER]},
        ),
        (
            {"det_orders": [_SECOND_ORDER, _FIRST_ORDER, _SECOND_ORDER] * 7},
            {"det_orders": [_SECOND_ORDER, _FIRST_ORDER, _SECOND_ORDER] * 7},
        ),
        (
            {"det_orders": [], "num_det_orders": 21, "det_order_method": "BFS", "seed": 41},
            {"det_orders": [], "num_det_orders": 21, "det_order_method": "BFS", "seed": 41},
        ),
    ],
    ids=["legacy-index", "legacy-explicit", "two-literal", "21-literal", "21-generated"],
)
def test_matrix_order_resolution_and_original_prior_cost(options, direct_options, monkeypatch):
    view, resolved = _case(_COORDINATE_DEM, **options)
    adapter = create_tesseract_upstream(view, resolved, ResourceContext())
    try:
        bits = np.asarray(list(product((False, True), repeat=view.num_detectors)))[::7]
        direct = _direct(adapter.transport_dem, {"merge_errors": False, **direct_options}, bits)
        _assert_config(adapter, direct, adapter.transport_dem)
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
        assert adapter.transport_artifact["coordinate_policy"] == "index-only/v1"
        assert adapter.descriptor.correction_weight.model_hash == view.matrix_model.model_hash
        assert (
            adapter.descriptor.correction_weight.probability_source == "dem_matrix_original_priors"
        )
    finally:
        adapter.close()


def test_matrix_sparsification_changes_search_with_the_same_original_model(monkeypatch):
    raw = """\
error(0.1) D0
error(0.1) D1
error(0.1) D2
error(0.1) D3
error(0.01) D0 D1 D2 D3 L0
"""
    sparse_settings = {
        "sparsify_errors": True,
        "sparsify_base_degree": 2,
        "sparsify_max_degree": 4,
        "sparsify_reactivate_limit": 0,
    }
    bits = np.asarray([[True, True, True, True]])
    results = []
    for options in ({}, sparse_settings):
        view, resolved = _case(raw, **options)
        adapter = create_tesseract_upstream(view, resolved, ResourceContext())
        try:
            direct = _direct(
                adapter.transport_dem,
                {"merge_errors": False, "det_orders": [[0, 1, 2, 3]], **options},
                bits,
            )
            _assert_config(adapter, direct, adapter.transport_dem)
            actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
            _assert_rows(actual, ordinals, direct)
            priors = view.matrix_model.priors[ordinals[0]]
            assert actual.correction_weight[0] == pytest.approx(
                sum(np.log1p(-priors) - np.log(priors)), rel=1e-14, abs=1e-14
            )
            results.append(
                (actual.estimated_obs_value[0, 0], adapter.descriptor.correction_weight.model_hash)
            )
        finally:
            adapter.close()
    assert results[0][0]
    assert not results[1][0]
    assert results[0][1] == results[1][1]


def test_matrix_merge_is_accepted_only_when_the_original_model_survives(monkeypatch):
    options = {"merge_errors": True}
    raw = "error(0.25) D0 L0\ndetector D1"
    view, resolved = _case(raw, **options)
    adapter = create_tesseract_upstream(view, resolved, ResourceContext())
    try:
        bits = np.array([[True, False]])
        direct = _direct(adapter.transport_dem, {"det_orders": [[0, 1]], **options}, bits)
        _assert_config(adapter, direct, adapter.transport_dem)
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
        assert adapter.descriptor.correction_weight.model_hash == view.matrix_model.model_hash
    finally:
        adapter.close()

    # The audited build round-trips 0.1 through native odds to the adjacent float.
    changed_view, changed_resolved = _case(raw.replace("0.25", "0.1"), **options)
    with pytest.raises(ValueError, match="shared matrix variables.*tesseract_upstream"):
        adapter = create_tesseract_upstream(changed_view, changed_resolved, ResourceContext())
        adapter.close()


@pytest.mark.parametrize(
    "options, matched",
    [
        (
            {"det_order_policy": "index", "det_orders": [_SECOND_ORDER]},
            "conflict|cannot be combined",
        ),
        (
            {"det_order_policy": "explicit", "det_order": _FIRST_ORDER, "num_det_orders": 3},
            "conflict|cannot be combined",
        ),
        ({"num_det_orders": 3, "det_order_method": "Coordinate"}, "tesseract_upstream"),
    ],
)
def test_matrix_rejects_conflicting_orders_or_missing_coordinates(options, matched):
    with pytest.raises(ValueError, match=matched):
        view, resolved = _case(_COORDINATE_DEM, **options)
        adapter = create_tesseract_upstream(view, resolved, ResourceContext())
        adapter.close()


def test_diagnostic_configuration_keeps_output_and_files_isolated(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    view = _raw_view(_COORDINATE_DEM)
    settings = {
        "verbose": True,
        "create_visualization": True,
        "pqlimit": 20,
        "det_orders": [list(range(view.num_detectors))],
    }
    resolved = _resolve(settings)
    adapter = create_tesseract_native(view, resolved, ResourceContext())
    try:
        bits = np.array([[True, False, False, True, False, False]])
        direct = _direct(view.raw_dem, settings, bits)
        _assert_config(adapter, direct, view.raw_dem)
        actual, ordinals = _run(adapter, resolved, bits, monkeypatch)
        _assert_rows(actual, ordinals, direct)
    finally:
        adapter.close()
    assert not any(tmp_path.iterdir())
    assert len(capfd.readouterr().out) < 8192
