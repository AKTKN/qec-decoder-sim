"""Match committed dataset cases to pinned paper references."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from inspect import getfile
from pathlib import Path

from scipy.stats import binomtest

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.benchmark.adapters import resolve_factory
from qec_decoder_sim.benchmark.config import CHROMOBIUS_STOCK, PAPER_RELAY
from qec_decoder_sim.benchmark.dataset.identity import (
    build_point_identity,
    builtin_source_hashes,
    canonical_json,
    case_science,
    content_digest,
    full_digest,
    identity_digest,
    point_store_id,
    view_for_case,
)
from qec_decoder_sim.benchmark.dataset.policy import LOGICAL_MISMATCH, StoppingPolicy
from qec_decoder_sim.benchmark.deployment import pypi_native_source
from qec_decoder_sim.benchmark.models import CHROMOBIUS_STOCK_WEIGHT, SamplingIdentity
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.sampling import sample_set_id
from qec_decoder_sim.benchmark.serial import PointPlan
from qec_decoder_sim.benchmark.statistics import CaseCounts, stopping_decision, wilson

from . import analyze as common
from .plan import METRIC, canonical_inventory, canonical_spec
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


def _case_recipe(family, arm, record: dict) -> None:
    expected = arm.case
    if expected.adapter == CHROMOBIUS_STOCK and record["adapter"] == "chromobius":
        expected = replace(expected, adapter="chromobius")
    if (
        record["adapter"] != expected.adapter
        or record["mode"] != expected.mode
        or canonical_json(record["parameters"]) != canonical_json(expected.parameter_dict())
    ):
        raise ValueError("decoder parameters, adapter, or view differ")
    implementation = record["implementation"]
    package, version = common.PUBLISHED_VERSIONS[arm.reference.decoder]
    native = implementation["native_builds"].get(package, {})
    if native.get("version") != version or implementation["packages"].get("stim") != "1.16.0":
        raise ValueError("native build version differs from the paper recipe")
    binary = full_digest(native.get("binary_sha256"), "native module digest")
    factory_path = Path(getfile(resolve_factory(expected.adapter)))
    if implementation.get("factory_sha256") != common._sha256(factory_path) or implementation.get(
        "source_hashes"
    ) != builtin_source_hashes(expected.adapter):
        raise ValueError("Benchmark decoder implementation differs from the pinned recipe")
    if expected.adapter == PAPER_RELAY and native.get("source_commit") != common.RELAY_SOURCE:
        raise ValueError("native Relay source differs")
    if expected.adapter == "chromobius" and (
        native.get("fork_source") != common.CHROMOBIUS_FORK_COMMIT
        or native.get("original_prior_api_version") != 1
    ):
        raise ValueError("Chromobius native fork or original-prior API differs")
    if expected.adapter == CHROMOBIUS_STOCK or native.get("release_channel") == "pypi":
        source = pypi_native_source(package, version, binary)
        if source is None or native.get("source_commit") != source:
            raise ValueError("Native build differs from the pinned PyPI release")
    descriptor = record["descriptor"]
    dem_kind = expected.parameters.get(
        "input_dem", "decomposed" if expected.adapter == "pymatching" else "raw"
    )
    weight = descriptor["correction_weight"]
    expected_weight = (
        CHROMOBIUS_STOCK_WEIGHT
        if expected.adapter == CHROMOBIUS_STOCK
        else ("prior_log_odds_sum", *common.WEIGHT_MODELS[arm.reference.decoder])
    )
    if (
        descriptor["dem_kind"] != dem_kind
        or (weight["formula"], weight["variable_domain"], weight["probability_source"])
        != expected_weight
        or weight["log_base"] != "e"
        or not weight["model_hash"]
        or record["artifacts"].get("weight.json") != weight["model_hash"]
        or record["view"]["num_observables"] != common.WIDTH[family]
    ):
        raise ValueError("decoder preprocessing, observable count, or cost definition differs")


def _point_recipe(family, arm, manifest: dict) -> None:
    physical = manifest["physical_identity"]
    point = physical["point"]
    if (
        any(
            canonical_json(point.get(key)) != canonical_json(value)
            for key, value in arm.point.to_dict().items()
        )
        or physical["provenance"].get("source_commit") != common.PROVIDER_SOURCE[family]
        or point["memory_basis"] != "Z"
        or point["k"] != common.WIDTH[family]
        or any(observable["basis"] != "Z" for observable in point["observables"])
    ):
        raise ValueError("physical provider, parameters, or observable recipe differs")
    if family != "color_code" and (
        physical["artifacts"]["circuit.stim"] != arm.point.parameters["sha256"]
    ):
        raise ValueError("physical circuit differs from the pinned Relay artifact")


def _science(family, arm, snapshot, expected_model) -> dict:
    manifest, state = snapshot.manifest, snapshot.state
    record = state.record
    _point_recipe(family, arm, manifest)
    _case_recipe(family, arm, record)
    if state.policy.error_metric != LOGICAL_MISMATCH:
        raise ValueError("paper comparison requires endpoint logical-mismatch stopping")
    expected, plan = expected_model(arm.point.id)
    view = view_for_case(plan, arm.case)
    projection = plan.prepared.z_circuit if arm.case.mode == "z_only" else None
    expected_view = {
        "model_hash": view.model_hash,
        "num_detectors": view.num_detectors,
        "num_observables": view.num_observables,
        "color_coordinates": view.color_coordinates,
        "detector_map_sha256": content_digest(canonical_json(view.detector_map)),
        "raw_dem_sha256": content_digest(view.raw_dem.encode()),
        "decomposed_dem_sha256": (
            None if view.decomposed_dem is None else content_digest(view.decomposed_dem.encode())
        ),
        "projection_sha256": None if projection is None else content_digest(projection.encode()),
    }
    if (
        manifest["physical_point_id"] != expected.physical_point_id
        or manifest["sampling_identity"]["sample_model_hash"] != plan.prepared.sample_model_hash
        or any(record["view"][key] != value for key, value in expected_view.items())
    ):
        raise ValueError("strict sampling or selected detector/observable model differs")
    if arm.case.adapter == PAPER_RELAY:
        weight = json.loads(snapshot.read_case_artifact("weight.json"))
        dem_kind = record["descriptor"]["dem_kind"]
        dem_hash = record["view"][f"{dem_kind}_dem_sha256"]
        if (
            weight["relay_check_matrices_commit"] != common.RELAY_SOURCE
            or weight["dem_kind"] != dem_kind
            or weight["input_dem_sha256"] != dem_hash
            or weight["route"] != record["view"]["preprocessing_route"]
            or weight["representation"] != "relay_bp.paper_check_matrices.v1"
        ):
            raise ValueError("pinned Relay CheckMatrices route differs")
    if record["adapter"] == CHROMOBIUS_STOCK:
        weight = json.loads(snapshot.read_case_artifact("weight.json"))
        if weight["raw_dem_sha256"] != expected_view["raw_dem_sha256"]:
            raise ValueError("Chromobius native weight model differs from the raw detector model")
    return {
        "dataset": snapshot.row["dataset"],
        "dataset_id": snapshot.dataset_id,
        "manifest": manifest,
        "case": record,
        "progress_generation": snapshot.progress_generation,
        "progress_sha256": snapshot.progress_sha256,
        "policy": state.policy.to_dict(),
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
    configured = canonical_inventory(family, root, require_full_coverage=False)
    spec = canonical_spec(family, root)
    p_key = None if p is None else probability(p)
    wanted = {
        key: arm
        for key, arm in configured.items()
        if (distance is None or arm.reference.d == distance)
        and (p_key is None or arm.reference.p == p_key)
    }
    if not wanted:
        raise ValueError("No pinned reference arms match the requested conditions")

    point_by_id = {arm.point.id: arm.point for arm in wanted.values()}

    @lru_cache(maxsize=1)
    def expected_model(identity: str):
        prepared = prepare_point(point_by_id[identity], spec.cases)
        plan = PointPlan(prepared, spec.sampling, spec.cases, dataset_semantics=True)
        return build_point_identity(plan), plan

    lookup = {
        (key[0], key[1], key[2], arm.case.adapter, key[4]): arm for key, arm in wanted.items()
    }
    if family == "color_code":
        lookup.update(
            {(key[0], key[1], key[2], "chromobius", key[4]): arm for key, arm in wanted.items()}
        )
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
        key = row["distance"], row["rounds"], probability(row["p"]), row["adapter"], row["mode"]
        arm = lookup.get(key)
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
            provenance = _science(family, arm, snapshot, expected_model)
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
                f"{prior['manifest']['point_store_id']} and {row['point_store_id']}. "
                "Select a seed or full case ID."
            )
        matches[reference.reference_id] = (snapshot.state.counts, provenance)
        if not row["complete"]:
            incomplete.append(reference.reference_id)
    if incomplete and not allow_incomplete:
        raise ValueError(f"Incomplete selected cases {sorted(incomplete)}. Use --allow-incomplete.")
    if not matches and incompatible:
        raise ValueError(f"No compatible dataset cases matched the paper recipe: {incompatible}")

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
            "full_reference_cases": len(configured),
            "full_primary_reference_cases": sum(
                arm.reference.primary for arm in configured.values()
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


def _check_portable_arm(family: str, arm, record: dict) -> None:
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
    _point_recipe(family, arm, manifest)
    _case_recipe(family, arm, case)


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
    configured = {
        arm.reference.reference_id: arm
        for arm in canonical_inventory(family, root, require_full_coverage=False).values()
    }
    ids = metadata["reference_ids"]
    if len(set(ids)) != len(ids) or not ids or not set(ids) <= configured.keys():
        raise ValueError("Invalid pinned reference selection in dataset count export")
    published = [_published(configured[ident].reference, method) for ident in ids]
    tables = common._read_count_tables(directory, metadata["count_files_sha256"], _TABLES)
    arms = metadata["arms"]
    simulations, seen = [], set()
    for raw in tables["simulation_counts.csv"]:
        ident = raw["reference_id"]
        if ident not in ids or ident not in arms or ident in seen:
            raise ValueError(f"Unexpected or duplicate exported simulation arm {ident}")
        arm = configured[ident]
        provenance = arms[ident]
        _check_portable_arm(family, arm, provenance)
        counts = CaseCounts(
            int(raw["shots"]),
            int(raw["errors"]),
            int(raw["nonconverged"]) if raw["nonconverged"] else None,
            tuple(json.loads(raw["observable_errors"])),
            int(raw["mismatch_or_nonconverged"]) if raw["mismatch_or_nonconverged"] else None,
        )
        counts.validate(common.WIDTH[family], convergence=arm.case.adapter == PAPER_RELAY)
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
