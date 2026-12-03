"""Read a single-node PBS allocation at coordinator startup."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

_JOB_ID = re.compile(r"[0-9]+(?:\[[0-9,:%-]*\])?(?:\.[A-Za-z0-9_.-]+)?")


def _positive(value: object) -> int | None:
    if not re.fullmatch(r"[0-9]+", str(value)):
        return None
    number = int(str(value))
    return number if number > 0 else None


def memory_bytes(value: object) -> int | None:
    """Read explicit binary PBS size units, with no guess for a bare number."""
    match = re.fullmatch(r"([0-9]+)\s*(b|kb|mb|gb|tb)", str(value).strip().lower())
    if not match or int(match[1]) == 0:
        return None
    return int(match[1]) * 1024 ** ("b", "kb", "mb", "gb", "tb").index(match[2])


def _select(value: object) -> dict | None:
    if not isinstance(value, str) or not value:
        return None
    chunks = value.split("+")
    fields = chunks[0].split(":")
    explicit_count = _positive(fields[0])
    if len(chunks) > 1 or (explicit_count is not None and explicit_count != 1):
        raise ValueError("A single PBS select chunk is required")
    if explicit_count is not None:
        fields = fields[1:]
    values = {}
    for field in fields:
        key, separator, val = field.partition("=")
        if not separator or not key or key in values:
            return None
        values[key] = val
    return values


def _query(job_id: str) -> dict:
    try:
        output = subprocess.run(
            ["qstat", "-f", "-F", "json", job_id],
            check=True,
            capture_output=True,
            text=True,
            timeout=6,
        )
        jobs = json.loads(output.stdout)["Jobs"]
        # A short numeric at submission may be expanded to a fully qualified job ID.
        job = jobs.get(job_id)
        if job is None and "." not in job_id and len(jobs) == 1:
            (key,) = jobs
            if key.split(".", 1)[0] == job_id:
                job = jobs[key]
        return job if isinstance(job, dict) else {}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _nodefile_single(name: str | None) -> bool:
    if not name:
        return False
    try:
        nodes = set(Path(name).read_text().split())
    except OSError as error:
        raise ValueError(f"Could not read PBS_NODEFILE {name!r}") from error
    if len(nodes) != 1:
        raise ValueError(f"A single PBS host is required, found {len(nodes)} in PBS_NODEFILE")
    return True


def pbs_limits(
    environ: Mapping[str, str],
) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """Intersect PBS CPU and memory evidence without treating MPI slots as CPUs."""
    job_id = environ.get("PBS_JOBID")
    if not job_id:
        return [], []
    if not _JOB_ID.fullmatch(job_id):
        raise ValueError(f"Invalid PBS_JOBID {job_id!r}")
    single = _nodefile_single(environ.get("PBS_NODEFILE"))
    job = _query(job_id)
    resources = job.get("Resource_List", {})
    if not isinstance(resources, Mapping):
        resources = {}
    node_count = _positive(resources.get("nodect"))
    if node_count and node_count != 1:
        raise ValueError("A single PBS allocation node is required")
    single |= node_count == 1
    cpus = []
    memory = []
    for key, value, parse, result in (
        ("ncpus", resources.get("ncpus"), _positive, cpus),
        ("mem", resources.get("mem"), memory_bytes, memory),
    ):
        if (limit := parse(value)) is not None:
            result.append((f"PBS.Resource_List.{key}", limit))
    for key, value in (
        ("select", resources.get("select")),
        ("schedselect", job.get("schedselect")),
    ):
        chunk = _select(value)
        if chunk is None:
            continue
        single = True
        if (count := _positive(chunk.get("ncpus"))) is not None:
            cpus.append((f"PBS.{key}.ncpus", count))
        if (limit := memory_bytes(chunk.get("mem"))) is not None:
            memory.append((f"PBS.{key}.mem", limit))
    if not single:
        raise ValueError(
            "PBS single-node allocation could not be verified with PBS_NODEFILE or qstat"
        )
    if not cpus and (slots := _positive(environ.get("PBS_NP"))) is not None:
        cpus.append(("PBS_NP", slots))
    if not cpus:
        cpus.append(("PBS_cpu_allocation_unknown_safe_serial", 1))
    return cpus, memory
