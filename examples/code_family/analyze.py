"""Audit and render a fixed-budget code-family benchmark."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from importlib.metadata import version
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

import matplotlib
import numpy as np
import yaml
from scipy.stats import binomtest

from qec_decoder_sim.benchmark import (
    AnalysisSpec,
    CircuitSpec,
    ViewSpec,
    build_circuit,
    prepare_circuit,
)
from qec_decoder_sim.benchmark.config import (
    BB_PROFILE,
    BB_PROVIDER,
    COLOR_PROFILE,
    COLOR_PROVIDER,
    RELAY_DEFAULTS,
    RELAY_METADATA,
)
from qec_decoder_sim.benchmark.models import EvaluatedBatch, SamplingIdentity
from qec_decoder_sim.benchmark.sampling import DemSampler
from qec_decoder_sim.benchmark.storage.coordinator import load_progress, run_lock

if TYPE_CHECKING:
    from qec_decoder_sim.benchmark.api import RunResult

PARITY = "logical_bit_parity_per_round"
BLOCK_SURVIVAL = "logical_block_survival_per_round"
PROBABILITIES = (0.0008, 0.001, 0.002, 0.003)
MODES = ("xyz", "z_only")
SHOTS = 10_000
ROOT_SEED = 20261203
CONFIDENCE = 0.95
RELAY_SOURCE = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
CHROMOBIUS_FORK = "1332b24387d3fca0fe9788201594ed6b0ae65345"
RELAY_ITERATION_BUDGET = RELAY_DEFAULTS["pre_iter"] + (
    RELAY_DEFAULTS["num_sets"] * RELAY_DEFAULTS["set_max_iter"]
)
RSMF_CLASS = r"\documentclass[twocolumn,10pt]{revtex4-2}"
ASPECT_RATIO = 0.47
PNG_DPI = 200
STYLES = (("#0072B2", "o"), ("#D55E00", "s"), ("#009E73", "^"), ("#CC79A7", "D"))

CASE_FIELDS = (
    "provider",
    "construction",
    "code_n",
    "code_k",
    "distance",
    "p",
    "rounds",
    "noise_profile",
    "decoder",
    "mode",
    "sample_set_id",
    "decoder_case_id",
)
ENDPOINT_FIELDS = ("n", "k", "memory_error_rate", "memory_ci_low", "memory_ci_high")
SUMMARY_FIELDS = (
    CASE_FIELDS
    + ENDPOINT_FIELDS
    + (
        "nonconverged_count",
        "metric",
        "per_round_rate",
        "per_round_ci_low",
        "per_round_ci_high",
        "per_round_interval_reason",
    )
)
OBSERVABLE_FIELDS = (
    CASE_FIELDS + ("observable_id", "logical_id", "basis", "support") + ENDPOINT_FIELDS
)


@dataclass(frozen=True, slots=True)
class Series:
    distance: int
    code_n: int
    label: str


@dataclass(frozen=True, slots=True)
class Family:
    provider: str
    noise_profile: str
    source_commit: str
    adapter: str
    metric: str
    code_k: int
    series: tuple[Series, ...]
    probabilities: tuple[float, ...] = PROBABILITIES
    shots: int = SHOTS

    @property
    def analysis(self) -> AnalysisSpec:
        return AnalysisSpec(self.metric, CONFIDENCE)


FAMILIES = {
    "color": Family(
        COLOR_PROVIDER,
        COLOR_PROFILE,
        "c407dd3c8cbac1ace62dcf39d42b7df364461673",
        "chromobius",
        PARITY,
        1,
        tuple(Series(d, (3 * d**2 + 1) // 4, rf"$d={d}$") for d in (3, 5, 7, 9)),
    ),
    "bb": Family(
        BB_PROVIDER,
        BB_PROFILE,
        "05d6b1f478f2b044effdc7477278647dfb99db07",
        "relay_bp",
        BLOCK_SURVIVAL,
        12,
        (Series(6, 72, r"$[[72,12,6]]$"), Series(12, 144, r"$[[144,12,12]]$")),
    ),
}


def per_round_rate(probability: float, rounds: int, metric: str) -> float:
    """Apply the declared monotone normalization on its valid endpoint domain."""
    if rounds <= 0:
        raise ValueError("Per-round normalization requires positive rounds")
    if metric == PARITY:
        if not 0 <= probability <= 0.5:
            raise ValueError("Parity normalization requires probabilities in [0, 0.5]")
        return (
            probability
            if probability == 0.5
            else -0.5 * math.expm1(math.log1p(-2 * probability) / rounds)
        )
    if metric != BLOCK_SURVIVAL or not 0 <= probability <= 1:
        raise ValueError(
            "Block normalization requires a supported metric and probabilities in [0, 1]"
        )
    return 1.0 if probability == 1.0 else -math.expm1(math.log1p(-probability) / rounds)


def endpoint(n: int, k: int) -> dict:
    """Keep exact integer counts and two-sided Clopper–Pearson interval endpoints."""
    ci = binomtest(k, n).proportion_ci(confidence_level=CONFIDENCE, method="exact")
    return {
        "n": n,
        "k": k,
        "memory_error_rate": k / n,
        "memory_ci_low": ci.low,
        "memory_ci_high": ci.high,
    }


def summarize(identity: dict, n: int, k: int, nonconverged: int | None, metric: str) -> dict:
    raw = endpoint(n, k)
    rate, low, high = (
        raw[name] for name in ("memory_error_rate", "memory_ci_low", "memory_ci_high")
    )
    valid_rate = metric != PARITY or rate <= 0.5
    valid_interval = metric != PARITY or high <= 0.5
    rounds = identity["rounds"]
    return {
        **identity,
        **raw,
        "nonconverged_count": nonconverged,
        "metric": metric,
        "per_round_rate": per_round_rate(rate, rounds, metric) if valid_rate else None,
        "per_round_ci_low": per_round_rate(low, rounds, metric) if valid_interval else None,
        "per_round_ci_high": per_round_rate(high, rounds, metric) if valid_interval else None,
        "per_round_interval_reason": None if valid_interval else "Raw interval exceeds 0.5",
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_value(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def _expected_points(family: Family) -> dict[str, CircuitSpec]:
    points = {}
    for series, p in product(family.series, family.probabilities):
        distance = series.distance
        selector = (
            {"distance": distance, "convert_to_cz": False}
            if family.metric == PARITY
            else {"code": f"bb{series.code_n}", "hzh": False}
        )
        spec = CircuitSpec(
            family.provider,
            {
                **selector,
                "p": p,
                "rounds": distance,
                "memory_basis": "Z",
                "noise_profile": family.noise_profile,
            },
        )
        if spec.n != series.code_n or spec.k != family.code_k or spec.distance != distance:
            raise ValueError("Installed provider dimensions differ from the fixed recipe")
        points[spec.id] = spec
    return points


def _validate_configuration(
    configuration: dict, family: Family, expected: dict[str, CircuitSpec]
) -> None:
    sampling = {
        "shots_per_point": family.shots,
        "backend": "dem",
        "block_size": 256,
        "seed_scheme_version": 1,
        "root_seed": ROOT_SEED,
    }
    if (
        configuration["schema_version"] != 2
        or configuration["generator"] != family.provider
        or configuration["sampling"] != sampling
        or configuration["analysis"] != {**asdict(family.analysis), "id": family.analysis.id}
    ):
        raise ValueError(
            "Run configuration differs from the fixed provider, sample, or analysis recipe"
        )
    parameters = json.loads(json.dumps(RELAY_DEFAULTS)) if family.adapter == "relay_bp" else {}
    metadata = list(RELAY_METADATA) if family.adapter == "relay_bp" else []
    expected_cases = [
        {
            "id": f"{family.adapter}:{mode}",
            "decoder": family.adapter,
            "adapter": family.adapter,
            "mode": mode,
            "parameters": parameters,
            "metadata": metadata,
        }
        for mode in sorted(MODES)
    ]
    if sorted(configuration["cases"], key=lambda case: case["id"]) != expected_cases:
        raise ValueError("Run configuration differs from the fixed decoder and detector views")
    if sorted(configuration["points"], key=lambda point: (point["distance"], point["p"])) != [
        spec.to_dict()
        for spec in sorted(expected.values(), key=lambda spec: (spec.distance, spec.p))
    ]:
        raise ValueError("Run configuration differs from the fixed physical point grid")


def _validate_environment(environment: dict, family: Family) -> None:
    packages = environment["packages"]
    if packages.get("stim") != "1.16.0" or packages.get("rsmf") != "0.2.1":
        raise ValueError("Fixed analysis requires the pinned Stim and rsmf environment")
    if family.adapter == "chromobius":
        native = environment["native_builds"]["chromobius"]
        if (
            packages.get("chromobius") != "1.1.1"
            or native.get("fork_source") != CHROMOBIUS_FORK
            or native.get("original_prior_api_version") != 1
        ):
            raise ValueError("Run requires the pinned native Chromobius original prior build")
    else:
        native = environment["native_builds"]["relay-bp"]
        if environment.get("relay_source") != RELAY_SOURCE:
            raise ValueError("Run requires the pinned Relay-BP source")
    if not _sha256_value(native.get("binary_sha256")):
        raise ValueError("Run manifest lacks the native decoder binary checksum")


def _replay_truth(
    run_path: Path,
    point: dict,
    spec: CircuitSpec,
    family: Family,
) -> tuple[np.ndarray, dict[str, str], dict[str, dict]]:
    point_id = point["point_id"]
    for field, expected in spec.to_dict().items():
        if point[field] != expected:
            raise ValueError(f"Prepared point {point_id} differs from the resolved physical recipe")
    if point["provider_provenance"].get("source_commit") != family.source_commit:
        raise ValueError(f"Wrong provider source at {point_id}")
    artifact = build_circuit(spec)
    table = point["observable_table"]
    metadata = json.loads(json.dumps(artifact.metadata()))
    if table != metadata["observables"] or any(row["basis"] != "Z" for row in table):
        raise ValueError(f"Observable order differs from the pinned provider at {point_id}")
    if point["provider_provenance"] != metadata["provenance"]:
        raise ValueError(f"Provider provenance differs from the regenerated artifact at {point_id}")

    prepared = prepare_circuit(artifact, tuple(ViewSpec(mode) for mode in MODES))
    expected_artifacts = prepared.artifact_hashes()
    if any(point["artifacts"].get(name) != digest for name, digest in expected_artifacts.items()):
        raise ValueError(
            f"Prepared circuit, raw DEM, or view differs from the pinned recipe at {point_id}"
        )
    inventory = {}
    for name, digest in point["artifacts"].items():
        artifact_path = Path("artifacts", point_id, name)
        if Path(name).name != name:
            raise ValueError(f"Unexpected artifact path {name!r}")
        path = run_path / artifact_path
        if digest != _file_sha256(path):
            raise ValueError(f"Artifact checksum differs for {artifact_path}")
        inventory[artifact_path.as_posix()] = {"sha256": digest, "bytes": path.stat().st_size}

    identity = SamplingIdentity(**point["sampling_identity"])
    if (
        identity.root_seed != ROOT_SEED
        or identity.stim_version != "1.16.0"
        or identity.sample_model_hash != prepared.sample_model_hash
    ):
        raise ValueError(f"Canonical sampling identity differs for {point_id}")
    raw_dem = (run_path / "artifacts" / point_id / "sampling.raw.dem").read_text(encoding="utf-8")
    sampler = DemSampler(raw_dem, identity, family.shots, cache_bytes=0)
    if (
        sampler.sample_set_id != point["sample_set_id"]
        or sampler.dem.num_observables != family.code_k
    ):
        raise ValueError(f"Canonical sampler differs from the declared physical point {point_id}")
    truth = np.empty((family.shots, family.code_k), dtype=bool)
    for block, selection in sampler.spans(0, family.shots):
        truth[block.shot_start : block.shot_stop] = block.actual_obs_value[selection]
    return truth, {view.mode: view.model_hash for view in prepared.views.values()}, inventory


def _validate_case(case: dict, point: dict, view_hashes: dict[str, str], family: Family) -> None:
    decoder = family.adapter
    if (
        case["decoder"] != decoder
        or case["adapter"] != decoder
        or case["mode"] not in MODES
        or case["decoder_case_id"] != f"{decoder}:{case['mode']}"
        or case["view_model_hash"] != view_hashes[case["mode"]]
    ):
        raise ValueError(f"Unexpected decoder case {case['decoder_case_id']}")
    domain, probability_source = (
        ("dem_mechanism", "raw_dem")
        if decoder == "relay_bp"
        else ("chromobius_mobius_graph_edge", "original_merged_mobius_graph")
    )
    descriptor = case["descriptor"]
    weight = descriptor["correction_weight"]
    if (
        descriptor["dem_kind"] != "raw"
        or weight["formula"] != "prior_log_odds_sum"
        or weight["variable_domain"] != domain
        or weight["probability_source"] != probability_source
        or point["artifacts"].get(case["weight_artifact"]) != weight["model_hash"]
    ):
        raise ValueError(f"Incorrect original-prior reference model for {case['decoder_case_id']}")


@dataclass(slots=True)
class Counts:
    """Accumulate any-of-K and per-observable failures independently."""

    seen: np.ndarray
    per_observable: np.ndarray
    block: int = 0
    nonconverged: int = 0

    @classmethod
    def empty(cls, shots: int, width: int) -> Counts:
        return cls(np.zeros(shots, dtype=bool), np.zeros(width, dtype=np.int64))

    def add(self, batch: EvaluatedBatch, truth: np.ndarray, *, relay: bool) -> None:
        if batch.shot_start < 0 or batch.shot_stop > len(self.seen):
            raise ValueError("Result row falls outside the fixed valid shot range")
        span = slice(batch.shot_start, batch.shot_stop)
        if self.seen[span].any():
            raise ValueError("Duplicate valid shot ID within one case")
        if not np.array_equal(batch.actual_obs_value, truth[span]):
            raise ValueError("Stored observable truth differs from canonical full DEM replay")
        if not np.isfinite(batch.decoder.correction_weight).all():
            raise ValueError("Nonfinite correction cost in a pinned fixed-run case")
        fields = batch.decoder.metadata
        expected_fields = set(RELAY_METADATA) if relay else set()
        if set(fields) != expected_fields:
            raise ValueError(f"Unexpected decoder metadata columns {tuple(fields)}")
        if relay:
            iterations, converged = (fields[name] for name in RELAY_METADATA)
            if (
                iterations.shape != (batch.count,)
                or iterations.dtype != np.uint32
                or converged.shape != (batch.count,)
                or converged.dtype != np.bool_
                or np.any((iterations < 1) | (iterations > RELAY_ITERATION_BUDGET))
            ):
                raise ValueError("Relay metadata shape, dtype or iteration budget is invalid")
            self.nonconverged += batch.count - int(np.count_nonzero(converged))
        errors = batch.logical_mismatch
        self.block += int(np.count_nonzero(errors.any(axis=1)))
        self.per_observable += np.count_nonzero(errors, axis=0)
        self.seen[span] = True


def _inventory(run_path: Path, progress: dict, artifact_inventory: dict[str, dict]) -> dict:
    segments = []
    for segment in progress["segments"]:
        path = run_path / "segments" / segment["name"]
        if _file_sha256(path) != segment["sha256"] or path.stat().st_size != segment["size"]:
            raise ValueError(
                f"Committed segment differs from the checksum inventory {segment['name']}"
            )
        segments.append(
            {
                "path": f"segments/{segment['name']}",
                "sha256": segment["sha256"],
                "bytes": segment["size"],
                "rows": segment["rows"],
                "schema": segment["schema"],
            }
        )
    controls = (
        "run_manifest.json",
        "progress.json",
        "resolved_config.yaml",
        "summary.json",
        "runtime_events.jsonl",
        "runtime_plan.json",
    )
    return {
        "run_id": progress["run_id"],
        "checkpoint_generation": progress["generation"],
        "file_sha256": {
            name: _file_sha256(run_path / name) for name in controls if (run_path / name).is_file()
        },
        "segments": segments,
        "artifacts": artifact_inventory,
    }


def _case_identity(point: dict, case: dict) -> dict:
    return {
        **{
            name: point[name]
            for name in (
                "provider",
                "construction",
                "distance",
                "p",
                "rounds",
                "noise_profile",
                "sample_set_id",
            )
        },
        "code_n": point["n"],
        "code_k": point["k"],
        **{name: case[name] for name in ("mode", "decoder", "decoder_case_id")},
    }


@dataclass(slots=True)
class ReportData:
    summary: list[dict]
    per_observable: list[dict]
    validation: dict
    inventory: dict
    manifest: dict


def verify_run(result: RunResult, family: Family) -> ReportData:
    """Verify one stable committed generation and recompute endpoint counts."""
    with run_lock(result.path, exclusive=False):
        return _verify_run(result, family)


def _verify_run(result: RunResult, family: Family) -> ReportData:
    manifest = result.manifest
    expected = _expected_points(family)
    _validate_configuration(manifest["configuration"], family, expected)
    _validate_environment(manifest["environment"], family)
    progress = load_progress(result.path)
    if progress["run_id"] != manifest["run_id"]:
        raise ValueError("Committed generation belongs to a different scientific run")

    points = {}
    truth = {}
    view_hashes = {}
    artifacts = {}
    observed_point_ids = set()
    for point in manifest["points"]:
        sample_id, point_id = point["sample_set_id"], point["point_id"]
        if sample_id in points or point_id in observed_point_ids or point_id not in expected:
            raise ValueError("Unexpected or duplicate physical point")
        points[sample_id] = point
        observed_point_ids.add(point_id)
        truth[sample_id], view_hashes[sample_id], inventory = _replay_truth(
            result.path, point, expected[point_id], family
        )
        artifacts.update(inventory)
    if observed_point_ids != set(expected):
        raise ValueError("Missing physical points in the committed run")

    cases = {}
    coverage = set()
    for case in manifest["cases"]:
        sample_id = case["sample_set_id"]
        key = sample_id, case["decoder_case_id"]
        pair = sample_id, case["mode"]
        if sample_id not in points or key in cases or pair in coverage:
            raise ValueError("Unexpected or duplicate case")
        _validate_case(case, points[sample_id], view_hashes[sample_id], family)
        coverage.add(pair)
        cases[key] = case
    if coverage != set(product(points, MODES)):
        raise ValueError("Missing detector-view case in the committed run")

    counts = {key: Counts.empty(family.shots, family.code_k) for key in cases}
    relay = family.adapter == "relay_bp"
    for batch in result.iter_batches():
        key = batch.sample_set_id, batch.decoder_case_id
        if key not in counts:
            raise ValueError(f"Unexpected committed case {key}")
        counts[key].add(batch, truth[batch.sample_set_id], relay=relay)

    rows, observable_rows = [], []
    for key, case in cases.items():
        point = points[key[0]]
        observed = counts[key]
        if not observed.seen.all():
            raise ValueError(f"Incomplete set of exact valid shot IDs for {key}")
        identity = _case_identity(point, case)
        rows.append(
            summarize(
                identity,
                family.shots,
                observed.block,
                observed.nonconverged if relay else None,
                family.metric,
            )
        )
        if family.code_k > 1:
            for record, k in zip(point["observable_table"], observed.per_observable, strict=True):
                observable_rows.append(
                    {
                        **identity,
                        **record,
                        "support": json.dumps(record["support"], separators=(",", ":")),
                        **endpoint(family.shots, int(k)),
                    }
                )
    rows.sort(key=lambda row: (row["distance"], row["p"], row["mode"]))
    observable_rows.sort(
        key=lambda row: (row["distance"], row["p"], row["mode"], row["observable_id"])
    )
    decoder_rows = sum(row["n"] for row in rows)
    if sum(segment["rows"] for segment in progress["segments"]) != decoder_rows:
        raise ValueError("Committed inventory and audited row totals disagree")
    validation = {
        "physical_points": len(points),
        "unique_physical_shots": sum(map(len, truth.values())),
        "decoder_rows": decoder_rows,
        "aggregate_cases": len(rows),
        "shots_per_case": family.shots,
        "observables_per_shot": family.code_k,
        "per_observable_rows": len(observable_rows),
        "valid_shot_id_range": [0, family.shots - 1],
        "zero_failure_cases": sum(row["k"] == 0 for row in rows),
        "revision": manifest["revision"],
        "run_id": manifest["run_id"],
        "truth_verification": "Every committed observable matched exact fixed-block full DEM replay",
    }
    if relay:
        validation["nonconverged_rows_by_mode"] = {
            mode: sum(row["nonconverged_count"] for row in rows if row["mode"] == mode)
            for mode in MODES
        }
    inventory = _inventory(result.path, progress, artifacts)
    return ReportData(rows, observable_rows, validation, inventory, manifest)


def _case_index(rows: list[dict], family: Family) -> dict[tuple, dict]:
    points = {(spec.distance, spec.p): spec for spec in _expected_points(family).values()}
    values = {}
    samples = {}
    for row in rows:
        key = row["mode"], row["distance"], row["p"]
        if key in values:
            raise ValueError(f"Duplicate figure point {key}")
        spec = points.get(key[1:])
        if (
            spec is None
            or row["provider"] != family.provider
            or row["decoder"] != family.adapter
            or row["metric"] != family.metric
            or row["n"] != family.shots
            or row["code_n"] != spec.n
            or row["code_k"] != spec.k
            or row["rounds"] != spec.rounds
            or row["noise_profile"] != family.noise_profile
            or row["construction"] != spec.construction
            or row["decoder_case_id"] != f"{family.adapter}:{row['mode']}"
        ):
            raise ValueError("Figure inputs differ from the declared family and budget")
        nonconverged = row["nonconverged_count"]
        if family.adapter == "relay_bp":
            if nonconverged is None or not 0 <= nonconverged <= row["n"]:
                raise ValueError("Figure inputs require the Relay nonconvergence count")
        elif nonconverged is not None:
            raise ValueError("Unexpected nonconvergence count for Chromobius")
        sample_id = row["sample_set_id"]
        if not _sha256_value(sample_id) or samples.setdefault(key[1:], sample_id) != sample_id:
            raise ValueError(
                "Figure inputs require the same physical samples across detector views"
            )
        values[key] = row
    if values.keys() != {(mode, *point) for mode, point in product(MODES, points)}:
        raise ValueError("Figure requires the complete expected point grid in both detector views")
    if len(set(samples.values())) != len(points):
        raise ValueError("Figure inputs reuse sample identities across physical points")
    return values


def make_figure(rows: list[dict], family: Family):
    """Build two rsmf panels with shared axes and separate upper-limit glyphs."""
    import rsmf
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

    values = _case_index(rows, family)
    formatter = rsmf.setup(RSMF_CLASS)
    fig = formatter.figure(wide=True, aspect_ratio=ASPECT_RATIO)
    axes = fig.subplots(1, 2, sharex=True, sharey=True)
    series_styles = list(zip(family.series, STYLES[: len(family.series)], strict=True))
    bounds = []
    for ax, mode, name in zip(
        axes, MODES, ("Full detector input (xyz)", "Z-only detector input"), strict=True
    ):
        ax.set_title(name, pad=5)
        ax.set_yscale("log")
        ax.set_xscale("log")
        ax.grid(axis="y", which="major", color="#D9D9D9", linewidth=0.45)
        ax.xaxis.set_major_locator(FixedLocator(family.probabilities))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda p, _: f"{p:g}"))
        ax.xaxis.set_minor_formatter(NullFormatter())
        for series, (color, marker) in series_styles:
            points = [values[mode, series.distance, p] for p in family.probabilities]
            estimates = [point["per_round_rate"] or np.nan for point in points]
            ax.plot(
                family.probabilities,
                estimates,
                color=color,
                marker=marker,
                linewidth=0.95,
                markersize=3.5,
            )
            for point in points:
                p, rate = point["p"], point["per_round_rate"]
                low, high = point["per_round_ci_low"], point["per_round_ci_high"]
                if rate:
                    bounds.append(rate)
                if high is None:
                    continue
                if point["k"] == 0:
                    extent = 0.18 * high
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
        raise ValueError("No positive points or limits are available on the per-round scale")
    axes[0].set_xlim(min(family.probabilities) * 0.93, max(family.probabilities) * 1.09)
    axes[0].set_ylim(min(bounds) * 0.7, max(bounds) * 1.5)
    legend = [
        Line2D(
            [0], [0], color=color, linewidth=0.95, marker=marker, markersize=4, label=series.label
        )
        for series, (color, marker) in series_styles
    ]
    fig.legend(
        handles=legend,
        loc="upper center",
        ncol=len(legend),
        frameon=False,
        bbox_to_anchor=(0.55, 1.01),
    )
    fig.supxlabel(r"Physical error probability $p$", x=0.55, y=0.025)
    ylabel = (
        r"Effective logical bit error per round $q$"
        if family.metric == PARITY
        else r"Logical block failure per round $q_{\mathrm{B}}$"
    )
    fig.supylabel(ylabel, x=0.025, y=0.49)
    fig.subplots_adjust(left=0.13, right=0.995, bottom=0.16, top=0.83, wspace=0.12)
    return fig


def render(rows: list[dict], family: Family, output_dir: Path) -> dict:
    """Use rsmf to save the vector PDF and rasterize that exact file."""
    from matplotlib import pyplot as plt

    rsmf_version = version("rsmf")
    if rsmf_version != "0.2.1":
        raise ValueError("Fixed analysis requires rsmf 0.2.1")
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf = output_dir / "logical_error_per_round.pdf"
    png = output_dir / "logical_error_per_round.png"
    with matplotlib.rc_context():
        fig = make_figure(rows, family)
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
    coordinates = (
        "mode",
        "distance",
        "p",
        "per_round_rate",
        "per_round_ci_low",
        "per_round_ci_high",
    )
    return {
        "formats": {
            path.suffix[1:]: {"name": path.name, "sha256": _file_sha256(path)}
            for path in (pdf, png)
        },
        "rsmf": rsmf_version,
        "matplotlib": version("matplotlib"),
        "scipy": version("scipy"),
        "formatter": {"documentclass": RSMF_CLASS, "wide": True, "aspect_ratio": ASPECT_RATIO},
        "analysis": {**asdict(family.analysis), "id": family.analysis.id},
        "zero_failure_marker": "Disconnected downward limit at the transformed upper endpoint.",
        "panel_order": list(MODES),
        "axis_scales": {"x": "log", "y": "log"},
        "plotted_points": [
            {
                **{key: row[key] for key in coordinates},
                "upper_limit": row["k"] == 0 and row["per_round_ci_high"] is not None,
            }
            for row in rows
        ],
        "png_dpi": PNG_DPI,
    }


def caption(manifest: dict, family: Family) -> str:
    environment = manifest["environment"]
    if family.metric == PARITY:
        native = environment["native_builds"]["chromobius"]
        text = (
            "Effective logical bit error per round in superdense planar color Z memory "
            f"at distances 3, 5, 7, and 9. The pinned circuit source is "
            f"`quantumlib/chromobius@{family.source_commit}` with "
            f"`{family.noise_profile}` and the CX schedule. Each round count equals the "
            "distance and includes preparation and the time-reversed final boundary. "
            f"Chromobius {environment['packages']['chromobius']} uses the original-prior "
            f"fork `{native['fork_source']}` with native binary SHA-256 "
            f"`{native['binary_sha256']}`. The endpoint failure event is a mismatch of "
            "the single observable. Its probability P is mapped to "
            "q = [1 − (1 − 2P)^(1/r)]/2, the effective normalization under independent "
            "identical round flips. "
        )
    else:
        native = environment["native_builds"]["relay-bp"]
        text = (
            "Logical block failure per round for Gong BB Z memory at [[72,12,6]] "
            "and [[144,12,12]]. The pinned circuit source is "
            f"`gongaa/SlidingWindowDecoder@{family.source_commit}` with "
            f"`{family.noise_profile}`, HZH=false, noisy preparation, and ideal "
            "final data measurements. The six or twelve extraction rounds include the "
            "initial round. Relay-BP F64 uses source "
            f"`{environment['relay_source']}`, native binary SHA-256 "
            f"`{native['binary_sha256']}`, and the published fixed configuration. "
            "The endpoint event is any mismatch among the twelve ordered Z observables. "
            "The Gong/IBM block-survival normalization maps its probability P_B to "
            "q_B = 1 − (1 − P_B)^(1/r). All nonconverged rows remain in the denominator. "
        )
    return (
        text + f"Each physical point supplies {family.shots:,} shared shots to the "
        "full and Z-only detector inputs. Error bars give the transformed two-sided "
        "95% Clopper–Pearson intervals. Downward markers show the upper endpoint of "
        "that interval for zero observed failures. "
        f"Execution revision `{manifest['revision']}`.\n"
    )


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_counts(path: Path, family: Family) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            identity = {key: row[key] for key in CASE_FIELDS}
            for field in ("code_n", "code_k", "distance", "rounds"):
                identity[field] = int(row[field])
            identity["p"] = float(row["p"])
            if row["metric"] != family.metric:
                raise ValueError("Summary metric does not match the requested family")
            count = int(row["nonconverged_count"]) if row["nonconverged_count"] else None
            rows.append(summarize(identity, int(row["n"]), int(row["k"]), count, family.metric))
    return rows


def _write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def main(name: str, argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--run-dir", type=Path, help="Audit and plot the fixed run.")
    inputs.add_argument("--counts", type=Path, help="Redraw using a complete summary CSV.")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    family = FAMILIES[name]
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    if args.run_dir is not None:
        from qec_decoder_sim.benchmark import open_run

        result = open_run(args.run_dir)
        data = verify_run(result, family)
        manifest = data.manifest
        rows = data.summary
        counts = output / "summary.csv"
        _write_csv(counts, SUMMARY_FIELDS, rows)
        if data.per_observable:
            _write_csv(
                output / "per_observable_summary.csv", OBSERVABLE_FIELDS, data.per_observable
            )
        _write_json(output / "validation.json", data.validation)
        _write_json(output / "run_inventory.json", data.inventory)
        provenance = {
            key: manifest[key]
            for key in (
                "revision",
                "run_id",
                "science_id",
                "source_hashes",
                "environment",
                "points",
                "cases",
            )
        }
        provenance["run_manifest_sha256"] = data.inventory["file_sha256"]["run_manifest.json"]
        provenance["execution"] = manifest["configuration"]["execution"]
        _write_json(output / "provenance.json", provenance)
        configuration = manifest["configuration"].copy()
        configuration["storage"] = {
            key: value
            for key, value in configuration["storage"].items()
            if key not in {"path", "scratch_directory"}
        }
        (output / "resolved_config.yaml").write_text(
            yaml.safe_dump(configuration), encoding="utf-8"
        )
        (output / "caption.md").write_text(caption(manifest, family), encoding="utf-8")
    else:
        counts = args.counts
        rows = _read_counts(counts, family)

    plot_metadata = render(rows, family, output)
    plot_metadata["summary_sha256"] = _file_sha256(counts)
    plot_metadata["analysis_source_sha256"] = _file_sha256(Path(__file__))
    _write_json(output / "plot_metadata.json", plot_metadata)
    if args.run_dir is not None:
        print(json.dumps(data.validation, sort_keys=True))
    return 0
