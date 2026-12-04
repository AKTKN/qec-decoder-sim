"""Render, verify, and submit single-node jobs for prepared point shards."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from ..benchmark.dataset.identity import canonical_json, content_digest, file_digest
from ..benchmark.dataset.repository import _read_object, _write_once
from ..benchmark.storage.coordinator import atomic_write
from .execution import _selected
from .lock import ResolvedCampaign
from .spec import RuntimeProfile

_JOB_ID = re.compile(r"[0-9]+(?:\.[A-Za-z0-9_.-]+)?")
_THREAD_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "BLIS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "RAYON_NUM_THREADS",
)


def verify_installation(path: Path) -> None:
    """Check the Python ABI and declared installed distribution file digests."""
    manifest = _read_object(Path(path))
    if (
        manifest.get("schema_version") != 1
        or manifest.get("python_abi") != sys.implementation.cache_tag
    ):
        raise ValueError("Deployment receipt is incompatible with this Python ABI")
    for name, record in manifest["distributions"].items():
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError as error:
            raise ValueError(f"Install {name} from the deployment wheelhouse") from error
        if distribution.version != record["version"]:
            raise ValueError(f"{name} version does not match the installed deployment receipt")
        inventory = {str(member): member for member in distribution.files or ()}
        for filename, digest in record["files"].items():
            if (
                filename not in inventory
                or file_digest(distribution.locate_file(inventory[filename])) != digest
            ):
                raise ValueError(f"Installed deployment file differs: {name}/{filename}")


def render_job(
    plan: ResolvedCampaign, runtime: RuntimeProfile, shard: str, *, max_shots: int | None = None
) -> str:
    """Render a complete shell program using the installed CLI and explicit paths."""
    scheduler = runtime.scheduler
    if scheduler.kind != "pbs":
        raise ValueError("submit requires a scheduler.kind: pbs profile")
    _selected(plan, shard)
    environment = scheduler.environment
    if environment.kind == "conda":
        command = [
            str(environment.executable or "conda"),
            "run",
            "--no-capture-output",
            "-n",
            environment.name,
            "python",
        ]
    else:
        command = [str(environment.executable)]
    command.extend(
        [
            "-I",
            "-m",
            "qec_decoder_sim.benchmark",
            "run",
            "--lock",
            str(plan.path),
            "--runtime",
            str(runtime.path),
            "--shard",
            shard,
            "--expected-lock-sha256",
            plan.sha256,
            "--expected-runtime-sha256",
            file_digest(runtime.path),
        ]
    )
    if max_shots is not None:
        command.extend(["--max-shots", str(max_shots)])
    lines = [
        "#!/bin/sh",
        f"#PBS -N qec-{shard[:10]}",
        f"#PBS -l select=1:ncpus={scheduler.cpus_per_node}:mem={scheduler.memory}",
        f"#PBS -l walltime={scheduler.walltime}",
    ]
    if scheduler.queue is not None:
        lines.append(f"#PBS -q {scheduler.queue}")
    lines += [
        "set -eu",
        "unset PYTHONPATH",
        "export PYTHONNOUSERSITE=1",
        *[f"export {name}=1" for name in _THREAD_VARS],
        f"exec {shlex.join(command)}",
        "",
    ]
    return "\n".join(lines)


def submit_campaign(
    plan: ResolvedCampaign,
    *,
    runtime: RuntimeProfile,
    output: str | Path | None = None,
    shard: str | None = None,
    dry_run: bool = False,
    max_shots: int | None = None,
    attempt: int = 1,
) -> dict:
    """Materialize a shard inventory and optionally submit each script exactly once per attempt."""
    if type(attempt) is not int or attempt <= 0:
        raise ValueError("PBS submission attempt must be a positive integer")
    if runtime.scheduler.kind != "pbs":
        raise ValueError("submit requires a PBS runtime profile")
    selections = _selected(plan, shard)
    runtime_sha = file_digest(runtime.path)
    profile = {
        "lock_sha256": plan.sha256,
        "runtime_sha256": runtime_sha,
        "max_shots": max_shots,
        "attempt": attempt,
        "shards": [point["point_store_id"] for point in selections],
    }
    token = content_digest(canonical_json(profile))
    directory = (
        Path(output).resolve()
        if output is not None
        else (runtime.storage.path.parent / "pbs-jobs" / token[:16])
    )
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    for point in selections:
        ident = point["point_store_id"]
        script = directory / f"{ident}.pbs"
        _write_once(script, render_job(plan, runtime, ident, max_shots=max_shots).encode())
        script.chmod(0o755)
        argv = [
            "qsub",
            "-o",
            str(directory / f"{ident}.out"),
            "-e",
            str(directory / f"{ident}.err"),
            str(script),
        ]
        records.append(
            {
                "point_store_id": ident,
                "case_ids": [case["record"]["decoder_case_id"] for case in point["cases"]],
                "script": str(script),
                "script_sha256": file_digest(script),
                "argv": argv,
            }
        )
    inventory = {
        "schema_version": 1,
        **profile,
        "lock": str(plan.path),
        "runtime": str(runtime.path),
        "jobs": records,
    }
    _write_once(directory / "job-plan.json", canonical_json(inventory))
    if not dry_run:
        for record in records:
            record["job_id"] = _submit_once(directory, record, profile)
    return {"path": str(directory), "dry_run": dry_run, **inventory}


def _submit_once(directory: Path, record: dict, profile: dict) -> str:
    path = directory / f"{record['point_store_id']}.submission.json"
    initial = {
        "schema_version": 1,
        "state": "submitting",
        "point_store_id": record["point_store_id"],
        "script_sha256": record["script_sha256"],
        "request": profile,
    }
    try:
        file = path.open("xb")
    except FileExistsError:
        prior = _read_object(path)
        if prior.get("request") != profile or prior.get("script_sha256") != record["script_sha256"]:
            raise ValueError(f"Existing PBS receipt belongs to a different request: {path}")
        if prior.get("state") == "submitted":
            return prior["job_id"]
        raise RuntimeError(f"Check scheduler state for the existing submission receipt {path}")
    with file:
        file.write(canonical_json(initial))
        file.flush()
        os.fsync(file.fileno())
    try:
        process = subprocess.run(
            record["argv"], capture_output=True, text=True, timeout=30, check=False
        )
        job = process.stdout.strip()
        if process.returncode != 0 or not _JOB_ID.fullmatch(job):
            raise RuntimeError(
                f"qsub exit {process.returncode}: {(process.stderr or process.stdout).strip()[:2000]}"
            )
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        atomic_write(path, canonical_json({**initial, "state": "unknown", "error": str(error)}))
        raise RuntimeError(f"PBS submission unresolved. Inspect {path}. {error}") from error
    atomic_write(path, canonical_json({**initial, "state": "submitted", "job_id": job}))
    return job
