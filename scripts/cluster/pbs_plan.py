"""Publish the existing PBS renderer's argv for a shell-only login node."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish_plan(plan: Path, inputs: Path, lock: Path, runtime: Path) -> None:
    directory = plan.parent
    inventory = json.loads(plan.read_bytes())
    if (
        Path(inventory["lock"]) != lock
        or Path(inventory["runtime"]) != runtime
        or digest(lock) != inventory["lock_sha256"]
        or digest(runtime) != inventory["runtime_sha256"]
    ):
        raise ValueError("Rendered PBS plan names a different lock or runtime")
    paths = [plan, lock, lock.parent / "plan.json", lock.parent / "implementations.json"]
    shards = []
    for job in inventory["jobs"]:
        shard = job["point_store_id"]
        script = directory / f"{shard}.pbs"
        argv = job["argv"]
        if (
            not re.fullmatch(r"[0-9a-f]{64}", shard)
            or shard in shards
            or Path(job["script"]) != script
            or digest(script) != job["script_sha256"]
            or argv[0] != "qsub"
            or argv[-1] != str(script)
            or any("\n" in value or "\r" in value for value in argv)
        ):
            raise ValueError("Rendered PBS job cannot be represented by the shell launcher")
        argv_path = directory / f"{shard}.argv"
        argv_path.write_text("".join(f"{value}\n" for value in argv), encoding="utf-8")
        shards.append(shard)
        paths.extend((script, argv_path))
    if not shards:
        raise ValueError("Rendered PBS plan has no jobs")
    index = directory / "shards.txt"
    index.write_text("".join(f"{shard}\n" for shard in shards), encoding="utf-8")
    paths.append(index)
    inputs_bytes = inputs.read_bytes()
    subprocess.run(["sha256sum", "--check", "--strict", "--quiet", str(inputs)], check=True)
    temporary = directory / ".ready.tmp"
    temporary.write_bytes(
        inputs_bytes + subprocess.check_output(["sha256sum", "--", *map(str, paths)])
    )
    subprocess.run(["sha256sum", "--check", "--strict", "--quiet", str(temporary)], check=True)
    temporary.replace(directory / "ready.sha256")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("files", nargs="*", type=Path)
    options = parser.parse_args()
    if options.dataset is not None and not options.files:
        from qec_decoder_sim.campaign import load_runtime_profile

        print(load_runtime_profile(options.dataset).storage.path)
    elif options.dataset is None and len(options.files) == 4:
        publish_plan(*(file.resolve() for file in options.files))
    else:
        parser.error("supply PLAN INPUTS LOCK RUNTIME or --dataset RUNTIME")


if __name__ == "__main__":
    main()
