"""Compare benchmark datasets and historical runs to pinned paper counts."""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import re
import subprocess
from dataclasses import dataclass, field, replace
from importlib.metadata import version
from pathlib import Path

import numpy as np
from scipy.stats import binomtest

from qec_decoder_sim.benchmark import ExperimentSpec, open_run
from qec_decoder_sim.benchmark.adapters.chromobius import CHROMOBIUS_FORK_COMMIT
from qec_decoder_sim.benchmark.config import PAPER_RELAY, RELAY_METADATA
from qec_decoder_sim.benchmark.models import EvaluatedBatch
from qec_decoder_sim.benchmark.providers.relay_paper import RELAY_SOURCE
from qec_decoder_sim.benchmark.storage.coordinator import load_progress, run_lock

from .plan import METRIC
from .references import ROOT, Reference, load_reference

FAMILY_LABEL = {
    "surface_code": "Rotated surface Z memory",
    "color_code": "Superdense color Z memory",
    "bb_code": "BB144 Z memory",
}
ARM_LABEL = {
    ("pymatching", "z_only"): "PyMatching, Z only",
    ("relay_bp", "xyz"): "Relay-BP, full",
    ("relay_bp", "z_only"): "Relay-BP, Z only",
    ("chromobius", "xyz"): "Chromobius, full",
}
ARM_ORDER = {arm: index for index, arm in enumerate(ARM_LABEL)}
PROVIDER_SOURCE = {
    "surface_code": RELAY_SOURCE,
    "bb_code": RELAY_SOURCE,
    "color_code": "c407dd3c8cbac1ace62dcf39d42b7df364461673",
}
WEIGHT_MODELS = {
    "pymatching": ("matching_graph_edge", "pre_correlation_graph"),
    "relay_bp": ("paper_relay_stochastic_variables", "preclamp_check_matrices_effective_priors"),
    "chromobius": ("chromobius_mobius_graph_edge", "original_merged_mobius_graph"),
}
PUBLISHED_VERSIONS = {
    "relay_bp": ("relay-bp", "0.3.0"),
    "pymatching": ("pymatching", "2.4.0"),
    "chromobius": ("chromobius", "1.1.1"),
}
WIDTH = {"surface_code": 1, "color_code": 1, "bb_code": 12}
STYLES = (
    "#2458a6",
    "#b25018",
    "#087a67",
    "#825394",
    "#c67c06",
    "#24777c",
    "#b74268",
    "#6b7024",
    "#565c65",
)
DOCUMENT_CLASS = r"\documentclass[twocolumn,10pt]{revtex4-2}"
PNG_DPI = 200
IDENTITY_FIELDS = ("reference_id", "family", "code", "basis", "d", "rounds", "p", "decoder", "view")
COUNT_FIELDS = (
    "shots",
    "errors",
    "discards",
    "valid_shots",
    "endpoint",
    "endpoint_ci_low",
    "endpoint_ci_high",
    "per_round",
    "per_round_ci_low",
    "per_round_ci_high",
)
REFERENCE_FIELDS = (
    *IDENTITY_FIELDS,
    *COUNT_FIELDS,
    "scope",
    "source_row",
    "source_sha256",
    "strong_id",
    "metadata_json",
)
SIMULATION_FIELDS = (
    *IDENTITY_FIELDS,
    *COUNT_FIELDS,
    "experiment_id",
    "kind",
    "run_id",
    "revision",
    "nonconverged",
    "mismatch_or_nonconverged",
    "observable_errors",
)
COMPARISON_FIELDS = (
    *IDENTITY_FIELDS,
    "experiment_id",
    "kind",
    *(f"reference_{key}" for key in COUNT_FIELDS),
    *(f"simulation_{key}" for key in COUNT_FIELDS),
    "simulation_nonconverged",
    "simulation_mismatch_or_nonconverged",
    "endpoint_difference",
    "per_round_difference",
)
REPORT_TABLES = {
    "reference_counts.csv": REFERENCE_FIELDS,
    "simulation_counts.csv": SIMULATION_FIELDS,
    "comparison.csv": COMPARISON_FIELDS,
}
SCOPES = {"reference_only", "pilot", "production", "extended"}


def sinter_per_round(probability: float, rounds: int, values: int) -> float:
    """Sinter's per-piece conversion with stable arithmetic at small rates."""
    if not 0.0 <= probability <= 1.0 or rounds < 1 or values < 1:
        raise ValueError("Invalid Sinter probability, rounds, or observable count")
    if rounds == 1 or probability in (0.0, 1.0):
        return probability
    per_bit = probability if values == 1 else -math.expm1(math.log1p(-probability) / values)
    flip = min(per_bit, 1 - per_bit)
    per_piece = 0.5 if flip == 0.5 else -0.5 * math.expm1(math.log1p(-2 * flip) / rounds)
    if per_bit > 0.5:
        per_piece = 1.0 - per_piece
    if values == 1 or per_piece == 1.0:
        return per_piece
    return -math.expm1(values * math.log1p(-per_piece))


def count_statistics(shots: int, errors: int, discards: int, rounds: int, width: int) -> dict:
    valid = shots - discards
    if not 0 <= errors <= valid or not 0 <= discards < shots:
        raise ValueError("Inconsistent attempted shots, errors, and discards")
    interval = binomtest(errors, valid).proportion_ci(confidence_level=0.95, method="exact")
    endpoint = errors / valid
    return {
        "shots": shots,
        "errors": errors,
        "discards": discards,
        "valid_shots": valid,
        "endpoint": endpoint,
        "endpoint_ci_low": interval.low,
        "endpoint_ci_high": interval.high,
        "per_round": sinter_per_round(endpoint, rounds, width),
        "per_round_ci_low": sinter_per_round(interval.low, rounds, width),
        "per_round_ci_high": sinter_per_round(interval.high, rounds, width),
    }


