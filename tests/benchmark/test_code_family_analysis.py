"""Exercise fixed family reports with bounded native runs and real rsmf renders."""

import csv
import json
from dataclasses import replace

import matplotlib
import numpy as np
import pytest
from matplotlib import pyplot as plt
from matplotlib.markers import CARETDOWNBASE
from PIL import Image
from scipy.stats import beta

from examples.code_family import analyze
from qec_decoder_sim.benchmark import ExperimentSpec, open_run, run
from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch


@pytest.mark.parametrize(
    ("name", "k", "rounds"), [("color", 0, 5), ("color", 47, 7), ("bb", 0, 6), ("bb", 713, 12)]
)
def test_endpoint_interval_and_each_normalization(name, k, rounds):
    family = analyze.FAMILIES[name]
    n = family.shots
    row = analyze.summarize({"rounds": rounds}, n, k, None, family.metric)
    interval = (
        beta.ppf(0.025, k, n - k + 1) if k else 0,
        beta.ppf(0.975, k + 1, n - k),
    )
    assert (row["n"], row["k"], row["memory_error_rate"]) == (n, k, k / n)
    assert (row["memory_ci_low"], row["memory_ci_high"]) == pytest.approx(interval, abs=1e-12)

    def recover_endpoint(q):
        return 1 - (1 - q) ** rounds if name == "bb" else (1 - (1 - 2 * q) ** rounds) / 2

    assert [
        recover_endpoint(row[field])
        for field in ("per_round_rate", "per_round_ci_low", "per_round_ci_high")
    ] == pytest.approx([k / n, *interval], abs=1e-12)
    if k == 0:
        assert row["per_round_rate"] == 0


def test_parity_domain_preserves_original_values():
    uncertain = analyze.summarize({"rounds": 7}, 10_000, 5_000, None, analyze.PARITY)
    assert uncertain["per_round_rate"] == 0.5
    assert uncertain["memory_ci_high"] > 0.5
    assert uncertain["per_round_ci_high"] is None
    assert uncertain["per_round_ci_low"] is None
    assert uncertain["per_round_interval_reason"] == "Raw interval exceeds 0.5"
    all_fail = analyze.summarize({"rounds": 7}, 10_000, 10_000, None, analyze.PARITY)
    assert all_fail["memory_error_rate"] == all_fail["memory_ci_high"] == 1
    assert all_fail["per_round_rate"] is None
    assert analyze.per_round_rate(1, 6, analyze.BLOCK_SURVIVAL) == 1


def _figure_rows(family):
    rows = []
    for spec in analyze._expected_points(family).values():
        position = family.probabilities.index(spec.p)
        code_index = next(
            i for i, series in enumerate(family.series) if series.distance == spec.distance
        )
        for index, mode in enumerate(analyze.MODES):
            identity = {
                "provider": spec.provider,
                "construction": spec.construction,
                "code_n": spec.n,
                "code_k": spec.k,
                "distance": spec.distance,
                "p": spec.p,
                "rounds": spec.rounds,
                "noise_profile": family.noise_profile,
                "decoder": family.adapter,
                "mode": mode,
                "sample_set_id": spec.id,
                "decoder_case_id": f"{family.adapter}:{mode}",
            }
            num = (2 + 7 * code_index) * 4**position * (index + 1)
            if code_index == 0 and position == 1:
                num = 0
            rows.append(
                analyze.summarize(
                    identity, family.shots, num, index if family.code_k > 1 else None, family.metric
                )
            )
    return rows


