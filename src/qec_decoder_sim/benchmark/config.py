"""Validate and resolve the version-one benchmark configuration."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from itertools import product
from pathlib import Path
from typing import Any

import yaml

GENERATOR = "stim.surface_code.rotated_memory_z"
NOISE_KNOBS = (
    "after_clifford_depolarization",
    "before_round_data_depolarization",
    "before_measure_flip_probability",
    "after_reset_flip_probability",
)
MODES = ("xyz", "z_only")
RELAY_METADATA = ("relay_bp.iterations", "relay_bp.converged")
RELAY_DEFAULTS = {
    "implementation": "RelayDecoderF64",
    "alpha": None,
    "alpha_iteration_scaling_factor": 1.0,
    "gamma0": 0.1,
    "data_scale_value": None,
    "max_data_value": None,
    "pre_iter": 80,
    "num_sets": 300,
    "set_max_iter": 60,
    "gamma_dist_interval": (-0.24, 0.66),
    "explicit_gammas": None,
    "stop_nconv": 1,
    "stopping_criterion": "nconv",
    "logging": False,
    "seed": 0,
    "min_log_prior_ratio": None,
}
_METADATA_NAME = r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+"
_FACTORY_PATH = r"(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*:[A-Za-z_]\w*"


@dataclass(frozen=True, slots=True, eq=False)
class _FrozenMapping(Mapping[str, Any]):
    """Small immutable and pickleable mapping for resolved scientific parameters."""

    _items: tuple[tuple[str, Any], ...]

    def __getitem__(self, key: str) -> Any:
        for name, value in self._items:
            if key == name:
                return value
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)


def _freeze(value: Any, field: str, ancestors: frozenset[int] = frozenset()) -> Any:
    if isinstance(value, (Mapping, list, tuple)):
        if id(value) in ancestors:
            raise ValueError(f"{field} contains a recursive value")
        ancestors = ancestors | {id(value)}
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise ValueError(f"{field} keys must be strings")
        return _FrozenMapping(
            tuple((key, _freeze(item, f"{field}.{key}", ancestors)) for key, item in value.items())
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item, f"{field}[{i}]", ancestors) for i, item in enumerate(value))
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError(f"{field} must contain finite JSON-compatible values")


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def _digest(value: Mapping[str, Any]) -> str:
    text = json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PhysicalPoint:
    distance: int
    p: float
    rounds: int
    noise: Mapping[str, float]

    def __post_init__(self) -> None:
        object.__setattr__(self, "noise", _freeze(self.noise, "noise"))

    @property
    def id(self) -> str:
        return _digest(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "distance": self.distance,
            "p": self.p,
            "rounds": self.rounds,
            "noise": dict(self.noise),
        }


@dataclass(frozen=True, slots=True)
class DecoderCase:
    id: str
    decoder: str
    adapter: str
    mode: str
    parameters: Mapping[str, Any]
    metadata: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameters", _freeze(self.parameters, "parameters"))
        object.__setattr__(self, "metadata", tuple(self.metadata))

    def parameter_dict(self) -> dict[str, Any]:
        return _plain(self.parameters)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "decoder": self.decoder,
            "adapter": self.adapter,
            "mode": self.mode,
            "parameters": self.parameter_dict(),
            "metadata": list(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class SamplingSpec:
    shots_per_point: int
    root_seed: int
    backend: str = "dem"
    block_size: int = 256
    seed_scheme_version: int = 1


@dataclass(frozen=True, slots=True)
class ExecutionTuning:
    task_shots: int | None = None
    decoder_microbatch_shots: int | None = None
    max_in_flight_tasks: int | None = None


@dataclass(frozen=True, slots=True)
class ExecutionSpec:
    cpus: int | None = None
    memory_limit: int | None = None
    tuning: ExecutionTuning = ExecutionTuning()


@dataclass(frozen=True, slots=True)
class StorageTuning:
    row_group_bytes: int | None = None
    segment_bytes: int | None = None
    writer_buffer_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class StorageSpec:
    path: Path
    format: str = "parquet"
    scratch_directory: Path | None = None
    checkpoint_interval: float | None = None
    compaction: bool | None = None
    save_detectors: bool = False
    tuning: StorageTuning = StorageTuning()


@dataclass(frozen=True, slots=True)
class ExperimentSpec:
    name: str
    generator: str
    points: tuple[PhysicalPoint, ...]
    cases: tuple[DecoderCase, ...]
    sampling: SamplingSpec
    execution: ExecutionSpec
    storage: StorageSpec
    schema_version: int = 1

    @classmethod
    def from_yaml(cls, path: str | Path) -> ExperimentSpec:
        path = Path(path).resolve()
        try:
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
        except yaml.YAMLError as error:
            raise ValueError(f"Invalid YAML in {path}: {error}") from error
        return cls.from_mapping(data, base_dir=path.parent)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: str | Path = ".") -> ExperimentSpec:
        root = _mapping(
            data,
            "config",
            required=("schema_version", "experiment", "sampling", "decoders", "storage"),
            optional=("execution",),
        )
        if type(root["schema_version"]) is not int or root["schema_version"] != 1:
            raise ValueError("schema_version must be 1")
        experiment = _mapping(
            root["experiment"],
            "experiment",
            required=("name", "generator", "distances", "rounds", "p_values", "noise", "modes"),
        )
        name = _string(experiment["name"], "experiment.name")
        if experiment["generator"] != GENERATOR:
            raise ValueError(f"experiment.generator must be {GENERATOR!r}")
        modes = tuple(
            _string(mode, "experiment.modes")
            for mode in _sequence(experiment["modes"], "experiment.modes")
        )
        _unique(modes, "experiment.modes")
        if set(modes) - set(MODES):
            raise ValueError(f"experiment.modes must use {', '.join(MODES)}")
        return cls(
            name,
            GENERATOR,
            _points(experiment),
            _cases(root["decoders"], modes),
            _sampling(root["sampling"]),
            _execution(root.get("execution", {})),
            _storage(root["storage"], Path(base_dir).resolve()),
        )

    @property
    def expanded_cases(self) -> Iterator[tuple[PhysicalPoint, DecoderCase]]:
        return product(self.points, self.cases)

    @property
    def scientific_spec(self) -> dict[str, Any]:
        """Canonical resolved science, independent of tuning and output locations."""
        return {
            "schema_version": self.schema_version,
            "generator": self.generator,
            "points": [
                point.to_dict() for point in sorted(self.points, key=lambda p: (p.distance, p.p))
            ],
            "cases": [case.to_dict() for case in sorted(self.cases, key=lambda case: case.id)],
            "sampling": asdict(self.sampling),
        }

    @property
    def science_id(self) -> str:
        """Configuration digest. Native and artifact identities are added at run time."""
        return _digest(self.scientific_spec)

    def to_dict(self) -> dict[str, Any]:
        """Expanded, JSON-compatible configuration for provenance and manifests."""
        return {
            **self.scientific_spec,
            "name": self.name,
            "execution": asdict(self.execution),
            "storage": _plain(asdict(self.storage)),
        }


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[str, Any]:
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise yaml.constructor.ConstructorError(
                    problem="Mapping keys must be strings", problem_mark=key_node.start_mark
                )
            if key in result:
                raise yaml.constructor.ConstructorError(
                    problem=f"Duplicate key {key!r}", problem_mark=key_node.start_mark
                )
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _mapping(
    value: Any, field: str, *, required: tuple[str, ...] = (), optional: tuple[str, ...] | None = ()
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or any(type(key) is not str for key in value):
        raise ValueError(f"{field} must be a mapping with string keys")
    missing = set(required) - value.keys()
    if missing:
        raise ValueError(f"{field} is missing required keys: {', '.join(sorted(missing))}")
    if optional is not None:
        unknown = value.keys() - set(required) - set(optional)
        if unknown:
            raise ValueError(f"{field} has unknown keys: {', '.join(sorted(unknown))}")
    return value


def _string(value: Any, field: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value


def _sequence(value: Any, field: str, *, empty: bool = False) -> list[Any] | tuple[Any, ...]:
    if not isinstance(value, (list, tuple)) or (not empty and not value):
        raise ValueError(f"{field} must be {'a' if empty else 'a nonempty'} sequence")
    return value


def _unique(values: tuple[Any, ...], field: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"{field} contains duplicates")


def _int(value: Any, field: str, *, low: int = 1, high: int | None = None) -> int:
    if type(value) is not int or value < low or (high is not None and value > high):
        limits = f"in [{low}, {high}]" if high is not None else f">= {low}"
        raise ValueError(f"{field} must be an integer {limits}")
    return value


def _number(value: Any, field: str) -> float:
    if type(value) is int and abs(value) <= 2**53:
        return float(value)
    if type(value) is float and math.isfinite(value):
        return 0.0 if value == 0 else value
    raise ValueError(f"{field} must be a finite number")


def _probability(value: Any, field: str) -> float:
    result = _number(value, field)
    if not 0 <= result < 0.5:
        raise ValueError(f"{field} must be in [0, 0.5)")
    return result


def _bool(value: Any, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return value


def _points(experiment: Mapping[str, Any]) -> tuple[PhysicalPoint, ...]:
    distances = tuple(
        _int(d, "experiment.distances", low=3)
        for d in _sequence(experiment["distances"], "experiment.distances")
    )
    _unique(distances, "experiment.distances")
    if any(d % 2 == 0 for d in distances):
        raise ValueError("experiment.distances must contain odd distances")
    probabilities = tuple(
        _probability(p, "experiment.p_values")
        for p in _sequence(experiment["p_values"], "experiment.p_values")
    )
    _unique(probabilities, "experiment.p_values")
    rounds = experiment["rounds"]
    if rounds != "distance":
        rounds = _int(rounds, "experiment.rounds (or 'distance')")
    noise = _mapping(experiment["noise"], "experiment.noise", required=NOISE_KNOBS)
    noise = {
        key: value if value == "p" else _probability(value, f"experiment.noise.{key} (or 'p')")
        for key, value in noise.items()
    }
    return tuple(
        PhysicalPoint(
            distance,
            p,
            distance if rounds == "distance" else rounds,
            {key: p if value == "p" else value for key, value in noise.items()},
        )
        for distance, p in product(distances, probabilities)
    )


def _cases(decoders: Any, modes: tuple[str, ...]) -> tuple[DecoderCase, ...]:
    cases = []
    ids = set()
    for index, value in enumerate(_sequence(decoders, "decoders")):
        field = f"decoders[{index}]"
        decoder = _mapping(
            value,
            field,
            required=("id", "adapter"),
            optional=("parameters", "mode_overrides", "metadata"),
        )
        ident = _string(decoder["id"], f"{field}.id")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", ident):
            raise ValueError(f"{field}.id must use letters, digits, underscores or hyphens")
        if ident in ids:
            raise ValueError(f"Duplicate decoder id: {ident!r}")
        ids.add(ident)
        adapter = _string(decoder["adapter"], f"{field}.adapter")
        if adapter not in ("pymatching", "relay_bp") and not re.fullmatch(_FACTORY_PATH, adapter):
            raise ValueError(f"{field}.adapter must be a built-in name or module:factory")
        default_metadata = RELAY_METADATA if adapter == "relay_bp" else ()
        metadata = tuple(
            _string(name, f"{field}.metadata")
            for name in _sequence(
                decoder.get("metadata", default_metadata), f"{field}.metadata", empty=True
            )
        )
        _unique(metadata, f"{field}.metadata")
        if any(not re.fullmatch(_METADATA_NAME, name) for name in metadata):
            raise ValueError(f"{field}.metadata entries must be namespaced")
        if adapter in ("pymatching", "relay_bp") and set(metadata) != set(default_metadata):
            raise ValueError(f"{field}.metadata must be {list(default_metadata)!r} for {adapter}")
        if adapter == "relay_bp":
            metadata = RELAY_METADATA
        allowed = {
            "pymatching": ("enable_correlations",),
            "relay_bp": tuple(RELAY_DEFAULTS),
        }.get(adapter)
        common = _mapping(decoder.get("parameters", {}), f"{field}.parameters", optional=allowed)
        overrides = _mapping(
            decoder.get("mode_overrides", {}), f"{field}.mode_overrides", optional=modes
        )
        for mode in modes:
            mode_field = f"{field}.mode_overrides.{mode}"
            override = _mapping(overrides.get(mode, {}), mode_field, optional=allowed)
            parameters = {**common, **override}
            if adapter == "pymatching":
                enable = _bool(
                    parameters.get("enable_correlations", mode == "xyz"),
                    f"{mode_field}.enable_correlations",
                )
                if enable != (mode == "xyz"):
                    raise ValueError(f"{mode_field}.enable_correlations must be {mode == 'xyz'}")
                parameters = {"enable_correlations": enable}
            elif adapter == "relay_bp":
                parameters = _relay(parameters, f"{field} ({mode})")
            cases.append(DecoderCase(f"{ident}:{mode}", ident, adapter, mode, parameters, metadata))
    return tuple(cases)


def _relay(parameters: Mapping[str, Any], field: str) -> dict[str, Any]:
    resolved = {**RELAY_DEFAULTS, **parameters}
    for key in ("implementation", "stopping_criterion"):
        if resolved[key] != RELAY_DEFAULTS[key]:
            raise ValueError(f"{field}.{key} must be {RELAY_DEFAULTS[key]!r}")
    if _bool(resolved["logging"], f"{field}.logging"):
        raise ValueError(f"{field}.logging must be false")
    for key in ("data_scale_value", "max_data_value", "min_log_prior_ratio", "explicit_gammas"):
        if resolved[key] is not None:
            raise ValueError(f"{field}.{key} must be null in schema version 1")
    if resolved["alpha"] is not None:
        resolved["alpha"] = _number(resolved["alpha"], f"{field}.alpha")
    for key in ("alpha_iteration_scaling_factor", "gamma0"):
        resolved[key] = _number(resolved[key], f"{field}.{key}")
    minimums = {
        "pre_iter": 1,
        "num_sets": 0,
        "stop_nconv": 1,
    }
    for key, minimum in minimums.items():
        resolved[key] = _int(resolved[key], f"{field}.{key}", low=minimum, high=2**32 - 1)
    resolved["set_max_iter"] = _int(
        resolved["set_max_iter"],
        f"{field}.set_max_iter",
        low=int(resolved["num_sets"] > 0),
        high=2**32 - 1,
    )
    iterations = resolved["pre_iter"] + resolved["num_sets"] * resolved["set_max_iter"]
    if iterations >= 2**32:
        raise ValueError(f"{field} total iteration budget must fit uint32")
    resolved["seed"] = _int(resolved["seed"], f"{field}.seed", low=0, high=2**64 - 1)
    interval = _sequence(resolved["gamma_dist_interval"], f"{field}.gamma_dist_interval")
    if len(interval) != 2:
        raise ValueError(f"{field}.gamma_dist_interval must be an increasing pair of numbers")
    low, high = (_number(value, f"{field}.gamma_dist_interval") for value in interval)
    if low >= high or not math.isfinite(high - low):
        raise ValueError(f"{field}.gamma_dist_interval must be increasing with finite width")
    resolved["gamma_dist_interval"] = (low, high)
    return resolved


def _sampling(value: Any) -> SamplingSpec:
    sampling = _mapping(
        value, "sampling", required=("shots_per_point", "root_seed"), optional=("backend",)
    )
    if sampling.get("backend", "dem") != "dem":
        raise ValueError("sampling.backend must be 'dem'")
    return SamplingSpec(
        shots_per_point=_int(
            sampling["shots_per_point"], "sampling.shots_per_point", high=2**63 - 1
        ),
        root_seed=_int(sampling["root_seed"], "sampling.root_seed", low=0, high=2**64 - 1),
    )


def _bytes(value: Any, field: str) -> int:
    if isinstance(value, str):
        match = re.fullmatch(r"([1-9][0-9]*)\s*(B|KiB|MiB|GiB|TiB)", value)
        if match:
            magnitude, unit = match.groups()
            return int(magnitude) * 1024 ** ("B", "KiB", "MiB", "GiB", "TiB").index(unit)
        raise ValueError(f"{field} must be positive bytes or a size such as '24GiB'")
    return _int(value, field)


def _duration(value: Any, field: str) -> float:
    if isinstance(value, str):
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([smh])", value)
        if match:
            magnitude, unit = match.groups()
            value = float(magnitude) * {"s": 1, "m": 60, "h": 3600}[unit]
        else:
            raise ValueError(f"{field} must be positive seconds or an interval such as '5m'")
    result = _number(value, field)
    if result <= 0:
        raise ValueError(f"{field} must be positive")
    return result


def _auto(mapping: Mapping[str, Any], key: str, field: str, parse: Any) -> Any:
    value = mapping.get(key, "auto")
    return None if value == "auto" else parse(value, f"{field}.{key}")


def _execution(value: Any) -> ExecutionSpec:
    execution = _mapping(value, "execution", optional=("cpus", "memory_limit", "tuning"))
    fields = tuple(ExecutionTuning.__dataclass_fields__)
    tuning = _mapping(execution.get("tuning", {}), "execution.tuning", optional=fields)
    return ExecutionSpec(
        cpus=_auto(execution, "cpus", "execution", _int),
        memory_limit=_auto(execution, "memory_limit", "execution", _bytes),
        tuning=ExecutionTuning(
            **{key: _auto(tuning, key, "execution.tuning", _int) for key in fields}
        ),
    )


def _storage(value: Any, base_dir: Path) -> StorageSpec:
    storage = _mapping(
        value,
        "storage",
        required=("path",),
        optional=(
            "format",
            "scratch_directory",
            "checkpoint_interval",
            "compaction",
            "save_detectors",
            "tuning",
        ),
    )
    if storage.get("format", "parquet") != "parquet":
        raise ValueError("storage.format must be 'parquet'")
    if _bool(storage.get("save_detectors", False), "storage.save_detectors"):
        raise ValueError("storage.save_detectors must be false in schema version 1")
    fields = tuple(StorageTuning.__dataclass_fields__)
    tuning = _mapping(storage.get("tuning", {}), "storage.tuning", optional=fields)
    resolved = StorageTuning(
        **{key: _auto(tuning, key, "storage.tuning", _bytes) for key in fields}
    )
    if (
        resolved.row_group_bytes is not None
        and resolved.segment_bytes is not None
        and resolved.row_group_bytes > resolved.segment_bytes
    ):
        raise ValueError("storage.tuning.row_group_bytes must be <= segment_bytes")

    def path(value: Any, field: str) -> Path:
        return (base_dir / _string(value, field)).resolve()

    return StorageSpec(
        path=path(storage["path"], "storage.path"),
        scratch_directory=_auto(storage, "scratch_directory", "storage", path),
        checkpoint_interval=_auto(storage, "checkpoint_interval", "storage", _duration),
        compaction=_auto(storage, "compaction", "storage", _bool),
        tuning=resolved,
    )
