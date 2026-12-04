import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from qec_decoder_sim.benchmark.config import CHROMOBIUS_STOCK, ExperimentSpec
from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from reproduction.common.plan import (
    CANONICAL_CONFIGS,
    ROOT,
    canonical_config,
    canonical_inventory,
    canonical_spec,
    inspect_case,
    main,
)
from reproduction.common.references import load_reference, probability, source_entries

_EXPECTED = {
    "surface_code": (15, 15),
    "color_code": (117, 12),
    "bb_code": (10, 10),
}


@pytest.mark.parametrize("family", _EXPECTED)
def test_pinned_reference_inventory_covers_all_published_observations(family):
    cases, primary = _EXPECTED[family]
    inventory = canonical_inventory(family)
    source = load_reference(family)
    assert len(inventory) == cases
    assert {key: arm.reference for key, arm in inventory.items()} == {
        row.key: row for row in source
    }
    assert sum(arm.reference.primary for arm in inventory.values()) == primary
    points = {arm.point.id: arm.point for arm in inventory.values()}.values()
    if family == "color_code":
        assert {point.distance for point in points} == set(range(3, 20, 2))
        assert all(point.rounds == 4 * point.distance for point in points)
        assert all(point.parameters["convert_to_cz"] is False for point in points)
    else:
        manifest = ROOT / family / "reference/sources.json"
        assets = {
            entry["p"]: entry for entry in source_entries(manifest) if entry["role"] == "circuit"
        }
        assert len(assets) == len(points) == 5
        for point in points:
            asset = assets[probability(point.p)]
            assert point.parameters["sha256"] == asset["sha256"]
            assert point.artifact_path == (manifest.parent / asset["path"]).resolve()
            assert asset["commit"] == "5eb5b8fc61b2169066962ef90e4a6826024b5565"
        if family == "bb_code":
            assert {arm.case.parameters["gamma0"] for arm in inventory.values()} == {
                0.15000000000000002
            }
            assert {arm.case.parameters["input_dem"] for arm in inventory.values()} == {"raw"}


def test_all_original_primary_configs_keep_their_science_in_the_pinned_inventory():
    inventories = {family: canonical_inventory(family) for family in _EXPECTED}
    plans = json.loads((ROOT / "plan.json").read_text())["experiments"]
    audited = set()
    for historical in plans:
        if historical["kind"] != "production":
            continue
        family = historical["family"]
        legacy = ExperimentSpec.from_yaml(ROOT / historical["config"])
        [point] = legacy.points
        for case in legacy.cases:
            key = point.distance, point.rounds, probability(point.p), case.decoder, case.mode
            arm = inventories[family][key]
            assert arm.reference.primary
            assert arm.point == point
            if case.adapter == "chromobius":
                case = replace(case, adapter=CHROMOBIUS_STOCK)
            assert arm.case == case
            audited.add((family, arm.reference.reference_id))
    assert len(audited) == 37


def _write_config(root, family, config):
    path = canonical_config(family, root)
    path.parent.mkdir(parents=True)
    (root / family / "reference").symlink_to(ROOT / family / "reference", target_is_directory=True)
    path.write_text(yaml.safe_dump(config))
    return path


def test_policy_override_and_selection_do_not_use_published_counts(tmp_path):
    family = "color_code"
    config = yaml.safe_load(canonical_config(family).read_text())
    config["experiment"]["circuit"]["parameters"].update(
        distances=[3, 5, 19], p_values=[0.001, 0.003], rounds={"distance_multiplier": 4}
    )
    _write_config(tmp_path, family, config)
    original = canonical_spec(family, tmp_path)
    selected = original.select(distances=[5, 19], p_values=["1e-3"])
    requested = replace(selected, policy=StoppingPolicy(max_shots=257))
    assert requested.storage.path == original.storage.path
    assert requested.points == selected.points
    assert requested.cases == original.cases
    assert requested.policy.max_shots == 257
    assert requested.policy.max_errors is None
    assert requested.policy.target_relative_ci_half_width is None
    reference = canonical_inventory(family)
    for point in requested.points:
        key = point.distance, point.rounds, "0.001", "chromobius", "xyz"
        assert reference[key].reference.shots != requested.policy.max_shots
        assert reference[key].point == point


