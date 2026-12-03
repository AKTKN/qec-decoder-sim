"""The new provider and decoder contracts preserve accepted surface behavior."""

import json
import pickle
from pathlib import Path

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark import (
    CircuitArtifact,
    CircuitSpec,
    DecoderSpec,
    DetectorInfo,
    ExperimentSpec,
    ObservableInfo,
    ViewSpec,
    compile_decoder,
    decoder_requirements,
    open_run,
    prepare_circuit,
)
from qec_decoder_sim.benchmark.config import BB_PROVIDER, COLOR_PROVIDER
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.serial import PointPlan

ROOT = Path(__file__).resolve().parents[2]


def configuration(provider):
    if provider == COLOR_PROVIDER:
        parameters = {"distances": [3, 5, 7, 9], "rounds": "distance"}
        decoders = [{"id": "chrome", "adapter": "chromobius", "views": ["xyz"]}]
    else:
        parameters = {"codes": ["bb72", "bb144"], "rounds": "nominal_distance"}
        decoders = []
    parameters["p_values"] = [0.0008, 0.001, 0.002, 0.003]
    return {
        "schema_version": 2,
        "experiment": {
            "name": "extension",
            "circuit": {"provider": provider, "provider_version": 1, "parameters": parameters},
        },
        "sampling": {"shots_per_point": 10000, "root_seed": 1},
        "decoders": [*decoders, {"id": "bp", "adapter": "relay_bp", "views": ["z_only"]}],
        "storage": {"path": "run"},
    }


def test_v2_resolves_physical_sweeps_and_independent_views(tmp_path):
    color = ExperimentSpec.from_mapping(configuration(COLOR_PROVIDER), base_dir=tmp_path)
    assert len(color.points) == 16
    assert {(p.n, p.k, p.distance, p.rounds) for p in color.points} == {
        (7, 1, 3, 3),
        (19, 1, 5, 5),
        (37, 1, 7, 7),
        (61, 1, 9, 9),
    }
    assert [(case.adapter, case.mode) for case in color.cases] == [
        ("chromobius", "xyz"),
        ("relay_bp", "z_only"),
    ]
    assert color.storage.path == tmp_path / "run"
    assert color.cases[1].parameters["pre_iter"] == 80
    bb = ExperimentSpec.from_mapping(configuration(BB_PROVIDER))
    assert {(p.n, p.k, p.distance, p.rounds) for p in bb.points} == {
        (72, 12, 6, 6),
        (144, 12, 12, 12),
    }
    assert len({point.id for point in bb.points}) == 8
    assert bb == pickle.loads(pickle.dumps(bb))


def test_analysis_and_execution_changes_leave_science_unchanged():
    source = configuration(BB_PROVIDER)
    first = ExperimentSpec.from_mapping(source)
    source["analysis"] = {"confidence_level": 0.9}
    source["execution"] = {"cpus": 1}
    second = ExperimentSpec.from_mapping(source)
    assert first.science_id == second.science_id
    assert first.analysis.id != second.analysis.id
    source["experiment"]["circuit"]["parameters"]["rounds"] = 1
    third = ExperimentSpec.from_mapping(source)
    assert first.points[0].id != third.points[0].id


@pytest.mark.parametrize(
    "field,value",
    [
        ("memory_basis", "X"),
        ("noise_profile", "uniform"),
        ("convert_to_cz", True),
        ("rounds", 1),
        ("distances", [4]),
        ("p_values", [0.1, float("inf")]),
    ],
)
def test_color_config_rejects_unsupported_physics(field, value):
    data = configuration(COLOR_PROVIDER)
    data["experiment"]["circuit"]["parameters"][field] = value
    with pytest.raises(ValueError):
        ExperimentSpec.from_mapping(data)


def test_raw_hypergraph_only_view_and_decoder_composition():
    spec = CircuitSpec(BB_PROVIDER, {"code": "bb72", "rounds": 1, "p": 0.001})
    circuit = stim.Circuit("""
        R 0 1 2 3
        E(0.001) X0 X1 X2
        X_ERROR(0.001) 3
        M 0 1 2 3
        DETECTOR rec[-4]
        DETECTOR rec[-3]
        DETECTOR rec[-2]
        OBSERVABLE_INCLUDE(11) rec[-1]
    """)
    artifact = CircuitArtifact(
        spec,
        str(circuit),
        tuple(DetectorInfo("Z", str(j), 0, "initial") for j in range(3)),
        tuple(ObservableInfo("Z", f"logical-z:{j}") for j in range(12)),
        {"upstream": "fixture"},
    )
    decoder = DecoderSpec("relay_bp")
    prepared = prepare_circuit(artifact, (ViewSpec("z_only"),), decoder_requirements(decoder))
    assert set(prepared.views) == {"z_only"}
    view = prepared.views["z_only"]
    assert view.decomposed_dem is None
    assert prepared.sampling_model.raw_dem == view.raw_dem
    assert set(prepared.artifact_text()) >= {"sampling.raw.dem", "z_only.raw.dem"}
    assert np.any(dem_matrices(view.raw_dem).H.getnnz(axis=0) == 0)
    both = prepare_circuit(artifact)
    assert prepared.sample_model_hash == both.sample_model_hash
    assert pickle.loads(pickle.dumps(prepared)).sampling_model == prepared.sampling_model
    result = compile_decoder(decoder, view).decode_batch(np.zeros((2, 3), dtype=bool))
    assert result.estimated_obs_value.shape == (2, 12)
    assert result.correction_weight.dtype == np.float64
    with pytest.raises(ValueError, match="Failed to decompose"):
        prepare_circuit(artifact, requirements=decoder_requirements(DecoderSpec("pymatching")))


def test_surface_artifact_and_sample_match_accepted_report():
    spec = ExperimentSpec.from_yaml(ROOT / "examples/surface_memory_z/baseline_10k.yaml")
    provenance = json.loads((ROOT / "reports/surface_memory_z_smoke/provenance.json").read_text())
    by_point = {p["point_id"]: p for p in provenance["points"]}
    point = spec.points[2]
    prepared = prepare_point(point, spec.cases)
    assert prepared.artifact_hashes() == {
        name: checksum
        for name, checksum in by_point[point.id]["artifacts"].items()
        if not name.endswith(".weight.json")
    }
    assert (
        PointPlan(prepared, spec.sampling, spec.cases).sample_set_id
        == by_point[point.id]["sample_set_id"]
    )


def test_accepted_surface_reader_when_local_results_available():
    run_directory = ROOT / "results/surface_memory_z_smoke"
    if not (run_directory / "run_manifest.json").exists():
        # Portable tests verify report identities above. E01 additionally exercises the actual local run.
        return
    result = open_run(run_directory)
    assert result.summary["decoder_rows"] == 480_000
    assert next(result.iter_batches()).actual_obs_value.shape[1] == 1
