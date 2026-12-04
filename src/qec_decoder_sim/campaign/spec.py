"""Scientific campaign and operational profile parsing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from ..benchmark.config import (
    PAPER_PROVIDER,
    ExecutionSpec,
    StorageSpec,
    _execution,
    _int,
    _mapping,
    _matrix_spec,
    _sequence,
    _storage,
    _string,
)
from ..benchmark.dataset.config import DatasetAnalysisSpec, load_config_yaml
from ..benchmark.dataset.identity import canonical_json, full_digest
from ..benchmark.dataset.policy import LoggingSpec, StoppingPolicy, parse_logging
from ..decoders import DecoderSpec
from ..inputs import SourceSpec

_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*")
_MODES = ("xyz", "z_only", "x_only", "y_only")


@dataclass(frozen=True, slots=True)
class SourceSelection:
    id: str
    spec: SourceSpec


@dataclass(frozen=True, slots=True)
class DecoderSelection:
    id: str
    spec: DecoderSpec
    sources: tuple[str, ...]
    views: tuple[str, ...]
    profile: str
    randomness: dict


@dataclass(frozen=True, slots=True)
class CampaignSpec:
    name: str
    sources: tuple[SourceSelection, ...]
    decoders: tuple[DecoderSelection, ...]
    root_seed: int
    policy: StoppingPolicy
    analysis: dict[str, DatasetAnalysisSpec]


@dataclass(frozen=True, slots=True)
class PbsEnvironment:
    kind: str
    name: str | None = None
    executable: Path | None = None
    receipt: Path | None = None


@dataclass(frozen=True, slots=True)
class SchedulerProfile:
    kind: str
    queue: str | None = None
    cpus_per_node: int | None = None
    memory: str | None = None
    walltime: str | None = None
    environment: PbsEnvironment | None = None


@dataclass(frozen=True, slots=True)
class RuntimeProfile:
    path: Path
    execution: ExecutionSpec
    storage: StorageSpec
    logging: LoggingSpec
    scheduler: SchedulerProfile


def _slug(value: object, field: str) -> str:
    if not isinstance(value, str) or not _SLUG.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase identifier of up to 64 characters")
    return value


def _sequence_values(value: object, field: str) -> tuple:
    values = tuple(_sequence(value, field))
    if not values:
        raise ValueError(f"{field} must contain at least one value")
    return values


def _expanded_parameters(entry: Mapping, field: str):
    fixed = _mapping(entry.get("parameters", {}), f"{field}.parameters", optional=None)
    sweeps = _mapping(entry.get("sweep", {}), f"{field}.sweep", optional=None)
    points = _sequence_values(entry.get("points", [{}]), f"{field}.points")
    if fixed.keys() & sweeps.keys():
        raise ValueError(f"{field} repeats parameters between fixed settings and sweep")
    values = [_sequence_values(sweeps[name], f"{field}.sweep.{name}") for name in sweeps]
    seen = set()
    for raw_point in points:
        point = _mapping(raw_point, f"{field}.points", optional=None)
        if point.keys() & (fixed.keys() | sweeps.keys()):
            raise ValueError(
                f"{field} repeats parameters between points and fixed settings or sweep"
            )
        for combination in product(*values):
            resolved = {**fixed, **point, **dict(zip(sweeps, combination, strict=True))}
            key = canonical_json(resolved)
            if key in seen:
                raise ValueError(f"{field} expands to a duplicate parameter selection")
            seen.add(key)
            yield resolved


def _path(value: object, base: Path, field: str) -> Path:
    return (base / _string(value, field)).resolve()


def _source_entries(items, base: Path) -> tuple[tuple[str, ...], tuple[SourceSelection, ...]]:
    names = []
    sources = []
    for item in _sequence_values(items, "sources"):
        raw = _mapping(item, "source", required=("kind", "id"), optional=None)
        ident = _slug(raw["id"], "source.id")
        field = f"sources.{ident}"
        if ident in names:
            raise ValueError(f"Duplicate source id {ident!r}")
        names.append(ident)
        kind = raw["kind"]
        coordinates = ("parameters", "points", "sweep")
        if kind == "builtin":
            entry = _mapping(
                raw,
                field,
                required=("id", "kind", "provider", "provider_version"),
                optional=coordinates,
            )
            provider = _string(entry["provider"], f"{field}.provider")
            version = _int(entry["provider_version"], f"{field}.provider_version")
            for params in _expanded_parameters(entry, field):
                if provider == PAPER_PROVIDER and "artifact_path" in params:
                    params["artifact_path"] = str(
                        _path(
                            params["artifact_path"],
                            base,
                            f"{field}.parameters.artifact_path",
                        )
                    )
                sources.append(
                    SourceSelection(
                        ident,
                        SourceSpec(
                            kind,
                            provider=provider,
                            provider_version=version,
                            parameters=params,
                        ),
                    )
                )
        elif kind == "catalog":
            entry = _mapping(
                raw, field, required=("id", "kind", "recipe"), optional=("snapshot", *coordinates)
            )
            recipe = _string(entry["recipe"], f"{field}.recipe")
            snapshot = entry.get("snapshot")
            if snapshot is not None:
                snapshot = _string(snapshot, f"{field}.snapshot")
                if "/" in snapshot or snapshot.endswith(".json"):
                    snapshot = _path(snapshot, base, f"{field}.snapshot")
            for params in _expanded_parameters(entry, field):
                sources.append(
                    SourceSelection(
                        ident,
                        SourceSpec(
                            kind,
                            recipe=recipe,
                            snapshot=snapshot,
                            parameters=params,
                        ),
                    )
                )
        elif kind == "portable_bundle":
            entry = _mapping(raw, field, required=("id", "kind", "lock"), optional=("lock_sha256",))
            digest = entry.get("lock_sha256")
            if digest is not None:
                digest = full_digest(digest, f"{field}.lock_sha256")
            sources.append(
                SourceSelection(
                    ident,
                    SourceSpec(
                        kind,
                        lock=_path(entry["lock"], base, f"{field}.lock"),
                        lock_sha256=digest,
                    ),
                )
            )
        else:
            raise ValueError(f"Unsupported {field}.kind {kind!r}")
    return tuple(names), tuple(sources)


def _decoders(items, source_names: tuple[str, ...]) -> tuple[DecoderSelection, ...]:
    results = []
    names = set()
    for item in _sequence_values(items, "decoders"):
        entry = _mapping(
            item,
            "decoder",
            required=("id", "adapter", "views"),
            optional=(
                "sources",
                "parameters",
                "metadata",
                "preprocessing",
                "randomness",
                "profile",
            ),
        )
        ident = _slug(entry["id"], "decoder.id")
        field = f"decoders.{ident}"
        if ident in names:
            raise ValueError(f"Duplicate decoder id {ident!r}")
        names.add(ident)
        sources = tuple(
            _slug(name, f"{field}.sources")
            for name in _sequence_values(entry.get("sources", source_names), f"{field}.sources")
        )
        if len(set(sources)) != len(sources) or set(sources) - set(source_names):
            raise ValueError(f"{field}.sources must contain unique declared source ids")
        modes = tuple(
            _string(mode, f"{field}.views")
            for mode in _sequence_values(entry["views"], f"{field}.views")
        )
        modes = tuple("xyz" if mode == "full" else mode for mode in modes)
        if len(set(modes)) != len(modes) or any(mode not in _MODES for mode in modes):
            raise ValueError(f"{field}.views must select unique supported views {_MODES}")
        metadata = entry.get("metadata")
        if "metadata" in entry:
            metadata = tuple(
                _string(key, f"{field}.metadata")
                for key in _sequence(metadata, f"{field}.metadata", empty=True)
            )
            if len(set(metadata)) != len(metadata):
                raise ValueError(f"{field}.metadata must contain unique fields")
        preprocessing = (
            _matrix_spec(entry["preprocessing"], f"{field}.preprocessing")
            if "preprocessing" in entry
            else None
        )
        spec = DecoderSpec(
            _string(entry["adapter"], f"{field}.adapter"),
            _mapping(entry.get("parameters", {}), f"{field}.parameters", optional=None),
            metadata,
            preprocessing,
        )
        profile = _string(entry.get("profile", "defaults"), f"{field}.profile")
        randomness = dict(
            _mapping(
                entry.get("randomness", {}),
                f"{field}.randomness",
                optional=("policy", "rng_stream_id"),
            )
        )
        results.append(DecoderSelection(ident, spec, sources, modes, profile, randomness))
    for name in source_names:
        if not any(name in entry.sources for entry in results):
            raise ValueError(f"Source {name!r} has no decoder cases")
    return tuple(results)


def load_campaign_spec(spec: str | Path | Mapping) -> CampaignSpec:
    """Parse schema 4 and expand its exact requested point selections."""
    if isinstance(spec, Mapping):
        base, contents = Path.cwd(), spec
    else:
        path = Path(spec).resolve()
        base, contents = path.parent, load_config_yaml(path)
    top = _mapping(
        contents,
        "campaign",
        required=("schema_version", "experiment", "sources", "decoders", "sampling", "analysis"),
    )
    if type(top["schema_version"]) is not int or top["schema_version"] != 4:
        raise ValueError("Campaign schema_version must be 4")
    experiment = _mapping(top["experiment"], "experiment", required=("name",))
    name = _slug(experiment["name"], "experiment.name")
    source_names, sources = _source_entries(top["sources"], base)
    decoders = _decoders(top["decoders"], source_names)
    settings = dict(
        _mapping(
            top["sampling"],
            "sampling",
            required=("root_seed", "max_shots"),
            optional=(
                "max_errors",
                "target_relative_ci_half_width",
                "confidence_level",
                "error_metric",
            ),
        )
    )
    seed = _int(settings.pop("root_seed"), "sampling.root_seed", low=0, high=2**64 - 1)
    policy = StoppingPolicy(version=2, **settings)
    analysis = _mapping(
        top["analysis"],
        "analysis",
        required=("metrics",),
        optional=("confidence_level", "interval"),
    )
    metrics = _mapping(analysis["metrics"], "analysis.metrics", required=source_names)
    resolved = {
        ident: DatasetAnalysisSpec(
            metric,
            analysis.get("confidence_level", 0.95),
            analysis.get("interval", "clopper_pearson"),
        )
        for ident, metric in metrics.items()
    }
    return CampaignSpec(name, sources, decoders, seed, policy, resolved)


def _scheduler(raw: object, base: Path) -> SchedulerProfile:
    headers = _mapping(raw, "scheduler", required=("kind",), optional=None)
    kind = headers["kind"]
    if kind == "local":
        _mapping(raw, "scheduler", required=("kind",))
        return SchedulerProfile(kind)
    if kind != "pbs":
        raise ValueError("scheduler.kind must be local or pbs")
    entry = _mapping(
        raw,
        "scheduler",
        required=("kind", "cpus_per_node", "memory", "walltime", "environment"),
        optional=("queue", "nodes"),
    )
    _int(entry.get("nodes", 1), "scheduler.nodes", high=1)
    queue = entry.get("queue")
    if queue is not None and (not isinstance(queue, str) or not _TOKEN.fullmatch(queue)):
        raise ValueError("scheduler.queue must be a PBS queue name")
    cpus = _int(entry["cpus_per_node"], "scheduler.cpus_per_node")
    memory = _string(entry["memory"], "scheduler.memory")
    if not re.fullmatch(r"[1-9][0-9]*(?:kb|mb|gb|tb)", memory, flags=re.IGNORECASE):
        raise ValueError("scheduler.memory must be a positive PBS size such as 16gb")
    walltime = _string(entry["walltime"], "scheduler.walltime")
    if not re.fullmatch(r"[0-9]+:[0-5][0-9]:[0-5][0-9]", walltime) or not any(
        int(part) for part in walltime.split(":")
    ):
        raise ValueError("scheduler.walltime must be a positive HH:MM:SS")
    env = _mapping(
        entry["environment"],
        "scheduler.environment",
        required=("kind",),
        optional=("name", "executable", "receipt"),
    )
    executable = env.get("executable")
    executable_path = None
    if executable is not None:
        path = base / _string(executable, "scheduler.environment.executable")
        # A venv's Python symlink must run from its own bin directory.
        executable_path = path.parent.resolve() / path.name
    receipt = env.get("receipt")
    verification = (
        None if receipt is None else _path(receipt, base, "scheduler.environment.receipt")
    )
    if env["kind"] == "conda":
        name = env.get("name")
        if not isinstance(name, str) or not _TOKEN.fullmatch(name):
            raise ValueError("scheduler.environment.name must be a Conda environment name")
        environment = PbsEnvironment(
            "conda",
            name,
            executable_path,
            verification,
        )
    elif env["kind"] == "python" and executable is not None and "name" not in env:
        environment = PbsEnvironment(
            "python",
            executable=executable_path,
            receipt=verification,
        )
    else:
        raise ValueError(
            "scheduler.environment must select conda with name or python with executable"
        )
    return SchedulerProfile(kind, queue, cpus, memory, walltime, environment)


def load_runtime_profile(path: str | Path) -> RuntimeProfile:
    """Resolve a runtime profile and normalize its resource and storage limits."""
    path = Path(path).resolve()
    base = path.parent
    top = _mapping(
        load_config_yaml(path),
        "runtime",
        required=("schema_version", "storage"),
        optional=("execution", "logging", "scheduler"),
    )
    if type(top["schema_version"]) is not int or top["schema_version"] != 1:
        raise ValueError("Runtime schema_version must be 1")
    run = _mapping(
        top.get("execution", {}), "execution", optional=("cpus", "memory_limit", "tuning")
    )
    execution = _execution({key: value for key, value in run.items() if value != "auto"})
    disk = _mapping(
        top["storage"],
        "storage",
        required=("path",),
        optional=("scratch", "checkpoint", "compaction", "tuning"),
    )
    names = {"scratch": "scratch_directory", "checkpoint": "checkpoint_interval"}
    storage = _storage(
        {
            names.get(key, key): value
            for key, value in disk.items()
            if key == "path" or value != "auto"
        },
        base,
    )
    logging = parse_logging(top.get("logging", {}))
    scheduler = _scheduler(top.get("scheduler", {"kind": "local"}), base)
    if scheduler.kind == "pbs" and execution.cpus and execution.cpus > scheduler.cpus_per_node:
        raise ValueError("execution.cpus exceeds the requested PBS allocation")
    return RuntimeProfile(path, execution, storage, logging, scheduler)
