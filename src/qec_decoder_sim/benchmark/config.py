"""Validate and resolve the version-one benchmark configuration."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from ..dem_manager import DemMatrixSpec

if TYPE_CHECKING:
    from .dataset.policy import LoggingSpec

GENERATOR = "stim.surface_code.rotated_memory_z"
COLOR_PROVIDER = "builtin.superdense_color_memory"
BB_PROVIDER = "builtin.gong_bb_memory"
PAPER_PROVIDER = "builtin.relay_paper_memory"
PAPER_RELAY = "paper_relay_check_matrices"
MATRIX_RELAY = "relay_bp_matrix"
CHROMOBIUS_STOCK = "chromobius_stock"
COLOR_PROFILE = "chromobius.uniform_depolarizing.v1"
BB_PROFILE = "gong.ibm_circuit_noise.v1"
PAPER_PROFILE = "relay.uniform_circuit.v1"
_BB_CODES = {"bb72": (72, 6), "bb144": (144, 12)}
_PAPER_FAMILIES = {"surface": (121, 1, 11), "bb144": (144, 12, 12)}
_PROFILES = {COLOR_PROVIDER: COLOR_PROFILE, BB_PROVIDER: BB_PROFILE, PAPER_PROVIDER: PAPER_PROFILE}
NOISE_KNOBS = (
    "after_clifford_depolarization",
    "before_round_data_depolarization",
    "before_measure_flip_probability",
    "after_reset_flip_probability",
)
MODES = ("xyz", "z_only")
RELAY_METADATA = ("relay_bp.iterations", "relay_bp.converged")
RELAY_ADAPTERS = ("relay_bp", PAPER_RELAY, MATRIX_RELAY)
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
class CircuitSpec:
    """One validated physical point, independent of decoders and execution."""

    provider: str
    parameters: Mapping[str, Any]
    provider_version: int = 1
    artifact_path: Path | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.provider, str)
            or self.provider not in _PROFILES
            or (type(self.provider_version) is not int or self.provider_version != 1)
        ):
            raise ValueError(
                f"Unsupported provider/version {self.provider!r}/{self.provider_version}"
            )
        if self.provider == PAPER_PROVIDER:
            values = _mapping(
                self.parameters,
                "circuit.parameters",
                required=("family", "p", "sha256"),
                optional=("rounds", "memory_basis", "noise_profile"),
            )
            family = _string(values["family"], "circuit.parameters.family")
            if family not in _PAPER_FAMILIES:
                raise ValueError(f"Unknown Relay paper circuit family {family!r}")
            rounds = _PAPER_FAMILIES[family][2]
            if "rounds" in values and _int(values["rounds"], "circuit.parameters.rounds") != rounds:
                raise ValueError(f"The pinned {family} circuit uses {rounds} rounds")
            if (
                values.get("memory_basis", "Z") != "Z"
                or values.get("noise_profile", PAPER_PROFILE) != PAPER_PROFILE
            ):
                raise ValueError(
                    "Relay paper circuits require Z memory and the pinned noise profile"
                )
            sha256 = _string(values["sha256"], "circuit.parameters.sha256")
            if not re.fullmatch(r"[0-9a-f]{64}", sha256):
                raise ValueError("Relay paper circuit sha256 must be 64 lowercase hex digits")
            if not isinstance(self.artifact_path, Path) or not self.artifact_path.is_absolute():
                raise ValueError("Relay paper circuit requires a resolved artifact path")
            object.__setattr__(
                self,
                "parameters",
                _freeze(
                    {
                        "family": family,
                        "p": _probability(values["p"], "circuit.parameters.p"),
                        "sha256": sha256,
                        "rounds": rounds,
                        "memory_basis": "Z",
                        "noise_profile": PAPER_PROFILE,
                    },
                    "parameters",
                ),
            )
            return
        if self.artifact_path is not None:
            raise ValueError("Only the Relay paper provider accepts an artifact path")
        family_key = "distance" if self.provider == COLOR_PROVIDER else "code"
        flag = "convert_to_cz" if self.provider == COLOR_PROVIDER else "hzh"
        values = _mapping(
            self.parameters,
            "circuit.parameters",
            required=(family_key, "rounds", "p"),
            optional=("memory_basis", "noise_profile", flag),
        )
        if self.provider == COLOR_PROVIDER:
            distance = _int(values["distance"], "circuit.parameters.distance", low=3)
            if distance % 2 == 0:
                raise ValueError("Color distance must be odd")
        elif _string(values["code"], "circuit.parameters.code") not in _BB_CODES:
            raise ValueError(f"Unknown Gong BB code {values['code']!r}")
        if values.get("memory_basis", "Z") != "Z":
            raise ValueError("Standard circuit providers support memory_basis Z")
        profile = _PROFILES[self.provider]
        if values.get("noise_profile", profile) != profile:
            raise ValueError(f"Unsupported noise profile for {self.provider}: expected {profile}")
        if _bool(values.get(flag, False), f"circuit.parameters.{flag}"):
            raise ValueError(f"The pinned noise profile requires {flag}: false")
        object.__setattr__(
            self,
            "parameters",
            _freeze(
                {
                    family_key: values[family_key],
                    "rounds": _int(
                        values["rounds"],
                        "circuit.parameters.rounds",
                        low=2 if self.provider == COLOR_PROVIDER else 1,
                    ),
                    "p": _probability(values["p"], "circuit.parameters.p"),
                    "memory_basis": "Z",
                    "noise_profile": profile,
                    flag: False,
                },
                "parameters",
            ),
        )

    @property
    def id(self) -> str:
        return _digest(self.to_dict())

    @property
    def distance(self) -> int:
        if self.provider == COLOR_PROVIDER:
            return self.parameters["distance"]
        if self.provider == PAPER_PROVIDER:
            return _PAPER_FAMILIES[self.parameters["family"]][2]
        return _BB_CODES[self.parameters["code"]][1]

    @property
    def n(self) -> int:
        if self.provider == COLOR_PROVIDER:
            return (3 * self.distance**2 + 1) // 4
        if self.provider == PAPER_PROVIDER:
            return _PAPER_FAMILIES[self.parameters["family"]][0]
        return _BB_CODES[self.parameters["code"]][0]

    @property
    def k(self) -> int:
        if self.provider == PAPER_PROVIDER:
            return _PAPER_FAMILIES[self.parameters["family"]][1]
        return 1 if self.provider == COLOR_PROVIDER else 12

    @property
    def construction(self) -> str:
        if self.provider == COLOR_PROVIDER:
            return f"superdense_d{self.distance}_z"
        if self.provider == PAPER_PROVIDER:
            return f"relay_paper_{self.parameters['family']}_z"
        return self.parameters["code"]

    @property
    def rounds(self) -> int:
        return self.parameters["rounds"]

    @property
    def p(self) -> float:
        return self.parameters["p"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "provider_version": self.provider_version,
            "parameters": _plain(self.parameters),
            "construction": self.construction,
            "n": self.n,
            "k": self.k,
            "distance": self.distance,
            "rounds": self.rounds,
            "p": self.p,
            "noise_profile": self.parameters["noise_profile"],
        }


@dataclass(frozen=True, slots=True)
class DecoderCase:
    id: str
    decoder: str
    adapter: str
    mode: str
    parameters: Mapping[str, Any]
    metadata: tuple[str, ...]
    preprocessing: DemMatrixSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameters", _freeze(self.parameters, "parameters"))
        object.__setattr__(self, "metadata", tuple(self.metadata))
        if self.preprocessing is not None and not isinstance(self.preprocessing, DemMatrixSpec):
            raise TypeError("preprocessing must be a DemMatrixSpec")

    def __setstate__(self, state: list) -> None:
        # Frozen slotted dataclasses pickle positionally. Older cases omit preprocessing.
        self.__init__(*state)

    def parameter_dict(self) -> dict[str, Any]:
        return _plain(self.parameters)

    def to_dict(self) -> dict[str, Any]:
        result = {
            "id": self.id,
            "decoder": self.decoder,
            "adapter": self.adapter,
            "mode": self.mode,
            "parameters": self.parameter_dict(),
            "metadata": list(self.metadata),
        }
        if self.preprocessing is not None:
            result["preprocessing"] = self.preprocessing.to_dict()
        return result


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
class AnalysisSpec:
    metric: str
    confidence_level: float = 0.95
    interval: str = "clopper_pearson"

    def __post_init__(self) -> None:
        if not isinstance(self.metric, str) or self.metric not in {
            "logical_bit_parity_per_round",
            "logical_block_survival_per_round",
            "sinter_piece_error_per_round",
        }:
            raise ValueError(f"Unsupported analysis metric {self.metric!r}")
        level = _number(self.confidence_level, "analysis.confidence_level")
        if not 0 < level < 1:
            raise ValueError("analysis.confidence_level must be between zero and one")
        if self.interval != "clopper_pearson":
            raise ValueError("analysis.interval must be clopper_pearson")
        object.__setattr__(self, "confidence_level", level)

    @property
    def id(self) -> str:
        return _digest(asdict(self))


@dataclass(frozen=True, slots=True)
class ExperimentSpec:
    name: str
    generator: str
    points: tuple[PhysicalPoint | CircuitSpec, ...]
    cases: tuple[DecoderCase, ...]
    sampling: SamplingSpec
    execution: ExecutionSpec
    storage: StorageSpec
    schema_version: int = 1
    analysis: AnalysisSpec | None = None
    logging: LoggingSpec | None = None

    def __post_init__(self) -> None:
        if any(case.preprocessing is not None for case in self.cases):
            raise ValueError("Decoder preprocessing requires a schema-v3 dataset")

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
        if (
            isinstance(data, Mapping)
            and type(data.get("schema_version")) is int
            and data["schema_version"] == 2
        ):
            return _experiment_v2(data, Path(base_dir).resolve())
        root = _mapping(
            data,
            "config",
            required=("schema_version", "experiment", "sampling", "decoders", "storage"),
            optional=("execution",),
        )
        if type(root["schema_version"]) is not int or root["schema_version"] != 1:
            raise ValueError("schema_version must be 1 or 2")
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
        execution, logging = _legacy_execution(root.get("execution", {}))
        return cls(
            name,
            GENERATOR,
            _points(experiment),
            _cases(root["decoders"], modes),
            _sampling(root["sampling"]),
            execution,
            _storage(root["storage"], Path(base_dir).resolve()),
            logging=logging,
        )

    @property
    def expanded_cases(self) -> Iterator[tuple[PhysicalPoint | CircuitSpec, DecoderCase]]:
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
        result = {
            **self.scientific_spec,
            "name": self.name,
            "execution": asdict(self.execution),
            "storage": _plain(asdict(self.storage)),
        }
        if self.logging is not None:
            result["execution"]["logging"] = asdict(self.logging)
        if self.analysis is not None:
            result["analysis"] = {**asdict(self.analysis), "id": self.analysis.id}
        return result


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


def _experiment_v2(data: Mapping[str, Any], base_dir: Path) -> ExperimentSpec:
    root = _mapping(
        data,
        "config",
        required=("schema_version", "experiment", "sampling", "decoders", "storage"),
        optional=("execution", "analysis"),
    )
    experiment = _mapping(root["experiment"], "experiment", required=("name", "circuit"))
    circuit = _mapping(
        experiment["circuit"],
        "experiment.circuit",
        required=("provider", "provider_version", "parameters"),
    )
    provider = _string(circuit["provider"], "experiment.circuit.provider")
    if provider not in _PROFILES:
        raise ValueError(f"Unsupported circuit provider {provider!r}")
    if provider == PAPER_PROVIDER:
        params = _mapping(
            circuit["parameters"],
            "experiment.circuit.parameters",
            required=("family", "p", "path", "sha256"),
            optional=("rounds", "memory_basis", "noise_profile"),
        )
        path = _string(params["path"], "experiment.circuit.parameters.path")
        point = CircuitSpec(
            provider,
            {key: val for key, val in params.items() if key != "path"},
            circuit["provider_version"],
            (base_dir / path).resolve(),
        )
        return _finish_v2(root, experiment, provider, (point,), base_dir)
    color = provider == COLOR_PROVIDER
    sweep_key, point_key = ("distances", "distance") if color else ("codes", "code")
    flag = "convert_to_cz" if color else "hzh"
    params = _mapping(
        circuit["parameters"],
        "experiment.circuit.parameters",
        required=(sweep_key, "rounds", "p_values"),
        optional=("memory_basis", "noise_profile", flag),
    )
    construction_values = tuple(_sequence(params[sweep_key], sweep_key))
    probability_values = tuple(
        _probability(p, "p_values") for p in _sequence(params["p_values"], "p_values")
    )
    _unique(probability_values, "p_values")
    if color:
        construction_values = tuple(_int(item, sweep_key, low=3) for item in construction_values)
    else:
        construction_values = tuple(_string(item, sweep_key) for item in construction_values)
        if any(item not in _BB_CODES for item in construction_values):
            raise ValueError("Gong BB codes must use bb72 or bb144")
    _unique(construction_values, sweep_key)
    rounds = params["rounds"]
    selector = "distance" if color else "nominal_distance"
    if rounds != selector:
        rounds = _int(rounds, f"rounds (integer or {selector!r})", low=2 if color else 1)
    common = {key: params[key] for key in ("memory_basis", "noise_profile", flag) if key in params}
    points = []
    for construction, p in product(construction_values, probability_values):
        distance = construction if color else _BB_CODES[construction][1]
        points.append(
            CircuitSpec(
                provider,
                {
                    **common,
                    point_key: construction,
                    "p": p,
                    "rounds": distance if rounds == selector else rounds,
                },
                circuit["provider_version"],
            )
        )
    return _finish_v2(root, experiment, provider, tuple(points), base_dir)


def _finish_v2(root, experiment, provider, points, base_dir) -> ExperimentSpec:
    analysis_values = _mapping(
        root.get("analysis", {}),
        "analysis",
        optional=("metric", "confidence_level", "interval"),
    )
    analysis = AnalysisSpec(
        **{
            "metric": {
                COLOR_PROVIDER: "logical_bit_parity_per_round",
                BB_PROVIDER: "logical_block_survival_per_round",
                PAPER_PROVIDER: "sinter_piece_error_per_round",
            }[provider],
            **analysis_values,
        }
    )
    if provider == BB_PROVIDER and analysis.metric == "logical_bit_parity_per_round":
        raise ValueError("Gong BB block analysis requires logical_block_survival_per_round")
    execution, logging = _legacy_execution(root.get("execution", {}))
    return ExperimentSpec(
        _string(experiment["name"], "experiment.name"),
        provider,
        points,
        _cases(root["decoders"], None),
        _sampling(root["sampling"]),
        execution,
        _storage(root["storage"], base_dir),
        schema_version=2,
        analysis=analysis,
        logging=logging,
    )


def _matrix_spec(value: Any, field: str) -> DemMatrixSpec:
    selection = _mapping(
        value, field, optional=("version", "input_dem", "merge_policy", "observable_conflicts")
    )
    try:
        return DemMatrixSpec(**selection)
    except ValueError as error:
        raise ValueError(f"{field}: {error}") from error


def _validate_matrix_relay_preprocessing(spec: DemMatrixSpec | None) -> None:
    if spec is None:
        raise ValueError(f"{MATRIX_RELAY} requires explicit matrix preprocessing")
    if spec.input_dem != "raw":
        raise ValueError(f"{MATRIX_RELAY} requires input_dem='raw'")


def _cases(
    decoders: Any, modes: tuple[str, ...] | None, *, allow_preprocessing: bool = False
) -> tuple[DecoderCase, ...]:
    cases = []
    ids = set()
    optional = ("parameters", "mode_overrides", "metadata")
    if allow_preprocessing:
        optional += ("preprocessing",)
    for index, value in enumerate(_sequence(decoders, "decoders")):
        field = f"decoders[{index}]"
        decoder = _mapping(
            value,
            field,
            required=("id", "adapter") if modes is not None else ("id", "adapter", "views"),
            optional=optional,
        )
        ident = _string(decoder["id"], f"{field}.id")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", ident):
            raise ValueError(f"{field}.id must use letters, digits, underscores or hyphens")
        if ident in ids:
            raise ValueError(f"Duplicate decoder id: {ident!r}")
        ids.add(ident)
        adapter = _string(decoder["adapter"], f"{field}.adapter")
        if adapter == MATRIX_RELAY and not allow_preprocessing:
            raise ValueError(f"{field}.adapter {MATRIX_RELAY} requires schema_version 3")
        builtin = adapter in ("pymatching", "relay_bp", MATRIX_RELAY) or (
            adapter in ("chromobius", CHROMOBIUS_STOCK, PAPER_RELAY) and modes is None
        )
        if not builtin and not re.fullmatch(_FACTORY_PATH, adapter):
            raise ValueError(f"{field}.adapter must be a built-in name or module:factory")
        preprocessing = None
        if "preprocessing" in decoder:
            if builtin and adapter != MATRIX_RELAY:
                raise ValueError(f"{field}.preprocessing is unsupported by {adapter}")
            preprocessing = _matrix_spec(decoder["preprocessing"], f"{field}.preprocessing")
        if adapter == MATRIX_RELAY:
            _validate_matrix_relay_preprocessing(preprocessing)
        requested = modes
        if requested is None:
            requested = tuple(
                _string(view, f"{field}.views")
                for view in _sequence(decoder["views"], f"{field}.views")
            )
            _unique(requested, f"{field}.views")
            if set(requested) - set(MODES):
                raise ValueError(f"{field}.views must use {', '.join(MODES)}")
        default_metadata = RELAY_METADATA if adapter in RELAY_ADAPTERS else ()
        metadata = tuple(
            _string(name, f"{field}.metadata")
            for name in _sequence(
                decoder.get("metadata", default_metadata), f"{field}.metadata", empty=True
            )
        )
        _unique(metadata, f"{field}.metadata")
        if any(not re.fullmatch(_METADATA_NAME, name) for name in metadata):
            raise ValueError(f"{field}.metadata entries must be namespaced")
        if builtin and set(metadata) != set(default_metadata):
            raise ValueError(f"{field}.metadata must be {list(default_metadata)!r} for {adapter}")
        if adapter in RELAY_ADAPTERS:
            metadata = RELAY_METADATA
        allowed = {
            "pymatching": ("enable_correlations",),
            "relay_bp": tuple(RELAY_DEFAULTS),
            MATRIX_RELAY: tuple(RELAY_DEFAULTS),
            PAPER_RELAY: (*RELAY_DEFAULTS, "input_dem"),
            "chromobius": (),
            CHROMOBIUS_STOCK: (),
        }.get(adapter)
        common = _mapping(decoder.get("parameters", {}), f"{field}.parameters", optional=allowed)
        overrides = _mapping(
            decoder.get("mode_overrides", {}), f"{field}.mode_overrides", optional=requested
        )
        for mode in requested:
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
            elif adapter in ("relay_bp", MATRIX_RELAY):
                parameters = _relay(parameters, f"{field} ({mode})")
            elif adapter == PAPER_RELAY:
                parameters = _paper_relay(parameters, f"{field} ({mode})")
            cases.append(
                DecoderCase(
                    f"{ident}:{mode}", ident, adapter, mode, parameters, metadata, preprocessing
                )
            )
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


def _paper_relay(parameters: Mapping[str, Any], field: str) -> dict[str, Any]:
    checked = _mapping(parameters, field, required=("input_dem",), optional=tuple(RELAY_DEFAULTS))
    input_dem = checked["input_dem"]
    if input_dem not in ("raw", "decomposed"):
        raise ValueError(f"{field}.input_dem must be 'raw' or 'decomposed'")
    native = _relay({key: value for key, value in checked.items() if key != "input_dem"}, field)
    return {"input_dem": input_dem, **native}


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


def _legacy_execution(value: Any) -> tuple[ExecutionSpec, LoggingSpec | None]:
    settings = dict(_mapping(value, "execution", optional=None))
    logging = None
    if "logging" in settings:
        from .dataset.policy import parse_logging

        logging = parse_logging(settings.pop("logging"))
    return _execution(settings), logging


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
