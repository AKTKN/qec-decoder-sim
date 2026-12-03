import json
from dataclasses import asdict, replace
from itertools import product
from types import SimpleNamespace

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib import pyplot as plt
from PIL import Image
from scipy.stats import beta

from examples.surface_memory_z import analyze
from qec_decoder_sim.benchmark.config import GENERATOR, NOISE_KNOBS, RELAY_DEFAULTS, PhysicalPoint
from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch, SamplingIdentity
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.sampling import DemSampler


def _rows():
    arms = product(analyze.DECODERS, analyze.MODES, analyze.DISTANCES, analyze.PROBABILITIES)
    return [
        analyze.summary_row(
            distance,
            p,
            distance,
            decoder,
            mode,
            analyze.SHOTS,
            {0.0008: 1, 0.001: 0, 0.002: 8, 0.003: 19}[p],
            3 if decoder == "relay_bp" else None,
        )
        for decoder, mode, distance, p in arms
    ]


def test_binomial_intervals_use_order_statistics_and_parity_inverse():
    row = analyze.summary_row(7, 0.001, 7, "relay_bp", "xyz", 10_000, 37, 3)
    endpoint = 37 / 10_000
    low = beta.ppf(0.025, 37, 10_000 - 37 + 1)
    high = beta.ppf(0.975, 37 + 1, 10_000 - 37)
    assert row["memory_error_rate"] == endpoint
    assert row["memory_ci_low"] == pytest.approx(low, abs=1e-15)
    assert row["memory_ci_high"] == pytest.approx(high, abs=1e-15)
    for original, transformed in (
        (endpoint, row["per_round_rate"]),
        (low, row["per_round_ci_low"]),
        (high, row["per_round_ci_high"]),
    ):
        assert (1 - (1 - 2 * transformed) ** 7) / 2 == pytest.approx(original, abs=1e-15)
    assert row["nonconverged_count"] == 3
    assert row["n"] == 10_000


def test_zero_and_out_of_model_probabilities_stay_on_raw_scale():
    zero = analyze.summary_row(9, 0.0008, 9, "pymatching", "z_only", 10_000, 0, None)
    assert zero["per_round_rate"] == zero["memory_error_rate"] == 0
    assert zero["memory_ci_low"] == zero["per_round_ci_low"] == 0
    assert zero["memory_ci_high"] == pytest.approx(1 - 0.025 ** (1 / 10_000), abs=1e-15)
    assert zero["nonconverged_count"] is None
    crossing = analyze.summary_row(5, 0.003, 5, "relay_bp", "xyz", 10_000, 4999, 0)
    outside = analyze.summary_row(5, 0.003, 5, "relay_bp", "xyz", 10_000, 5001, 0)
    assert crossing["per_round_rate"] is not None
    assert outside["per_round_rate"] is None
    for row in (crossing, outside):
        assert row["per_round_ci_high"] is None
        assert row["per_round_ci_low"] is None
        assert row["memory_ci_high"] > 0.5
        assert row["per_round_interval_reason"]
    assert analyze.parity_rate(0.5, 5) == 0.5
    with pytest.raises(ValueError, match="parity inversion"):
        analyze.parity_rate(0.5001, 5)


def test_rsmf_panels_break_estimate_curves_at_zero_limit_markers():
    rows = _rows()
    with mpl.rc_context():
        figure = analyze.make_figure(rows)
        try:
            assert [axis.get_title() for axis in figure.axes] == [
                "PyMatching / xyz",
                "PyMatching / z-only",
                "Relay-BP / xyz",
                "Relay-BP / z-only",
            ]
            for axis in figure.axes:
                estimates = [line for line in axis.lines if len(line.get_xdata()) == 4]
                assert axis.get_yscale() == "log"
                assert len(estimates) == 3
                for distance, line in zip(analyze.DISTANCES, estimates, strict=True):
                    np.testing.assert_array_equal(line.get_xdata(), analyze.PROBABILITIES)
                    assert np.isnan(line.get_ydata()[1])
                    assert line.get_color() == analyze.STYLES[distance][0]
                    assert line.get_marker() == analyze.STYLES[distance][1]
                assert len(axis.containers) == 12
        finally:
            plt.close(figure)