@dataclass(slots=True)
class CaseCounts:
    """Reduce bounded batches with coalesced coverage and no per-shot accumulator."""

    budget: int
    width: int
    max_iterations: int | None
    spans: list[tuple[int, int]] = field(default_factory=list)
    errors: int = 0
    nonconverged: int = 0
    union: int = 0
    observable_errors: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.observable_errors = np.zeros(self.width, dtype=np.int64)

    def add(self, batch: EvaluatedBatch) -> None:
        start, stop = batch.shot_start, batch.shot_stop
        if not 0 <= start < stop <= self.budget:
            raise ValueError("Shot IDs outside fixed case budget")
        index = bisect.bisect_left(self.spans, (start, stop))
        left = self.spans[index - 1] if index else None
        right = self.spans[index] if index < len(self.spans) else None
        if (left and left[1] > start) or (right and right[0] < stop):
            raise ValueError("Duplicate committed shot IDs")

        mismatch = batch.logical_mismatch
        if mismatch.shape != (batch.count, self.width) or mismatch.dtype != np.bool_:
            raise ValueError("Unexpected observable row width or dtype")
        if not np.isfinite(batch.decoder.correction_weight).all():
            raise ValueError("Nonfinite correction weight")
        block = mismatch.any(axis=1)
        metadata = batch.decoder.metadata
        expected_fields = set(RELAY_METADATA) if self.max_iterations is not None else set()
        if set(metadata) != expected_fields:
            raise ValueError("Unexpected decoder metadata schema")
        if self.max_iterations is not None:
            iterations, converged = (metadata[key] for key in RELAY_METADATA)
            if (
                iterations.dtype != np.uint32
                or converged.dtype != np.bool_
                or iterations.shape != (batch.count,)
                or converged.shape != (batch.count,)
                or np.any((iterations < 1) | (iterations > self.max_iterations))
            ):
                raise ValueError("Invalid native Relay iteration or convergence metadata")
            self.nonconverged += int(np.count_nonzero(~converged))
            self.union += int(np.count_nonzero(block | ~converged))

        if left and left[1] == start:
            index -= 1
            start, _ = self.spans.pop(index)
        if right and right[0] == stop:
            _, stop = self.spans.pop(index)
        self.spans.insert(index, (start, stop))
        self.errors += int(np.count_nonzero(block))
        self.observable_errors += np.count_nonzero(mismatch, axis=0)

    def finish(self, rounds: int) -> dict:
        if self.spans != [(0, self.budget)]:
            raise ValueError("Incomplete committed fixed-budget coverage")
        return {
            **count_statistics(self.budget, self.errors, 0, rounds, self.width),
            "nonconverged": None if self.max_iterations is None else self.nonconverged,
            "mismatch_or_nonconverged": None if self.max_iterations is None else self.union,
            "observable_errors": self.observable_errors.tolist(),
        }


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def _check_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _location(root: Path, entry: str) -> Path:
    path = (root / entry).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Plan location leaves the reproduction tree: {entry}")
    return path


def read_plans(family: str, root: Path) -> dict[str, dict]:
    """Index generated configs using their resolved run names."""
    paths = [root / "plan.json"]
    extended = root / "extended_color_plan.json"
    if family == "color_code" and extended.is_file():
        paths.append(extended)
    plans = {}
    for path in paths:
        data = _read_json(path)
        if data["schema_version"] != 1 or data["execution"] != "explicit_selection_only":
            raise ValueError(f"Unsupported reproduction plan {path}")
        for plan in data["experiments"]:
            if plan["family"] != family:
                continue
            name = plan["experiment_id"]
            if name in plans or plan["kind"] not in ("pilot", "production", "extended"):
                raise ValueError(f"Duplicate or invalid plan experiment {name!r}")
            plans[name] = plan
    return plans


def _check_environment(manifest: dict, cases: list) -> None:
    environment = manifest["environment"]
    if environment["packages"].get("stim") != "1.16.0":
        raise ValueError("Run did not use the pinned Stim build")
    natives = environment["native_builds"]
    for decoder in {case.decoder for case in cases}:
        package, release = PUBLISHED_VERSIONS[decoder]
        if environment["packages"].get(package) != release or not _check_digest(
            natives.get(package, {}).get("binary_sha256")
        ):
            raise ValueError(f"Unexpected native version or binary identity for {decoder}")
        if decoder == "relay_bp" and environment["relay_source"] != RELAY_SOURCE:
            raise ValueError("Unexpected native Relay source")
        if decoder == "chromobius" and (
            natives["chromobius"].get("fork_source") != CHROMOBIUS_FORK_COMMIT
            or natives["chromobius"].get("original_prior_api_version") != 1
        ):
            raise ValueError("Unexpected Chromobius fork or original-prior API")
    if not manifest["source_hashes"] or not all(
        _check_digest(digest) for digest in manifest["source_hashes"].values()
    ):
        raise ValueError("Missing benchmark source identity")


