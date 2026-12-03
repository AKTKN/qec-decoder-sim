#!/usr/bin/env python3
"""Validate the fixed surface-memory run and render its four-panel rsmf figure."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
from collections.abc import Iterable
from importlib.metadata import version
from itertools import product
from pathlib import Path

import matplotlib
import numpy as np
import stim
import yaml
from scipy.stats import binomtest

from qec_decoder_sim.benchmark.config import GENERATOR, NOISE_KNOBS, RELAY_DEFAULTS
from qec_decoder_sim.benchmark.models import SamplingIdentity
from qec_decoder_sim.benchmark.sampling import DemSampler
from qec_decoder_sim.benchmark.statistics import count_batch

DISTANCES = (5, 7, 9)
PROBABILITIES = (0.0008, 0.001, 0.002, 0.003)
DECODERS = ("pymatching", "relay_bp")
MODES = ("xyz", "z_only")
SHOTS = 10_000
ROOT_SEED = 20261203
CONFIDENCE_LEVEL = 0.95
RELEASE_PACKAGES = {"stim": "1.16.0", "pymatching": "2.4.0", "rsmf": "0.2.1"}
RELAY_SOURCE = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
RSMF_CLASS = r"\documentclass[twocolumn,10pt]{revtex4-2}"
ASPECT_RATIO = 0.76
PNG_DPI = 200
RELAY_ITERATION_BUDGET = RELAY_DEFAULTS["pre_iter"] + (
    RELAY_DEFAULTS["num_sets"] * RELAY_DEFAULTS["set_max_iter"]
)
STYLES = {5: ("#0072B2", "o"), 7: ("#D55E00", "s"), 9: ("#009E73", "^")}
FIELDNAMES = (
    "distance",
    "p",
    "rounds",
    "decoder",
    "mode",
    "n",
    "k",
    "memory_error_rate",
    "memory_ci_low",
    "memory_ci_high",
    "per_round_rate",
    "per_round_ci_low",
    "per_round_ci_high",
    "nonconverged_count",
    "per_round_interval_reason",
)


def parity_rate(probability: float, rounds: int) -> float:
    """Invert the endpoint parity probability for independent identical toggles."""
    if not 0 <= probability <= 0.5 or rounds <= 0:
        raise ValueError("parity inversion requires P in [0, 0.5] and positive rounds")
    if probability == 0 or probability == 0.5:
        return probability
    return -0.5 * math.expm1(math.log1p(-2 * probability) / rounds)


def summary_row(distance, p, rounds, decoder, mode, n, k, nonconverged_count):
    probability = k / n
    ci = binomtest(k, n).proportion_ci(confidence_level=CONFIDENCE_LEVEL, method="exact")
    interval_valid = ci.high <= 0.5
    return {
        "distance": distance,
        "p": p,
        "rounds": rounds,
        "decoder": decoder,
        "mode": mode,
        "n": n,
        "k": k,
        "memory_error_rate": probability,
        "memory_ci_low": ci.low,
        "memory_ci_high": ci.high,
        "per_round_rate": parity_rate(probability, rounds) if probability <= 0.5 else None,
        "per_round_ci_low": parity_rate(ci.low, rounds) if interval_valid else None,
        "per_round_ci_high": parity_rate(ci.high, rounds) if interval_valid else None,
        "nonconverged_count": nonconverged_count,
        "per_round_interval_reason": None if interval_valid else "Raw interval exceeds 0.5",
    }


def _validate_configuration(configuration):
    sampling = configuration["sampling"]
    if (
        configuration["generator"] != GENERATOR
        or sampling["shots_per_point"] != SHOTS
        or sampling["backend"] != "dem"
        or sampling["block_size"] != 256
        or sampling["seed_scheme_version"] != 1
        or sampling["root_seed"] != ROOT_SEED
    ):
        raise ValueError("run does not use the fixed Stim/DEM 10,000-shot configuration")
    arms = {}
    for case in configuration["cases"]:
        decoder, mode = case["decoder"], case["mode"]
        arm = (decoder, mode)
        if arm in arms or decoder != case["adapter"]:
            raise ValueError(f"duplicate or inconsistent configured decoder arm {arm}")
        arms[arm] = case
    if set(arms) != set(product(DECODERS, MODES)):
        raise ValueError("run must configure precisely the four baseline decoder arms")
    for (decoder, mode), case in arms.items():
        parameters = case["parameters"]
        if decoder == "pymatching":
            if parameters != {"enable_correlations": mode == "xyz"}:
                raise ValueError("unexpected PyMatching correlation setting")
        else:
            expected = json.loads(json.dumps(RELAY_DEFAULTS))
            if parameters != expected:
                raise ValueError("run does not use the frozen Relay-BP F64 preset")
    return sampling


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _validate_environment(environment):
    packages = environment["packages"]
    for name, expected in RELEASE_PACKAGES.items():
        if packages.get(name) != expected:
            raise ValueError(f"fixed release requires run dependency {name}=={expected}")
    if environment["relay_source"] != RELAY_SOURCE:
        raise ValueError(f"fixed release requires Relay-BP source {RELAY_SOURCE}")


def _replay_truth(run_path, point, sampling):
    identity = SamplingIdentity(**point["sampling_identity"])
    if identity.root_seed != sampling["root_seed"]:
        raise ValueError("sample identity root seed differs from the resolved run")
    artifact_dir = run_path / "artifacts" / point["point_id"]
    circuit_text = None
    raw_dem = None
    for name, expected_hash in point["artifacts"].items():
        content = (artifact_dir / name).read_bytes()
        if _digest(content) != expected_hash:
            raise ValueError(f"artifact checksum differs for {point['point_id']}/{name}")
        if name == "xyz.raw.dem":
            raw_dem = content.decode("utf-8")
        elif name == "circuit.stim":
            circuit_text = content.decode("utf-8")
    if raw_dem is None or circuit_text is None:
        raise ValueError(f"missing full circuit or strict raw DEM for {point['point_id']}")
    expected_circuit = stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=point["distance"],
        rounds=point["rounds"],
        **point["noise"],
    )
    if stim.Circuit(circuit_text) != expected_circuit:
        raise ValueError(f"stored circuit differs from the Stim generator at {point['point_id']}")
    expected_model = expected_circuit.detector_error_model(
        decompose_errors=False, allow_gauge_detectors=False, approximate_disjoint_errors=False
    )
    sampler = DemSampler(raw_dem, identity, SHOTS, cache_bytes=0)
    if sampler.dem != expected_model:
        raise ValueError(f"stored raw DEM differs from strict Stim analysis at {point['point_id']}")
    if sampler.sample_set_id != point["sample_set_id"] or sampler.dem.num_observables != 1:
        raise ValueError("sample identity or full DEM width differs from the fixed run")
    truth = np.empty((SHOTS, 1), dtype=bool)
    for block, selection in sampler.spans(0, SHOTS):
        truth[block.shot_start : block.shot_stop] = block.actual_obs_value[selection]
    return truth


def verify_run(result):
    """Audit all case IDs, exact coverage, regenerated truth, and typed metadata."""
    manifest = result.manifest
    sampling = _validate_configuration(manifest["configuration"])
    _validate_environment(manifest["environment"])
    points = {}
    physical = set()
    for point in manifest["points"]:
        point_key = (point["distance"], point["p"])
        sample_id = point["sample_set_id"]
        if point_key in physical or sample_id in points:
            raise ValueError("duplicate physical condition or sample set")
        if point["rounds"] != point["distance"] or point["noise"] != dict.fromkeys(
            NOISE_KNOBS, point["p"]
        ):
            raise ValueError("fixed surface-memory run requires rounds=d and all noise knobs=p")
        physical.add(point_key)
        points[sample_id] = point
    if physical != set(product(DISTANCES, PROBABILITIES)):
        raise ValueError("physical points differ from the fixed distance and probability grid")

    truth = {
        sample_id: _replay_truth(result.path, point, sampling)
        for sample_id, point in points.items()
    }
    cases = {}
    panel_points = set()
    for case in manifest["cases"]:
        key = (case["sample_set_id"], case["decoder_case_id"])
        sample_id, _ = key
        arm = (case["decoder"], case["mode"])
        if key in cases or sample_id not in points:
            raise ValueError(f"duplicate case or unknown sample set {key}")
        panel_point = (sample_id, *arm)
        if panel_point in panel_points or case["adapter"] != case["decoder"]:
            raise ValueError(f"duplicate panel point or inconsistent native adapter {panel_point}")
        panel_points.add(panel_point)
        cases[key] = case
    if panel_points != set(product(points, DECODERS, MODES)):
        raise ValueError("the run must contain 48 distinct case combinations")

    seen = {key: np.zeros(SHOTS, dtype=bool) for key in cases}
    totals = {}
    for batch in result.iter_batches():
        key = (batch.sample_set_id, batch.decoder_case_id)
        if key not in cases or batch.shot_start < 0 or batch.shot_stop > SHOTS:
            raise ValueError(f"unknown case or shot outside the fixed budget {key}")
        interval = slice(batch.shot_start, batch.shot_stop)
        if seen[key][interval].any():
            raise ValueError(f"duplicate committed shot in case {key}")
        if not np.array_equal(batch.actual_obs_value, truth[batch.sample_set_id][interval]):
            raise ValueError(f"case {key} truth differs from exact full DEM replay")
        metadata = batch.decoder.metadata
        if cases[key]["decoder"] == "relay_bp":
            iterations = metadata.get("relay_bp.iterations")
            if (
                set(metadata) != {"relay_bp.iterations", "relay_bp.converged"}
                or iterations.dtype != np.uint32
                or iterations.shape != (batch.count,)
                or np.any((iterations < 1) | (iterations > RELAY_ITERATION_BUDGET))
            ):
                raise ValueError(f"invalid Relay-BP typed metadata in case {key}")
        elif metadata:
            raise ValueError(f"unexpected PyMatching metadata in case {key}")
        seen[key][interval] = True
        counts = count_batch(batch)
        totals[key] = totals[key] + counts if key in totals else counts
    for key, coverage in seen.items():
        if not coverage.all() or totals[key].n != SHOTS:
            raise ValueError(f"case {key} has missing committed shots")

    rows = []
    for key, counts in totals.items():
        point, case = points[key[0]], cases[key]
        rows.append(
            summary_row(
                point["distance"],
                point["p"],
                point["rounds"],
                case["decoder"],
                case["mode"],
                counts.n,
                counts.k,
                counts.nonconverged_count,
            )
        )
    rows.sort(key=lambda row: (row["distance"], row["p"], row["decoder"], row["mode"]))
    validation = {
        "physical_points": len(points),
        "unique_physical_shots": sum(len(value) for value in truth.values()),
        "decoder_rows": sum(row["n"] for row in rows),
        "aggregate_cases": len(rows),
        "shots_per_case": SHOTS,
        "valid_shot_id_range": [0, SHOTS - 1],
        "truth_verification": "Every stored observable matched exact fixed-block full DEM replay",
        "revision": manifest["revision"],
    }
    return rows, validation


def _case_index(rows):
    values = {}
    for row in rows:
        key = (row["decoder"], row["mode"], row["distance"], row["p"])
        if key in values:
            raise ValueError(f"duplicate summary row for {key}")
        values[key] = row
    if values.keys() != set(product(DECODERS, MODES, DISTANCES, PROBABILITIES)):
        raise ValueError("summary must contain all 48 panel points")
    return values


def make_figure(rows: Iterable[dict]):
    """Build the wide rsmf figure with a shared scale and independent limit symbols."""
    import rsmf
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FixedLocator, FuncFormatter

    values = _case_index(rows)
    formatter = rsmf.setup(RSMF_CLASS)
    fig = formatter.figure(wide=True, aspect_ratio=ASPECT_RATIO)
    axes = fig.subplots(2, 2, sharex=True, sharey=True)
    names = {"pymatching": "PyMatching", "relay_bp": "Relay-BP", "xyz": "xyz", "z_only": "z-only"}
    bounds = []
    for (decoder, mode), ax in zip(product(DECODERS, MODES), axes.flat, strict=True):
        ax.set_title(f"{names[decoder]} / {names[mode]}", pad=5)
        ax.set_yscale("log")
        ax.set_xscale("log")
        ax.grid(axis="y", which="major", color="#D9D9D9", linewidth=0.45)
        ax.xaxis.set_major_locator(FixedLocator(PROBABILITIES))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda p, _: f"{p:g}"))
        ax.xaxis.set_minor_formatter(FuncFormatter(lambda _p, _i: ""))
        for distance, (color, marker) in STYLES.items():
            points = [values[decoder, mode, distance, p] for p in PROBABILITIES]
            rates = [point["per_round_rate"] or np.nan for point in points]
            ax.plot(
                PROBABILITIES, rates, color=color, marker=marker, linewidth=0.95, markersize=3.5
            )
            for point in points:
                p, k = point["p"], point["k"]
                rate = point["per_round_rate"]
                low, high = point["per_round_ci_low"], point["per_round_ci_high"]
                if rate:
                    bounds.append(rate)
                if high is None:
                    continue
                if k == 0:
                    # A separate downward limit symbol at the upper interval endpoint.
                    extent = 0.29 * high
                    ax.errorbar(
                        p,
                        high,
                        yerr=extent,
                        uplims=True,
                        fmt="none",
                        color=color,
                        linewidth=0.8,
                        capsize=2.5,
                    )
                    bounds.extend((high - extent, high))
                else:
                    ax.errorbar(
                        p,
                        rate,
                        yerr=[[rate - low], [high - rate]],
                        fmt="none",
                        color=color,
                        linewidth=0.8,
                        capsize=2,
                    )
                    bounds.extend((low, high))
    if not bounds:
        raise ValueError("no per-round values fall in the parity model's domain")
    axes[0, 0].set_xlim(PROBABILITIES[0] * 0.93, PROBABILITIES[-1] * 1.09)
    axes[0, 0].set_ylim(min(bounds) * 0.7, max(bounds) * 1.5)
    legend = [
        Line2D(
            [0],
            [0],
            color=color,
            linewidth=0.95,
            marker=marker,
            markersize=4,
            label=rf"$d={distance}$",
        )
        for distance, (color, marker) in STYLES.items()
    ]
    fig.legend(
        handles=legend, loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.54, 1.01)
    )
    fig.supxlabel(r"Physical error probability $p$", x=0.54, y=0.035)
    fig.supylabel(r"Effective logical error probability per round $q$", x=0.03)
    fig.subplots_adjust(left=0.15, right=0.985, bottom=0.13, top=0.89, wspace=0.10, hspace=0.25)
    return fig


def render(rows, output_dir: Path) -> dict:
    """Save the vector PDF and rasterize that exact file for visual review."""
    from matplotlib import pyplot as plt

    rsmf_version = version("rsmf")
    if rsmf_version != RELEASE_PACKAGES["rsmf"]:
        raise ValueError(f"fixed release requires rsmf=={RELEASE_PACKAGES['rsmf']}")
    pdf = output_dir / "logical_error_per_round.pdf"
    png = output_dir / "logical_error_per_round.png"
    with matplotlib.rc_context():
        fig = make_figure(rows)
        try:
            fig.savefig(pdf, bbox_inches="tight", pad_inches=0.06)
        finally:
            plt.close(fig)
    subprocess.run(
        [
            "pdftocairo",
            "-png",
            "-singlefile",
            "-r",
            str(PNG_DPI),
            str(pdf),
            str(png.with_suffix("")),
        ],
        check=True,
    )
    return {
        "formats": {
            path.suffix[1:]: {"name": path.name, "sha256": _digest(path.read_bytes())}
            for path in (pdf, png)
        },
        "rsmf": rsmf_version,
        "matplotlib": version("matplotlib"),
        "scipy": version("scipy"),
        "formatter": {"documentclass": RSMF_CLASS, "wide": True, "aspect_ratio": ASPECT_RATIO},
        "interval": {
            "method": "two-sided Clopper-Pearson exact binomial",
            "confidence_level": CONFIDENCE_LEVEL,
        },
        "parity_transform": "q = (1 - (1 - 2*k/n)**(1/rounds))/2, rounds=d",
        "zero_failure_marker": "Downward limit at the transformed upper interval endpoint.",
        "png_dpi": PNG_DPI,
    }


def _caption(manifest):
    environment = manifest["environment"]
    packages = environment["packages"]
    relay_source = environment["relay_source"]
    stim_version = packages["stim"]
    pm_version = packages["pymatching"]
    revision = manifest["revision"]
    return (
        f"Effective logical error probability per round for Stim {stim_version} "
        "`surface_code:rotated_memory_z` with rounds = distance and all four circuit noise "
        "parameters equal to the physical error probability p "
        "(`after_clifford_depolarization`, `before_round_data_depolarization`, "
        "`before_measure_flip_probability` and `after_reset_flip_probability`). "
        "All four arms share the same 10,000 valid physical samples at each (distance, p). "
        f"PyMatching {pm_version} uses native correlated matching for xyz and ordinary matching "
        f"for z-only. Relay-BP uses F64 at source commit `{relay_source}` with seed 0 and "
        "the pinned native defaults (80 pre-iterations, 300 sets, 60 iterations per set, "
        "and a stopping threshold of one converged candidate). All Relay-BP rows contribute "
        "to the denominator, including nonconverged rows. The endpoint error fraction k/n "
        "is shown as q = [1 − (1 − 2k/n)^(1/d)]/2 under a model of independent identically "
        "distributed logical toggles in each round. Error bars transform the two-sided 95% "
        "Clopper–Pearson exact binomial intervals. Downward markers show the transformed "
        "upper endpoint of that interval when k = 0. "
        f"Execution revision `{revision}`.\n"
    )


def _json_file(path, value):
    path.write_text(
        json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def _read_counts(path):
    with path.open(encoding="utf-8", newline="") as source:
        return [
            summary_row(
                int(row["distance"]),
                float(row["p"]),
                int(row["rounds"]),
                row["decoder"],
                row["mode"],
                int(row["n"]),
                int(row["k"]),
                int(row["nonconverged_count"]) if row["nonconverged_count"] else None,
            )
            for row in csv.DictReader(source)
        ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--run-dir", type=Path, help="Read and independently verify the fixed run.")
    inputs.add_argument("--counts", type=Path, help="Render the existing summary CSV.")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    if args.run_dir is not None:
        from qec_decoder_sim.benchmark import open_run

        result = open_run(args.run_dir)
        rows, validation = verify_run(result)
        manifest = result.manifest
        counts = output / "summary.csv"
        with counts.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, FIELDNAMES)
            writer.writeheader()
            writer.writerows(rows)
        _json_file(output / "validation.json", validation)
        provenance = {
            key: manifest[key]
            for key in ("revision", "run_id", "science_id", "source_hashes", "points", "cases")
        }
        provenance["environment"] = {
            key: manifest["environment"][key] for key in ("packages", "relay_source")
        }
        provenance["run_manifest_sha256"] = _digest(
            (result.path / "run_manifest.json").read_bytes()
        )
        provenance["execution"] = manifest["configuration"]["execution"]
        _json_file(output / "provenance.json", provenance)
        science = {
            key: manifest["configuration"][key]
            for key in ("schema_version", "name", "generator", "points", "cases", "sampling")
        }
        (output / "resolved_config.yaml").write_text(yaml.safe_dump(science), encoding="utf-8")
        (output / "caption.md").write_text(_caption(manifest), encoding="utf-8")
        print(json.dumps(validation, sort_keys=True))
    else:
        counts = args.counts
        rows = _read_counts(counts)
    plot_metadata = render(rows, output)
    plot_metadata["summary_sha256"] = _digest(counts.read_bytes())
    plot_metadata["analysis_source_sha256"] = _digest(Path(__file__).read_bytes())
    _json_file(output / "plot_metadata.json", plot_metadata)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
