"""Prepared source contracts and native decoding across verified catalog inputs."""

import hashlib
import json
import shutil

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark import DecoderSpec, compile_decoder
from qec_decoder_sim.benchmark.config import (
    BB_PROVIDER,
    COLOR_PROVIDER,
    GENERATOR,
    NOISE_KNOBS,
    CircuitSpec,
    PhysicalPoint,
)
from qec_decoder_sim.benchmark.models import SamplingIdentity
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.sampling import DemSampler, unpack_detectors
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices
from qec_decoder_sim.inputs import (
    PreparedCircuitInput,
    PreparedDemInput,
    SourceSpec,
    export_input,
    load_input,
    prepare_input,
    prepare_source,
    prepare_view,
)

_P = 0.001
_DEMO_SURFACE = {"distance": 3, "rounds": 3, "p": _P, "noise": dict.fromkeys(NOISE_KNOBS, "p")}
_DEMO_COLOR = {"distance": 3, "rounds": 3, "p": _P}
_DEMO_BB = {"code": "bb72", "rounds": 6, "p": _P}
_CATALOG_PARAMETERS = {"distance": 3, "rounds": 3, "p": _P, "memory_basis": "Z"}
_CORRELATED_DEM = b"""repeat 2 {
    error(0.4) D0 D1 L0 ^ D1 L1
    shift_detectors 2
}
error(0.3) L1
detector D6
logical_observable L2
"""


@pytest.mark.parametrize(
    ("provider", "parameters", "point"),
    [
        (GENERATOR, _DEMO_SURFACE, PhysicalPoint(3, _P, 3, dict.fromkeys(NOISE_KNOBS, _P))),
        (COLOR_PROVIDER, _DEMO_COLOR, CircuitSpec(COLOR_PROVIDER, _DEMO_COLOR)),
        (BB_PROVIDER, _DEMO_BB, CircuitSpec(BB_PROVIDER, _DEMO_BB)),
    ],
)
def test_builtin_preparation_matches_existing_sampling_and_view_identity(
    provider, parameters, point
):
    original = prepare_point(point)
    source = prepare_source(
        SourceSpec("builtin", provider=provider, provider_version=1, parameters=parameters)
    )
    assert source.payload == original.circuit.encode()
    assert source.record["builtin_point"] == point.to_dict()
    sampler = prepare_input(source)
    assert sampler == original.sampling_model
    for mode, old_view in original.views.items():
        assert (
            prepare_view(
                source, mode, sampling_model=sampler, decomposed=old_view.decomposed_dem is not None
            )
            == old_view
        )


def test_owned_source_and_parameters_are_immutable_snapshots():
    parameters = {"noise": {"after_reset_flip_probability": _P}}
    spec = SourceSpec("catalog", recipe="synthetic", parameters=parameters)
    parameters["noise"]["after_reset_flip_probability"] = 0.2
    spec.parameters["noise"]["after_reset_flip_probability"] = 0.3
    assert spec.parameters == {"noise": {"after_reset_flip_probability": _P}}
    assert SourceSpec(**spec.to_dict()) == spec
    with pytest.raises(ValueError, match="fixed by its lock"):
        SourceSpec("portable_bundle", lock="lock.json", parameters={})
    circuit = stim.Circuit("M 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]")
    prepared = PreparedCircuitInput(circuit)
    circuit.clear()
    prepared.to_stim().clear()
    prepared.record["observables"].clear()
    assert prepared.to_stim().num_detectors == len(prepared.record["observables"]) == 1
    assert len(prepare_view(prepared, "full").detector_map) == 1