@pytest.mark.parametrize("name", ["color", "bb"])
def test_real_figure_and_counts_only_redraw(tmp_path, name):
    family = analyze.FAMILIES[name]
    rows = _figure_rows(family)
    mode = analyze.MODES[0]
    distance = family.series[0].distance
    positive, zero = [row for row in rows if row["mode"] == mode and row["distance"] == distance][
        :2
    ]
    with matplotlib.rc_context():
        fig = analyze.make_figure(rows, family)
        try:
            assert len(fig.axes) == 2
            assert [text.get_text() for text in fig.legends[0].get_texts()] == [
                series.label for series in family.series
            ]
            for ax in fig.axes:
                assert ax.get_yscale() == "log"
                np.testing.assert_array_equal(ax.get_xticks(), family.probabilities)
                curve_lines = [line for line in ax.lines if len(line.get_xdata()) == 4]
                assert len(curve_lines) == len(family.series)
                curve = curve_lines[0]
                assert np.isnan(curve.get_ydata()[1])
                assert curve.get_ydata()[0] > 0 and curve.get_ydata()[2] > 0
            positive_container, zero_container = fig.axes[0].containers[:2]
            np.testing.assert_allclose(
                positive_container.lines[2][0].get_segments()[0],
                [
                    [positive["p"], positive["per_round_ci_low"]],
                    [positive["p"], positive["per_round_ci_high"]],
                ],
            )
            arrow, upper_cap = zero_container.lines[1]
            assert arrow.get_marker() == CARETDOWNBASE
            assert upper_cap.get_ydata()[0] == pytest.approx(zero["per_round_ci_high"])
            assert zero["per_round_rate"] == 0
        finally:
            plt.close(fig)

    direct = tmp_path / "direct"
    metadata = analyze.render(rows, family, direct)
    assert metadata["rsmf"] == "0.2.1"
    assert sum(row["upper_limit"] for row in metadata["plotted_points"]) == 2
    counts = tmp_path / "summary.csv"
    analyze._write_csv(counts, analyze.SUMMARY_FIELDS, rows)
    assert b"\r\n" not in counts.read_bytes()
    redraw = tmp_path / "redraw"
    assert analyze.main(name, ["--counts", str(counts), "--output-dir", str(redraw)]) == 0
    png_name = "logical_error_per_round.png"
    assert (direct / "logical_error_per_round.pdf").read_bytes().startswith(b"%PDF-")
    with Image.open(direct / png_name) as original, Image.open(redraw / png_name) as repeated:
        assert original.width >= 1000 and original.height >= 400
        np.testing.assert_array_equal(original, repeated)
    regenerated = json.loads((redraw / "plot_metadata.json").read_text())
    assert regenerated["plotted_points"] == metadata["plotted_points"]


def _pilot_spec(path, family_name, family):
    color = family_name == "color"
    return ExperimentSpec.from_mapping(
        {
            "schema_version": 2,
            "experiment": {
                "name": f"bounded-{family_name}-analysis-test",
                "circuit": {
                    "provider": family.provider,
                    "provider_version": 1,
                    "parameters": {
                        **({"distances": [3]} if color else {"codes": ["bb72"]}),
                        "rounds": "distance" if color else "nominal_distance",
                        "p_values": list(family.probabilities),
                    },
                },
            },
            "decoders": [
                {"id": family.adapter, "adapter": family.adapter, "views": list(analyze.MODES)}
            ],
            "sampling": {"shots_per_point": family.shots, "root_seed": analyze.ROOT_SEED},
            "storage": {"path": str(path)},
            "execution": {"cpus": 1},
            "analysis": {"metric": family.metric},
        }
    )


