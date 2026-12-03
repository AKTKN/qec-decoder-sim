"""Reproduction-specific comparison contracts and real rsmf figures."""

import copy
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import sinter

from qec_decoder_sim.benchmark import ExperimentSpec
from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch
from reproduction.common.analyze import (
    CaseCounts,
    _bind_plan,
    compare_rows,
    count_statistics,
    published_row,
    read_plans,
    redraw,
    report,
    sinter_per_round,
)
from reproduction.common.references import load_reference

ROOT = Path(__file__).resolve().parents[2] / "reproduction"


@pytest.mark.parametrize("values", (1, 12))
def test_per_round_matches_pinned_sinter_including_reflection(values):
    for probability in (0, 1e-10, 0.01, 0.2, 0.5, 0.51, 0.99, 1):
        assert sinter_per_round(probability, 12, values) == pytest.approx(
            sinter.shot_error_rate_to_piece_error_rate(probability, pieces=12, values=values),
            abs=2e-15,
        )
    interval = count_statistics(12, 0, 2, 6, values)
    assert interval["valid_shots"] == 10
    assert interval["per_round"] == interval["per_round_ci_low"] == 0
    assert interval["endpoint_ci_high"] == pytest.approx(1 - 0.025**0.1)
    assert interval["per_round_ci_high"] > 0
    assert sinter_per_round(1e-19, 12, values) > 0


def _batch(start, mismatched_bits, converged):
    estimated = np.zeros((len(mismatched_bits), 12), dtype=np.bool_)
    for index, bits in enumerate(mismatched_bits):
        estimated[index, bits] = True
    native = DecoderBatch(
        estimated,
        np.zeros(len(estimated), dtype=np.float64),
        {
            "relay_bp.iterations": np.ones(len(estimated), dtype=np.uint32),
            "relay_bp.converged": np.array(converged, dtype=np.bool_),
        },
    )
    return EvaluatedBatch("sample", "relay_bp:xyz", start, native, np.zeros_like(estimated))


def test_k12_accumulator_preserves_block_iterations_union_and_exact_ids():
    counts = CaseCounts(budget=4, width=12, max_iterations=10)
    counts.add(_batch(2, [[11], []], [False, True]))
    with pytest.raises(ValueError, match="Incomplete"):
        counts.finish(12)
    counts.add(_batch(0, [[0, 11], []], [True, False]))
    tally = counts.finish(12)
    assert tally["shots"] == 4
    assert tally["errors"] == tally["nonconverged"] == 2
    assert tally["mismatch_or_nonconverged"] == 3
    assert tally["observable_errors"] == [1] + [0] * 10 + [2]
    assert counts.spans == [(0, 4)]
    with pytest.raises(ValueError, match="Duplicate"):
        counts.add(_batch(1, [[]], [True]))
    with pytest.raises(ValueError, match="outside"):
        counts.add(_batch(4, [[]], [True]))


def test_bind_plan_rejects_changed_science_budget_and_reference_counts():
    family = "color_code"
    plans = read_plans(family, ROOT)
    pilot = next(plan for plan in plans.values() if plan["kind"] == "pilot")
    path = ROOT / pilot["config"]
    config = ExperimentSpec.from_yaml(path)
    refs = {row.reference_id: row for row in load_reference(family, ROOT)}
    manifest = {"science_id": config.science_id, "configuration": config.to_dict()}
    assert set(_bind_plan(pilot, path, manifest, refs)["references"]) == {"chromobius:xyz"}
    with pytest.raises(ValueError, match="science or analysis identity"):
        _bind_plan(pilot, path, {**manifest, "science_id": "wrong"}, refs)
    with pytest.raises(ValueError, match="resolved configuration"):
        _bind_plan({**pilot, "physical_shots": 42}, path, manifest, refs)
    broken = copy.deepcopy(pilot)
    broken["cases"][0]["published_errors"] += 1
    with pytest.raises(ValueError, match="unique pinned reference"):
        _bind_plan(broken, path, manifest, refs)


