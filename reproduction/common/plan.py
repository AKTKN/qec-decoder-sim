"""Inspect the canonical dataset sweeps and their pinned reference inventories."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

import yaml

from qec_decoder_sim.benchmark.config import (
    CHROMOBIUS_STOCK,
    COLOR_PROVIDER,
    PAPER_PROVIDER,
    CircuitSpec,
    DecoderCase,
    _cases,
)
from qec_decoder_sim.benchmark.dataset.config import DatasetSpec

from .references import FAMILIES, ROOT, Reference, load_reference, probability, source_entries

SEED = 20261203
PILOT_SHOTS = 256
PILOT_CPUS = 8
PRODUCTION_CPUS = 96
METRIC = "sinter_piece_error_per_round"
PILOT_POINTS = {
    "surface_code": (11, "0.005"),
    "color_code": (3, "0.003"),
    "bb_code": (12, "0.005"),
}
CANONICAL_CONFIGS = {
    "surface_code": Path("surface_code/configs/relay_surface.yaml"),
    "color_code": Path("color_code/configs/chromobius.yaml"),
    "bb_code": Path("bb_code/configs/relay_bb144.yaml"),
}
ReferenceKey = tuple[int, int, str, str, str]


@dataclass(frozen=True, slots=True)
class CanonicalArm:
    reference: Reference
    point: CircuitSpec
    case: DecoderCase


def canonical_config(family: str, root: Path = ROOT) -> Path:
    """Return the repository YAML for a paper reproduction family."""
    try:
        return root / CANONICAL_CONFIGS[family]
    except KeyError as error:
        raise ValueError(f"Unknown reproduction family {family!r}") from error


def canonical_spec(family: str, root: Path = ROOT) -> DatasetSpec:
    """Resolve the scientific sweep without compiling native decoder models."""
    return DatasetSpec.from_yaml(canonical_config(family, root))


def canonical_inventory(
    family: str, root: Path = ROOT, *, require_full_coverage: bool = True
) -> dict[ReferenceKey, CanonicalArm]:
    """Match the configured science arms to uniquely identified reference observations."""
    return _canonical_inventory(
        family, canonical_spec(family, root), root, require_full_coverage=require_full_coverage
    )


def _circuit(family: str, record: Reference, root: Path, extended: bool) -> dict:
    if family == "color_code":
        return {
            "provider": "builtin.superdense_color_memory",
            "provider_version": 1,
            "parameters": {
                "distances": [record.d],
                "p_values": [float(record.p)],
                "rounds": record.rounds,
                "memory_basis": "Z",
                "convert_to_cz": False,
                "noise_profile": "chromobius.uniform_depolarizing.v1",
            },
        }
    source = root / family / "reference/sources.json"
    (asset,) = [
        entry
        for entry in source_entries(source)
        if entry.get("role") == "circuit" and entry["p"] == record.p
    ]
    parent = "../.." if extended else ".."
    return {
        "provider": "builtin.relay_paper_memory",
        "provider_version": 1,
        "parameters": {
            "family": "surface" if family == "surface_code" else "bb144",
            "rounds": record.rounds,
            "p": float(record.p),
            "sha256": asset["sha256"],
            "path": f"{parent}/reference/{asset['path']}",
            "memory_basis": "Z",
            "noise_profile": "relay.uniform_circuit.v1",
        },
    }


def _decoders(
    family: str, records: list[Reference], *, stock_chromobius: bool = False
) -> list[dict]:
    by_decoder = defaultdict(list)
    for record in sorted(records, key=lambda row: (row.decoder, row.view)):
        by_decoder[record.decoder].append(record)
    configs = []
    for decoder, rows in by_decoder.items():
        config = {"id": decoder, "adapter": decoder, "views": [row.view for row in rows]}
        if decoder == "relay_bp":
            config["adapter"] = "paper_relay_check_matrices"
            parameters = [json.loads(row.metadata_json)["decoder_params"] for row in rows]
            if any(item != parameters[0] for item in parameters):
                raise ValueError(f"Distinct native parameters cannot share this arm group {rows}")
            config["parameters"] = {"input_dem": "raw", **parameters[0]}
            if family == "surface_code" and "z_only" in config["views"]:
                config["mode_overrides"] = {"z_only": {"input_dem": "decomposed"}}
        elif decoder == "pymatching":
            config["parameters"] = {"enable_correlations": False}
        elif decoder == "chromobius" and stock_chromobius:
            config["adapter"] = CHROMOBIUS_STOCK
        configs.append(config)
    return configs


def _reference_point(family: str, reference: Reference, root: Path) -> CircuitSpec:
    recipe = _circuit(family, reference, root, extended=False)
    parameters = recipe["parameters"].copy()
    artifact = None
    if family == "color_code":
        (parameters["distance"],) = parameters.pop("distances")
        (parameters["p"],) = parameters.pop("p_values")
    else:
        artifact = (root / family / "configs" / parameters.pop("path")).resolve()
    return CircuitSpec(recipe["provider"], parameters, recipe["provider_version"], artifact)


def _canonical_inventory(
    family: str, spec: DatasetSpec, root: Path, *, require_full_coverage: bool = True
) -> dict[ReferenceKey, CanonicalArm]:
    references = {row.key: row for row in load_reference(family, root)}
    physical = defaultdict(list)
    for row in references.values():
        physical[row.key[:3]].append(row)
    configured = {}
    provider = COLOR_PROVIDER if family == "color_code" else PAPER_PROVIDER
    for point in spec.points:
        if not isinstance(point, CircuitSpec) or point.provider != provider:
            raise ValueError(f"Unexpected circuit provider in {family} canonical sweep")
        condition = point.distance, point.rounds, probability(point.p)
        source_rows = physical.get(condition)
        if source_rows is not None:
            if point != _reference_point(family, source_rows[0], root):
                raise ValueError(
                    f"Canonical point differs from the pinned {family} recipe at {condition}"
                )
            expected_cases = {
                (case.decoder, case.mode): case
                for case in _cases(_decoders(family, source_rows, stock_chromobius=True), None)
            }
        else:
            expected_cases = {}
        for case in spec.cases:
            key = (*condition, case.decoder, case.mode)
            if key in configured:
                raise ValueError(f"Duplicate canonical {family} arm {key}")
            expected = expected_cases.get((case.decoder, case.mode))
            if expected is not None and case != expected:
                raise ValueError(
                    f"Canonical decoder differs from the pinned {family} recipe at {key}"
                )
            configured[key] = point, case
    missing = sorted(references.keys() - configured.keys())
    unexpected = sorted(configured.keys() - references.keys())
    if (missing and require_full_coverage) or unexpected:
        raise ValueError(
            f"Canonical {family} coverage has missing arms {missing} and unexpected arms {unexpected}"
        )
    return {
        key: CanonicalArm(row, *configured[key])
        for key, row in references.items()
        if key in configured
    }


def _legacy_recipe(
    root: Path, family: str, rows: list[Reference], kind: str, budget: int
) -> tuple[dict, dict]:
    row = rows[0]
    if len({(r.d, r.p, r.rounds) for r in rows}) != 1:
        raise ValueError("A historical config describes one physical point")
    pilot = kind == "pilot"
    extended = kind == "extended"
    filename = "pilot" if pilot else f"d{row.d}_p{row.p.replace('.', 'p')}"
    subdir = "extended/" if extended else ""
    experiment_id = f"{family}_pilot" if pilot else f"{family}_{kind}_{filename}"
    output = f"outputs/{experiment_id}"
    config = {
        "schema_version": 2,
        "experiment": {"name": experiment_id, "circuit": _circuit(family, row, root, extended)},
        "sampling": {"backend": "dem", "shots_per_point": budget, "root_seed": SEED},
        "decoders": _decoders(family, rows),
        "execution": {"cpus": PILOT_CPUS if pilot else PRODUCTION_CPUS, "memory_limit": "auto"},
        "storage": {
            "path": f"{'../..' if extended else '..'}/{output}",
            "format": "parquet",
            "scratch_directory": "auto",
            "checkpoint_interval": "10s" if pilot else "5m",
            "compaction": "auto",
            "save_detectors": False,
        },
        "analysis": {"metric": METRIC, "confidence_level": 0.95, "interval": "clopper_pearson"},
    }
    path = f"{family}/configs/{subdir}{filename}.yaml"
    arm_rows = budget * len(rows)
    plan = {
        "experiment_id": experiment_id,
        "family": family,
        "kind": kind,
        "config": path,
        "output": f"{family}/{output}",
        "distance": row.d,
        "rounds": row.rounds,
        "p": row.p,
        "physical_shots": budget,
        "decoder_rows": arm_rows,
        "cpu_budget": config["execution"]["cpus"],
        "pbs_walltime_hours": 24,
        "storage_planning_bytes": arm_rows * 256 + 128 * 1024**2,
        "cases": [
            {
                "reference_id": r.reference_id,
                "case_id": f"{r.decoder}:{r.view}",
                "published_shots": r.shots,
                "published_errors": r.errors,
                "published_discards": r.discards,
                "fixed_shots": budget,
            }
            for r in rows
        ],
    }
    return plan, config


def _groups(rows: list[Reference]) -> list[list[Reference]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.d, Decimal(row.p), row.rounds, row.shots].append(row)
    groups = list(grouped.values())
    physical = [(group[0].d, group[0].p) for group in groups]
    if len(physical) != len(set(physical)):
        raise ValueError("Pinned plan unexpectedly contains unequal budgets at one physical point")
    return groups


def build_plan(root: Path = ROOT, *, extended: bool = False) -> list[tuple[dict, dict]]:
    """Recreate the historical fixed-budget fixtures for compatibility audits."""
    out = []
    for family in ("color_code",) if extended else FAMILIES:
        refs = load_reference(family, root)
        if not extended:
            d, p = PILOT_POINTS[family]
            pilot = [row for row in refs if (row.d, row.p) == (d, p)]
            out.append(_legacy_recipe(root, family, pilot, "pilot", PILOT_SHOTS))
        for group in _groups([row for row in refs if row.primary != extended]):
            kind = "extended" if extended else "production"
            out.append(_legacy_recipe(root, family, group, kind, group[0].shots))
    return out


def _canonical_summary(family: str, root: Path) -> dict:
    spec = canonical_spec(family, root)
    inventory = _canonical_inventory(family, spec, root)
    return {
        "family": family,
        "schema_version": spec.schema_version,
        "config": CANONICAL_CONFIGS[family].as_posix(),
        "dataset": spec.name,
        "output": str(spec.storage.path),
        "points": len(spec.points),
        "cases_per_point": len(spec.cases),
        "reference_arms": len(inventory),
        "primary_reference_arms": sum(arm.reference.primary for arm in inventory.values()),
        "policy": spec.policy.to_dict(),
        "max_decoder_rows": len(inventory) * spec.policy.max_shots,
    }


def _inspect_legacy(path: Path, root: Path) -> dict:
    inventories = [root / "plan.json"]
    extended = root / "extended_color_plan.json"
    if extended.is_file():
        inventories.append(extended)
    for inventory in inventories:
        data = json.loads(inventory.read_text(encoding="utf-8"))
        if data["schema_version"] != 1 or data["execution"] != "explicit_selection_only":
            raise ValueError(f"Unsupported historical reproduction plan {inventory}")
        for item in data["experiments"]:
            if path != (root / item["config"]).resolve():
                continue
            refs = {row.reference_id: row for row in load_reference(item["family"], root)}
            try:
                arms = [refs[arm["reference_id"]] for arm in item["cases"]]
            except KeyError as error:
                raise ValueError(
                    f"Unknown source observation in historical plan {inventory}"
                ) from error
            expected, recipe = _legacy_recipe(
                root, item["family"], arms, item["kind"], item["physical_shots"]
            )
            if item != expected or yaml.safe_load(path.read_text(encoding="utf-8")) != recipe:
                raise ValueError(f"Configuration differs from the published plan: {path}")
            return item
    raise ValueError(f"Configuration is outside the paper plan: {path}")


def inspect_case(config: Path, max_decoder_rows: int | None, root: Path = ROOT) -> dict:
    """Inspect a known config against an optional conservative decoder-row limit."""
    path = config.resolve()
    for family in CANONICAL_CONFIGS:
        if path == canonical_config(family, root).resolve():
            item = _canonical_summary(family, root)
            rows = item["max_decoder_rows"]
            break
    else:
        item = _inspect_legacy(path, root)
        rows = item["decoder_rows"]
    if max_decoder_rows is not None and not 0 < rows <= max_decoder_rows:
        raise ValueError(f"{rows} decoder rows exceed the selected budget of {max_decoder_rows}")
    return item


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--extended",
        action="store_true",
        help="List the 105 additional color reference observations",
    )
    action.add_argument(
        "--inspect", type=Path, help="Validate and print the inventory for one YAML"
    )
    action.add_argument("--family", choices=FAMILIES, help="Show one canonical paper family")
    parser.add_argument(
        "--max-decoder-rows", type=int, help="Apply an explicit budget with --inspect"
    )
    args = parser.parse_args(argv)
    if args.inspect is None and args.max_decoder_rows is not None:
        parser.error("--max-decoder-rows requires --inspect")
    try:
        if args.inspect is not None:
            result = inspect_case(args.inspect, args.max_decoder_rows)
        elif args.extended:
            result = [asdict(row) for row in load_reference("color_code") if not row.primary]
        else:
            families = (args.family,) if args.family is not None else FAMILIES
            result = [_canonical_summary(family, ROOT) for family in families]
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