@pytest.mark.parametrize("name", ["color", "bb"])
def test_native_bounded_report_and_corrupt_artifact_rejected(tmp_path, monkeypatch, name):
    if name == "color":
        chromobius = pytest.importorskip("chromobius")
        if getattr(chromobius, "original_prior_api_version", None) != 1:
            pytest.skip("Writes the accepted original-prior color benchmark recipe")
    standard = analyze.FAMILIES[name]
    family = replace(standard, series=standard.series[:1], probabilities=(0.0008,), shots=17)
    monkeypatch.setitem(analyze.FAMILIES, name, family)
    run_dir, report = tmp_path / "raw", tmp_path / "report"
    run(_pilot_spec(run_dir, name, family), revision="bounded-native-analysis-fixture")
    result = open_run(run_dir)

    assert analyze.main(name, ["--run-dir", str(run_dir), "--output-dir", str(report)]) == 0
    validation = json.loads((report / "validation.json").read_text())
    assert validation["unique_physical_shots"] == family.shots
    assert validation["decoder_rows"] == 2 * family.shots
    assert validation["aggregate_cases"] == 2
    assert validation["observables_per_shot"] == family.code_k
    assert validation["valid_shot_id_range"] == [0, family.shots - 1]
    inventory = json.loads((report / "run_inventory.json").read_text())
    assert sum(item["rows"] for item in inventory["segments"]) == 2 * family.shots
    assert "run_manifest.json" in inventory["file_sha256"]

    with (report / "summary.csv").open(newline="") as source:
        summary = {row["mode"]: row for row in csv.DictReader(source)}
    rows_by_mode = {
        mode: list(result.iter_shots(decoder=family.adapter, mode=mode)) for mode in analyze.MODES
    }
    for mode, rows in rows_by_mode.items():
        assert [row.shot_id for row in rows] == list(range(family.shots))
        errors = np.stack([row.estimated_obs_value != row.actual_obs_value for row in rows])
        assert int(summary[mode]["k"]) == sum(errors.any(axis=1))
        if name == "bb":
            assert int(summary[mode]["nonconverged_count"]) == sum(
                not row.metadata["relay_bp.converged"] for row in rows
            )

    observable_path = report / "per_observable_summary.csv"
    if name == "bb":
        with observable_path.open(newline="") as source:
            observable_rows = list(csv.DictReader(source))
        assert len(observable_rows) == 24
        for mode, series in rows_by_mode.items():
            metadata = result.manifest["points"][0]["observable_table"]
            subtable = [row for row in observable_rows if row["mode"] == mode]
            assert [int(row["observable_id"]) for row in subtable] == list(range(12))
            assert [row["logical_id"] for row in subtable] == [
                row["logical_id"] for row in metadata
            ]
            assert [json.loads(row["support"]) for row in subtable] == [
                row["support"] for row in metadata
            ]
            errors = np.stack([row.estimated_obs_value != row.actual_obs_value for row in series])
            assert [int(row["k"]) for row in subtable] == errors.sum(axis=0).tolist()
    else:
        assert not observable_path.exists()

    segment = run_dir / inventory["segments"][0]["path"]
    payload = segment.read_bytes()
    segment.write_bytes(payload + b"modified")
    with pytest.raises(ValueError, match="Corrupt committed segment"):
        analyze.verify_run(result, family)
    segment.write_bytes(payload)

    raw_dem = next(path for path in inventory["artifacts"] if path.endswith("/sampling.raw.dem"))
    raw_path = run_dir / raw_dem
    raw_payload = raw_path.read_bytes()
    raw_path.write_text("error(0.1) L0", encoding="utf-8")
    with pytest.raises(ValueError, match="Artifact checksum differs"):
        analyze.verify_run(result, family)
    raw_path.write_bytes(raw_payload)


def test_k12_block_mismatch_nonconvergence_and_exact_shot_coverage():
    truth = np.zeros((3, 12), dtype=bool)
    estimate = truth.copy()
    estimate[0, [0, 11]] = True
    estimate[1, 11] = True
    iterations = np.ones(3, dtype=np.uint32)
    converged = np.array([False, True, False])
    decoder = DecoderBatch(
        estimate,
        np.zeros(3, dtype=np.float64),
        {"relay_bp.iterations": iterations, "relay_bp.converged": converged},
    )
    batch = EvaluatedBatch("sample", "case", 0, decoder, truth)
    counts = analyze.Counts.empty(3, 12)
    counts.add(batch, truth, relay=True)
    assert counts.block == 2
    assert counts.per_observable.tolist() == [1] + [0] * 10 + [2]
    assert counts.nonconverged == 2
    assert counts.seen.all()
    with pytest.raises(ValueError, match="Duplicate valid shot"):
        counts.add(batch, truth, relay=True)
    with pytest.raises(ValueError, match="outside the fixed valid shot range"):
        counts.add(replace(batch, shot_start=1), truth, relay=True)
    with pytest.raises(ValueError, match="canonical full DEM replay"):
        analyze.Counts.empty(3, 12).add(batch, ~truth, relay=True)


def test_counts_redraw_rejects_incomplete_or_mixed_samples():
    family = analyze.FAMILIES["bb"]
    rows = _figure_rows(family)
    with pytest.raises(ValueError, match="complete expected point grid"):
        analyze.make_figure(rows[:-1], family)
    wrong_sample = {**rows[1], "sample_set_id": "f" * 64}
    with pytest.raises(ValueError, match="same physical samples"):
        analyze.make_figure([rows[0], wrong_sample, *rows[2:]], family)
