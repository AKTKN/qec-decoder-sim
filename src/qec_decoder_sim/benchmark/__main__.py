"""Command line entry point for benchmark runs and committed datasets."""

from __future__ import annotations

import argparse
import json
import os
import signal
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .api import preflight, run
from .config import ExperimentSpec, _bytes
from .dataset.config import DatasetSpec, _point_probability, load_config_yaml
from .dataset.policy import LoggingSpec
from .runtime.scratch import pbs_scratch

_SELECTION = ("distances", "p_values", "decoders", "modes", "constructions")
_POLICY_FIELDS = ("max_shots", "max_errors", "target_relative_ci_half_width")
_FILTERS = (
    "distance",
    "p",
    "rounds",
    "provider",
    "construction",
    "decoder",
    "adapter",
    "mode",
    "seed",
    "physical_point_id",
    "point_store_id",
    "sample_set_id",
    "decoder_case_id",
)


def _positive_count(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return value


def _seed(raw: str) -> int:
    value = int(raw)
    if not 0 <= value < 2**64:
        raise argparse.ArgumentTypeError("Expected an unsigned 64-bit seed")
    return value


def _max_errors(raw: str) -> int | None:
    return None if raw == "none" else _positive_count(raw)


def _target_precision(raw: str) -> float | None:
    if raw == "none":
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("Expected relative precision in (0, 1] or none") from error
    if not value.is_finite() or not 0 < float(value) <= 1 or value > 1:
        raise argparse.ArgumentTypeError("Expected relative precision in (0, 1] or none")
    return float(value)


def _probability(raw: str) -> float:
    try:
        return _point_probability(raw, "--p")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _memory_limit(raw: str) -> int | None:
    if raw == "auto":
        return None
    try:
        return _bytes(int(raw) if raw.isascii() and raw.isdecimal() else raw, "--memory-limit")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _run_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("config")
    command.add_argument("--cpus", type=_positive_count)
    command.add_argument("--revision", help="Source revision to record in provenance")
    command.add_argument(
        "--distance", dest="distances", action="append", type=_positive_count, help="Repeatable"
    )
    command.add_argument(
        "--p", dest="p_values", action="append", type=_probability, help="Repeatable"
    )
    command.add_argument("--construction", dest="constructions", action="append", help="Repeatable")
    command.add_argument(
        "--decoder", dest="decoders", action="append", help="Repeatable case label"
    )
    command.add_argument("--mode", dest="modes", action="append", help="Repeatable detector view")
    command.add_argument("--max-shots", type=_positive_count, default=argparse.SUPPRESS)
    command.add_argument(
        "--max-errors",
        type=_max_errors,
        default=argparse.SUPPRESS,
        help="Override the stopping threshold or pass none to disable it",
    )
    command.add_argument(
        "--target-relative-ci-half-width",
        type=_target_precision,
        default=argparse.SUPPRESS,
        help="Override the relative Wilson half-width target or pass none to disable it",
    )
    command.add_argument(
        "--memory-limit",
        type=_memory_limit,
        default=argparse.SUPPRESS,
        help="Execution memory as bytes, a size such as 8GiB, or auto",
    )
    command.add_argument("--log-level", choices=("off", "summary", "debug"))


def _reader_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("dataset")
    types = {
        "distance": _positive_count,
        "p": _probability,
        "rounds": _positive_count,
        "seed": _seed,
    }
    for name in _FILTERS:
        command.add_argument("--" + name.replace("_", "-"), type=types.get(name, str))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qec-benchmark")
    commands = parser.add_subparsers(dest="command", required=True)
    _run_options(commands.add_parser("run", help="Start or resume a YAML experiment"))
    _run_options(
        commands.add_parser("preflight", help="Check selected models, allocation and output")
    )
    summary = commands.add_parser("summarize", help="Read committed dataset counts")
    _reader_options(summary)
    summary.add_argument(
        "--output", type=Path, help="Atomically export a .csv or .parquet snapshot"
    )
    verify = commands.add_parser(
        "verify", help="Check dataset integrity and recount committed rows"
    )
    _reader_options(verify)
    verify.add_argument("--rows-per-batch", type=_positive_count, default=4096)
    return parser


def _configured_run(args: argparse.Namespace) -> tuple[ExperimentSpec | DatasetSpec, dict]:
    config = Path(args.config).resolve()
    contents = load_config_yaml(config)
    version = contents.get("schema_version") if isinstance(contents, Mapping) else None
    spec_class = DatasetSpec if type(version) is int and version == 3 else ExperimentSpec
    spec = spec_class.from_mapping(contents, base_dir=config.parent)
    changes = {name: getattr(args, name) for name in _POLICY_FIELDS if hasattr(args, name)}
    selection = {
        name: getattr(args, name) for name in _SELECTION if getattr(args, name) is not None
    }
    if not isinstance(spec, DatasetSpec) and (selection or changes):
        raise ValueError("Sweep selectors and adaptive policy overrides require schema_version 3")
    if changes:
        selection["policy"] = replace(spec.policy, **changes)
    execution = spec.execution
    if args.cpus is not None:
        execution = replace(execution, cpus=args.cpus)
    if hasattr(args, "memory_limit"):
        execution = replace(execution, memory_limit=args.memory_limit)
    logging = spec.logging
    if args.log_level is not None:
        logging = replace(logging or LoggingSpec(), level=args.log_level)
    return replace(spec, execution=execution, logging=logging), selection


def _show(record: dict) -> None:
    print(json.dumps(record, allow_nan=False, sort_keys=True), flush=True)


def _run_command(spec, selection: dict, args: argparse.Namespace) -> int:
    if isinstance(spec, DatasetSpec):
        from .dataset.runner import preflight_dataset, run_dataset

        check, execute = preflight_dataset, run_dataset
    else:
        check, execute = preflight, run
    options = {"revision": args.revision, **selection}
    if args.command == "preflight":
        with pbs_scratch(spec, os.environ) as resolved:
            _show(check(resolved, **options))
        return 0

    interrupted = False

    def request_stop(signum, frame):
        nonlocal interrupted
        interrupted = True

    original = {kind: signal.signal(kind, request_stop) for kind in (signal.SIGINT, signal.SIGTERM)}
    try:
        with pbs_scratch(spec, os.environ) as resolved:
            result = execute(
                resolved, on_summary=_show, stop_requested=lambda: interrupted, **options
            )
    finally:
        for kind, handler in original.items():
            signal.signal(kind, handler)
    if isinstance(spec, DatasetSpec):
        complete = result.complete
        interrupted = interrupted or result.interrupted
        _show(
            {
                "path": str(result.path),
                "dataset_id": result.dataset_id,
                "complete": complete,
                "interrupted": interrupted,
                "decoder_rows": result.decoder_rows,
                "configured_points": result.configured_points,
                "selected_points": result.selected_points,
                "configured_cases_per_point": result.configured_cases_per_point,
                "selected_cases_per_point": result.selected_cases_per_point,
                "completed_points": sum(point.complete for point in result.points),
            }
        )
    else:
        summary = result.summary
        complete = summary["complete"]
        _show(
            {
                "path": str(result.path),
                "complete": complete,
                "decoder_rows": summary["decoder_rows"],
                "run_id": summary["run_id"],
            }
        )
    return 130 if interrupted or not complete else 0


def _read_command(args: argparse.Namespace) -> int:
    from .dataset.reader import open_dataset

    dataset = open_dataset(args.dataset)
    filters = {name: getattr(args, name) for name in _FILTERS if getattr(args, name) is not None}
    if args.command == "verify":
        table = dataset.verify(rows_per_batch=args.rows_per_batch, **filters)
        _show(
            {
                "path": str(dataset.path),
                "verified_cases": table.num_rows,
                "decoder_rows": sum(table.column("shots").to_pylist()),
            }
        )
    elif args.output is not None:
        output = dataset.export_summary(args.output, **filters)
        _show({"path": str(dataset.path), "output": str(output)})
    else:
        table = dataset.summary(**filters)
        _show(
            {"path": str(dataset.path), "matched_cases": table.num_rows, "cases": table.to_pylist()}
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command in ("summarize", "verify"):
            return _read_command(args)
        spec, selection = _configured_run(args)
        return _run_command(spec, selection, args)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"qec-benchmark: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
