import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from qec_decoder_sim.benchmark.config import CHROMOBIUS_STOCK, ExperimentSpec
from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from reproduction.common.plan import (
    CANONICAL_CONFIGS,
    METRIC,
    ROOT,
    _canonical_inventory,
    canonical_config,
    canonical_inventory,
    canonical_spec,
    inspect_case,
    main,
)
from reproduction.common.references import load_reference, probability, source_entries

_EXPECTED = {
    "surface_code": ("relay_surface_z_uniform", 5, 15, 15),
    "color_code": ("chromobius_superdense_z_uniform", 117, 117, 12),
    "bb_code": ("relay_bb_z_uniform", 5, 10, 10),
}


@pytest.mark.parametrize("family", _EXPECTED)
def test_canonical_sweep_matches_every_pinned_reference_observation(family):
    dataset, count, cases, primary = _EXPECTED[family]
    spec = canonical_spec(family)
    inventory = canonical_inventory(family)
    source = load_reference(family)
    assert spec.name == dataset
    assert spec.storage.path == ROOT / family / "outputs" / dataset
    assert len(spec.points) == count
    assert len(inventory) == cases
    assert {key: arm.reference for key, arm in inventory.items()} == {
        row.key: row for row in source
    }
    assert sum(arm.reference.primary for arm in inventory.values()) == primary
    assert spec.policy == StoppingPolicy(
        max_shots=100_000_000,
        max_errors=1600,
        target_relative_ci_half_width=0.05,
        confidence_level=0.95,
        error_metric="logical_mismatch",
    )
    assert spec.root_seed == 20261203
    assert spec.analysis.metric == METRIC
    assert spec.analysis.interval == "wilson"
    if family == "color_code":
        assert {point.distance for point in spec.points} == set(range(3, 20, 2))
        assert all(point.rounds == 4 * point.distance for point in spec.points)
        assert all(point.parameters["convert_to_cz"] is False for point in spec.points)
    else:
        manifest = ROOT / family / "reference/sources.json"
        assets = {
            entry["p"]: entry for entry in source_entries(manifest) if entry["role"] == "circuit"
        }
        assert len(assets) == len(spec.points) == 5
        for point in spec.points:
            asset = assets[probability(point.p)]
            assert point.parameters["sha256"] == asset["sha256"]
            assert point.artifact_path == (manifest.parent / asset["path"]).resolve()
            assert asset["commit"] == "5eb5b8fc61b2169066962ef90e4a6826024b5565"
        if family == "bb_code":
            assert {case.parameters["gamma0"] for case in spec.cases} == {0.15000000000000002}
            assert {case.parameters["input_dem"] for case in spec.cases} == {"raw"}


def test_all_original_primary_configs_keep_their_science_in_the_canonical_sweeps():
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


def test_policy_override_and_selection_do_not_use_published_counts():
    family = "color_code"
    original = canonical_spec(family)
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


def test_inventory_rejects_missing_arms_and_relay_science_changes():
    surface = canonical_spec("surface_code")
    with pytest.raises(ValueError, match="missing arms"):
        _canonical_inventory("surface_code", replace(surface, points=surface.points[:-1]), ROOT)
    relay_xyz = next(case for case in surface.cases if case.id == "relay_bp:xyz")
    changed = replace(relay_xyz, parameters={**relay_xyz.parameters, "gamma0": 0.15})
    cases = tuple(changed if case == relay_xyz else case for case in surface.cases)
    with pytest.raises(ValueError, match="differs from the pinned surface_code recipe"):
        _canonical_inventory("surface_code", replace(surface, cases=cases), ROOT)


def test_cli_plan_is_read_only_and_reports_conservative_dataset_row_limit(monkeypatch, capsys):
    def refuse_write(*args, **kwargs):
        pytest.fail("plan CLI tried to write a file")

    monkeypatch.setattr(Path, "write_text", refuse_write)
    main([])
    output = json.loads(capsys.readouterr().out)
    assert {row["family"]: row["reference_arms"] for row in output} == {
        family: expected[2] for family, expected in _EXPECTED.items()
    }
    assert {row["family"]: row["config"] for row in output} == {
        family: path.as_posix() for family, path in CANONICAL_CONFIGS.items()
    }
    main(["--extended"])
    additional = json.loads(capsys.readouterr().out)
    assert len(additional) == 105
    assert all(row["family"] == "color_code" and not row["primary"] for row in additional)
    surface = canonical_config("surface_code")
    assert inspect_case(surface, 1_500_000_000)["max_decoder_rows"] == 1_500_000_000
    with pytest.raises(ValueError, match="1500000000 decoder rows exceed"):
        inspect_case(surface, 1_499_999_999)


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
