"""Select private node-local staging without relocating durable checkpoints."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory

from ..config import ExperimentSpec


@contextmanager
def pbs_scratch(spec: ExperimentSpec, environ: Mapping[str, str]) -> Iterator[ExperimentSpec]:
    base = environ.get("TMPDIR")
    if not environ.get("PBS_JOBID") or not base or not Path(base).is_absolute():
        yield spec
        return
    site = Path(base).resolve()
    if spec.storage.path.resolve().is_relative_to(site):
        raise ValueError("PBS TMPDIR may stage data, but cannot hold the durable output path")
    if spec.storage.scratch_directory is not None:
        yield spec
        return
    tuning = spec.storage.tuning
    needed = 2 * (tuning.segment_bytes or 128 * 1024**2) + (tuning.row_group_bytes or 4 * 1024**2)
    try:
        private = (
            site.is_dir() and os.access(site, os.W_OK | os.X_OK) and disk_usage(site).free >= needed
        )
    except OSError:
        private = False
    if not private:
        yield spec
        return
    with TemporaryDirectory(prefix="qec-parquet-", dir=site) as temp:
        yield replace(spec, storage=replace(spec.storage, scratch_directory=Path(temp)))
