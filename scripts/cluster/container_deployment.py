#!/usr/bin/env python3
"""Record, verify, or run the simulator from its container venv."""

import argparse
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from qec_decoder_sim.benchmark import __main__ as benchmark
from qec_decoder_sim.benchmark.deployment import _RECEIPT, record, verify


def run(checkout: Path, prefix: Path, cpus: int, memory: int, command: list[str]) -> int:
    parser = benchmark._parser()
    args = parser.parse_args(["run", *command])
    if not args.config or args.runtime is not None or args.shard is not None:
        raise ValueError("Use a legacy experiment YAML with the checkout-verified runner")
    spec, selection = benchmark._configured_run(args)
    execution = replace(
        spec.execution,
        cpus=spec.execution.cpus or cpus,
        memory_limit=spec.execution.memory_limit or memory,
    )
    if execution.cpus > cpus or execution.memory_limit > memory:
        raise ValueError(
            f"Runtime requests {execution.cpus} CPUs/{execution.memory_limit} bytes, "
            f"but PBS allocated {cpus} CPUs/{memory} bytes"
        )

    args.revision = verify(checkout, prefix)
    receipt = json.loads((prefix / _RECEIPT).read_text(encoding="utf-8"))
    print(
        json.dumps(
            {
                "checkout_revision": args.revision,
                "built_revision": receipt["built_revision"],
                "installed": receipt["installed"],
            },
            sort_keys=True,
        ),
        file=sys.stderr,
    )
    return benchmark._run_command(replace(spec, execution=execution), selection, args)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("record", "verify", "run"):
        command = commands.add_parser(name)
        command.add_argument("--checkout", type=Path, required=True)
        if name == "record":
            command.add_argument("--wheel", type=Path, required=True)
        if name == "run":
            command.add_argument("--cpus", type=benchmark._positive_count, required=True)
            command.add_argument("--memory-bytes", type=benchmark._positive_count, required=True)
            command.add_argument("run_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    prefix = Path(sys.prefix).resolve()
    if (
        sys.version_info[:2] != (3, 12)
        or sys.prefix == sys.base_prefix
        or not (prefix / "pyvenv.cfg").is_file()
    ):
        parser.exit(1, "cluster deployment requires the container Python 3.12 venv\n")
    checkout = args.checkout.resolve()
    try:
        if args.action == "record":
            print(json.dumps(record(checkout, prefix, args.wheel), sort_keys=True))
        elif args.action == "verify":
            print(verify(checkout, prefix))
        else:
            run_args = args.run_args
            if run_args and run_args[0] == "--":
                run_args = run_args[1:]
            return run(checkout, prefix, args.cpus, args.memory_bytes, run_args)
    except (ValueError, RuntimeError, ImportError, OSError, TypeError, KeyError,
            subprocess.CalledProcessError) as ex:
        parser.exit(1, f"cluster deployment: {ex}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
