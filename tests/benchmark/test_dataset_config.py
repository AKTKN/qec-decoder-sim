"""Schema-v3 sweeps resolve to the existing scientific circuit and decoder types."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from qec_decoder_sim.benchmark.config import (
    BB_PROVIDER,
    COLOR_PROVIDER,
    GENERATOR,
    NOISE_KNOBS,
    PAPER_PROVIDER,
    PAPER_RELAY,
    ExperimentSpec,
    SamplingSpec,
)
from qec_decoder_sim.benchmark.dataset.config import DatasetSpec, load_config_yaml
from qec_decoder_sim.benchmark.dataset.policy import LoggingSpec, StoppingPolicy
from qec_decoder_sim.benchmark.providers import build_circuit

REPO = Path(__file__).resolve().parents[2]
COLOR_P = [
    0.0001,
    0.0002,
    0.0003,
    0.0005,
    0.0007,
    0.001,
    0.002,
    0.003,
    0.005,
    0.006,
    0.007,
    0.008,
    0.01,
]


def configuration():
    return {
        "schema_version": 3,
        "experiment": {
            "name": "surface_z",
            "circuit": {
                "provider": GENERATOR,
                "provider_version": 1,
                "parameters": {
                    "distances": [5, 7, 9],
                    "rounds": "distance",
                    "p_values": ["8e-4", 0.001, 0.002, "0.003"],
                    "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                },
            },
        },
        "sampling": {"backend": "dem", "root_seed": 20261203, "max_shots": 257},
        "decoders": [
            {"id": "matching", "adapter": "pymatching", "views": ["xyz", "z_only"]},
            {"id": "relay_bp", "adapter": "relay_bp", "views": ["xyz"]},
        ],
        "execution": {
            "cpus": 2,
            "memory_limit": "8GiB",
            "logging": {"level": "debug", "max_file_bytes": "1MiB", "max_files": 2},
        },
        "storage": {"path": "../outputs/surface_z", "checkpoint_interval": "5m"},
    }


def _paper_configuration(directory, family):
    name = "surface_code" if family == "surface" else "bb_code"
    source = REPO / f"reproduction/{name}/reference/sources.json"
    manifest = directory / "reference/sources.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_bytes(source.read_bytes())
    config = configuration()
    config["experiment"]["circuit"] = {
        "provider": PAPER_PROVIDER,
        "provider_version": 1,
        "parameters": {
            "family": family,
            "p_values": ["1e-3", 0.005],
            "artifact_manifest": "../reference/sources.json",
            "rounds": 11 if family == "surface" else 12,
            "memory_basis": "Z",
        },
    }
    config["decoders"] = [
        {
            "id": "relay_bp",
            "adapter": PAPER_RELAY,
            "views": ["xyz", "z_only"],
            "parameters": {"alpha": 1.0, "stop_nconv": 5, "input_dem": "raw"},
            "mode_overrides": {"z_only": {"input_dem": "decomposed"}}
            if family == "surface"
            else {},
        }
    ]
    return config, manifest


def test_surface_v3_same_science_as_accepted_provider_and_numeric_selection(tmp_path):
    config = configuration()
    path = tmp_path / "configs/surface.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(config).replace("'8e-4'", "8e-4"))
    spec = DatasetSpec.from_yaml(path)
    legacy = ExperimentSpec.from_yaml(REPO / "docs/architecture/baseline_10k.template.yaml")
    assert spec.generator == GENERATOR
    assert {p.id for p in spec.points} == {p.id for p in legacy.points}
    assert spec.sampling == SamplingSpec(257, legacy.sampling.root_seed)
    assert spec.policy == StoppingPolicy(257)
    assert spec.analysis.interval == "wilson"
    assert spec.execution.cpus == 2 and spec.execution.memory_limit == 8 * 1024**3
    assert spec.storage.path == tmp_path / "outputs/surface_z"
    assert spec.storage.checkpoint_interval == 300
    assert spec.logging == LoggingSpec("debug", 1024**2, 2)
    selected = spec.select(
        distances=[5, 9],
        p_values=[0.001, "1e-3", "0.003"],
        decoders=["matching"],
        modes=["z_only"],
        constructions=["rotated_memory_z"],
    )
    assert [(p.distance, p.p) for p in selected.points] == [
        (5, 0.001),
        (5, 0.003),
        (9, 0.001),
        (9, 0.003),
    ]
    assert [c.id for c in selected.cases] == ["matching:z_only"]
    assert selected.storage == spec.storage and selected.policy == spec.policy
    assert len(spec.points) == 12
    snapshot = selected.to_dict()
    assert json.loads(json.dumps(snapshot, allow_nan=False)) == snapshot


def test_full_color_grid_and_rounds_multiplier():
    config = configuration()
    config["experiment"]["circuit"] = {
        "provider": COLOR_PROVIDER,
        "provider_version": 1,
        "parameters": {
            "distances": list(range(3, 20, 2)),
            "p_values": COLOR_P,
            "rounds": {"distance_multiplier": 4},
            "memory_basis": "Z",
            "convert_to_cz": False,
            "noise_profile": "chromobius.uniform_depolarizing.v1",
        },
    }
    config["decoders"] = [{"id": "chromobius", "adapter": "chromobius", "views": ["xyz"]}]
    config["analysis"] = {
        "metric": "sinter_piece_error_per_round",
        "interval": "clopper_pearson",
        "confidence_level": 0.9,
    }
    del config["execution"]
    spec = DatasetSpec.from_mapping(config)
    assert len(spec.points) == 117
    assert {(p.distance, p.rounds, p.p) for p in spec.points} == {
        (d, 4 * d, p) for d in range(3, 20, 2) for p in COLOR_P
    }
    assert spec.points[0].parameters["noise_profile"] == "chromobius.uniform_depolarizing.v1"
    assert spec.points[0].parameters["convert_to_cz"] is False
    assert spec.logging == LoggingSpec()
    assert spec.analysis.interval == "clopper_pearson"
    assert spec.analysis.confidence_level == 0.9
    assert spec.policy.confidence_level == 0.95


def test_gong_sweep_and_strict_construction_intersection():
    config = configuration()
    config["experiment"]["circuit"] = {
        "provider": BB_PROVIDER,
        "provider_version": 1,
        "parameters": {
            "codes": ["bb72", "bb144"],
            "rounds": "nominal_distance",
            "p_values": [0.001, 0.002],
        },
    }
    spec = DatasetSpec.from_mapping(config)
    assert {(p.construction, p.distance, p.rounds, p.n, p.k) for p in spec.points} == {
        ("bb72", 6, 6, 72, 12),
        ("bb144", 12, 12, 144, 12),
    }
    assert spec.analysis.metric == "logical_block_survival_per_round"
    assert all(p.parameters["hzh"] is False for p in spec.points)
    with pytest.raises(ValueError, match="selection is empty"):
        spec.select(distances=[6], constructions=["bb144"])


@pytest.mark.parametrize(
    ("family", "dimensions"),
    [("surface", (11, 11, 121, 1)), ("bb144", (12, 12, 144, 12))],
)
def test_pinned_paper_role_decimal_paths_and_relocated_manifest(tmp_path, family, dimensions):
    config, manifest = _paper_configuration(tmp_path / "a", family)
    first = DatasetSpec.from_mapping(config, base_dir=manifest.parent.parent / "configs")
    _, moved_manifest = _paper_configuration(tmp_path / "b", family)
    second = DatasetSpec.from_mapping(config, base_dir=moved_manifest.parent.parent / "configs")
    assert [p.id for p in first.points] == [p.id for p in second.points]
    assert [(p.distance, p.rounds, p.n, p.k) for p in first.points] == [dimensions] * 2
    assert [p.p for p in first.points] == [0.001, 0.005]
    selected = first.select(p_values=["0.0050"])
    [point] = selected.points
    assert point.artifact_path.parent == manifest.parent / "cache"
    assert not point.artifact_path.exists()  # Parsing never needs downloaded assets.
    assert point.parameters["sha256"] == next(
        item["sha256"]
        for item in json.loads(manifest.read_bytes())["files"]
        if item.get("role") == "circuit" and item["p"] == "0.005"
    )
    point.artifact_path.parent.mkdir()
    point.artifact_path.write_bytes(b"detector D0\n")
    with pytest.raises(ValueError, match="size or checksum mismatch"):
        build_circuit(point)


@pytest.mark.parametrize(
    ("problem", "match"),
    [
        ("traversal", "Unsafe"),
        ("symlink", "Unsafe"),
        ("role", "No pinned"),
        ("duplicate", "Duplicate"),
        ("digest", "Invalid pinned"),
        ("commit", "Invalid pinned"),
        ("family", "different Relay paper family"),
    ],
)
def test_invalid_pinned_artifact_tables(tmp_path, problem, match):
    config, manifest = _paper_configuration(tmp_path, "surface")
    source = json.loads(manifest.read_bytes())
    entry = next(item for item in source["files"] if item.get("p") == "0.001")
    if problem == "traversal":
        entry["path"] = "../outside.stim"
    elif problem == "symlink":
        (manifest.parent / "cache").symlink_to(tmp_path, target_is_directory=True)
    elif problem == "role":
        entry["role"] = "reference_source"
    elif problem == "duplicate":
        source["files"].append({**entry, "p": "1e-3"})
    elif problem == "digest":
        entry["sha256"] = "a" * 64
    elif problem == "commit":
        entry["commit"] = "a" * 40
    else:
        source["selection"]["memory_basis"] = "X"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ValueError, match=match):
        DatasetSpec.from_mapping(config, base_dir=tmp_path / "configs")


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        (("schema_version",), True, "schema_version"),
        (("experiment", "name"), "../outside", "slug"),
        (("experiment", "circuit", "provider_version"), True, "provider_version"),
        (("experiment", "circuit", "parameters", "distances"), [6], "odd"),
        (("experiment", "circuit", "parameters", "p_values"), [0.001, "1e-3"], "duplicates"),
        (("experiment", "circuit", "parameters", "p_values"), [True], "finite"),
        (("experiment", "circuit", "parameters", "p_values"), [float("nan")], "finite"),
        (("experiment", "circuit", "parameters", "p_values"), ["1e-10000"], "too small"),
        (("experiment", "circuit", "parameters", "p_values"), [0.5], "in \\[0, 0.5"),
        (("experiment", "circuit", "parameters", "rounds"), "4*d", "integer"),
        (
            ("experiment", "circuit", "parameters", "rounds"),
            {"distance_multiplier": True},
            "integer",
        ),
        (("sampling", "root_seed"), -1, "root_seed"),
        (("sampling", "max_shots"), 2**63, "max_shots"),
        (("sampling", "max_shots"), True, "max_shots"),
        (("sampling", "max_errors"), 0, "max_errors"),
        (("sampling", "target_relative_ci_half_width"), float("inf"), "finite"),
        (("sampling", "target_relative_ci_half_width"), 1.1, "in \\(0, 1"),
        (("sampling", "confidence_level"), 0.90, "must be 0.95"),
        (("sampling", "error_metric"), "unknown", "error_metric"),
        (("sampling", "shots_per_point"), 257, "unknown keys"),
        (("execution", "logging", "level"), "trace", "level"),
        (("execution", "logging", "max_files"), 0, "max_files"),
    ],
)
def test_strict_configuration(path, value, match, tmp_path):
    config = configuration()
    parent = config
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValueError, match=match):
        DatasetSpec.from_mapping(config, base_dir=tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"distances": [5, 99]}, "do not match"),
        ({"p_values": [0.003, 0.004]}, "do not match"),
        ({"p_values": [True]}, "finite"),
        ({"distances": []}, "nonempty"),
        ({"decoders": ["relay_bp"], "modes": ["z_only"]}, "selection is empty"),
        ({"modes": "xyz"}, "nonempty sequence"),
    ],
)
def test_strict_selections(kwargs, match):
    with pytest.raises(ValueError, match=match):
        DatasetSpec.from_mapping(configuration()).select(**kwargs)


def test_yaml_duplicates_and_policy_epochs_use_resolved_values(tmp_path):
    path = tmp_path / "duplicate.yaml"
    path.write_text(yaml.safe_dump(configuration()) + "schema_version: 3\n")
    with pytest.raises(ValueError, match="Duplicate key"):
        DatasetSpec.from_yaml(path)
    spec = DatasetSpec.from_mapping(configuration())
    policy = replace(spec.policy, max_shots=999, max_errors=8, target_relative_ci_half_width=1)
    changed = replace(spec, policy=policy)
    assert {p.id for p in changed.points} == {p.id for p in spec.points}
    assert changed.sampling == SamplingSpec(999, spec.root_seed)
    assert len(changed.policy.id) == 64 and changed.policy.id != spec.policy.id
    assert StoppingPolicy(**changed.policy.to_dict()).id == changed.policy.id
    assert changed.policy.to_dict()["target_relative_ci_half_width"] == 1.0


@pytest.mark.parametrize(
    ("token", "match"),
    [
        ("1.0e-10000", "too small"),
        ("1.0e+10000", "finite"),
        (".nan", "finite"),
    ],
)
def test_v3_yaml_rejects_unrepresentable_float_tokens(tmp_path, token, match):
    config = configuration()
    config["experiment"]["circuit"]["parameters"]["p_values"] = ["1.0e-10000"]
    path = tmp_path / "number.yaml"
    path.write_text(yaml.safe_dump(config).replace("'1.0e-10000'", token))
    with pytest.raises(ValueError, match=match):
        DatasetSpec.from_yaml(path)


@pytest.mark.parametrize("version", [1, 2])
def test_dispatch_loader_preserves_legacy_float_loading(tmp_path, version):
    path = tmp_path / "legacy.yaml"
    path.write_text(f"schema_version: {version}\np_values: [1.0e-10000]\n")
    assert load_config_yaml(path)["p_values"] == [0.0]


def test_paper_bb_rejects_single_bit_analysis(tmp_path):
    config, manifest = _paper_configuration(tmp_path, "bb144")
    config["analysis"] = {"metric": "logical_bit_parity_per_round"}

    with pytest.raises(ValueError, match="requires a single observable"):
        DatasetSpec.from_mapping(config, base_dir=manifest.parent.parent / "configs")
