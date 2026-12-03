import json
from pathlib import Path

import pytest

from qec_decoder_sim.benchmark.config import PAPER_PROVIDER, PAPER_RELAY, ExperimentSpec
from reproduction.common.plan import ROOT, build_plan, inspect_case

REPO = ROOT.parent


def test_plan_executable_and_exact_primary_budgets():
    tracked = json.loads((ROOT / "plan.json").read_text())["experiments"]
    generated = build_plan()
    assert tracked == [item for item, _ in generated]
    assert len(tracked) == len({item["output"] for item in tracked}) == 25
    assert len(tracked) == len({item["config"] for item in tracked})
    primary = [item for item in tracked if item["kind"] == "production"]
    assert len(primary) == 22
    assert sum(len(item["cases"]) for item in primary) == 37
    assert sum(item["decoder_rows"] for item in primary) == 56_015_512
    for item, data in generated:
        spec = ExperimentSpec.from_yaml(ROOT / item["config"])
        expected = ExperimentSpec.from_mapping(data, base_dir=(ROOT / item["config"]).parent)
        assert spec.to_dict() == expected.to_dict()
        assert spec.storage.path == ROOT / item["output"]
        assert len(spec.points) == 1
        assert spec.analysis.metric == "sinter_piece_error_per_round"
        assert spec.sampling.shots_per_point * len(spec.cases) == item["decoder_rows"]
        assert spec.execution.cpus == (8 if item["kind"] == "pilot" else 96)
        assert {case.id for case in spec.cases} == {case["case_id"] for case in item["cases"]}
        if item["kind"] == "production":
            for row in item["cases"]:
                assert spec.sampling.shots_per_point == row["published_shots"]
                assert row["published_discards"] == 0
        else:
            assert spec.sampling.shots_per_point == 256
        point = spec.points[0]
        if item["family"] == "color_code":
            assert point.rounds == 4 * point.distance
            assert point.k == 1
            assert [(case.adapter, case.mode) for case in spec.cases] == [("chromobius", "xyz")]
        else:
            assert point.provider == PAPER_PROVIDER
            assert point.artifact_path.parent.name == "cache"
            surface = item["family"] == "surface_code"
            assert (point.distance, point.rounds, point.k) == (
                (11, 11, 1) if surface else (12, 12, 12)
            )
            for case in spec.cases:
                if case.adapter == PAPER_RELAY:
                    expected_kind = "decomposed" if surface and case.mode == "z_only" else "raw"
                    assert case.parameters["input_dem"] == expected_kind
                    assert case.parameters["stop_nconv"] == 5
                else:
                    assert case.adapter == "pymatching" and case.mode == "z_only"
                    assert case.parameters["enable_correlations"] is False


def test_optional_color_cases_are_disjoint_and_resolved():
    pairs = build_plan(extended=True)
    assert len(pairs) == 105
    primary = {row["reference_id"] for item, _ in build_plan() for row in item["cases"]}
    assert not primary & {item["cases"][0]["reference_id"] for item, _ in pairs}
    for item, config in pairs:
        spec = ExperimentSpec.from_mapping(config, base_dir=(ROOT / item["config"]).parent)
        assert spec.storage.path == ROOT / item["output"]
        assert spec.points[0].rounds == 4 * spec.points[0].distance
        assert spec.sampling.shots_per_point == item["cases"][0]["published_shots"]


@pytest.mark.parametrize("family", ["surface_code", "color_code", "bb_code"])
def test_generated_output_policy(family):
    marker = ROOT / family / "outputs/.gitignore"
    assert marker.read_text().splitlines() == ["*", "!.gitignore"]
    assert (ROOT / family / "run.sh").is_file()


def test_bb72_optional_standard_case_is_separate():
    spec = ExperimentSpec.from_yaml(Path(ROOT / "bb_code/configs/standard_bb72.yaml"))
    assert spec.points[0].parameters["code"] == "bb72"
    assert spec.points[0].k == 12
    assert [(case.adapter, case.mode) for case in spec.cases] == [
        ("relay_bp", "xyz"),
        ("relay_bp", "z_only"),
    ]
    assert spec.storage.path.name == "bb72_standard_cluster_pilot"


def test_explicit_submission_budget_is_checked_for_the_selected_config():
    config = ROOT / "surface_code/configs/d11_p0p005.yaml"
    assert inspect_case(config, max_decoder_rows=15_000)["decoder_rows"] == 15_000
    with pytest.raises(ValueError, match="15000 decoder rows exceed"):
        inspect_case(config, max_decoder_rows=14_999)
