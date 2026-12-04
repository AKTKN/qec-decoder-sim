import copy
import json
import pickle
from pathlib import Path

import pytest
import yaml

from qec_decoder_sim.benchmark.config import ExperimentSpec, SamplingSpec

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "docs/architecture/baseline_10k.template.yaml"


@pytest.fixture()
def baseline():
    return yaml.safe_load(TEMPLATE.read_text())


def test_fixed_sweep_and_resolved_native_settings():
    spec = ExperimentSpec.from_yaml(TEMPLATE)
    assert {(p.distance, p.p) for p in spec.points} == {
        (d, p) for d in (5, 7, 9) for p in (0.0008, 0.001, 0.002, 0.003)
    }
    assert len(spec.points) == 12
    assert all(p.rounds == p.distance for p in spec.points)
    assert all(len(p.noise) == 4 and set(p.noise.values()) == {p.p} for p in spec.points)
    assert len(list(spec.expanded_cases)) == 48
    assert {case.id for case in spec.cases} == {
        "pymatching:xyz",
        "pymatching:z_only",
        "relay_bp:xyz",
        "relay_bp:z_only",
    }
    for case in spec.cases:
        if case.decoder == "pymatching":
            assert dict(case.parameters) == {"enable_correlations": case.mode == "xyz"}
            assert case.metadata == ()
        else:
            assert case.metadata == ("relay_bp.iterations", "relay_bp.converged")
            assert case.parameters["explicit_gammas"] is None
            assert case.parameters["gamma_dist_interval"] == (-0.24, 0.66)
            assert case.parameters["pre_iter"] == 80
            assert case.parameters["num_sets"] == 300
            assert case.parameters["set_max_iter"] == 60
    assert spec.sampling == SamplingSpec(10_000, 20261203)


