"""Command line entry point for the benchmark platform."""

from __future__ import annotations

import argparse
import json
import os
import signal
from dataclasses import replace

from .api import preflight, run
from .config import ExperimentSpec
from .runtime.scratch import pbs_scratch


def _cpu_count(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("CPU budget must be positive")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qec-benchmark")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("run", "Start or resume a YAML experiment"),
        ("preflight", "Check the installed decoder models, allocation and expected output"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("config")
        command.add_argument("--cpus", type=_cpu_count)
        command.add_argument("--revision", help="Source revision to record in provenance")
    args = parser.parse_args(argv)
    spec = ExperimentSpec.from_yaml(args.config)
    if args.cpus is not None:
        spec = replace(spec, execution=replace(spec.execution, cpus=args.cpus))
    if args.command == "preflight":
        with pbs_scratch(spec, os.environ) as resolved:
            print(json.dumps(preflight(resolved, revision=args.revision), sort_keys=True))
        return 0

    interrupted = False

    def request_stop(signum, frame):
        nonlocal interrupted
        interrupted = True

    def progress(event):
        if event["event"] in {
            "preflight",
            "run_start",
            "point_start",
            "point_end",
            "run_checkpointed",
        }:
            print(json.dumps(event, sort_keys=True), flush=True)

    original = {kind: signal.signal(kind, request_stop) for kind in (signal.SIGINT, signal.SIGTERM)}
    try:
        with pbs_scratch(spec, os.environ) as resolved:
            result = run(
                resolved,
                revision=args.revision,
                on_progress=progress,
                stop_requested=lambda: interrupted,
            )
    finally:
        for kind, handler in original.items():
            signal.signal(kind, handler)
    summary = result.summary
    print(
        json.dumps(
            {
                "path": str(result.path),
                "complete": summary["complete"],
                "decoder_rows": summary["decoder_rows"],
                "run_id": summary["run_id"],
            },
            sort_keys=True,
        ),
        flush=True,
    )
    return 0 if summary["complete"] else 130


if __name__ == "__main__":
    raise SystemExit(main())