def _point_artifacts(path: Path, point: dict, provider_spec, family: str) -> dict[str, Path]:
    if (
        point["point_id"] != provider_spec.id
        or any(point.get(field) != value for field, value in provider_spec.to_dict().items())
        or point["provider_provenance"].get("source_commit") != PROVIDER_SOURCE[family]
        or len(point["observable_table"]) != WIDTH[family]
        or any(row["basis"] != "Z" for row in point["observable_table"])
    ):
        raise ValueError("Run physical point or source does not match the reference recipe")
    if (
        family != "color_code"
        and point["artifacts"].get("circuit.stim") != (provider_spec.parameters["sha256"])
    ):
        raise ValueError("Run circuit is different from the pinned Relay artifact")
    if (
        not {"circuit.stim", "circuit_metadata.json", "sampling.raw.dem"}
        <= point["artifacts"].keys()
    ):
        raise ValueError("Missing physical circuit or sampling artifact")
    base = path / "artifacts" / provider_spec.id
    artifacts = {}
    for name, expected in point["artifacts"].items():
        if Path(name).name != name:
            raise ValueError(f"Unexpected artifact path {name!r}")
        artifact = base / name
        if _sha256(artifact) != expected:
            raise ValueError(f"Run artifact checksum mismatch: {artifact}")
        artifacts[name] = artifact
    return artifacts


def _check_case(record: dict, expected, sample_id: str, artifacts: dict, point: dict) -> None:
    if any(
        record[field] != value
        for field, value in {
            "sample_set_id": sample_id,
            "adapter": expected.adapter,
            "decoder": expected.decoder,
            "mode": expected.mode,
        }.items()
    ):
        raise ValueError(f"Run case identity differs from the plan: {expected.id}")
    descriptor = record["descriptor"]
    weight = descriptor["correction_weight"]
    map_name = f"{expected.mode}.detector_map.json"
    dem_kind = (
        expected.parameters["input_dem"]
        if expected.adapter == PAPER_RELAY
        else ("decomposed" if expected.decoder == "pymatching" else "raw")
    )
    if (
        descriptor["dem_kind"] != dem_kind
        or (weight["variable_domain"], weight["probability_source"])
        != WEIGHT_MODELS[expected.decoder]
        or weight["formula"] != "prior_log_odds_sum"
        or weight["log_base"] != "e"
        or point["artifacts"].get(record.get("weight_artifact")) != weight["model_hash"]
        or map_name not in artifacts
    ):
        raise ValueError(f"Unexpected view or cost reference: {expected.id}")
    raw_name = "sampling.raw.dem" if expected.mode == "xyz" else f"{expected.mode}.raw.dem"
    decomposed_name = f"{expected.mode}.decomposed.dem"
    raw_hash = point["artifacts"].get(raw_name)
    graph_hash = point["artifacts"].get(decomposed_name)
    view_identity = [
        "stim-dem-view/v1",
        expected.mode,
        _read_json(artifacts[map_name]),
        raw_hash,
        graph_hash,
    ]
    if (
        not raw_hash
        or hashlib.sha256(json.dumps(view_identity).encode()).hexdigest()
        != (record["view_model_hash"])
    ):
        raise ValueError(f"Run detector model differs from its declared identity: {expected.id}")
    if expected.adapter == PAPER_RELAY:
        prior_artifact = _read_json(artifacts[record["weight_artifact"]])
        if (
            prior_artifact["relay_check_matrices_commit"] != RELAY_SOURCE
            or prior_artifact["dem_kind"] != dem_kind
            or prior_artifact["input_dem_sha256"]
            != (graph_hash if dem_kind == "decomposed" else raw_hash)
        ):
            raise ValueError(f"Relay paper CheckMatrices source or DEM mismatch: {expected.id}")


def _row_identity(reference: Reference) -> dict:
    return {field: getattr(reference, field) for field in IDENTITY_FIELDS}


def _bind_plan(plan: dict, config: Path, run_manifest: dict, refs: dict[str, Reference]) -> dict:
    archived = ExperimentSpec.from_yaml(config)
    budget = run_manifest["configuration"]["sampling"]["shots_per_point"]
    seed = run_manifest["configuration"]["sampling"]["root_seed"]
    if type(budget) is not int or not 1 <= budget < 2**63:
        raise ValueError("Invalid fixed budget in the committed run")
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("Invalid sampling seed in the committed run")
    spec = replace(
        archived, sampling=replace(archived.sampling, shots_per_point=budget, root_seed=seed)
    )
    if (
        spec.name != plan["experiment_id"]
        or run_manifest["science_id"] != spec.science_id
        or run_manifest["configuration"].get("analysis") != spec.to_dict().get("analysis")
        or spec.analysis is None
        or spec.analysis.metric != METRIC
        or spec.analysis.confidence_level != 0.95
        or spec.analysis.interval != "clopper_pearson"
    ):
        raise ValueError(f"Run science or analysis identity differs for {plan['experiment_id']}")
    [provider_spec] = spec.points
    family = plan["family"]
    archived_budget = archived.sampling.shots_per_point
    plans_by_case = {item["case_id"]: item for item in plan["cases"]}
    if (
        len(plans_by_case) != len(plan["cases"])
        or set(plans_by_case) != {item.id for item in spec.cases}
        or archived_budget != plan["physical_shots"]
        or archived_budget * len(spec.cases) != plan["decoder_rows"]
        or (provider_spec.distance, provider_spec.rounds, provider_spec.p)
        != (plan["distance"], plan["rounds"], float(plan["p"]))
        or provider_spec.k != WIDTH[family]
    ):
        raise ValueError("Reproduction plan differs from its resolved configuration")
    references = {}
    for case in spec.cases:
        entry = plans_by_case[case.id]
        reference = refs.get(entry["reference_id"])
        if reference is None or (
            reference.family != family
            or reference.key
            != (plan["distance"], plan["rounds"], plan["p"], case.decoder, case.mode)
            or tuple(
                entry[field]
                for field in ("published_shots", "published_errors", "published_discards")
            )
            != (reference.shots, reference.errors, reference.discards)
            or entry["fixed_shots"] != archived_budget
            or (plan["kind"] == "production" and not reference.primary)
            or (plan["kind"] == "extended" and reference.primary)
        ):
            raise ValueError(f"Plan arm does not match a unique pinned reference: {case.id}")
        references[case.id] = reference
    return {"spec": spec, "references": references}