def test_actual_rsmf_pdf_and_rasterization(tmp_path):
    metadata = analyze.render(_rows(), tmp_path)
    assert metadata["rsmf"]
    assert metadata["formatter"]["wide"] is True
    assert metadata["interval"]["confidence_level"] == 0.95
    pdf = tmp_path / "logical_error_per_round.pdf"
    assert pdf.read_bytes().startswith(b"%PDF")
    with Image.open(tmp_path / "logical_error_per_round.png") as image:
        image.verify()
        assert image.width > 900
        assert image.height > 700


def test_panel_coverage_is_required():
    rows = _rows()
    with pytest.raises(ValueError, match="all 48"):
        analyze.make_figure(rows[:-1])
    with pytest.raises(ValueError, match="duplicate summary row"):
        analyze.make_figure(rows + rows[:1])


def test_validator_replays_native_truth_and_rejects_inconsistent_cover(monkeypatch, tmp_path):
    monkeypatch.setattr(analyze, "DISTANCES", (3,))
    monkeypatch.setattr(analyze, "PROBABILITIES", (0.002,))
    monkeypatch.setattr(analyze, "SHOTS", 5)
    point = PhysicalPoint(3, 0.002, 3, dict.fromkeys(NOISE_KNOBS, 0.002))
    prepared = prepare_point(point)
    artifact_dir = tmp_path / "artifacts" / point.id
    artifact_dir.mkdir(parents=True)
    for name, artifact in prepared.artifact_text().items():
        (artifact_dir / name).write_text(artifact, encoding="utf-8")
    identity = SamplingIdentity(
        prepared.sample_model_hash, analyze.ROOT_SEED, analyze.stim.__version__
    )
    sampler = DemSampler(prepared.views["xyz"].raw_dem, identity, 5)
    truth = sampler.block(0).actual_obs_value
    cases = []
    configurations = []
    batches = []
    for decoder, mode in product(analyze.DECODERS, analyze.MODES):
        case_id = f"{decoder}:{mode}"
        cases.append(
            {
                "sample_set_id": sampler.sample_set_id,
                "decoder_case_id": case_id,
                "decoder": decoder,
                "adapter": decoder,
                "mode": mode,
            }
        )
        metadata = {}
        parameters = {"enable_correlations": mode == "xyz"}
        if decoder == "relay_bp":
            metadata = {
                "relay_bp.iterations": np.ones(5, dtype=np.uint32),
                "relay_bp.converged": np.array([False, True, True, True, True]),
            }
            parameters = json.loads(json.dumps(RELAY_DEFAULTS))
        configurations.append({**cases[-1], "parameters": parameters})
        estimates = truth.copy()
        estimates[0] ^= True
        batches.append(
            EvaluatedBatch(
                sampler.sample_set_id,
                case_id,
                0,
                DecoderBatch(estimates, np.zeros(5), metadata),
                truth,
            )
        )
    manifest = {
        "environment": {
            "packages": analyze.RELEASE_PACKAGES.copy(),
            "relay_source": analyze.RELAY_SOURCE,
        },
        "configuration": {
            "generator": GENERATOR,
            "cases": configurations,
            "sampling": {**asdict(identity), "shots_per_point": 5},
        },
        "points": [
            {
                **point.to_dict(),
                "point_id": point.id,
                "sample_set_id": sampler.sample_set_id,
                "sampling_identity": asdict(identity),
                "artifacts": prepared.artifact_hashes(),
            }
        ],
        "cases": cases,
        "revision": "synthetic",
    }
    result = SimpleNamespace(path=tmp_path, manifest=manifest, iter_batches=lambda: iter(batches))

    audited, report = analyze.verify_run(result)
    assert report["unique_physical_shots"] == 5
    assert report["decoder_rows"] == 20
    assert report["aggregate_cases"] == 4
    assert all(row["n"] == 5 and row["k"] == 1 for row in audited)
    assert [row["nonconverged_count"] for row in audited if row["decoder"] == "relay_bp"] == [1, 1]
    batches.append(batches[0])
    with pytest.raises(ValueError, match="duplicate committed shot"):
        analyze.verify_run(result)
    batches.pop()
    last = batches.pop()
    with pytest.raises(ValueError, match="missing committed shots"):
        analyze.verify_run(result)
    batches.append(replace(last, actual_obs_value=~truth))
    with pytest.raises(ValueError, match="truth differs"):
        analyze.verify_run(result)
    manifest["environment"]["packages"]["pymatching"] = "unknown"
    with pytest.raises(ValueError, match="fixed release.*pymatching"):
        analyze.verify_run(result)
