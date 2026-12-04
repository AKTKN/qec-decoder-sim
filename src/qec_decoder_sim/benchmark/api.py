"""Public experiment execution and persisted result access."""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from importlib import import_module, metadata, util
from inspect import getsourcefile
from pathlib import Path

import psutil
import yaml
from threadpoolctl import threadpool_limits

from .adapters import resolve_factory
from .config import CHROMOBIUS_STOCK, PAPER_RELAY, ExperimentSpec
from .dataset.policy import LoggingSpec
from .legacy_sources import compatible_source_hashes
from .models import DecoderDescriptor, EvaluatedBatch
from .prepare import prepare_point
from .runtime import execute_point
from .runtime.observations import RuntimeRecorder
from .runtime.resources import RuntimePlan, case_resources, discover_resources, plan_resources
from .serial import PointExecutor, PointPlan
from .statistics import aggregate
from .storage.codec import BatchLayout
from .storage.coordinator import (
    CaseKey,
    CaseLayout,
    ParquetStore,
    _sync_directory,
    atomic_write,
    load_progress,
    pending_ranges,
    read_batches,
    run_lock,
)

_MIB = 1024 * 1024
_SCIENCE_KEYS = ("schema_version", "science_id", "environment", "source_hashes", "points", "cases")
_CONFIG_SCIENCE_KEYS = ("schema_version", "generator", "points", "cases", "sampling")