def summarize_run(
    result, plan: dict, refs: dict[str, Reference], root: Path
) -> tuple[list[dict], dict]:
    """Bind one committed run to its planned config and reduce all rows once."""
    path = result.path
    with run_lock(path, exclusive=False):
        manifest = result.manifest
        config = _location(root, plan["config"])
        binding = _bind_plan(plan, config, manifest, refs)
        spec, references = binding["spec"], binding["references"]
        _check_environment(manifest, spec.cases)
        [point] = manifest["points"]
        [provider_spec] = spec.points
        sample_id = point["sample_set_id"]
        family = plan["family"]
        artifacts = _point_artifacts(path, point, provider_spec, family)
        manifest_cases = {case["decoder_case_id"]: case for case in manifest["cases"]}
        expected_ids = {case.id for case in spec.cases}
        if set(manifest_cases) != expected_ids or len(manifest_cases) != len(manifest["cases"]):
            raise ValueError("Missing, extra, or duplicate decoder arms in run manifest")

        counts = {}
        budget = spec.sampling.shots_per_point
        for case in spec.cases:
            _check_case(manifest_cases[case.id], case, sample_id, artifacts, point)
            iterations = None
            if case.adapter == PAPER_RELAY:
                params = case.parameters
                iterations = params["pre_iter"] + params["num_sets"] * params["set_max_iter"]
            counts[case.id] = CaseCounts(budget, WIDTH[family], iterations)

        progress = load_progress(path)
        if progress["run_id"] != manifest["run_id"] or progress["coverage"] != [
            [sample_id, case_id, 0, budget] for case_id in sorted(expected_ids)
        ]:
            raise ValueError("Incomplete or extra committed fixed-budget coverage")
        for batch in result.iter_batches():
            if batch.sample_set_id != sample_id or batch.decoder_case_id not in counts:
                raise ValueError("Unexpected committed sample or case ID")
            counts[batch.decoder_case_id].add(batch)

        common = {
            "experiment_id": spec.name,
            "kind": plan["kind"],
            "run_id": manifest["run_id"],
            "revision": manifest["revision"],
        }
        rows = [
            {
                **_row_identity(references[case_id]),
                **counts[case_id].finish(provider_spec.rounds),
                **common,
            }
            for case_id in sorted(counts)
        ]
        provenance = {
            **common,
            "science_id": manifest["science_id"],
            "analysis_id": spec.analysis.id,
            "config": plan["config"],
            "config_sha256": _sha256(config),
            "sample_set_id": sample_id,
            "committed_fixed_budget": budget,
            "root_seed": spec.sampling.root_seed,
            "progress_generation": progress["generation"],
            "artifact_sha256": point["artifacts"],
            "source_hashes": manifest["source_hashes"],
            "environment": manifest["environment"],
            "decoder_cases": [case.to_dict() for case in spec.cases],
            "run_manifest_sha256": _sha256(path / "run_manifest.json"),
            "progress_sha256": _sha256(path / "progress.json"),
        }
    return rows, provenance


def published_row(reference: Reference) -> dict:
    return {
        **_row_identity(reference),
        **count_statistics(
            reference.shots,
            reference.errors,
            reference.discards,
            reference.rounds,
            WIDTH[reference.family],
        ),
        "scope": "primary" if reference.primary else "extended",
        "source_row": reference.source_row,
        "source_sha256": reference.source_sha256,
        "strong_id": reference.strong_id,
        "metadata_json": reference.metadata_json,
    }


def compare_rows(published: list[dict], simulated: list[dict]) -> list[dict]:
    by_id = {item["reference_id"]: item for item in published}
    if len(by_id) != len(published):
        raise ValueError("Duplicate published report rows")
    seen = set()
    result = []
    for row in simulated:
        ident = row["reference_id"]
        if ident in seen:
            raise ValueError(f"Duplicate simulation for {ident}")
        source = by_id.get(ident)
        if source is None or any(source[key] != row[key] for key in IDENTITY_FIELDS):
            raise ValueError(f"Simulation report row cannot join its reference: {ident}")
        seen.add(ident)
        result.append(
            {
                **{key: row[key] for key in IDENTITY_FIELDS},
                "experiment_id": row["experiment_id"],
                "kind": row["kind"],
                **{f"reference_{key}": source[key] for key in COUNT_FIELDS},
                **{f"simulation_{key}": row[key] for key in COUNT_FIELDS},
                "simulation_nonconverged": row["nonconverged"],
                "simulation_mismatch_or_nonconverged": row["mismatch_or_nonconverged"],
                "endpoint_difference": row["endpoint"] - source["endpoint"],
                "per_round_difference": row["per_round"] - source["per_round"],
            }
        )
    return result