def test_plan_uses_the_edited_sweep_and_tuned_relay_settings(tmp_path):
    family = "surface_code"
    config = yaml.safe_load(canonical_config(family).read_text())
    config["experiment"]["circuit"]["parameters"]["p_values"] = [0.005]
    config["sampling"]["max_shots"] = 41
    relay = next(case for case in config["decoders"] if case["id"] == "relay_bp")
    relay.update(views=["z_only"], mode_overrides={})
    relay["parameters"].update(gamma0=0.2, input_dem="raw", pre_iter=3, num_sets=0)
    config["decoders"] = [relay]
    path = _write_config(tmp_path, family, config)

    [case] = canonical_spec(family, tmp_path).cases
    assert case.parameters["gamma0"] == 0.2
    assert case.parameters["pre_iter"] == 3
    item = inspect_case(path, 41, root=tmp_path)
    assert item["points"] == item["cases_per_point"] == 1
    assert item["max_decoder_rows"] == item["policy"]["max_shots"] == 41
    assert item["reference_arms"] == 15
    with pytest.raises(ValueError, match="41 decoder rows exceed"):
        inspect_case(path, 40, root=tmp_path)


def test_plan_includes_points_without_published_reference_counts(tmp_path):
    family = "color_code"
    config = yaml.safe_load(canonical_config(family).read_text())
    config["experiment"]["circuit"]["parameters"].update(distances=[5], p_values=[0.001, 0.004])
    config["sampling"]["max_shots"] = 17
    path = _write_config(tmp_path, family, config)
    item = inspect_case(path, 34, root=tmp_path)
    assert item["points"] == 2
    assert item["max_decoder_rows"] == 34
    assert item["reference_arms"] == 117


def test_cli_plan_is_read_only_and_reports_conservative_dataset_row_limit(monkeypatch, capsys):
    def refuse_write(*args, **kwargs):
        pytest.fail("plan CLI tried to write a file")

    monkeypatch.setattr(Path, "write_text", refuse_write)
    main([])
    output = json.loads(capsys.readouterr().out)
    assert {row["family"]: row["reference_arms"] for row in output} == {
        family: expected[0] for family, expected in _EXPECTED.items()
    }
    assert {row["family"]: row["config"] for row in output} == {
        family: path.as_posix() for family, path in CANONICAL_CONFIGS.items()
    }
    for row in output:
        spec = canonical_spec(row["family"])
        assert row["policy"] == spec.policy.to_dict()
        assert row["max_decoder_rows"] == len(spec.points) * len(spec.cases) * spec.policy.max_shots
    main(["--extended"])
    additional = json.loads(capsys.readouterr().out)
    assert len(additional) == 105
    assert all(row["family"] == "color_code" and not row["primary"] for row in additional)


def test_legacy_inspection_uses_its_archived_config_budget_when_reference_n_differs(tmp_path):
    family = "surface_code"
    old_inventory = json.loads((ROOT / "plan.json").read_text())
    item = next(
        row
        for row in old_inventory["experiments"]
        if row["config"] == "surface_code/configs/d11_p0p005.yaml"
    )
    original = yaml.safe_load((ROOT / item["config"]).read_text())
    budget = 512
    original["sampling"]["shots_per_point"] = budget
    item["physical_shots"] = budget
    item["decoder_rows"] = budget * len(item["cases"])
    item["storage_planning_bytes"] = item["decoder_rows"] * 256 + 128 * 1024**2
    for case in item["cases"]:
        case["fixed_shots"] = budget
        assert case["published_shots"] != budget

    config = tmp_path / item["config"]
    config.parent.mkdir(parents=True)
    (tmp_path / family / "reference").symlink_to(
        ROOT / family / "reference", target_is_directory=True
    )
    config.write_text(yaml.safe_dump(original))
    (tmp_path / "plan.json").write_text(json.dumps({**old_inventory, "experiments": [item]}))
    assert inspect_case(config, item["decoder_rows"], root=tmp_path) == item