def test_catalog_generator_and_portable_input_relocation(tmp_path, monkeypatch):
    qbc = pytest.importorskip("qec_benchmark_catalog")
    recipe = "surface/rotated/stim-uniform"
    catalog = qbc.Catalog.open(cache_dir=tmp_path / "cache", offline=True)
    bundle = catalog.materialize(catalog.resolve(recipe, **_CATALOG_PARAMETERS))
    lock = bundle.export(tmp_path / "catalog-bundle")
    lock_sha256 = hashlib.sha256(lock.read_bytes()).hexdigest()
    direct = prepare_source(
        SourceSpec("catalog", recipe=recipe, parameters=_CATALOG_PARAMETERS),
        offline=True,
        cache_dir=tmp_path / "cache",
    )
    shutil.move(lock.parent, tmp_path / "relocated-catalog")
    monkeypatch.chdir(tmp_path)
    source = prepare_source(
        SourceSpec(
            "portable_bundle",
            lock="relocated-catalog/lock.json",
            lock_sha256=lock_sha256,
        )
    )
    assert source == direct
    assert source.payload == str(bundle.circuit).encode()
    assert source.record["catalog_metadata"] == bundle.metadata.to_dict()
    assert source.record["recipe"] == recipe
    assert source.record["distance"] == 3
    assert source.record["rounds"] == 3
    assert source.num_observables == source.code_k == 1
    assert {item.basis for item in source.detector_annotations} == {"X", "Z"}

    manifest = export_input(source, "prepared")
    shutil.move(manifest.parent, "relocated")
    restored = load_input("relocated/input.json")
    assert restored == source
    complete = prepare_input(restored)
    matrix = DemMatrixSpec()
    z_view = prepare_view(restored, "z_only", sampling_model=complete, preprocessing=matrix)
    assert z_view.detector_map == tuple(
        detector.detector_id for detector in source.detector_annotations if detector.basis == "Z"
    )
    sampler = DemSampler(
        complete.raw_dem, SamplingIdentity(complete.model_hash, 42, stim.__version__), 128
    )
    shot = sampler.block(0)
    syndromes = unpack_detectors(shot.packed_detectors, complete.num_detectors)
    z_decoder = compile_decoder(DecoderSpec("relay_bp_matrix", preprocessing=matrix), z_view)
    batch = z_decoder.decode_batch(syndromes[:, z_view.detector_map])
    assert batch.estimated_obs_value.shape == (128, 1)
    assert batch.correction_weight.dtype == np.float64
    assert z_decoder.descriptor.correction_weight.model_hash == z_view.matrix_model.model_hash

    with pytest.raises(ValueError, match="lock SHA-256"):
        prepare_source(
            SourceSpec("portable_bundle", lock="relocated-catalog/lock.json", lock_sha256="0" * 64)
        )
    metadata = tmp_path / "relocated/catalog/metadata.json"
    original = metadata.read_bytes()
    metadata.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="checksum"):
        load_input("relocated/input.json")
    metadata.write_bytes(original)
    payload = tmp_path / "relocated/catalog/circuit.stim"
    payload.unlink()
    with pytest.raises(FileNotFoundError, match="circuit.stim"):
        load_input("relocated/input.json")


def test_clorco_color_authority_and_published_unknown_basis(tmp_path):
    pytest.importorskip("qec_benchmark_catalog")
    cache = tmp_path / "cache"
    source = prepare_source(
        SourceSpec(
            "catalog", recipe="color/666/clorco-superdense-uniform", parameters=_CATALOG_PARAMETERS
        ),
        offline=True,
        cache_dir=cache,
    )
    view = prepare_view(source, "full", color_coordinates=True)
    assert view.color_coordinates
    assert view.detector_map == tuple(range(source.num_detectors))
    decoder = compile_decoder(DecoderSpec("chromobius_stock"), view)
    result = decoder.decode_batch(np.zeros((2, view.num_detectors), dtype=bool))
    np.testing.assert_array_equal(result.estimated_obs_value, np.zeros((2, 1), dtype=bool))
    assert decoder.descriptor.correction_weight.probability_source == "quantized_mobius_graph"

    source = prepare_source(
        SourceSpec(
            "catalog",
            recipe="surface/rotated/pymatching-uniform",
            parameters={"distance": 5, "rounds": 5, "p": _P, "memory_basis": "X"},
        ),
        offline=True,
        cache_dir=cache,
    )
    assert all(item.basis is None for item in source.detector_annotations)
    assert all(item.label is None for item in source.observable_annotations)
    matrices = DemMatrixSpec()
    view = prepare_view(source, "full", preprocessing=matrices)
    decoder = compile_decoder(DecoderSpec("relay_bp_matrix", preprocessing=matrices), view)
    assert decoder.decode_batch(np.zeros((1, view.num_detectors), dtype=bool)).count == 1
    with pytest.raises(ValueError, match="complete detector basis"):
        prepare_view(source, "z_only")
    with pytest.raises(ValueError, match="authoritative Chromobius"):
        prepare_view(source, "xyz", color_coordinates=True)
    assert prepare_view(source, "explicit", detector_map=(5, 1)).detector_map == (5, 1)