def _write_csv(path: Path, fields: list[str] | tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _with_intervals(ax, rows: list[dict], color: str, *, filled: bool) -> None:
    marker = "o" if filled else "s"
    for row in rows:
        p, rate = float(row["p"]), row["per_round"]
        low, high = row["per_round_ci_low"], row["per_round_ci_high"]
        if row["errors"] == 0:
            ax.errorbar(
                p,
                high,
                yerr=high * 0.22,
                uplims=True,
                capsize=2.2,
                fmt="none",
                color=color,
                linewidth=0.75 if filled else 1.1,
                alpha=0.72 if filled else 1,
            )
        else:
            ax.errorbar(
                p,
                rate,
                yerr=[[max(0.0, rate - low)], [max(0.0, high - rate)]],
                fmt=marker,
                markersize=3.2 if filled else 4.2,
                markerfacecolor=color if filled else "white",
                markeredgecolor=color,
                markeredgewidth=0.8,
                capsize=2.2,
                color=color,
                linewidth=0.6 if filled else 0.9,
                alpha=0.70 if filled else 1,
                zorder=2 if filled else 3,
            )


def make_figure(family: str, published: list[dict], simulated: list[dict], kind: str):
    """Plot source series and isolated simulation markers at their true p."""
    import rsmf
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

    arms = sorted({(row["decoder"], row["view"]) for row in published}, key=ARM_ORDER.__getitem__)
    distances = sorted({row["d"] for row in published})
    formatter = rsmf.setup(DOCUMENT_CLASS)
    fig = formatter.figure(wide=True, aspect_ratio=0.50 if len(arms) < 3 else 0.42)
    axes = fig.subplots(1, len(arms), sharex=True, sharey=True, squeeze=False)[0]
    colors = dict(zip(distances, STYLES, strict=False))
    ticks = sorted({float(row["p"]) for row in published})
    # Dense optional extended sweeps retain x-values but show fewer labeled ticks.
    major_ticks = ticks if len(ticks) <= 5 else ticks[:: len(ticks) // 5]
    if len(arms) == 3 and len(ticks) == 5 and kind in {"dataset", "dataset_pilot"}:
        major_ticks = [*ticks[:3], ticks[-1]]
    for arm, ax in zip(arms, axes, strict=True):
        ax.set_title(ARM_LABEL[arm], pad=4)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.xaxis.set_major_locator(FixedLocator(major_ticks))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda p, _: f"{p:g}"))
        ax.xaxis.set_minor_formatter(NullFormatter())
        if len(arms) == 3:
            ax.tick_params(axis="x", labelsize=7.4)
        ax.grid(axis="y", which="major", color="#dce0e4", linewidth=0.45)
        for distance in distances:
            subset = sorted(
                (
                    row
                    for row in published
                    if (row["decoder"], row["view"], row["d"]) == (*arm, distance)
                ),
                key=lambda row: float(row["p"]),
            )
            color = colors[distance]
            ax.plot(
                [float(row["p"]) for row in subset],
                [row["per_round"] if row["errors"] else math.nan for row in subset],
                color=color,
                linewidth=0.85,
                alpha=0.75,
            )
            _with_intervals(ax, subset, color, filled=True)
            _with_intervals(
                ax,
                [
                    row
                    for row in simulated
                    if (row["decoder"], row["view"], row["d"]) == (*arm, distance)
                ],
                color,
                filled=False,
            )
        ax.set_xlim(ticks[0] * 0.93, ticks[-1] * 1.08)

    legend = [
        Line2D(
            [],
            [],
            color="#46505c",
            marker="o",
            linewidth=0.85,
            markersize=3.2,
            label="Published reference",
        ),
    ]
    if simulated:
        legend.append(
            Line2D(
                [],
                [],
                color="#46505c",
                marker="s",
                markerfacecolor="white",
                linestyle="none",
                markersize=4.2,
                label={
                    "pilot": "Pilot",
                    "dataset_pilot": "Dataset pilot",
                    "dataset": "Dataset simulation",
                }.get(kind, "Fixed-budget simulation"),
            )
        )
    if len(distances) > 1:
        legend.extend(
            Line2D([], [], color=colors[d], linewidth=0.9, label=rf"$d={d}$") for d in distances
        )
    legend_columns = min(len(legend), 6)
    fig.legend(
        handles=legend,
        loc="upper center",
        frameon=False,
        ncol=legend_columns,
        bbox_to_anchor=(0.55, 1.0),
    )
    fig.supxlabel(r"Physical error probability $p$", y=0.03, x=0.55)
    fig.supylabel("Sinter logical error rate per round", x=0.025)
    fig.subplots_adjust(
        left=0.15, right=0.99, bottom=0.17, top=0.83 if len(legend) <= 6 else 0.76, wspace=0.17
    )
    return fig


def render(
    family: str, published: list[dict], simulated: list[dict], kind: str, output: Path
) -> dict:
    import matplotlib
    from matplotlib import pyplot as plt

    pdf = output / "reproduction.pdf"
    png = output / "reproduction.png"
    with matplotlib.rc_context():
        figure = make_figure(family, published, simulated, kind)
        try:
            figure.savefig(pdf, bbox_inches="tight", pad_inches=0.06)
        finally:
            plt.close(figure)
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
    plot_fields = (
        "reference_id",
        "d",
        "p",
        "decoder",
        "view",
        "per_round",
        "per_round_ci_low",
        "per_round_ci_high",
    )
    return {
        "schema_version": 1,
        "family": family,
        "scope": kind,
        "metric": METRIC,
        "failure_values": WIDTH[family],
        "confidence_level": 0.95,
        "interval": "clopper_pearson",
        "axis_scales": {"x": "log", "y": "log"},
        "zero_failure_marker": "Downward limit at the transformed upper endpoint",
        "formatter": {
            "rsmf_version": version("rsmf"),
            "documentclass": DOCUMENT_CLASS,
            "matplotlib_version": version("matplotlib"),
            "scipy_version": version("scipy"),
            "raster_dpi": PNG_DPI,
        },
        "figure_sha256": {path.name: _sha256(path) for path in (pdf, png)},
        "coordinates": {
            name: [
                {**{key: row[key] for key in plot_fields}, "upper_limit": row["errors"] == 0}
                for row in data
            ]
            for name, data in (("reference", published), ("simulation", simulated))
        },
    }


