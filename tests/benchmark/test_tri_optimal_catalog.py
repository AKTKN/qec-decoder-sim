"""Exercise the external Lee recipe through the simulator's full raw view."""

import numpy as np
import pytest
import stim

from qec_decoder_sim.dem_manager import DemMatrixSpec
from qec_decoder_sim.inputs import SourceSpec, prepare_source, prepare_view
from qec_decoder_sim.integrations.catalog import _record


_RECIPE = "color/666/color-code-stim-tri-optimal"
_CONVENTION = "chromobius-color-basis-coordinate-3/v1"
_BASIS_COLORS = tuple((basis, color) for basis in ("X", "Z") for color in ("red", "green", "blue"))


def _raw_columns(dem):
    """Read probabilities and toggle target parity independently of dem_manager."""
    checks = []
    observables = []
    probabilities = []
    for instruction in dem.flattened():
        if instruction.type != "error":
            continue
        check = np.zeros(dem.num_detectors, dtype=np.uint8)
        observable = np.zeros(dem.num_observables, dtype=np.uint8)
        for target in instruction.targets_copy():
            if target.is_relative_detector_id():
                check[target.val] ^= 1
            elif target.is_logical_observable_id():
                observable[target.val] ^= 1
        checks.append(check)
        observables.append(observable)
        probabilities.append(instruction.args_copy()[0])
    return np.stack(checks, axis=1), np.stack(observables, axis=1), probabilities


@pytest.fixture
def catalog(tmp_path):
    qbc = pytest.importorskip("qec_benchmark_catalog")
    return qbc.Catalog.open(cache_dir=tmp_path / "cache", offline=True)


@pytest.mark.parametrize("basis", ["X", "Z"])
def test_tri_optimal_catalog_full_raw_view_and_portable_lock(catalog, tmp_path, basis):
    parameters = {"distance": 5, "rounds": 3, "p": 0.001, "memory_basis": basis}
    bundle = catalog.load(_RECIPE, **parameters)
    circuit = bundle.circuit
    expected_dem = circuit.detector_error_model(
        decompose_errors=False,
        approximate_disjoint_errors=False,
        allow_gauge_detectors=False,
        ignore_decomposition_failures=False,
        flatten_loops=False,
    )
    coordinates = circuit.get_detector_coordinates()
    checks, observables, probabilities = _raw_columns(expected_dem)
    expected_map = tuple(range(circuit.num_detectors))
    lock = bundle.export(tmp_path / "portable")
    models = []
    for spec in (
        SourceSpec("catalog", recipe=_RECIPE, parameters=parameters),
        SourceSpec("portable_bundle", lock=lock),
    ):
        source = prepare_source(spec, offline=True, cache_dir=catalog.cache_dir)
        assert source.to_stim() == circuit
        assert source.record["detector_coordinate_convention"] == _CONVENTION
        assert source.record["catalog_metadata"] == bundle.metadata.to_dict()
        assert tuple(item.detector_id for item in source.detector_annotations) == expected_map
        for item in source.detector_annotations:
            assert item.coordinates == tuple(coordinates[item.detector_id])
            assert (item.basis, item.color) == _BASIS_COLORS[int(item.coordinates[3])]
        assert [(item.observable_id, item.label) for item in source.observable_annotations] == [
            (0, f"logical_{basis}")
        ]

        view = prepare_view(
            source, "full", color_coordinates=True, preprocessing=DemMatrixSpec(merge_policy="none")
        )
        assert view.color_coordinates
        assert view.detector_map == expected_map
        assert (view.num_detectors, view.num_observables) == (circuit.num_detectors, 1)
        assert view.decomposed_dem is None
        assert stim.DetectorErrorModel(view.raw_dem) == expected_dem
        model = view.matrix_model
        np.testing.assert_array_equal(model.H.toarray(), checks)
        np.testing.assert_array_equal(model.O.toarray(), observables)
        np.testing.assert_array_equal(model.priors, probabilities)
        np.testing.assert_array_equal(model.source_to_column, np.arange(len(probabilities)))
        models.append((view.model_hash, model.model_hash))
    assert models[0] == models[1]


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("identity", "recipe_id", "color/666/untrusted-annotation"),
        ("identity", "source_id", "untrusted-source"),
        ("provenance", "provider_id", "untrusted-provider"),
        ("structure", "detector_coordinate_convention", "unknown/v1"),
    ],
)
def test_tri_optimal_color_authority_requires_the_verified_recipe(catalog, section, key, value):
    bundle = catalog.load(_RECIPE)
    metadata = bundle.metadata.to_dict()
    metadata[section][key] = value
    record = _record(metadata, bundle.circuit)
    assert record["detector_coordinate_convention"] is None
    assert all(detector["color"] is None for detector in record["detectors"])


def test_tri_optimal_color_authority_validates_source_pin_and_basis(catalog):
    bundle = catalog.load(_RECIPE)
    metadata = bundle.metadata.to_dict()
    metadata["provenance"]["source"]["revision"] = "0" * 40
    assert _record(metadata, bundle.circuit)["detector_coordinate_convention"] is None

    metadata = bundle.metadata.to_dict()
    bases = metadata["structure"]["detector_bases"]
    bases[0] = "Z" if bases[0] == "X" else "X"
    with pytest.raises(ValueError, match="contradicts declared Chromobius coordinates"):
        _record(metadata, bundle.circuit)
