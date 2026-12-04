"""Native paper dataset comparison and portable evidence regression tests."""

import copy
import csv
import hashlib
import json
import math
from dataclasses import replace
from statistics import NormalDist

import chromobius
import pytest
import sinter
import yaml
from scipy.stats import beta

from qec_decoder_sim.benchmark import DatasetSpec, ExperimentSpec, open_dataset, run, run_dataset
from qec_decoder_sim.benchmark.config import ExecutionTuning
from qec_decoder_sim.benchmark.dataset.identity import case_science, identity_digest
from reproduction.common import analyze, dataset_report
from reproduction.common.plan import canonical_config, canonical_spec
from reproduction.common.references import ROOT, load_reference

_FAMILY = "color_code"
_POINT = {"distance": 3, "p": "0.003"}
_SOURCE_CONFIG = ROOT / "color_code/configs/d3_p0p003.yaml"


def _color_spec(path, *, cap=13, precision=0.01, task=13):
    spec = canonical_spec(_FAMILY, ROOT).select(distances=[3], p_values=[0.003])
    return replace(
        spec,
        policy=replace(
            spec.policy, max_shots=cap, max_errors=None, target_relative_ci_half_width=precision
        ),
        execution=replace(spec.execution, cpus=1, tuning=ExecutionTuning(task_shots=task)),
        storage=replace(spec.storage, path=path),
    )


def _rows(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _metadata(path):
    return json.loads((path / "plot_metadata.json").read_text(encoding="utf-8"))


def _wilson_shot(k, n):
    z = NormalDist().inv_cdf(0.975)
    fraction = k / n
    scale = 1 + z**2 / n
    center = (fraction + z**2 / (2 * n)) / scale
    width = z * math.sqrt(fraction * (1 - fraction) / n + z**2 / (4 * n**2)) / scale
    return max(0.0, center - width), min(1.0, center + width)


def _exact_shot(k, n):
    return (
        0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1),
        1.0 if k == n else beta.ppf(0.975, k + 1, n - k),
    )


def _test_counts(row, k, n, method, *, width=1):
    low, high = (_wilson_shot if method == "wilson" else _exact_shot)(k, n)
    assert float(row["endpoint"]) == pytest.approx(k / n)
    assert float(row["endpoint_ci_low"]) == pytest.approx(low)
    assert float(row["endpoint_ci_high"]) == pytest.approx(high)
    for column, endpoint in (
        ("per_round", k / n),
        ("per_round_ci_low", low),
        ("per_round_ci_high", high),
    ):
        assert float(row[column]) == pytest.approx(
            sinter.shot_error_rate_to_piece_error_rate(
                endpoint, pieces=int(row["rounds"]), values=width
            )
        )


@pytest.fixture
def complete_color(tmp_path):
    spec = _color_spec(tmp_path / "color")
    result = run_dataset(spec)
    assert result.complete and result.decoder_rows == 13
    return spec


@pytest.mark.parametrize("method", ["wilson", "clopper_pearson"])
def test_pinned_color_independent_shots_and_uncertainty(complete_color, tmp_path, method):
    path = tmp_path / method
    options = [] if method == "wilson" else ["--interval", "clopper_pearson"]
    assert (
        analyze.main(
            _FAMILY,
            [
                "--dataset",
                str(complete_color.storage.path),
                "--counts-only",
                "--pilot",
                "--audit",
                "--distance",
                "3",
                "--p",
                "3e-3",
                "--output-dir",
                str(path),
                *options,
            ],
        )
        == 0
    )
    evidence = _metadata(path)
    assert evidence["interval"] == method
    assert evidence["scope"] == "dataset_pilot" and evidence["rendered"] is False
    (reference,) = _rows(path / "reference_counts.csv")
    (simulated,) = _rows(path / "simulation_counts.csv")
    (comparison,) = _rows(path / "comparison.csv")
    actual_source = next(
        row
        for row in load_reference(_FAMILY, ROOT)
        if row.key == (3, 12, "0.003", "chromobius", "xyz")
    )
    (actual_dataset,) = open_dataset(complete_color.storage.path).verify().to_pylist()
    assert int(reference["shots"]) == int(comparison["reference_shots"]) == actual_source.shots
    assert int(reference["errors"]) == actual_source.errors
    assert reference["source_sha256"] == actual_source.source_sha256
    assert reference["strong_id"] == actual_source.strong_id
    assert int(simulated["shots"]) == int(comparison["simulation_shots"]) == 13
    assert int(simulated["errors"]) == actual_dataset["errors"]
    assert int(simulated["shots"]) != int(reference["shots"])
    assert simulated["stop_reason"] == "max_shots" and simulated["precision_met"] == "False"
    assert simulated["complete"] == "True"
    for key in (
        "dataset_id",
        "physical_point_id",
        "point_store_id",
        "sample_set_id",
        "decoder_case_id",
        "policy_id",
        "progress_sha256",
    ):
        assert simulated[key] == actual_dataset[key]
        assert len(simulated[key]) == 64
    assert int(simulated["progress_generation"]) == actual_dataset["progress_generation"]
    assert float(simulated["target_relative_ci_half_width"]) == 0.01
    _test_counts(reference, actual_source.errors, actual_source.shots, method)
    _test_counts(simulated, actual_dataset["errors"], 13, method)
    assert evidence["coverage"]["full_reference_cases"] == 117
    assert evidence["coverage"]["full_primary_reference_cases"] == 12
    assert evidence["coverage"]["available"] == [actual_source.reference_id]
    caption = (path / "caption.md").read_text()
    assert "pilot" in caption.lower() and "sequential stopping" in caption
    assert "historical d=3" in caption and "strict raw DEM" in caption