def test_yaml_paths_and_manual_values(baseline, tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    baseline["storage"].update(
        path="../result",
        scratch_directory="./scratch",
        checkpoint_interval="5m",
        tuning={"row_group_bytes": "16MiB", "segment_bytes": "128MiB"},
    )
    baseline["execution"].update(
        cpus=8,
        memory_limit="24GiB",
        tuning={"task_shots": 8192, "decoder_microbatch_shots": 16},
    )
    path = config_dir / "experiment.yaml"
    path.write_text(yaml.safe_dump(baseline))
    monkeypatch.chdir(tmp_path)
    spec = ExperimentSpec.from_yaml(path)
    assert spec.storage.path == tmp_path / "result"
    assert spec.storage.scratch_directory == config_dir / "scratch"
    assert spec.storage.checkpoint_interval == 300
    assert spec.storage.tuning.row_group_bytes == 16 * 2**20
    assert spec.storage.tuning.segment_bytes == 128 * 2**20
    assert spec.storage.tuning.writer_buffer_bytes is None
    assert spec.execution.cpus == 8
    assert spec.execution.memory_limit == 24 * 2**30
    assert spec.execution.tuning.task_shots == 8192
    assert spec.execution.tuning.decoder_microbatch_shots == 16
    assert spec.execution.tuning.max_in_flight_tasks is None
    assert spec.execution.tuning.ipc_buffer_bytes is None
    assert json.loads(json.dumps(spec.to_dict(), allow_nan=False)) == spec.to_dict()


@pytest.mark.parametrize("value", ["2GiB", "2048MiB", 2**31])
def test_normalized_execution_ipc_budget_roundtrips(baseline, value):
    baseline["execution"] = {
        "cpus": 8,
        "memory_limit": "24GiB",
        "tuning": {
            "task_shots": 137,
            "decoder_microbatch_shots": 16,
            "max_in_flight_tasks": 8,
            "ipc_buffer_bytes": value,
        },
    }
    spec = ExperimentSpec.from_mapping(baseline)
    baseline["execution"] = yaml.safe_load(yaml.safe_dump(spec.to_dict()["execution"]))
    assert baseline["execution"]["tuning"]["ipc_buffer_bytes"] == 2**31
    assert ExperimentSpec.from_mapping(baseline).execution == spec.execution


@pytest.mark.parametrize("value", [True, False, 0, -1, 0.5, "0GiB", "512MB", "2.5GiB"])
def test_invalid_ipc_buffer_sizes_have_field_context(baseline, value):
    baseline["execution"]["tuning"] = {"ipc_buffer_bytes": value}
    with pytest.raises(ValueError, match=r"execution\.tuning\.ipc_buffer_bytes"):
        ExperimentSpec.from_mapping(baseline)


def test_configuration_identity_separates_science_and_tuning(baseline):
    original = ExperimentSpec.from_mapping(baseline)
    reordered = copy.deepcopy(baseline)
    reordered["experiment"]["distances"].reverse()
    reordered["experiment"]["modes"].reverse()
    reordered["decoders"].reverse()
    reordered["experiment"]["name"] = "new label"
    reordered["execution"] = {
        "cpus": 8,
        "tuning": {"task_shots": 137, "ipc_buffer_bytes": "64MiB"},
    }
    reordered["storage"] = {"path": "/tmp/alternate", "checkpoint_interval": "1s"}
    assert ExperimentSpec.from_mapping(reordered).science_id == original.science_id

    for section, key, value in (
        ("sampling", "root_seed", 91),
        ("sampling", "shots_per_point", 5),
        ("experiment", "rounds", 1),
    ):
        altered = copy.deepcopy(baseline)
        altered[section][key] = value
        assert ExperimentSpec.from_mapping(altered).science_id != original.science_id
    baseline["decoders"][1]["parameters"]["seed"] += 1
    altered = ExperimentSpec.from_mapping(baseline)
    assert altered.science_id != original.science_id
    assert [p.id for p in altered.points] == [p.id for p in original.points]


def test_external_case_config_is_serializable_and_owned(baseline):
    decoder = {
        "id": "my-decoder",
        "adapter": "my_package.adapter:make_decoder",
        "parameters": {"options": {"thresholds": [0.1, 0.2]}},
        "mode_overrides": {"xyz": {"group": "both"}},
        "metadata": ["example.residual"],
    }
    baseline["decoders"] = [decoder]
    spec = ExperimentSpec.from_mapping(baseline)
    transported = pickle.loads(pickle.dumps(spec))
    xyz, z = transported.cases
    decoder["parameters"]["options"]["thresholds"].append(0.3)
    assert xyz.parameter_dict() == {"options": {"thresholds": [0.1, 0.2]}, "group": "both"}
    assert z.parameter_dict() == {"options": {"thresholds": [0.1, 0.2]}}
    assert xyz.metadata == ("example.residual",)
    with pytest.raises(TypeError):
        xyz.parameters["group"] = "writable"
    assert transported.science_id == spec.science_id


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("unexpected",), True, "unknown keys"),
        (("schema_version",), True, "schema_version"),
        (("experiment", "distances"), [5, 5], "duplicates"),
        (("experiment", "distances"), [6], "odd"),
        (("experiment", "p_values"), [float("nan")], "finite"),
        (("experiment", "p_values"), ["0.001"], "finite"),
        (("experiment", "rounds"), "2*distance", "experiment.rounds"),
        (("experiment", "noise", "after_clifford_depolarization"), "p/2", "finite"),
        (("experiment", "modes"), ["z"], "experiment.modes"),
        (("sampling", "root_seed"), -1, "root_seed"),
        (("sampling", "shots_per_point"), False, "shots_per_point"),
        (("sampling", "block_size"), 32, "unknown keys"),
        (("decoders", 0, "adapter"), "fake", "module:factory"),
        (("decoders", 0, "parameters", "bad_option"), True, "unknown keys"),
        (("decoders", 0, "mode_overrides", "xyz", "enable_correlations"), False, "correlations"),
        (("decoders", 0, "mode_overrides", "z_only", "enable_correlations"), True, "correlations"),
        (("decoders", 1, "parameters", "logging"), True, "logging"),
        (("decoders", 1, "parameters", "gamma_dist_interval"), [0.5, 0.0], "increasing"),
        (("decoders", 1, "parameters", "gamma_dist_interval"), [-1e308, 1e308], "finite width"),
        (("decoders", 1, "parameters", "pre_iter"), 0, "pre_iter"),
        (("decoders", 1, "parameters", "set_max_iter"), 0, "set_max_iter"),
        (("decoders", 1, "parameters", "stop_nconv"), 0, "stop_nconv"),
        (("decoders", 1, "metadata"), [], "relay_bp.iterations"),
        (("decoders", 1, "metadata"), ["iterations"], "namespaced"),
        (("execution", "cpus"), 0, "execution.cpus"),
        (("execution", "memory_limit"), "-3GB", "execution.memory_limit"),
        (("storage", "checkpoint_interval"), "0m", "checkpoint_interval"),
        (("storage", "save_detectors"), True, "save_detectors"),
        (("storage", "tuning"), {"row_group_bytes": "32MiB", "segment_bytes": "8MiB"}, "row_group"),
    ],
)
def test_invalid_configuration_has_field_context(baseline, path, value, match):
    target = baseline
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError, match=match):
        ExperimentSpec.from_mapping(baseline)


def test_yaml_rejects_duplicate_keys(tmp_path):
    path = tmp_path / "duplicate.yaml"
    path.write_text("schema_version: 1\nexperiment: first\nexperiment: second\n")
    with pytest.raises(ValueError, match="Duplicate key 'experiment'"):
        ExperimentSpec.from_yaml(path)


def test_external_parameters_reject_recursive_values(baseline):
    parameter = []
    parameter.append(parameter)
    baseline["decoders"] = [
        {"id": "client", "adapter": "client:factory", "parameters": {"cycle": parameter}}
    ]
    with pytest.raises(ValueError, match="recursive value"):
        ExperimentSpec.from_mapping(baseline)