def caption(
    family: str,
    kind: str,
    published: list[dict],
    simulated: list[dict],
    provenance: list[dict],
) -> str:
    family_context = {
        "surface_code": (
            "Distance 11 and 11 extraction rounds. Relay's pinned uniform circuit uses an "
            "ideal final data readout. Ordinary PyMatching uses the Z-only decomposed view. "
            "Relay uses the paper CheckMatrices route for full and Z-only detectors."
        ),
        "bb_code": (
            "BB144 [[144,12,12]] Z memory with 12 extraction rounds under Relay's pinned "
            "uniform circuit. The paper Relay CheckMatrices route uses raw DEMs in "
            "both detector views. A block failure is any of the 12 logical mismatches. "
            "The source notebook labels its Sinter normalization per round/qubit."
        ),
        "color_code": (
            "The pinned uniform CX superdense generator uses 4d rounds and full detectors. "
            "The original-prior Chromobius fork receives the strict raw DEM. The historical "
            "d=3 task IDs correspond to a decomposed DEM, which can change predictions. "
            "This is an artifact-based reconstruction."
        ),
    }
    sample_scope = {
        "reference_only": "Published reference only. No simulated points are plotted.",
        "pilot": "Open markers use the small fixed pilot budgets and support descriptive comparison.",
        "production": "Open markers show completed fixed-budget primary cases.",
        "extended": "Open markers show completed fixed-budget extended color cases.",
    }
    revisions = sorted({run["revision"] or "unrecorded" for run in provenance})
    revision_note = f" Execution revision(s) {', '.join(revisions)}." if revisions else ""
    settings = next(
        (
            json.loads(row["metadata_json"])["decoder_params"]
            for row in published
            if row["decoder"] == "relay_bp"
        ),
        None,
    )
    relay_note = ""
    if settings:
        low, high = settings["gamma_dist_interval"]
        relay_note = (
            f" Relay F64 uses alpha {settings['alpha']}, gamma0 {settings['gamma0']}, "
            f"gamma interval [{low}, {high}], {settings['pre_iter']} initial iterations, up to "
            f"{settings['num_sets']} sets of {settings['set_max_iter']} iterations, and "
            f"a target of {settings['stop_nconv']} converged solutions."
        )
    total = (
        f"The reference contains {len(published)} cases and "
        f"{sum(row['valid_shots'] for row in published):,} accepted decoder rows."
    )
    if simulated:
        total += (
            f" The simulation contains {len(simulated)} cases and "
            f"{sum(row['valid_shots'] for row in simulated):,} committed decoder rows."
        )
    return (
        f"# {FAMILY_LABEL[family]}\n\n"
        f"{family_context[family]}{relay_note} Filled markers are published endpoint counts transformed to "
        f"per-round rates. {sample_scope[kind]} Confidence intervals use the transformed "
        "two-sided 95% Clopper–Pearson endpoints. Downward arrows mark the upper interval "
        "endpoint where zero failures were observed. Relay nonconvergence and its union "
        f"with mismatches are tabulated separately from the plotted endpoint failure. {total} "
        f"The source snapshot is `{PROVIDER_SOURCE[family]}`."
        f"\n\nThe ordinate uses the Sinter per-piece convention with pieces equal to the "
        f"extraction rounds and values equal to {WIDTH[family]}. The multi-observable "
        "conversion models the endpoint block probability as an OR over independent "
        "observables and applies the parity transform per observable; the displayed result "
        "is the corresponding block probability per round. The Sinter reflection above one "
        "half extends the display outside the independent parity model. The published "
        "collection may use error-target stopping, so the intervals and differences are "
        f"descriptive.{revision_note}\n"
    )


def report(
    family: str,
    run_dirs: list[Path],
    output: Path,
    *,
    root: Path = ROOT,
    counts_only: bool = False,
) -> dict:
    references = {row.reference_id: row for row in load_reference(family, root)}
    kind = "reference_only"
    simulated = []
    provenance = []
    if run_dirs:
        plans = read_plans(family, root)
        seen_names = set()
        seen_runs = set()
        for directory in run_dirs:
            result = open_run(directory)
            manifest = result.manifest
            name = manifest["configuration"]["name"]
            plan = plans.get(name)
            if plan is None:
                raise ValueError(f"Run {name!r} is outside the generated {family} plan")
            if name in seen_names or manifest["run_id"] in seen_runs:
                raise ValueError(f"Duplicate reproduction run {name!r}")
            if kind != "reference_only" and kind != plan["kind"]:
                raise ValueError("Report must contain only pilot, production, or extended runs")
            seen_names.add(name)
            seen_runs.add(manifest["run_id"])
            kind = plan["kind"]
            rows, identity = summarize_run(result, plan, references, root)
            simulated.extend(rows)
            provenance.append(identity)

    published = _selected_references(references, kind)
    args = [arg for path in run_dirs for arg in ("--run-dir", str(path))]
    if counts_only:
        args.append("--counts-only")
    if not run_dirs:
        args.append("--reference-only")
    return _emit_report(
        family, kind, published, simulated, provenance, output, args, counts_only=counts_only
    )


