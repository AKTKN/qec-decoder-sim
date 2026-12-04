"""Match committed dataset cases to pinned paper references."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from scipy.stats import binomtest

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.benchmark.config import CHROMOBIUS_STOCK, PAPER_RELAY
from qec_decoder_sim.benchmark.dataset.identity import (
    canonical_json,
    case_science,
    full_digest,
    identity_digest,
    point_store_id,
)
from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from qec_decoder_sim.benchmark.models import SamplingIdentity
from qec_decoder_sim.benchmark.sampling import sample_set_id
from qec_decoder_sim.benchmark.statistics import CaseCounts, stopping_decision, wilson

from . import analyze as common
from .plan import METRIC, CanonicalArm, ReferenceKey, canonical_inventory
from .references import ROOT, probability

_INTERVALS = {"wilson", "clopper_pearson"}
_LEVEL = 0.95
_CASE_COLUMNS = (
    "dataset_id",
    "physical_point_id",
    "point_store_id",
    "sample_set_id",
    "decoder_case_id",
    "root_seed",
    "progress_generation",
    "progress_sha256",
    "policy_id",
    "max_shots",
    "max_errors",
    "target_relative_ci_half_width",
    "error_metric",
    "stop_reason",
    "precision_met",
    "complete",
    "interval_method",
    "confidence_level",
)
_TABLES = {
    **common.REPORT_TABLES,
    "simulation_counts.csv": (*common.SIMULATION_FIELDS, *_CASE_COLUMNS),
}


def _stats(n: int, k: int, discards: int, rounds: int, width: int, method: str) -> dict:
    accepted = n - discards
    if not 0 <= k <= accepted or not 0 <= discards < n:
        raise ValueError("Invalid logical mismatch or discard counts")
    if method == "wilson":
        interval = wilson(accepted, k, _LEVEL)
        low, high = interval.low, interval.high
    elif method == "clopper_pearson":
        interval = binomtest(k, accepted).proportion_ci(confidence_level=_LEVEL, method="exact")
        low, high = interval.low, interval.high
    else:
        raise ValueError(f"Unsupported display interval {method!r}")
    endpoint = k / accepted
    return {
        "shots": n,
        "errors": k,
        "discards": discards,
        "valid_shots": accepted,
        "endpoint": endpoint,
        "endpoint_ci_low": low,
        "endpoint_ci_high": high,
        "per_round": common.sinter_per_round(endpoint, rounds, width),
        "per_round_ci_low": common.sinter_per_round(low, rounds, width),
        "per_round_ci_high": common.sinter_per_round(high, rounds, width),
    }


def _published(reference, method: str) -> dict:
    return {
        **common._row_identity(reference),
        **_stats(
            reference.shots,
            reference.errors,
            reference.discards,
            reference.rounds,
            common.WIDTH[reference.family],
            method,
        ),
        "scope": "primary" if reference.primary else "extended",
        "source_row": reference.source_row,
        "source_sha256": reference.source_sha256,
        "strong_id": reference.strong_id,
        "metadata_json": reference.metadata_json,
    }


def _reference_key(point: dict, adapter: str, mode: str) -> ReferenceKey:
    decoder = {PAPER_RELAY: "relay_bp", CHROMOBIUS_STOCK: "chromobius"}.get(adapter, adapter)
    return point["distance"], point["rounds"], probability(point["p"]), decoder, mode


def _reference_differences(arm: CanonicalArm, manifest: dict, case: dict) -> list[str]:
    physical = manifest["physical_identity"]
    point = physical["point"]
    if (
        _reference_key(point, case["adapter"], case["mode"]) != arm.reference.key
        or point["provider"] != arm.point.provider
        or point["construction"] != arm.point.construction
        or point["memory_basis"] != "Z"
        or point["k"] != arm.point.k
        or any(observable["basis"] != "Z" for observable in point["observables"])
    ):
        raise ValueError("Circuit family, reference condition, or observable layout differs")
    expected = arm.point.to_dict()
    return [
        field
        for field, actual, published in (
            ("circuit_parameters", point["parameters"], expected["parameters"]),
            ("circuit_provider_version", point["provider_version"], arm.point.provider_version),
            ("decoder_adapter", case["adapter"], arm.case.adapter),
            ("decoder_parameters", case["parameters"], arm.case.parameter_dict()),
        )
        if canonical_json(actual) != canonical_json(published)
    ]


def _check_model_binding(manifest: dict, case: dict) -> None:
    physical = manifest["physical_identity"]
    view, descriptor = case["view"], case["descriptor"]
    weight_hash = full_digest(descriptor["correction_weight"]["model_hash"], "weight model digest")
    if (
        view["num_observables"] != physical["point"]["k"]
        or not view.get(f"{descriptor['dem_kind']}_dem_sha256")
        or case["artifacts"].get("weight.json") != weight_hash
        or (
            case["mode"] == "xyz"
            and view["raw_dem_sha256"] != physical["artifacts"]["sampling.raw.dem"]
        )
    ):
        raise ValueError("Committed view or correction weight disagrees with its model")


def _provenance(snapshot, differences: list[str]) -> dict:
    manifest, state = snapshot.manifest, snapshot.state
    record = state.record
    _check_model_binding(manifest, record)
    if record["adapter"] in (PAPER_RELAY, CHROMOBIUS_STOCK):
        weight = json.loads(snapshot.read_case_artifact("weight.json"))
        view = record["view"]
        if record["adapter"] == PAPER_RELAY:
            dem_kind = record["descriptor"]["dem_kind"]
            if (
                weight["dem_kind"] != dem_kind
                or weight["input_dem_sha256"] != view[f"{dem_kind}_dem_sha256"]
                or weight["route"] != view["preprocessing_route"]
            ):
                raise ValueError("Relay CheckMatrices artifact differs from its declared model")
        elif weight["raw_dem_sha256"] != view["raw_dem_sha256"]:
            raise ValueError("Chromobius native weight model differs from its raw detector model")
    return {
        "dataset": snapshot.row["dataset"],
        "dataset_id": snapshot.dataset_id,
        "manifest": manifest,
        "case": record,
        "progress_generation": snapshot.progress_generation,
        "progress_sha256": snapshot.progress_sha256,
        "policy": state.policy.to_dict(),
        "recipe_differences": differences,
    }


def _simulation(reference, counts: CaseCounts, arm: dict, scope: str, method: str) -> dict:
    manifest, record = arm["manifest"], arm["case"]
    policy = StoppingPolicy(**arm["policy"])
    decision = stopping_decision(counts, policy)
    return {
        **common._row_identity(reference),
        **_stats(counts.n, counts.k, 0, reference.rounds, common.WIDTH[reference.family], method),
        "experiment_id": arm["dataset"],
        "kind": scope,
        "run_id": manifest["point_store_id"],
        "revision": manifest["revision"],
        "nonconverged": counts.nonconverged_count,
        "mismatch_or_nonconverged": counts.failure_count,
        "observable_errors": list(counts.per_observable),
        "dataset_id": arm["dataset_id"],
        "physical_point_id": manifest["physical_point_id"],
        "point_store_id": manifest["point_store_id"],
        "sample_set_id": manifest["sample_set_id"],
        "decoder_case_id": record["decoder_case_id"],
        "root_seed": manifest["sampling_identity"]["root_seed"],
        "progress_generation": arm["progress_generation"],
        "progress_sha256": arm["progress_sha256"],
        "policy_id": policy.id,
        "max_shots": policy.max_shots,
        "max_errors": policy.max_errors,
        "target_relative_ci_half_width": policy.target_relative_ci_half_width,
        "error_metric": policy.error_metric,
        "stop_reason": decision.stop_reason,
        "precision_met": decision.precision_met,
        "complete": decision.complete,
        "interval_method": method,
        "confidence_level": _LEVEL,
    }


def report(
    family: str,
    dataset_path: Path,
    output: Path,
    *,
    root: Path = ROOT,
    method: str = "wilson",
    distance: int | None = None,
    p: str | None = None,
    seed: int | None = None,
    case_id: str | None = None,
    counts_only: bool = False,
    allow_incomplete: bool = False,
    pilot: bool = False,
    audit: bool = False,
) -> dict:
    if method not in _INTERVALS:
        raise ValueError(f"Unsupported display interval {method!r}")
    inventory = canonical_inventory(family, root)
    p_key = None if p is None else probability(p)
    wanted = {
        key: arm
        for key, arm in inventory.items()
        if (distance is None or arm.reference.d == distance)
        and (p_key is None or arm.reference.p == p_key)
    }
    if not wanted:
        raise ValueError("No pinned reference arms match the requested conditions")

    dataset = open_dataset(dataset_path)
    filters = {
        key: value
        for key, value in {
            "distance": distance,
            "p": p_key,
            "seed": seed,
            "decoder_case_id": case_id,
        }.items()
        if value is not None
    }
    audited = (
        {
            (row["point_store_id"], row["decoder_case_id"]): (
                row["progress_generation"],
                row["progress_sha256"],
            )
            for row in dataset.verify(**filters).to_pylist()
        }
        if audit
        else None
    )
    matches = {}
    incompatible = []
    incomplete = []
    for snapshot in dataset.iter_cases(**filters):
        row = snapshot.row
        if row["p"] <= 0:
            continue
        arm = wanted.get(_reference_key(row, row["adapter"], row["mode"]))
        if arm is None:
            continue
        reference = arm.reference
        if audited is not None and audited.get((row["point_store_id"], row["decoder_case_id"])) != (
            snapshot.progress_generation,
            snapshot.progress_sha256,
        ):
            raise ValueError(
                "Dataset generation changed since the streaming audit. Retry the report."
            )
        try:
            differences = _reference_differences(arm, snapshot.manifest, snapshot.state.record)
        except ValueError as error:
            incompatible.append(
                {
                    "reference_id": reference.reference_id,
                    "point_store_id": row["point_store_id"],
                    "decoder_case_id": row["decoder_case_id"],
                    "detail": str(error),
                }
            )
            continue
        if reference.reference_id in matches:
            prior = matches[reference.reference_id][1]
            raise ValueError(
                f"Ambiguous dataset cases for {reference.reference_id} at "
                f"{prior['manifest']['point_store_id']}/{prior['case']['decoder_case_id']} and "
                f"{row['point_store_id']}/{row['decoder_case_id']}. "
                "Select a seed or full case ID."
            )
        provenance = _provenance(snapshot, differences)
        matches[reference.reference_id] = (snapshot.state.counts, provenance)
        if not row["complete"]:
            incomplete.append(reference.reference_id)
    if incomplete and not allow_incomplete:
        raise ValueError(f"Incomplete selected cases {sorted(incomplete)}. Use --allow-incomplete.")

    references = [arm.reference for arm in wanted.values()]
    scope = "dataset_pilot" if pilot else "dataset"
    published = [_published(reference, method) for reference in references]
    simulations, arms = [], {}
    for reference in references:
        data = matches.get(reference.reference_id)
        if data is not None and data[0].n:
            counts, provenance = data
            simulations.append(_simulation(reference, counts, provenance, scope, method))
            arms[reference.reference_id] = provenance
    metadata = {
        "coverage": {
            "configured_reference_cases": len(wanted),
            "full_reference_cases": len(inventory),
            "full_primary_reference_cases": sum(
                arm.reference.primary for arm in inventory.values()
            ),
            "available": list(arms),
            "missing": sorted({ref.reference_id for ref in references} - matches.keys()),
            "incomplete": sorted(incomplete),
            "incompatible_variants": incompatible,
        },
        "reference_ids": [reference.reference_id for reference in references],
        "arms": arms,
    }
    return _emit(family, scope, method, published, simulations, metadata, output, counts_only)


def _emit(family, scope, method, published, simulated, evidence, output, counts_only):
    output.mkdir(parents=True, exist_ok=True)
    for (name, fields), rows in zip(
        _TABLES.items(),
        (published, simulated, common.compare_rows(published, simulated)),
        strict=True,
    ):
        common._write_csv(output / name, fields, rows)
    interval_label = "Wilson" if method == "wilson" else "Clopper–Pearson"
    scope_text = "Bounded dataset pilot." if scope == "dataset_pilot" else "Dataset comparison."
    qualification = (
        " The historical d=3 Chromobius collection used a decomposed DEM. "
        "This reconstruction uses the strict raw DEM."
        if family == "color_code"
        else ""
    )
    changed = sum(bool(arm.get("recipe_differences")) for arm in evidence["arms"].values())
    if changed:
        qualification += (
            f" {changed} simulation arms use circuit or decoder settings that differ from the "
            "reference recipe. Their settings are recorded in the report provenance."
        )
    reasons = Counter(row["stop_reason"] or "incomplete" for row in simulated)
    unmet = sum(row["complete"] and row["precision_met"] is False for row in simulated)
    stopping = (
        f" Simulations include {reasons['max_shots']} shot-cap, "
        f"{reasons['max_errors']} error-threshold, {reasons['target_precision']} precision, "
        f"and {reasons['incomplete']} incomplete arms. "
        f"{unmet} completed arms did not meet their requested precision."
        if simulated
        else ""
    )
    (output / "caption.md").write_text(
        f"# {common.FAMILY_LABEL[family]}\n\n"
        f"{scope_text} Shown are {len(simulated)} simulation arms and "
        f"{len(published)} pinned reference arms. Each estimate uses its own observed counts "
        f"with a nominal two-sided 95% {interval_label} interval. The Sinter transform uses "
        f"{common.WIDTH[family]} observables and the configured extraction rounds. Downward "
        "markers indicate transformed upper endpoints for zero observed mismatches. "
        "The intervals describe the observed counts under sequential stopping. "
        "Historical native executable identities are unverified." + qualification + stopping + "\n",
        encoding="utf-8",
    )
    metadata = {} if counts_only else common.render(family, published, simulated, scope, output)
    metadata.update(
        {
            **evidence,
            "schema_version": 2,
            "family": family,
            "scope": scope,
            "metric": METRIC,
            "failure_values": common.WIDTH[family],
            "confidence_level": _LEVEL,
            "interval": method,
            "rendered": not counts_only,
            "reference_cases": len(published),
            "simulation_cases": len(simulated),
            "source_counts_sha256": sorted({row["source_sha256"] for row in published}),
            "analysis_source_sha256": common._sha256(Path(__file__)),
            "count_files_sha256": {name: common._sha256(output / name) for name in _TABLES},
        }
    )
    common._write_json(output / "plot_metadata.json", metadata)
    return metadata


def _check_portable_arm(arm: CanonicalArm, record: dict) -> list[str]:
    manifest, case = record["manifest"], record["case"]
    point_id = identity_digest("physical-point", manifest["physical_identity"])
    sample_id = sample_set_id(SamplingIdentity(**manifest["sampling_identity"]))
    manifest_receipt = identity_digest(
        "point-manifest",
        {key: value for key, value in manifest.items() if key != "manifest_sha256"},
    )
    if (
        manifest.get("manifest_sha256") != manifest_receipt
        or manifest["physical_point_id"] != point_id
        or manifest["sample_set_id"] != sample_id
        or manifest["point_store_id"] != point_store_id(point_id, sample_id)
        or case["decoder_case_id"] != identity_digest("decoder-case", case_science(case))
        or manifest["dataset_id"] != full_digest(record["dataset_id"], "dataset ID")
        or type(record["progress_generation"]) is not int
        or record["progress_generation"] < 1
    ):
        raise ValueError("Portable export has inconsistent scientific identities")
    full_digest(record["progress_sha256"], "progress digest")
    _check_model_binding(manifest, case)
    differences = _reference_differences(arm, manifest, case)
    if record.get("recipe_differences", differences) != differences:
        raise ValueError("Portable export has inconsistent settings differences")
    return differences


def redraw(family: str, directory: Path, output: Path, *, root: Path = ROOT) -> dict:
    metadata = common._read_json(directory / "plot_metadata.json")
    method = metadata["interval"]
    scope = metadata["scope"]
    if (
        metadata["schema_version"] != 2
        or metadata["family"] != family
        or metadata["metric"] != METRIC
        or method not in _INTERVALS
        or metadata["failure_values"] != common.WIDTH[family]
        or metadata["confidence_level"] != _LEVEL
        or scope not in ("dataset", "dataset_pilot")
    ):
        raise ValueError("Unexpected dataset count export family or analysis schema")
    inventory = {
        arm.reference.reference_id: arm
        for arm in canonical_inventory(family, root).values()
    }
    ids = metadata["reference_ids"]
    if len(set(ids)) != len(ids) or not ids or not set(ids) <= inventory.keys():
        raise ValueError("Invalid pinned reference selection in dataset count export")
    published = [_published(inventory[ident].reference, method) for ident in ids]
    tables = common._read_count_tables(directory, metadata["count_files_sha256"], _TABLES)
    arms = metadata["arms"]
    simulations, seen = [], set()
    for raw in tables["simulation_counts.csv"]:
        ident = raw["reference_id"]
        if ident not in ids or ident not in arms or ident in seen:
            raise ValueError(f"Unexpected or duplicate exported simulation arm {ident}")
        arm = inventory[ident]
        provenance = arms[ident]
        provenance["recipe_differences"] = _check_portable_arm(arm, provenance)
        counts = CaseCounts(
            int(raw["shots"]),
            int(raw["errors"]),
            int(raw["nonconverged"]) if raw["nonconverged"] else None,
            tuple(json.loads(raw["observable_errors"])),
            int(raw["mismatch_or_nonconverged"]) if raw["mismatch_or_nonconverged"] else None,
        )
        counts.validate(common.WIDTH[family], convergence=arm.reference.decoder == "relay_bp")
        simulations.append(_simulation(arm.reference, counts, provenance, scope, method))
        seen.add(ident)
    if seen != arms.keys() or metadata["simulation_cases"] != len(simulations):
        raise ValueError("Portable export has incomplete case provenance")
    if metadata["source_counts_sha256"] != sorted({row["source_sha256"] for row in published}):
        raise ValueError("Portable export source checksums differ")
    for name, rows in zip(
        _TABLES, (published, simulations, common.compare_rows(published, simulations)), strict=True
    ):
        common._check_exported_rows(tables[name], rows, name)
    evidence = {key: metadata[key] for key in ("coverage", "reference_ids", "arms")}
    return _emit(family, scope, method, published, simulations, evidence, output, False)