def test_seed_variants_are_ambiguous_and_explicit_filters_do_not_pool(complete_color, tmp_path):
    second = replace(
        complete_color,
        root_seed=complete_color.root_seed + 1,
        policy=replace(complete_color.policy, max_shots=17),
    )
    assert run_dataset(second).complete
    source = complete_color.storage.path
    with pytest.raises(ValueError, match="Ambiguous dataset cases"):
        dataset_report.report(_FAMILY, source, tmp_path / "ambiguous", counts_only=True, **_POINT)
    for spec in (complete_color, second):
        output = tmp_path / f"seed-{spec.root_seed}"
        result = dataset_report.report(
            _FAMILY, source, output, seed=spec.root_seed, counts_only=True, **_POINT
        )
        (row,) = _rows(output / "simulation_counts.csv")
        assert result["simulation_cases"] == 1
        assert int(row["shots"]) == spec.policy.max_shots
        assert int(row["root_seed"]) == spec.root_seed
    missing = dataset_report.report(
        _FAMILY, source, tmp_path / "missing", case_id="0" * 64, counts_only=True, **_POINT
    )
    assert missing["simulation_cases"] == 0
    assert missing["coverage"]["missing"] == missing["reference_ids"]


def test_tuned_relay_yaml_runs_and_compares_committed_settings(tmp_path):
    family = "surface_code"
    root = tmp_path / "reproduction"
    config_path = canonical_config(family, root)
    config_path.parent.mkdir(parents=True)
    (root / family / "reference").symlink_to(ROOT / family / "reference", target_is_directory=True)
    config = yaml.safe_load(canonical_config(family).read_text())
    config["experiment"]["circuit"]["parameters"]["p_values"] = [0.005]
    config["sampling"].update(
        max_shots=7,
        max_errors=None,
        target_relative_ci_half_width=None,
        error_metric="logical_or_nonconverged",
    )
    relay = next(case for case in config["decoders"] if case["id"] == "relay_bp")
    relay.update(id="tuned_relay", views=["z_only"], mode_overrides={})
    relay["parameters"].update(gamma0=0.2, input_dem="raw", pre_iter=3, num_sets=0)
    config["decoders"] = [relay]
    config["execution"]["cpus"] = 1
    config["storage"]["path"] = str(tmp_path / "dataset")
    config_path.write_text(yaml.safe_dump(config))
    spec = DatasetSpec.from_yaml(config_path)
    assert run_dataset(spec).decoder_rows == 7

    relay["parameters"]["gamma0"] = 0.25
    config["sampling"]["max_shots"] = 9
    config_path.write_text(yaml.safe_dump(config))
    assert run_dataset(DatasetSpec.from_yaml(config_path)).decoder_rows == 9
    config_path.unlink()

    dataset = spec.storage.path
    cases = open_dataset(dataset).verify().to_pylist()
    assert {row["shots"] for row in cases} == {7, 9}
    assert len({row["sample_set_id"] for row in cases}) == 1
    assert len({row["decoder_case_id"] for row in cases}) == 2
    with pytest.raises(ValueError, match="Ambiguous dataset cases"):
        dataset_report.report(family, dataset, tmp_path / "ambiguous", root=root, counts_only=True)

    original = next(row for row in cases if row["shots"] == 7)
    output = tmp_path / "counts"
    evidence = dataset_report.report(
        family,
        dataset,
        output,
        root=root,
        case_id=original["decoder_case_id"],
        counts_only=True,
        audit=True,
    )
    [row] = _rows(output / "simulation_counts.csv")
    assert evidence["simulation_cases"] == 1
    assert evidence["coverage"]["full_reference_cases"] == 15
    assert evidence["coverage"]["incompatible_variants"] == []
    assert len(evidence["coverage"]["missing"]) == 14
    assert int(row["shots"]) == 7
    assert int(row["errors"]) == original["errors"]
    assert row["error_metric"] == "logical_or_nonconverged"
    assert row["decoder"] == "relay_bp" and row["view"] == "z_only"
    [provenance] = evidence["arms"].values()
    assert provenance["recipe_differences"] == ["decoder_parameters"]
    assert provenance["case"]["parameters"]["gamma0"] == 0.2
    assert provenance["case"]["descriptor"]["dem_kind"] == "raw"
    assert "settings that differ from the reference recipe" in (output / "caption.md").read_text()
    redraw = dataset_report.redraw(family, output, tmp_path / "redraw", root=root)
    assert redraw["count_files_sha256"] == evidence["count_files_sha256"]