def _selected_references(refs: dict[str, Reference], kind: str) -> list[dict]:
    return [published_row(row) for row in refs.values() if row.primary == (kind != "extended")]


def _emit_report(
    family: str,
    kind: str,
    published: list[dict],
    simulated: list[dict],
    provenance: list[dict],
    output: Path,
    args: list[str],
    *,
    counts_only: bool,
) -> dict:
    comparisons = compare_rows(published, simulated)
    output.mkdir(parents=True, exist_ok=True)
    for (name, fields), rows in zip(
        REPORT_TABLES.items(), (published, simulated, comparisons), strict=True
    ):
        _write_csv(output / name, fields, rows)
    (output / "caption.md").write_text(
        caption(family, kind, published, simulated, provenance), encoding="utf-8"
    )
    metadata = {} if counts_only else render(family, published, simulated, kind, output)
    metadata.update(
        {
            "schema_version": 1,
            "family": family,
            "scope": kind,
            "metric": METRIC,
            "failure_values": WIDTH[family],
            "confidence_level": 0.95,
            "interval": "clopper_pearson",
            "rendered": not counts_only,
            "reference_cases": len(published),
            "simulation_cases": len(simulated),
            "source_counts_sha256": sorted({row["source_sha256"] for row in published}),
            "input_runs": provenance,
            "analysis_source_sha256": _sha256(Path(__file__)),
            "analysis_argv": [
                "python",
                f"reproduction/{family}/analyze.py",
                *args,
                "--output-dir",
                str(output),
            ],
            "count_files_sha256": {file: _sha256(output / file) for file in REPORT_TABLES},
        }
    )
    _write_json(output / "plot_metadata.json", metadata)
    return metadata


def _read_count_tables(
    directory: Path, checksums: dict, report_tables: dict | None = None
) -> dict[str, list[dict]]:
    report_tables = REPORT_TABLES if report_tables is None else report_tables
    if set(checksums) != report_tables.keys():
        raise ValueError("Incomplete count file inventory")
    tables = {}
    for name, fields in report_tables.items():
        path = directory / name
        if _sha256(path) != checksums[name]:
            raise ValueError(f"Count file checksum mismatch: {name}")
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            rows = list(reader)
            if reader.fieldnames != list(fields) or any(
                set(row) != set(fields) or any(value is None for value in row.values())
                for row in rows
            ):
                raise ValueError(f"Unexpected count file layout: {name}")
        tables[name] = rows
    return tables


def _check_exported_rows(actual: list[dict], expected: list[dict], label: str) -> None:
    if len(actual) != len(expected):
        raise ValueError(f"Unexpected exported row count in {label}")
    for record, recomputed in zip(actual, expected, strict=True):
        for column, value in recomputed.items():
            text = record[column]
            ok = (
                math.isclose(float(text), value, rel_tol=1e-10, abs_tol=7e-13)
                if isinstance(value, float)
                else text == ("" if value is None else str(value))
            )
            if not ok:
                raise ValueError(f"Exported {label} differs at {record['reference_id']} / {column}")


def _exported_arms(
    family: str, kind: str, runs: list[dict], refs: dict[str, Reference], root: Path
) -> dict[tuple[str, str], tuple[Reference, int, dict]]:
    if kind == "reference_only":
        if runs:
            raise ValueError("A reference-only count export includes a simulation run")
        return {}
    if not runs:
        raise ValueError("Simulation count export has no run provenance")
    plans = read_plans(family, root)
    arms = {}
    seen_names = set()
    seen_ids = set()
    for run in runs:
        name, run_id = run["experiment_id"], run["run_id"]
        plan = plans.get(name)
        if (
            plan is None
            or plan["kind"] != kind
            or run["kind"] != kind
            or name in seen_names
            or run_id in seen_ids
            or not _check_digest(run_id)
            or run["config"] != plan["config"]
        ):
            raise ValueError(f"Unexpected exported experiment or run identity: {name}")
        config = _location(root, plan["config"])
        spec = ExperimentSpec.from_yaml(config)
        if (
            spec.analysis is None
            or run["analysis_id"] != spec.analysis.id
            or run["config_sha256"] != _sha256(config)
            or run["decoder_cases"] != [case.to_dict() for case in spec.cases]
        ):
            raise ValueError(f"Exported configuration or analysis identity differs for {name}")
        effective = replace(
            spec,
            sampling=replace(
                spec.sampling,
                shots_per_point=run.get("committed_fixed_budget", spec.sampling.shots_per_point),
                root_seed=run.get("root_seed", spec.sampling.root_seed),
            ),
        )
        binding = _bind_plan(
            plan,
            config,
            {"science_id": run["science_id"], "configuration": effective.to_dict()},
            refs,
        )
        _check_environment(run, spec.cases)
        identity = {key: run[key] for key in ("experiment_id", "kind", "run_id", "revision")}
        for reference in binding["references"].values():
            arms[name, reference.reference_id] = (
                reference,
                effective.sampling.shots_per_point,
                identity,
            )
        seen_names.add(name)
        seen_ids.add(run_id)
    return arms