def test_comparison_join_is_exact_and_descriptive():
    ref = load_reference("bb_code", ROOT)[0]
    published = published_row(ref)
    simulated = {
        **published,
        **count_statistics(256, 1, 0, 12, 12),
        "experiment_id": "bb_test",
        "kind": "pilot",
        "nonconverged": 2,
        "mismatch_or_nonconverged": 3,
    }
    [comparison] = compare_rows([published], [simulated])
    assert comparison["reference_shots"] == ref.shots
    assert comparison["simulation_shots"] == 256
    assert comparison["simulation_nonconverged"] == 2
    assert "p_value" not in comparison
    with pytest.raises(ValueError, match="Duplicate simulation"):
        compare_rows([published], [simulated, simulated])
    with pytest.raises(ValueError, match="cannot join"):
        compare_rows([published], [{**simulated, "rounds": 13}])


@pytest.mark.parametrize(
    ("family", "expected"),
    [
        ("surface_code", 15),
        ("color_code", 12),
        ("bb_code", 10),
    ],
)
def test_rsmf_reference_only_render_preserves_counts_and_plotted_coordinates(
    family, expected, tmp_path
):
    report(family, [], tmp_path, root=ROOT)
    evidence = json.loads((tmp_path / "plot_metadata.json").read_text(encoding="utf-8"))
    assert evidence["scope"] == "reference_only"
    assert evidence["reference_cases"] == expected and evidence["simulation_cases"] == 0
    assert evidence["formatter"]["rsmf_version"] == "0.2.1"
    assert (tmp_path / "reproduction.pdf").read_bytes().startswith(b"%PDF-")
    assert (tmp_path / "reproduction.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "No simulated points" in (tmp_path / "caption.md").read_text(encoding="utf-8")
    with (tmp_path / "reference_counts.csv").open(newline="", encoding="utf-8") as stream:
        readback = {record["reference_id"]: record for record in csv.DictReader(stream)}
    assert len(readback) == expected
    for point in evidence["coordinates"]["reference"]:
        original = readback[point["reference_id"]]
        assert point["p"] == original["p"]
        assert point["per_round"] == float(original["per_round"])
        assert point["upper_limit"] == (int(original["errors"]) == 0)


def test_reference_counts_export_redraw_and_tamper_rejection(tmp_path):
    exported = tmp_path / "export"
    rendered = tmp_path / "redraw"
    family = "color_code"
    evidence = report(family, [], exported, root=ROOT, counts_only=True)
    assert evidence["rendered"] is False
    assert evidence["reference_cases"] == 12 and evidence["simulation_cases"] == 0
    assert {path.name for path in exported.iterdir()} == {
        "reference_counts.csv",
        "simulation_counts.csv",
        "comparison.csv",
        "caption.md",
        "plot_metadata.json",
    }
    redrawn = redraw(family, exported, rendered, root=ROOT)
    assert redrawn["rendered"] is True and redrawn["scope"] == "reference_only"
    assert redrawn["count_files_sha256"] == evidence["count_files_sha256"]
    assert len(redrawn["coordinates"]["reference"]) == 12
    assert (rendered / "reproduction.pdf").read_bytes().startswith(b"%PDF-")
    assert (rendered / "reproduction.png").read_bytes().startswith(b"\x89PNG")
    with pytest.raises(ValueError, match="family, scope"):
        redraw("bb_code", exported, rendered, root=ROOT)

    source = exported / "reference_counts.csv"
    original = source.read_bytes()
    tampered = original.replace(b",37244,1001,0,", b",37244,1002,0,", 1)
    assert tampered != original
    source.write_bytes(tampered)
    with pytest.raises(ValueError, match="checksum mismatch"):
        redraw(family, exported, rendered, root=ROOT)
    evidence["count_files_sha256"]["reference_counts.csv"] = hashlib.sha256(tampered).hexdigest()
    (exported / "plot_metadata.json").write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(ValueError, match="Exported reference_counts.csv differs.*errors"):
        redraw(family, exported, rendered, root=ROOT)