def _json(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _validate_manifest(manifest: dict) -> dict:
    if manifest["schema_version"] != 1:
        raise ValueError("Unsupported run manifest version")
    if _sha256(_json({key: manifest[key] for key in _SCIENCE_KEYS})) != manifest["run_id"]:
        raise ValueError("Stored run manifest does not match its science identity")
    configuration = manifest["configuration"]
    if (
        _sha256(_json({key: configuration[key] for key in _CONFIG_SCIENCE_KEYS}))
        != manifest["science_id"]
    ):
        raise ValueError("Resolved configuration does not match the run science identity")
    if configuration["schema_version"] == 2:
        analysis = configuration["analysis"]
        fields = ("metric", "confidence_level", "interval")
        if _sha256(_json({key: analysis[key] for key in fields})) != analysis["id"]:
            raise ValueError("Resolved analysis does not match its declared report identity")
    return manifest


@dataclass(frozen=True, slots=True)
class RunResult:
    """Lazy access to a checkpointed experiment and its committed shot rows."""

    path: Path

    @property
    def manifest(self) -> dict:
        return _validate_manifest(_read_json(self.path / "run_manifest.json"))

    @property
    def summary(self) -> dict:
        with run_lock(self.path, exclusive=False):
            summary = _read_json(self.path / "summary.json")
            progress = load_progress(self.path)
            if (summary["run_id"], summary["progress_generation"]) != (
                progress["run_id"],
                progress["generation"],
            ):
                raise ValueError("Summary is stale. Read committed batches or resume the run.")
            return summary

    def iter_batches(
        self, *, decoder: str | None = None, mode: str | None = None
    ) -> Iterator[EvaluatedBatch]:
        manifest = self.manifest
        cases = None
        if decoder is not None or mode is not None:
            cases = {
                case["decoder_case_id"]
                for case in manifest["cases"]
                if (decoder is None or decoder == case["decoder"])
                and (mode is None or mode == case["mode"])
            }
        yield from read_batches(self.path, cases=cases, expected_run_id=manifest["run_id"])

    def iter_shots(
        self, *, decoder: str | None = None, mode: str | None = None
    ) -> Iterator[ShotResult]:
        for batch in self.iter_batches(decoder=decoder, mode=mode):
            for offset in range(batch.count):
                yield ShotResult(batch, offset)


@dataclass(frozen=True, slots=True)
class ShotResult:
    """A lazy row view. The enclosing batch owns the underlying arrays."""

    batch: EvaluatedBatch
    offset: int

    @property
    def shot_id(self) -> int:
        return self.batch.shot_start + self.offset

    @property
    def sample_set_id(self) -> str:
        return self.batch.sample_set_id

    @property
    def decoder_case_id(self) -> str:
        return self.batch.decoder_case_id

    @property
    def actual_obs_value(self):
        return self.batch.actual_obs_value[self.offset]

    @property
    def estimated_obs_value(self):
        return self.batch.decoder.estimated_obs_value[self.offset]

    @property
    def correction_weight(self) -> float:
        return float(self.batch.decoder.correction_weight[self.offset])

    @property
    def metadata(self) -> dict:
        return {name: column[self.offset] for name, column in self.batch.decoder.metadata.items()}


def open_run(path: str | Path) -> RunResult:
    """Open a stored run. Result iteration reads the current committed generation."""
    result = RunResult(Path(path).resolve())
    manifest = result.manifest
    with run_lock(result.path, exclusive=False):
        if load_progress(result.path)["run_id"] != manifest["run_id"]:
            raise ValueError("Progress manifest belongs to a different run")
    return result


def _environment(cases) -> dict:
    from .deployment import pypi_native_source

    names = ["stim", "numpy", "scipy", "pyarrow", "psutil", "threadpoolctl"]
    adapters = {case.adapter for case in cases}
    if PAPER_RELAY in adapters:
        adapters.add("relay_bp")
    if CHROMOBIUS_STOCK in adapters:
        adapters.add("chromobius")
    for package in ("pymatching", "relay-bp", "chromobius"):
        if package.replace("-", "_") in adapters:
            names.append(package)
    packages = {name: metadata.version(name) for name in names}
    for optional in ("matplotlib", "rsmf", "PyYAML"):
        try:
            packages[optional] = metadata.version(optional)
        except metadata.PackageNotFoundError:
            continue
    relay = None
    if "relay-bp" in packages:
        direct_url = metadata.distribution("relay-bp").read_text("direct_url.json")
        if direct_url:
            # Record the VCS identity without exposing machine-local paths or URL credentials.
            relay = json.loads(direct_url).get("vcs_info", {}).get("commit_id")
    native = {}
    for package, module_name in (
        ("pymatching", "pymatching._cpp_pymatching"),
        ("relay-bp", "relay_bp._relay_bp"),
        ("chromobius", "chromobius"),
    ):
        if package in packages:
            loaded = import_module(module_name)
            digest = _sha256(Path(loaded.__file__).read_bytes())
            native[package] = {"binary_sha256": digest}
            pypi_source = pypi_native_source(package, packages[package], digest)
            if pypi_source is not None:
                native[package].update(source_commit=pypi_source, release_channel="pypi")
                if package == "relay-bp":
                    relay = pypi_source
    if any(case.adapter == "chromobius" for case in cases):
        from .adapters.chromobius import CHROMOBIUS_FORK_COMMIT, ORIGINAL_PRIOR_API_VERSION

        native["chromobius"].update(
            {
                "fork_source": CHROMOBIUS_FORK_COMMIT,
                "original_prior_api_version": ORIGINAL_PRIOR_API_VERSION,
                "embedded_pymatching": "08f4f03fc876bd3e13351b677241fc2e160b8b38",
                "embedded_stim": "1320ad7eac7de34d2e9c70daa44fbc6d84174450",
            }
        )
    return {
        "python": platform.python_version(),
        "implementation": sys.implementation.name,
        "machine": platform.machine(),
        "system": platform.system(),
        "packages": packages,
        "relay_source": relay,
        "native_builds": native,
    }


def _source_hashes(cases) -> dict[str, str]:
    root = Path(__file__).parent
    hashes = {
        file.relative_to(root).as_posix(): _sha256(file.read_bytes())
        for file in sorted(root.rglob("*.py"))
    }
    for package in ("decoder_api", "decoders"):
        directory = root.parent / package
        for file in sorted(directory.rglob("*.py")):
            if file.name != "mero.py":
                hashes[file.relative_to(root.parent).as_posix()] = _sha256(file.read_bytes())
    for case in cases:
        if ":" not in case.adapter or case.adapter in hashes:
            continue
        source = getsourcefile(resolve_factory(case.adapter))
        if source is None:
            raise ValueError(
                f"External factory {case.adapter!r} must have inspectable Python source"
            )
        module = case.adapter.partition(":")[0].split(".")[0]
        module_spec = util.find_spec(module)
        locations = module_spec.submodule_search_locations if module_spec else None
        files = {"factory": _sha256(Path(source).read_bytes())}
        for index, location in enumerate(locations or ()):
            directory = Path(location)
            for file in sorted(directory.rglob("*")):
                if file.is_file() and file.suffix in (".py", ".so", ".pyd"):
                    files[f"{index}/{file.relative_to(directory).as_posix()}"] = _sha256(
                        file.read_bytes()
                    )
        hashes[case.adapter] = _sha256(_json(files))
    return hashes


@dataclass(slots=True)
class _PreparedRun:
    plans: list[PointPlan]
    descriptors: dict[str, dict[str, DecoderDescriptor]]
    layouts: dict[CaseKey, CaseLayout]
    policies: dict[str, RuntimePlan]
    manifest: dict
    artifacts: dict[str, dict[str, bytes]]


def _durable_mkdir(path: Path) -> None:
    parents = []
    directory = path
    while not directory.exists():
        parents.append(directory.parent)
        directory = directory.parent
    path.mkdir(parents=True, exist_ok=True)
    for parent in reversed(parents):
        _sync_directory(parent)


def _filesystem(path: Path) -> str | None:
    mounts = [
        partition
        for partition in psutil.disk_partitions(all=True)
        if path.is_relative_to(partition.mountpoint)
    ]
    return max(mounts, key=lambda item: len(item.mountpoint)).fstype if mounts else None


def _existing_parent(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def _preflight_record(spec: ExperimentSpec, prepared: _PreparedRun) -> dict:
    directory = _existing_parent(spec.storage.path)
    expected_rows = sum(layout.shots for layout in prepared.layouts.values())
    estimated_bytes = sum(
        profile.writer_row_bytes * plan.sampling.shots_per_point
        for plan in prepared.plans
        for profile in prepared.policies[plan.sample_set_id].task_profiles
    )
    return {
        "run_id": prepared.manifest["run_id"],
        "revision": prepared.manifest["revision"],
        "output_path": str(spec.storage.path),
        "durable_filesystem": _filesystem(directory),
        "available_output_bytes": psutil.disk_usage(str(directory)).free,
        "expected_decoder_rows": expected_rows,
        "estimated_uncompressed_writer_row_bytes": estimated_bytes,
        "staging_path": str(spec.storage.scratch_directory or spec.storage.path),
        "package_origin": str(Path(__file__).resolve()),
        "environment": prepared.manifest["environment"],
        "point_policies": {key: policy.to_dict() for key, policy in prepared.policies.items()},
    }


def preflight(spec: ExperimentSpec, *, revision: str | None = None) -> dict:
    """Prepare native models and report allocation without creating a durable run."""
    if _filesystem(_existing_parent(spec.storage.path)) in {"tmpfs", "ramfs"}:
        raise ValueError("The durable run directory must use persistent storage")
    with threadpool_limits(limits=1):
        return _preflight_record(spec, _prepare(spec, revision))


def _prepare(spec: ExperimentSpec, revision: str | None) -> _PreparedRun:
    plans = []
    descriptors = {}
    layouts = {}
    policies = {}
    points = []
    cases = []
    artifacts = {}
    snapshot = discover_resources()
    staging = spec.storage.scratch_directory
    scratch_reserve = 0
    if staging is not None and _filesystem(staging) in {"tmpfs", "ramfs"}:
        tuning = spec.storage.tuning
        scratch_reserve = (tuning.segment_bytes or 128 * _MIB) + (
            tuning.row_group_bytes or 4 * _MIB
        )
    for point in spec.points:
        prepared = prepare_point(point, spec.cases)
        plan = PointPlan(prepared, spec.sampling, spec.cases)
        plans.append(plan)
        files = {name: text.encode("utf-8") for name, text in prepared.artifact_text().items()}
        executor = PointExecutor(plan, cache_bytes=0)
        model_descriptors = executor.descriptors
        # Relay scratch and model profiles depend on the actual raw mechanism count.
        profiles = case_resources(plan, model_descriptors)
        identity = plan.sample_set_id
        descriptors[identity] = model_descriptors
        for case in spec.cases:
            descriptor = model_descriptors[case.id]
            view = prepared.views[case.mode]
            layouts[identity, case.id] = CaseLayout(
                BatchLayout(view.num_observables, descriptor.metadata_schema),
                spec.sampling.shots_per_point,
            )
            record = {
                "sample_set_id": identity,
                "decoder_case_id": case.id,
                "decoder": case.decoder,
                "adapter": case.adapter,
                "mode": case.mode,
                "view_model_hash": view.model_hash,
                "descriptor": asdict(descriptor),
            }
            artifact = getattr(executor.decoders[case.id], "weight_artifact", None)
            if artifact is not None:
                content = _json(artifact)
                if _sha256(content) != descriptor.correction_weight.model_hash:
                    raise ValueError(f"Weight artifact hash differs from descriptor for {case.id}")
                filename = f"{case.decoder}.{case.mode}.weight.json"
                files[filename] = content
                record["weight_artifact"] = filename
            cases.append(record)
        del executor
        profiles = tuple(
            replace(
                profile,
                writer_row_bytes=layouts[identity, profile.case_id].layout.estimated_bytes_per_row(
                    identity, profile.case_id
                ),
            )
            for profile in profiles
        )
        # Use the same discovered allocation throughout the run.
        policies[identity] = plan_resources(
            spec.execution,
            task_profiles=profiles,
            snapshot=snapshot,
            writer_bytes=spec.storage.tuning.writer_buffer_bytes,
            parent_bytes=max(128 * _MIB, psutil.Process().memory_info().rss) + scratch_reserve
            if scratch_reserve
            else None,
        )
        provider_fields = {}
        if spec.schema_version == 2:
            metadata_record = prepared.artifact.metadata()
            provider_fields = {
                "provider_provenance": metadata_record["provenance"],
                "observable_table": metadata_record["observables"],
            }
        points.append(
            {
                **point.to_dict(),
                **provider_fields,
                "point_id": point.id,
                "sample_set_id": identity,
                "sampling_identity": asdict(plan.sampling_identity),
                "artifacts": {name: _sha256(content) for name, content in files.items()},
            }
        )
        artifacts[point.id] = files

    science = {
        "schema_version": 1,
        "science_id": spec.science_id,
        "environment": _environment(spec.cases),
        "source_hashes": _source_hashes(spec.cases),
        "points": sorted(points, key=lambda row: row["sample_set_id"]),
        "cases": sorted(cases, key=lambda row: (row["sample_set_id"], row["decoder_case_id"])),
    }
    manifest = {
        **science,
        "run_id": _sha256(_json(science)),
        "revision": revision,
        "configuration": spec.to_dict(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return _PreparedRun(plans, descriptors, layouts, policies, manifest, artifacts)


def _save_manifest(path: Path, prepared: _PreparedRun) -> dict:
    target = path / "run_manifest.json"
    if target.exists():
        existing = _validate_manifest(_read_json(target))
        if existing["run_id"] != prepared.manifest["run_id"]:
            proposed = prepared.manifest
            same_science = all(
                _json(existing[key]) == _json(proposed[key])
                for key in _SCIENCE_KEYS
                if key != "source_hashes"
            )
            if not same_science or not compatible_source_hashes(
                existing["source_hashes"], proposed["source_hashes"]
            ):
                raise ValueError("Run science, dependency or artifact identity changed")
        for point in prepared.manifest["points"]:
            for name, checksum in point["artifacts"].items():
                artifact = path / "artifacts" / point["point_id"] / name
                if _sha256(artifact.read_bytes()) != checksum:
                    raise ValueError(f"Corrupt prepared artifact {point['point_id']}/{name}")
        return existing

    for point_id, files in prepared.artifacts.items():
        directory = path / "artifacts" / point_id
        _durable_mkdir(directory)
        for name, content in files.items():
            atomic_write(directory / name, content)
    atomic_write(
        path / "resolved_config.yaml", yaml.safe_dump(prepared.manifest["configuration"]).encode()
    )
    atomic_write(target, _json(prepared.manifest) + b"\n")
    return prepared.manifest


def _write_summary(path: Path, store: ParquetStore, manifest: dict, runtime: dict) -> None:
    counts = aggregate(store.iter_committed())
    points = {item["sample_set_id"]: item for item in manifest["points"]}
    rows = []
    complete = True
    for case in manifest["cases"]:
        sample_set_id, case_id = case["sample_set_id"], case["decoder_case_id"]
        key = (sample_set_id, case_id)
        data = counts.get(key)
        n = 0 if data is None else data.n
        complete &= n == store.layouts[key].shots
        point = points[sample_set_id]
        family_fields = {}
        if "observable_table" in point:
            table = point["observable_table"]
            counts_per_observable = (0,) * len(table) if data is None else data.per_observable
            family_fields = {
                "construction": point["construction"],
                "code_n": point["n"],
                "code_k": point["k"],
                "provider": point["provider"],
                "noise_profile": point["noise_profile"],
                "observable_counts": [
                    {**metadata, "k": count, "memory_error_rate": count / n if n else None}
                    for metadata, count in zip(table, counts_per_observable, strict=True)
                ],
            }
        rows.append(
            {
                **family_fields,
                "sample_set_id": sample_set_id,
                "decoder_case_id": case_id,
                "distance": point["distance"],
                "p": point["p"],
                "rounds": point["rounds"],
                "decoder": case["decoder"],
                "mode": case["mode"],
                "n": n,
                "k": 0 if data is None else data.k,
                "memory_error_rate": None if data is None else data.memory_error_rate,
                "nonconverged_count": None if data is None else data.nonconverged_count,
            }
        )
    rows.sort(key=lambda item: (item["distance"], item["p"], item["decoder"], item["mode"]))
    summary = {
        "run_id": manifest["run_id"],
        "complete": complete,
        "decoder_rows": sum(row["n"] for row in rows),
        "cases": rows,
        "progress_generation": store.progress["generation"],
        "runtime": runtime,
    }
    atomic_write(path / "summary.json", _json(summary) + b"\n")


def run(
    spec: ExperimentSpec,
    *,
    revision: str | None = None,
    on_progress: Callable[[dict], None] | None = None,
    on_summary: Callable[[dict], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> RunResult:
    """Execute or resume a validated experiment, returning a lazy result reader."""
    path = spec.storage.path
    if (path / "dataset.json").exists():
        raise ValueError(f"A dataset directory cannot be used for a legacy run: {path}")
    _durable_mkdir(path)
    if _filesystem(path) in {"tmpfs", "ramfs"}:
        raise ValueError("The durable run directory must use persistent storage")
    stop = stop_requested or (lambda: False)
    with run_lock(path, exclusive=True), threadpool_limits(limits=1):
        if (path / "dataset.json").exists():
            raise ValueError(f"A dataset directory cannot be used for a legacy run: {path}")
        prepared = _prepare(spec, revision)
        manifest = _save_manifest(path, prepared)
        recorder = RuntimeRecorder(
            path, spec.logging or LoggingSpec(), on_progress, summary_notify=on_summary
        )
        if on_progress is not None or on_summary is not None:
            recorder({"event": "preflight", **_preflight_record(spec, prepared)})
        writer_bytes = min(policy.writer_bytes for policy in prepared.policies.values())
        tuning = spec.storage.tuning
        segment_bytes = tuning.segment_bytes or 128 * _MIB
        row_group_bytes = tuning.row_group_bytes or min(4 * _MIB, writer_bytes // 4, segment_bytes)
        checkpoint = spec.storage.checkpoint_interval or 600.0
        store = ParquetStore(
            path,
            manifest["run_id"],
            prepared.layouts,
            writer_bytes=writer_bytes,
            row_group_bytes=row_group_bytes,
            segment_bytes=segment_bytes,
            checkpoint_seconds=checkpoint,
            scratch_directory=spec.storage.scratch_directory,
        )
        _execute_plans(prepared, store, revision, stop, recorder)
        if spec.storage.compaction is not False and not stop():
            store.compact(min_segments=2 if spec.storage.compaction else 4)
        observations = _legacy_observations(path, manifest["run_id"], recorder, store.progress)
        _write_summary(
            path,
            store,
            manifest,
            {
                "plan": _runtime_plan(prepared, store, revision),
                "observations": observations,
                "writer_peak_buffered_bytes": store.peak_buffered_bytes,
            },
        )
    return RunResult(path)


def _legacy_observations(
    path: Path, run_id: str, recorder: RuntimeRecorder, progress: dict
) -> dict:
    # Observations are derived evidence. A damaged legacy summary must not
    # prevent rebuilding counts from the verified checkpoint.
    try:
        summary = _read_json(path / "summary.json")
        if summary["run_id"] == run_id:
            prior = summary.get("runtime", {}).get("observations")
            if prior is not None:
                _json(prior)
                return recorder.summary(progress, prior)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        pass
    return recorder.summary(progress)


def _runtime_plan(prepared: _PreparedRun, store: ParquetStore, revision: str | None) -> dict:
    path = store.path
    return {
        "revision": revision,
        "point_policies": {key: policy.to_dict() for key, policy in prepared.policies.items()},
        "storage": {
            "writer_bytes": store.writer_bytes,
            "row_group_bytes": store.row_group_bytes,
            "segment_bytes": store.segment_bytes,
            "checkpoint_seconds": store.checkpoint_seconds,
            "filesystem": _filesystem(path),
            "scratch_filesystem": _filesystem(store.scratch_directory or path),
            "scratch_available_bytes": psutil.disk_usage(str(store.scratch_directory or path)).free,
        },
    }


def _execute_plans(
    prepared: _PreparedRun,
    store: ParquetStore,
    revision: str | None,
    stop: Callable[[], bool],
    recorder: RuntimeRecorder,
) -> None:
    recorder(
        {
            "event": "run_start",
            "revision": revision,
            "prior_generation": store.progress["generation"],
            "coordinator_pid": psutil.Process().pid,
        }
    )

    def record_commit() -> None:
        recorder(
            {
                "event": "commit",
                "generation": store.progress["generation"],
                "decoder_rows": sum(item["rows"] for item in store.progress["segments"]),
                "segment_bytes": sum(item["size"] for item in store.progress["segments"]),
            }
        )

    def consume(result) -> None:
        before = store.progress["generation"]
        store.put(result.batches)
        if store.progress["generation"] != before:
            record_commit()

    try:
        for plan in prepared.plans:
            if stop():
                break
            identity = plan.sample_set_id
            point = plan.prepared.point
            ranges = list(
                pending_ranges(
                    store.committed_coverage,
                    identity,
                    tuple(case.id for case in plan.cases),
                    plan.sampling.shots_per_point,
                )
            )
            if not ranges:
                continue
            recorder({"event": "point_start", "distance": point.distance, "p": point.p})
            execute_point(
                plan,
                prepared.policies[identity],
                ranges,
                consume,
                expected_descriptors=prepared.descriptors[identity],
                on_event=recorder,
                stop_requested=stop,
            )
            recorder(
                {
                    "event": "point_end",
                    "distance": point.distance,
                    "p": point.p,
                    "stopped": stop(),
                    "generation": store.progress["generation"],
                    "writer_peak_buffered_bytes": store.peak_buffered_bytes,
                }
            )
    finally:
        if not store.tainted:
            before = store.progress["generation"]
            store.flush()
            if store.progress["generation"] != before:
                record_commit()
    recorder(
        {
            "event": "run_checkpointed",
            "generation": store.progress["generation"],
            "writer_peak_buffered_bytes": store.peak_buffered_bytes,
        }
    )