def test_natively_interrupted_prefix_and_missing_conditions_are_explicit(tmp_path):
    spec = _color_spec(tmp_path / "incomplete", cap=513, precision=None, task=256)
    interrupted = False

    def stop_after_task(event):
        nonlocal interrupted
        if event["event"] == "completed":
            interrupted = True

    result = run_dataset(spec, on_progress=stop_after_task, stop_requested=lambda: interrupted)
    assert result.interrupted and not result.complete and result.decoder_rows == 256
    with pytest.raises(ValueError, match="Incomplete selected cases"):
        dataset_report.report(
            _FAMILY, spec.storage.path, tmp_path / "refused", distance=3, counts_only=True
        )
    output = tmp_path / "explicit-partial"
    report = dataset_report.report(
        _FAMILY, spec.storage.path, output, distance=3, counts_only=True, allow_incomplete=True
    )
    (row,) = _rows(output / "simulation_counts.csv")
    assert row["complete"] == "False" and row["stop_reason"] == "" and int(row["shots"]) == 256
    assert report["coverage"]["incomplete"] == [row["reference_id"]]
    assert len(report["coverage"]["missing"]) == 12
    assert report["coverage"]["configured_reference_cases"] == 13
    assert report["coverage"]["available"] == [row["reference_id"]]


def test_portable_redraw_and_science_tamper_rejection(complete_color, tmp_path):
    counts = tmp_path / "export"
    images = tmp_path / "compare"
    evidence = dataset_report.report(
        _FAMILY, complete_color.storage.path, counts, counts_only=True, pilot=True, **_POINT
    )
    redrawn = dataset_report.redraw(_FAMILY, counts, images)
    assert redrawn["rendered"] and redrawn["count_files_sha256"] == evidence["count_files_sha256"]
    assert (images / "reproduction.pdf").read_bytes().startswith(b"%PDF-")
    assert (images / "reproduction.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    (exported,) = _rows(counts / "simulation_counts.csv")
    (plotted,) = redrawn["coordinates"]["simulation"]
    assert plotted["per_round"] == float(exported["per_round"])
    assert plotted["per_round_ci_high"] == float(exported["per_round_ci_high"])
    assert plotted["upper_limit"] == (int(exported["errors"]) == 0)

    counts_csv = counts / "simulation_counts.csv"
    original = counts_csv.read_bytes()
    counts_csv.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        dataset_report.redraw(_FAMILY, counts, images)
    counts_csv.write_bytes(original)
    metadata_path = counts / "plot_metadata.json"
    modified = copy.deepcopy(evidence)
    (arm,) = modified["arms"].values()
    arm["manifest"]["sampling_identity"]["root_seed"] += 1
    metadata_path.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="identit|manifest checksum mismatch"):
        dataset_report.redraw(_FAMILY, counts, images)

    modified = copy.deepcopy(evidence)
    (arm,) = modified["arms"].values()
    case = arm["case"]
    case["parameters"] = {"unregistered_parameter": 1}
    case["decoder_case_id"] = identity_digest("decoder-case", case_science(case))
    metadata_path.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="inconsistent settings differences"):
        dataset_report.redraw(_FAMILY, counts, images)


