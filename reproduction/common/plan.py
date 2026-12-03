"""Generate fixed-budget paper configs and the explicit PBS case inventory."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import yaml

from .references import FAMILIES, ROOT, Reference, load_reference, source_entries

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


def _decoders(family: str, records: list[Reference]) -> list[dict]:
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
        configs.append(config)
    return configs


def _recipe(root: Path, family: str, rows: list[Reference], kind: str) -> tuple[dict, dict]:
    row = rows[0]
    if len({(r.d, r.p, r.rounds, r.shots) for r in rows}) != 1:
        raise ValueError("Only equal-budget arms at one physical point can share a config")
    pilot = kind == "pilot"
    extended = kind == "extended"
    filename = "pilot" if pilot else f"d{row.d}_p{row.p.replace('.', 'p')}"
    subdir = "extended/" if extended else ""
    experiment_id = f"{family}_pilot" if pilot else f"{family}_{kind}_{filename}"
    budget = PILOT_SHOTS if pilot else row.shots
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
    out = []
    for family in ("color_code",) if extended else FAMILIES:
        refs = load_reference(family, root)
        if not extended:
            d, p = PILOT_POINTS[family]
            pilot = [row for row in refs if (row.d, row.p) == (d, p)]
            out.append(_recipe(root, family, pilot, "pilot"))
        for group in _groups([row for row in refs if row.primary != extended]):
            out.append(_recipe(root, family, group, "extended" if extended else "production"))
    return out


def inspect_case(config: Path, max_decoder_rows: int | None, root: Path = ROOT) -> dict:
    """Check a single shipped plan entry against an optional submission budget."""
    path = config.resolve()
    for item, expected in build_plan(root, extended=path.parent.name == "extended"):
        if path != (root / item["config"]).resolve():
            continue
        if yaml.safe_load(path.read_text(encoding="utf-8")) != expected:
            raise ValueError(f"Configuration differs from the published plan: {path}")
        if max_decoder_rows is not None and not 0 < item["decoder_rows"] <= max_decoder_rows:
            raise ValueError(
                f"{item['decoder_rows']} decoder rows exceed the selected budget of {max_decoder_rows}"
            )
        return item
    raise ValueError(f"Configuration is outside the paper plan: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--extended", action="store_true", help="Materialize the optional 105 color cases"
    )
    action.add_argument("--inspect", type=Path, help="Validate and print one planned YAML")
    parser.add_argument(
        "--max-decoder-rows", type=int, help="Apply an explicit budget with --inspect"
    )
    args = parser.parse_args()
    if args.inspect is not None:
        try:
            print(json.dumps(inspect_case(args.inspect, args.max_decoder_rows), indent=2))
        except (OSError, ValueError) as error:
            parser.error(str(error))
        return
    if args.max_decoder_rows is not None:
        parser.error("--max-decoder-rows requires --inspect")
    generated = build_plan(extended=args.extended)
    for plan, config in generated:
        path = ROOT / plan["config"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    filename = "extended_color_plan.json" if args.extended else "plan.json"
    (ROOT / filename).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "execution": "explicit_selection_only",
                "experiments": [plan for plan, _ in generated],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Generated {len(generated)} explicit configurations")


if __name__ == "__main__":
    main()
