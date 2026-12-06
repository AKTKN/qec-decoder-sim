"""Schema-v3 dataset configuration and sweep selection."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal, InvalidOperation
from itertools import product
from pathlib import Path, PurePosixPath
from typing import Any, TypeVar

import yaml

from ..config import (
    _BB_CODES,
    _PAPER_FAMILIES,
    BB_PROVIDER,
    COLOR_PROVIDER,
    GENERATOR,
    NOISE_KNOBS,
    PAPER_PROVIDER,
    AnalysisSpec,
    CircuitSpec,
    DecoderCase,
    ExecutionSpec,
    PhysicalPoint,
    SamplingSpec,
    StorageSpec,
    _cases,
    _digest,
    _execution,
    _int,
    _mapping,
    _plain,
    _probability,
    _sequence,
    _storage,
    _string,
    _unique,
    _UniqueKeyLoader,
)
from .policy import LoggingSpec, StoppingPolicy, parse_logging

_METRICS = {
    GENERATOR: "logical_bit_parity_per_round",
    COLOR_PROVIDER: "logical_bit_parity_per_round",
    BB_PROVIDER: "logical_block_survival_per_round",
    PAPER_PROVIDER: "sinter_piece_error_per_round",
}
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_ANALYSIS_FIELDS = ("metric", "confidence_level", "interval")
_POLICY_FIELDS = ("max_errors", "target_relative_ci_half_width", "confidence_level", "error_metric")
_T = TypeVar("_T")


class _SchemaYamlLoader(_UniqueKeyLoader):
    """Extend duplicate-key checking with v3 numeric lexeme checks."""

    _strict_floats = False

    def get_single_data(self) -> Any:
        root = self.get_single_node()
        if isinstance(root, yaml.MappingNode):
            self._strict_floats = any(
                isinstance(key, yaml.ScalarNode)
                and key.value == "schema_version"
                and isinstance(value, yaml.ScalarNode)
                and value.tag == "tag:yaml.org,2002:int"
                and self.construct_yaml_int(value) in (3, 4)
                for key, value in root.value
            )
        return None if root is None else self.construct_document(root)

    def construct_yaml_float(self, node: yaml.ScalarNode) -> float:
        value = super().construct_yaml_float(node)
        if self._strict_floats:
            problem = None
            if not math.isfinite(value):
                problem = "Floating-point values must be finite"
            elif value == 0:
                token = self.construct_scalar(node).replace("_", "")
                try:
                    # The SafeLoader accepts sexagesimal as well as decimal floats.
                    if any(Decimal(part) != 0 for part in token.split(":")):
                        problem = "Floating-point value is too small to represent"
                except InvalidOperation:
                    problem = "Floating-point value is outside the supported range"
            if problem is not None:
                raise yaml.constructor.ConstructorError(
                    problem=problem, problem_mark=node.start_mark
                )
        return value


_SchemaYamlLoader.add_constructor("tag:yaml.org,2002:float", _SchemaYamlLoader.construct_yaml_float)


def load_config_yaml(path: str | Path) -> Any:
    """Read a single config document before dispatching by schema version."""
    path = Path(path)
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_SchemaYamlLoader)
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid YAML in {path}: {error}") from error


@dataclass(frozen=True, slots=True)
class DatasetAnalysisSpec:
    """Display preferences independent of the Wilson stopping policy."""

    metric: str
    confidence_level: float = 0.95
    interval: str = "wilson"

    def __post_init__(self) -> None:
        metric = "logical_block_survival_per_round" if self.metric == "logical_endpoint" else self.metric
        checked = AnalysisSpec(metric, self.confidence_level)
        object.__setattr__(self, "confidence_level", checked.confidence_level)
        if self.interval not in ("wilson", "clopper_pearson"):
            raise ValueError("analysis.interval must be wilson or clopper_pearson")

    @property
    def id(self) -> str:
        return _digest(asdict(self))


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    """A named dataset sweep with a default per-case stopping policy."""

    name: str
    generator: str
    points: tuple[PhysicalPoint | CircuitSpec, ...]
    cases: tuple[DecoderCase, ...]
    policy: StoppingPolicy
    root_seed: int
    execution: ExecutionSpec
    storage: StorageSpec
    analysis: DatasetAnalysisSpec
    logging: LoggingSpec = field(default_factory=LoggingSpec)
    schema_version: int = 3

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9_-]{0,63}", self.name
        ):
            raise ValueError(
                "experiment.name must be a lowercase dataset slug of up to 64 characters"
            )
        _int(self.root_seed, "sampling.root_seed", low=0, high=2**64 - 1)
        if type(self.schema_version) is not int or self.schema_version != 3:
            raise ValueError("schema_version must be 3 for datasets")
        if not self.points or not self.cases:
            raise ValueError("A dataset requires at least one physical point and decoder case")

    @property
    def sampling(self) -> SamplingSpec:
        """Adapt the policy cap to the fixed-width native point executor."""
        return SamplingSpec(self.policy.max_shots, self.root_seed)

    @classmethod
    def from_yaml(cls, path: str | Path) -> DatasetSpec:
        path = Path(path).resolve()
        return cls.from_mapping(load_config_yaml(path), base_dir=path.parent)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: str | Path = ".") -> DatasetSpec:
        root = _mapping(
            data,
            "config",
            required=("schema_version", "experiment", "sampling", "decoders", "storage"),
            optional=("execution", "analysis"),
        )
        if type(root["schema_version"]) is not int or root["schema_version"] != 3:
            raise ValueError("schema_version must be 3 for datasets")
        base = Path(base_dir).resolve()
        experiment = _mapping(root["experiment"], "experiment", required=("name", "circuit"))
        circuit = _mapping(
            experiment["circuit"],
            "experiment.circuit",
            required=("provider", "provider_version", "parameters"),
        )
        provider = _string(circuit["provider"], "experiment.circuit.provider")
        version = _int(circuit["provider_version"], "experiment.circuit.provider_version", high=1)
        points = _circuit_points(provider, version, circuit["parameters"], base)
        sampling = _mapping(
            root["sampling"],
            "sampling",
            required=("max_shots", "root_seed"),
            optional=("backend", *_POLICY_FIELDS),
        )
        if sampling.get("backend", "dem") != "dem":
            raise ValueError("sampling.backend must be 'dem'")
        policy = StoppingPolicy(
            max_shots=sampling["max_shots"],
            **{key: sampling[key] for key in _POLICY_FIELDS if key in sampling},
        )
        execution = dict(_mapping(root.get("execution", {}), "execution", optional=None))
        logging = parse_logging(execution.pop("logging", {}))
        display = _mapping(root.get("analysis", {}), "analysis", optional=_ANALYSIS_FIELDS)
        analysis = DatasetAnalysisSpec(**{"metric": _METRICS[provider], **display})
        if analysis.metric == "logical_bit_parity_per_round" and any(
            isinstance(point, CircuitSpec) and point.k != 1 for point in points
        ):
            raise ValueError("Logical bit parity analysis requires a single observable")
        return cls(
            name=experiment["name"],
            generator=provider,
            points=points,
            cases=_cases(root["decoders"], None, allow_preprocessing=True),
            policy=policy,
            root_seed=sampling["root_seed"],
            execution=_execution(execution),
            storage=_storage(root["storage"], base),
            analysis=analysis,
            logging=logging,
        )

    def select(
        self,
        *,
        distances: Sequence[int] | None = None,
        p_values: Sequence[float | str] | None = None,
        decoders: Sequence[str] | None = None,
        modes: Sequence[str] | None = None,
        constructions: Sequence[str] | None = None,
    ) -> DatasetSpec:
        """Select a union within each dimension and intersect the chosen dimensions."""
        distance = _selector(distances, (p.distance for p in self.points), "distances", _int)
        probability = _selector(
            p_values, (p.p for p in self.points), "p_values", _point_probability
        )
        construction = _selector(
            constructions, (_construction(p) for p in self.points), "constructions", _string
        )
        decoder = _selector(decoders, (c.decoder for c in self.cases), "decoders", _string)
        mode = _selector(modes, (c.mode for c in self.cases), "modes", _string)
        points = tuple(
            p
            for p in self.points
            if p.distance in distance and p.p in probability and _construction(p) in construction
        )
        cases = tuple(c for c in self.cases if c.decoder in decoder and c.mode in mode)
        if not points or not cases:
            raise ValueError("Dataset selection is empty")
        return replace(self, points=points, cases=cases)

    def to_dict(self) -> dict[str, Any]:
        """Return a resolved configuration snapshot for provenance."""
        sampling = asdict(self.sampling)
        del sampling["shots_per_point"]
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "generator": self.generator,
            "points": [point.to_dict() for point in self.points],
            "cases": [case.to_dict() for case in self.cases],
            "sampling": {**sampling, **self.policy.to_dict()},
            "execution": {**self.execution.to_dict(), "logging": asdict(self.logging)},
            "storage": _plain(asdict(self.storage)),
            "analysis": {**asdict(self.analysis), "id": self.analysis.id},
        }


def _selector(
    requested: Sequence[Any] | None,
    available: Iterable[_T],
    field: str,
    normalize: Callable[[Any, str], _T],
) -> set[_T]:
    configured = set(available)
    if requested is None:
        return configured
    if not isinstance(requested, Sequence) or isinstance(requested, (str, bytes)) or not requested:
        raise ValueError(f"{field} must be a nonempty sequence of selectors")
    selected = {normalize(value, field) for value in requested}
    if missing := selected - configured:
        raise ValueError(f"{field} selectors do not match the configured sweep: {sorted(missing)}")
    return selected


def _construction(point: PhysicalPoint | CircuitSpec) -> str:
    return point.construction if isinstance(point, CircuitSpec) else "rotated_memory_z"


def _decimal_probability(value: str, field: str) -> Decimal:
    if not _DECIMAL.fullmatch(value):
        raise ValueError(f"{field} must be a finite probability")
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{field} must be a finite probability") from error


def _point_probability(value: Any, field: str) -> float:
    # PyYAML can leave tokens such as 1e-3 as text. Stim consumes float64.
    if isinstance(value, str):
        exact = _decimal_probability(value, field)
        parsed = float(exact)
        if exact != 0 and parsed == 0:
            raise ValueError(f"{field} is too small for a physical probability")
        value = parsed
    return _probability(value, field)


def _rounds(value: Any, distance: int, alias: str) -> int:
    if value == alias:
        return distance
    if isinstance(value, Mapping):
        setting = _mapping(value, "circuit.parameters.rounds", required=("distance_multiplier",))
        return distance * _int(setting["distance_multiplier"], "rounds.distance_multiplier")
    return _int(value, f"circuit.parameters.rounds (integer, {alias!r}, or distance multiplier)")


def _probabilities(params: Mapping[str, Any]) -> tuple[float, ...]:
    values = tuple(
        _point_probability(p, "circuit.parameters.p_values")
        for p in _sequence(params["p_values"], "circuit.parameters.p_values")
    )
    _unique(values, "circuit.parameters.p_values")
    return values


def _circuit_points(
    provider: str, version: int, value: object, base: Path
) -> tuple[PhysicalPoint | CircuitSpec, ...]:
    field = "circuit.parameters"
    if provider == PAPER_PROVIDER:
        return _paper_points(version, value, base)
    if provider == GENERATOR:
        params = _mapping(value, field, required=("distances", "p_values", "rounds", "noise"))
        distances = tuple(
            _int(d, "distances", low=3) for d in _sequence(params["distances"], "distances")
        )
        _unique(distances, "distances")
        if any(distance % 2 == 0 for distance in distances):
            raise ValueError("distances must contain odd distances")
        noise = _mapping(params["noise"], "circuit.parameters.noise", required=NOISE_KNOBS)
        return tuple(
            PhysicalPoint(
                distance,
                p,
                _rounds(params["rounds"], distance, "distance"),
                {
                    key: p if item == "p" else _point_probability(item, f"noise.{key}")
                    for key, item in noise.items()
                },
            )
            for distance, p in product(distances, _probabilities(params))
        )
    if provider not in (COLOR_PROVIDER, BB_PROVIDER):
        raise ValueError(f"Unsupported circuit provider {provider!r}")
    color = provider == COLOR_PROVIDER
    sweep_key, point_key = ("distances", "distance") if color else ("codes", "code")
    option_keys = ("memory_basis", "noise_profile", "convert_to_cz" if color else "hzh")
    params = _mapping(
        value, field, required=(sweep_key, "rounds", "p_values"), optional=option_keys
    )
    members = _sequence(params[sweep_key], sweep_key)
    if color:
        coordinates = tuple((_int(d, sweep_key, low=3), d) for d in members)
    else:
        codes = tuple(_string(item, sweep_key) for item in members)
        if any(code not in _BB_CODES for code in codes):
            raise ValueError("Gong BB codes must use bb72 or bb144")
        coordinates = tuple((code, _BB_CODES[code][1]) for code in codes)
    _unique(coordinates, sweep_key)
    common = {key: params[key] for key in option_keys if key in params}
    alias = "distance" if color else "nominal_distance"
    return tuple(
        CircuitSpec(
            provider,
            {
                **common,
                point_key: member,
                "p": p,
                "rounds": _rounds(params["rounds"], distance, alias),
            },
            version,
        )
        for (member, distance), p in product(coordinates, _probabilities(params))
    )


def _paper_points(version: int, value: object, base: Path) -> tuple[CircuitSpec, ...]:
    field = "circuit.parameters"
    common_keys = ("memory_basis", "noise_profile")
    params = _mapping(
        value,
        field,
        required=("family", "p_values", "artifact_manifest"),
        optional=("rounds", *common_keys),
    )
    family = _string(params["family"], f"{field}.family")
    if family not in _PAPER_FAMILIES:
        raise ValueError(f"Unknown Relay paper circuit family {family!r}")
    distance = _PAPER_FAMILIES[family][2]
    alias = "distance" if family == "surface" else "nominal_distance"
    rounds = _rounds(params.get("rounds", distance), distance, alias)
    manifest = base / _string(params["artifact_manifest"], f"{field}.artifact_manifest")
    assets = _paper_assets(manifest.resolve(), family)
    common = {key: params[key] for key in common_keys if key in params}
    points = []
    for p in _probabilities(params):
        key = Decimal(str(p))
        if key not in assets:
            raise ValueError(f"No pinned {family} circuit asset at p={key} in {manifest}")
        path, digest = assets[key]
        points.append(
            CircuitSpec(
                PAPER_PROVIDER,
                {**common, "family": family, "p": p, "sha256": digest, "rounds": rounds},
                version,
                path,
            )
        )
    return tuple(points)


def _json_object(records: list[tuple[str, Any]]) -> dict[str, Any]:
    data = {}
    for key, value in records:
        if key in data:
            raise ValueError(f"Duplicate key {key!r} in artifact manifest")
        data[key] = value
    return data


def _paper_assets(manifest: Path, family: str) -> dict[Decimal, tuple[Path, str]]:
    # Use the same pins as the provider, which checks selected file bytes before building.
    from ..providers.relay_paper import _ARTIFACT_DIGESTS, _ARTIFACT_DIMENSIONS, RELAY_SOURCE

    document = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
    data = _mapping(
        document,
        "artifact_manifest",
        required=("schema_version", "source", "selection", "files"),
        optional=None,
    )
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError(f"Unsupported artifact manifest schema in {manifest}")
    source = _mapping(
        data["source"], "artifact_manifest.source", required=("repository",), optional=None
    )
    if source["repository"] != "https://github.com/trmue/relay":
        raise ValueError(f"Unexpected repository for Relay paper artifacts in {manifest}")
    selection = _mapping(
        data["selection"],
        "artifact_manifest.selection",
        required=("n", "k", "d", "r", "memory_basis", "circuit"),
        optional=None,
    )
    n, k, d = _PAPER_FAMILIES[family]
    code = (
        "rotated_surface_code_memory_Z"
        if family == "surface"
        else "bicycle_bivariate_144_12_12_memory_Z"
    )
    dimensions = tuple(_int(selection[key], f"artifact_manifest.selection.{key}") for key in "nkdr")
    if (
        dimensions != (n, k, d, d)
        or selection["memory_basis"] != "Z"
        or selection["circuit"] != code
    ):
        raise ValueError(f"Artifact manifest {manifest} is for a different Relay paper family")

    expected = {Decimal(str(p)): digest for p, digest in _ARTIFACT_DIGESTS[family].items()}
    size, _, detectors = _ARTIFACT_DIMENSIONS[family]
    assets = {}
    paths = set()
    for raw in _sequence(data["files"], "artifact_manifest.files"):
        entry = _mapping(raw, "artifact_manifest.files entry", required=("role",), optional=None)
        if entry["role"] != "circuit":
            continue
        p = _decimal_probability(_string(entry.get("p"), "asset.p"), "asset.p")
        if p in assets:
            raise ValueError(f"Duplicate Relay paper circuit asset at p={p} in {manifest}")
        digest = expected.get(p)
        if (
            digest is None
            or entry.get("sha256") != digest
            or entry.get("commit") != RELAY_SOURCE
            or _int(entry.get("bytes"), "asset.bytes") != size
            or _int(entry.get("detectors"), "asset.detectors") != detectors
            or _int(entry.get("observables"), "asset.observables") != k
        ):
            raise ValueError(f"Invalid pinned Relay paper circuit at p={p} in {manifest}")
        path = _asset_path(manifest.parent, _string(entry.get("path"), "asset.path"))
        if path in paths:
            raise ValueError(f"Duplicate Relay paper circuit path: {path}")
        paths.add(path)
        assets[p] = path, digest
    return assets


def _asset_path(root: Path, value: str) -> Path:
    relative = PurePosixPath(value)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.suffix != ".stim"
        or relative.as_posix() != value
        or "\\" in value
    ):
        raise ValueError(f"Unsafe Relay paper circuit path {value!r}")
    path = (root / value).resolve()
    if not path.is_relative_to(root) or (path.exists() and not path.is_file()):
        raise ValueError(f"Unsafe Relay paper circuit path {value!r}")
    return path