def test_portable_dem_retains_correlated_events_and_declared_observable_order(tmp_path, capsys):
    qbc = pytest.importorskip("qec_benchmark_catalog")
    snapshot = qbc.Catalog.open().snapshot()
    source_template = {
        "id": "synthetic",
        "name": "Synthetic DEM fixture",
        "revision": "fixture-1",
        "revision_kind": "dataset_release",
        "url": "https://example.invalid/unused",
        "license": "MIT",
        "provenance_notes": "Hand-authored Stim DEM for testing consumer projection.",
    }
    recipe = next(r for r in snapshot["recipes"] if r["id"] == "bhardwaj-mitten-150-dem")
    detector_bases = ["Z", "Y", "X", "Z"] + ["Z"] * 7
    labels = ["third", "first", "second"]
    recipe.update(
        id="fixture/repeat-separator-dem",
        source_id="synthetic",
        references=[],
        title="Synthetic DEM",
        description="Synthetic DEM used for checking event-preserving projection.",
        code={"k": 4},
        extraction="source-unavailable",
        experiment={
            "kind": "memory",
            "round_unit": "unspecified",
            "boundary_protocol": "unavailable",
        },
        noise={"id": "synthetic", "level": "circuit", "definition": "Fixture event probabilities"},
        paper_protocol_status="synthetic",
        artifacts=[
            {
                "id": "local-dem",
                "parameters": {"p": _P},
                "format": "dem",
                "locator": {"url": "https://example.invalid/unused"},
                "bundled_path": "fixture.dem",
                "sha256": hashlib.sha256(_CORRELATED_DEM).hexdigest(),
                "size_bytes": len(_CORRELATED_DEM),
                "license": "MIT",
                "metadata": {
                    "structure": {"detector_bases": detector_bases, "observable_labels": labels}
                },
            }
        ],
    )
    snapshot.update(
        snapshot_id="synthetic-dem-test", sources=[source_template], recipes=[recipe], paper_data=[]
    )
    (tmp_path / "fixture.dem").write_bytes(_CORRELATED_DEM)
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot))
    catalog = qbc.Catalog.open(snapshot_path, offline=True, cache_dir=tmp_path / "cache")
    with pytest.warns(qbc.DemOnlyWarning):
        bundle = catalog.materialize(catalog.resolve(recipe["id"]))
    original = bundle.export(tmp_path / "dem-bundle")
    from qec_benchmark_catalog.cli import main as catalog_cli

    with pytest.warns(qbc.DemOnlyWarning):
        assert (
            catalog_cli(
                [
                    "--offline",
                    "--cache-dir",
                    str(tmp_path / "cache"),
                    "--snapshot",
                    str(snapshot_path),
                    "fetch",
                    recipe["id"],
                    "--output",
                    str(tmp_path / "cli-bundle"),
                ]
            )
            == 0
        )
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["payload_kind"] == "dem"
    assert receipt["payload_sha256"] == receipt["dem_sha256"]
    assert receipt["circuit_sha256"] is None
    with pytest.warns(qbc.DemOnlyWarning):
        source = prepare_source(SourceSpec("portable_bundle", lock=original))
    assert isinstance(source, PreparedDemInput)
    assert not hasattr(source, "num_measurements")
    assert source.num_observables == 3 != source.code_k
    assert [annotation.basis for annotation in source.detector_annotations] == detector_bases
    assert [annotation.label for annotation in source.observable_annotations] == labels
    assert source.payload == original.with_name("model.dem").read_bytes()
    prepared = load_input(export_input(source, tmp_path / "prepared"))
    assert prepared == source
    assert (tmp_path / "prepared/catalog/source.dem").read_bytes() == _CORRELATED_DEM

    sampling = prepare_input(prepared)
    assert sampling.raw_dem.encode() == source.payload
    with pytest.raises(ValueError, match="requires a circuit"):
        prepare_view(source, "xyz", decomposed=True, sampling_model=sampling)
    mode = prepare_view(
        source, "z_only", preprocessing=DemMatrixSpec(merge_policy="none"), sampling_model=sampling
    )
    assert mode.detector_map == (0, 3, 4, 5, 6, 7, 8, 9, 10)
    model = mode.matrix_model
    assert model.O.shape == (3, 3)
    assert model.H.shape == (9, 3)
    assert "^" not in mode.raw_dem
    assert model.H[:, 2].nnz == 0
    assert model.O[1, 2] == 1
    full, truth, errors = source.to_stim().compile_sampler(seed=431).sample(128, return_errors=True)
    prediction, _ = model.evaluate_corrections(errors)
    np.testing.assert_array_equal(((model.H @ errors.T).T & 1), full[:, mode.detector_map])
    np.testing.assert_array_equal(prediction, truth)


def test_explicit_view_empty_dimensions_and_foreign_sampling_model():
    empty = PreparedDemInput(b"")
    assert empty.num_detectors == empty.num_observables == 0
    model = build_dem_matrices(prepare_input(empty).raw_dem)
    assert model.H.shape == model.O.shape == (0, 0)
    full = PreparedDemInput(b"error(0.1) D0 L0\ndetector D1")
    unrelated = PreparedDemInput(b"error(0.2) D0 L0\ndetector D1")
    with pytest.raises(ValueError, match="Sampling model identity"):
        prepare_view(full, "full", sampling_model=prepare_input(unrelated))
    with pytest.raises(ValueError, match="unique"):
        prepare_view(full, "explicit", detector_map=(0, 0))
    with pytest.raises(ValueError, match="invalid full detector ID"):
        prepare_view(full, "explicit", detector_map=(2,))
    model = prepare_view(
        full, "explicit", detector_map=(), preprocessing=DemMatrixSpec()
    ).matrix_model
    assert model.H.shape == (0, 1)
    np.testing.assert_array_equal(model.O.toarray(), [[1]])