def _import_simulation(table: list[dict], arms: dict) -> list[dict]:
    simulated = []
    missing = arms.copy()
    for row in table:
        key = (row["experiment_id"], row["reference_id"])
        entry = missing.pop(key, None)
        if entry is None:
            raise ValueError(f"Unexpected or duplicate exported simulation arm: {key}")
        reference, shots, identity = entry
        errors = int(row["errors"])
        width = WIDTH[reference.family]
        tally = count_statistics(shots, errors, 0, reference.rounds, width)
        observable_errors = json.loads(row["observable_errors"])
        if (
            not isinstance(observable_errors, list)
            or len(observable_errors) != width
            or any(type(k) is not int or not 0 <= k <= errors for k in observable_errors)
            or sum(observable_errors) < errors
        ):
            raise ValueError(f"Invalid exported logical mismatch counts: {key}")
        nc = union = None
        if reference.decoder == "relay_bp":
            nc, union = int(row["nonconverged"]), int(row["mismatch_or_nonconverged"])
            if not 0 <= nc <= shots or not max(nc, errors) <= union <= min(shots, nc + errors):
                raise ValueError(f"Invalid exported Relay convergence counts: {key}")
        simulated.append(
            {
                **_row_identity(reference),
                **tally,
                **identity,
                "nonconverged": nc,
                "mismatch_or_nonconverged": union,
                "observable_errors": observable_errors,
            }
        )
    if missing:
        raise ValueError("Incomplete exported simulation arms")
    return simulated


def redraw(family: str, directory: Path, output: Path, *, root: Path = ROOT) -> dict:
    """Revalidate a trusted compact export against the local source and plan."""
    metadata = _read_json(directory / "plot_metadata.json")
    if metadata.get("schema_version") == 2:
        from .dataset_report import redraw as redraw_dataset

        return redraw_dataset(family, directory, output, root=root)
    kind = metadata["scope"]
    if (
        kind not in SCOPES
        or (kind == "extended" and family != "color_code")
        or metadata["family"] != family
        or metadata["schema_version"] != 1
        or metadata["metric"] != METRIC
        or metadata["failure_values"] != WIDTH[family]
        or metadata["confidence_level"] != 0.95
        or metadata["interval"] != "clopper_pearson"
    ):
        raise ValueError("Unexpected count export family, scope, or analysis identity")
    tables = _read_count_tables(directory, metadata["count_files_sha256"])
    refs = {row.reference_id: row for row in load_reference(family, root)}
    published = _selected_references(refs, kind)
    runs = metadata["input_runs"]
    simulated = _import_simulation(
        tables["simulation_counts.csv"], _exported_arms(family, kind, runs, refs, root)
    )
    if (
        metadata["source_counts_sha256"] != sorted({row["source_sha256"] for row in published})
        or metadata["reference_cases"] != len(published)
        or metadata["simulation_cases"] != len(simulated)
    ):
        raise ValueError("Counts export source or case totals differ")
    for name, rows in zip(
        REPORT_TABLES, (published, simulated, compare_rows(published, simulated)), strict=True
    ):
        _check_exported_rows(tables[name], rows, name)
    return _emit_report(
        family,
        kind,
        published,
        simulated,
        runs,
        output,
        ["--counts-dir", str(directory)],
        counts_only=False,
    )


def main(family: str, argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--dataset", type=Path, help="Durable schema-v3 dataset directory.")
    inputs.add_argument(
        "--run-dir",
        type=Path,
        action="append",
        help="Completed durable run directory. Repeat for additional plan points.",
    )
    inputs.add_argument(
        "--reference-only",
        action="store_true",
        help="Use original counts with no simulation data.",
    )
    inputs.add_argument("--counts-dir", type=Path, help="Redraw a verified compact counts export.")
    parser.add_argument("--counts-only", action="store_true", help="Export counts without TeX.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--distance", type=int)
    parser.add_argument("--p")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--case-id")
    parser.add_argument("--interval", choices=("wilson", "clopper_pearson"))
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--pilot", action="store_true", help="Label a bounded dataset pilot.")
    parser.add_argument(
        "--audit", action="store_true", help="Stream and recount committed dataset rows."
    )
    args = parser.parse_args(argv)
    dataset_filters = (args.distance, args.p, args.seed, args.case_id, args.interval)
    if args.dataset is None and (
        any(value is not None for value in dataset_filters)
        or args.allow_incomplete
        or args.pilot
        or args.audit
    ):
        parser.error("Selection, interval, pilot and recount arguments require --dataset")
    if args.counts_dir is not None and args.counts_only:
        parser.error("--counts-dir redraw renders figures and cannot use --counts-only")
    try:
        if args.dataset is not None:
            from .dataset_report import report as report_dataset

            evidence = report_dataset(
                family,
                args.dataset,
                args.output_dir,
                method=args.interval or "wilson",
                distance=args.distance,
                p=args.p,
                seed=args.seed,
                case_id=args.case_id,
                counts_only=args.counts_only,
                allow_incomplete=args.allow_incomplete,
                pilot=args.pilot,
                audit=args.audit,
            )
        elif args.counts_dir is not None:
            evidence = redraw(family, args.counts_dir, args.output_dir)
        else:
            evidence = report(
                family, args.run_dir or [], args.output_dir, counts_only=args.counts_only
            )
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"reproduction analysis: {exc}\n")
    artifacts = "counts and provenance" if args.counts_only else "PDF and PNG"
    print(
        f"{family}: {evidence['scope']}, {evidence['reference_cases']} reference cases, "
        f"{evidence['simulation_cases']} simulation cases, {artifacts} in {args.output_dir}"
    )
    return 0