def test_audited_report_cannot_switch_to_a_later_generation(complete_color, tmp_path, monkeypatch):
    source = complete_color.storage.path
    reader_type = type(open_dataset(source))
    verify = reader_type.verify
    later = replace(complete_color, policy=replace(complete_color.policy, max_shots=14))
    audited = []

    def verify_then_extend(self, **filters):
        table = verify(self, **filters)
        (row,) = table.to_pylist()
        audited.append(row["progress_sha256"])
        assert run_dataset(later).complete
        return table

    monkeypatch.setattr(reader_type, "verify", verify_then_extend)
    output = tmp_path / "portable-audit"
    try:
        dataset_report.report(_FAMILY, source, output, counts_only=True, audit=True, **_POINT)
    except ValueError as error:
        assert any(word in str(error).lower() for word in ("audit", "changed", "generation"))
    else:
        (row,) = _rows(output / "simulation_counts.csv")
        assert int(row["shots"]) == 13
        assert row["progress_sha256"] == audited[0]
    assert len(audited) == 1


def test_redraw_rejects_tampered_manifest_even_with_updated_csv_checksum(complete_color, tmp_path):
    counts = tmp_path / "portable"
    evidence = dataset_report.report(
        _FAMILY, complete_color.storage.path, counts, counts_only=True, **_POINT
    )
    [arm] = evidence["arms"].values()
    arm["manifest"]["revision"] = "f" * 40
    target = counts / "simulation_counts.csv"
    [row] = _rows(target)
    row["revision"] = arm["manifest"]["revision"]
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row), lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
    evidence["count_files_sha256"][target.name] = hashlib.sha256(target.read_bytes()).hexdigest()
    (counts / "plot_metadata.json").write_text(json.dumps(evidence))
    with pytest.raises(ValueError, match="manifest.*(?:checksum|digest)|identit"):
        dataset_report.redraw(_FAMILY, counts, tmp_path / "refused")
    assert not (tmp_path / "refused").exists()


@pytest.mark.parametrize("method", ["wilson", "clopper_pearson"])
def test_bb_piece_transform_uses_all_twelve_observables_and_actual_counts(method):
    # This is a numerical oracle, not a BB144 simulation.
    row = dataset_report._stats(10, 2, 1, 12, 12, method)
    assert row["discards"] == 1 and row["valid_shots"] == 9
    _test_counts({**row, "rounds": 12}, 2, 9, method, width=12)


def _legacy_spec(path, task=13):
    spec = ExperimentSpec.from_yaml(_SOURCE_CONFIG)
    return replace(
        spec,
        sampling=replace(spec.sampling, shots_per_point=13),
        execution=replace(spec.execution, cpus=1, tuning=ExecutionTuning(task_shots=task)),
        storage=replace(spec.storage, path=path),
    )


@pytest.mark.skipif(
    getattr(chromobius, "original_prior_api_version", None) != 1,
    reason="Writes a historical original-prior color run",
)
def test_legacy_run_dir_accepts_different_budget_and_keeps_exact_coverage(tmp_path, monkeypatch):
    source = _legacy_spec(tmp_path / "legacy")
    assert run(source).summary["decoder_rows"] == 13
    counts = tmp_path / "legacy-counts"
    assert (
        analyze.main(
            _FAMILY,
            ["--run-dir", str(source.storage.path), "--counts-only", "--output-dir", str(counts)],
        )
        == 0
    )
    evidence = _metadata(counts)
    (row,) = _rows(counts / "comparison.csv")
    assert int(row["reference_shots"]) == 5882 and int(row["simulation_shots"]) == 13
    (fixed,) = evidence["input_runs"]
    assert fixed["committed_fixed_budget"] == 13
    monkeypatch.setattr(analyze, "render", lambda *_: {})
    redrawn = analyze.redraw(_FAMILY, counts, tmp_path / "legacy-redraw")
    assert redrawn["count_files_sha256"] == evidence["count_files_sha256"]

    incomplete = _legacy_spec(tmp_path / "partial-fixed", task=5)
    interrupted = False

    def stop_after_task(event):
        nonlocal interrupted
        if event["event"] == "completed":
            interrupted = True

    partial = run(incomplete, on_progress=stop_after_task, stop_requested=lambda: interrupted)
    assert not partial.summary["complete"] and partial.summary["decoder_rows"] == 5
    with pytest.raises(ValueError, match="Incomplete or extra committed fixed-budget coverage"):
        analyze.report(_FAMILY, [incomplete.storage.path], tmp_path / "rejected", counts_only=True)
