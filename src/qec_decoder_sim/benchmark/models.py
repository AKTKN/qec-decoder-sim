"""Array and identity contracts shared by benchmark providers, decoders and storage."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from numbers import Integral
from types import MappingProxyType
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray

from ..dem_manager import DemMatrixModel

_METADATA_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
_METADATA_DTYPES = {
    np.dtype(name)
    for name in (
        "bool",
        "int8",
        "int16",
        "int32",
        "int64",
        "uint8",
        "uint16",
        "uint32",
        "uint64",
        "float32",
        "float64",
    )
}
_MAX_SHOT_ID = int(np.iinfo(np.int64).max)
_SAMPLING_BLOCK_SIZE = 256


def _integer(value: int, *, name: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return int(value)


def _identity(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")


def _owned_array(
    array: NDArray,
    *,
    name: str,
    dtype: np.dtype,
    ndim: int,
) -> NDArray:
    if not isinstance(array, np.ndarray) or array.dtype != dtype or array.ndim != ndim:
        raise ValueError(f"{name} must be a {ndim}-dimensional {dtype.name} array")
    stored = np.array(array, order="C", copy=True, subok=False)
    stored.setflags(write=False)
    return stored


@dataclass(frozen=True, slots=True)
class MetadataField:
    """A fixed-size per-shot array, with the leading shot axis omitted from its shape."""

    name: str
    dtype: str
    trailing_shape: tuple[int, ...] = ()
    description: str = ""
    unit: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or _METADATA_NAME.fullmatch(self.name) is None:
            raise ValueError(f"metadata field {self.name!r} must have a namespace")
        if not isinstance(self.description, str) or (
            self.unit is not None and not isinstance(self.unit, str)
        ):
            raise ValueError(f"{self.name}: description and unit must be text")
        # NumPy interprets dtype=None as a default float. Require a deliberate dtype.
        if not isinstance(self.dtype, str):
            raise TypeError(f"{self.name}: dtype must be a string")
        try:
            dtype = np.dtype(self.dtype)
        except TypeError as exc:
            raise ValueError(f"{self.name}: unsupported dtype {self.dtype!r}") from exc
        if dtype not in _METADATA_DTYPES:
            raise ValueError(f"{self.name}: unsupported dtype {self.dtype!r}")
        shape = tuple(
            _integer(size, name=f"{self.name} trailing dimension", minimum=1)
            for size in self.trailing_shape
        )
        object.__setattr__(self, "dtype", dtype.name)
        object.__setattr__(self, "trailing_shape", shape)


@dataclass(frozen=True, slots=True)
class MetadataSchema:
    """The declared columns of a decoder result and their format version."""

    fields: tuple[MetadataField, ...] = ()
    version: int = 1

    def __post_init__(self) -> None:
        fields = tuple(self.fields)
        if any(not isinstance(item, MetadataField) for item in fields):
            raise ValueError("metadata schema fields must be MetadataField objects")
        if len({item.name for item in fields}) != len(fields):
            raise ValueError("metadata field names must be unique")
        object.__setattr__(self, "fields", fields)
        object.__setattr__(
            self, "version", _integer(self.version, name="schema version", minimum=1)
        )

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(item.name for item in self.fields)

    @property
    def bytes_per_shot(self) -> int:
        return sum(
            np.dtype(item.dtype).itemsize * math.prod(item.trailing_shape) for item in self.fields
        )

    def validate(self, batch: DecoderBatch) -> None:
        expected = set(self.names)
        provided = set(batch.metadata)
        if expected != provided:
            raise ValueError(
                f"metadata fields differ from schema: missing={sorted(expected - provided)}, "
                f"unexpected={sorted(provided - expected)}"
            )
        for item in self.fields:
            array = batch.metadata[item.name]
            shape = (batch.count, *item.trailing_shape)
            if array.dtype != np.dtype(item.dtype) or array.shape != shape:
                raise ValueError(
                    f"{item.name}: expected dtype {item.dtype} and shape {shape}, "
                    f"got {array.dtype} and {array.shape}"
                )


@dataclass(frozen=True, slots=True, eq=False)
class DecoderBatch:
    """Predicted observable flips, declared correction weight and typed decoder columns."""

    estimated_obs_value: NDArray[np.bool_]
    correction_weight: NDArray[np.float64]
    metadata: Mapping[str, NDArray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        estimates = _owned_array(
            self.estimated_obs_value, name="estimated_obs_value", dtype=np.dtype(bool), ndim=2
        )
        costs = _owned_array(
            self.correction_weight, name="correction_weight", dtype=np.dtype("float64"), ndim=1
        )
        if estimates.shape[1] == 0 or estimates.shape[0] != costs.shape[0]:
            raise ValueError(
                "estimated_obs_value (B, K) and correction_weight (B,) "
                "must share B and have at least one observable"
            )
        if np.isnan(costs).any():
            raise ValueError("correction_weight must not contain NaN")
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a mapping of decoder column names to arrays")
        columns = {}
        for name, array in self.metadata.items():
            if not isinstance(name, str) or _METADATA_NAME.fullmatch(name) is None:
                raise ValueError(f"metadata field {name!r} must have a namespace")
            if (
                not isinstance(array, np.ndarray)
                or array.ndim == 0
                or array.dtype not in _METADATA_DTYPES
                or array.shape[0] != estimates.shape[0]
            ):
                raise ValueError(f"{name}: expected a typed NumPy array with B rows")
            columns[name] = _owned_array(array, name=name, dtype=array.dtype, ndim=array.ndim)
        object.__setattr__(self, "estimated_obs_value", estimates)
        object.__setattr__(self, "correction_weight", costs)
        object.__setattr__(self, "metadata", MappingProxyType(columns))

    def __reduce__(self) -> tuple:
        # Rebuild through validation because mappingproxy is unpicklable and
        # NumPy's pickle reader can restore an array with a writable buffer.
        return type(self), (self.estimated_obs_value, self.correction_weight, dict(self.metadata))

    @property
    def count(self) -> int:
        return self.estimated_obs_value.shape[0]

    @property
    def nbytes(self) -> int:
        return (
            self.estimated_obs_value.nbytes
            + self.correction_weight.nbytes
            + sum(array.nbytes for array in self.metadata.values())
        )

    def validate(
        self,
        schema: MetadataSchema,
        *,
        num_observables: int,
        count: int | None = None,
    ) -> None:
        if self.estimated_obs_value.shape[1] != num_observables:
            raise ValueError(f"estimated_obs_value must have {num_observables} observables")
        if count is not None and self.count != count:
            raise ValueError(f"decoder returned {self.count} shots, expected {count}")
        schema.validate(self)


CHROMOBIUS_STOCK_WEIGHT = (
    "native_matching_weight",
    "chromobius_mobius_graph_edge",
    "quantized_mobius_graph",
)


@dataclass(frozen=True, slots=True)
class CorrectionWeightSpec:
    """Declare the score for the correction selected by the decoder."""

    formula: str
    variable_domain: str
    probability_source: str
    model_hash: str
    log_base: str = "e"

    def __post_init__(self) -> None:
        _identity(self.variable_domain, "variable_domain")
        _identity(self.probability_source, "probability_source")
        _identity(self.model_hash, "model_hash")
        stock_weight = (
            self.formula,
            self.variable_domain,
            self.probability_source,
        ) == CHROMOBIUS_STOCK_WEIGHT
        if stock_weight and self.log_base == "e":
            return
        if self.formula != "prior_log_odds_sum" or self.log_base != "e":
            raise ValueError("correction weight must sum original prior log-odds in base e")
        builtins = {
            "dem_mechanism": "raw_dem",
            "matching_graph_edge": "pre_correlation_graph",
            "chromobius_mobius_graph_edge": "original_merged_mobius_graph",
        }
        expected_source = builtins.get(self.variable_domain)
        if expected_source is not None and self.probability_source != expected_source:
            raise ValueError(f"{self.variable_domain} requires {expected_source} probabilities")


def _matrix_correction_weight(model_hash: str) -> CorrectionWeightSpec:
    return CorrectionWeightSpec(
        "prior_log_odds_sum", "dem_matrix_variable", "dem_matrix_original_priors", model_hash
    )


@dataclass(frozen=True, slots=True)
class PreparedView:
    """Fixed model inputs and map from view detector IDs to full detector IDs."""

    mode: str
    num_detectors: int
    num_observables: int
    detector_map: tuple[int, ...]
    raw_dem: str
    decomposed_dem: str | None
    model_hash: str
    color_coordinates: bool = False
    matrix_model: DemMatrixModel | None = None

    def __post_init__(self) -> None:
        _identity(self.mode, "mode")
        _identity(self.model_hash, "model_hash")
        detectors = _integer(self.num_detectors, name="num_detectors")
        observables = _integer(self.num_observables, name="num_observables", minimum=1)
        detector_map = tuple(
            _integer(index, name="detector_map index") for index in self.detector_map
        )
        if len(detector_map) != detectors or len(set(detector_map)) != detectors:
            raise ValueError("detector_map must contain one distinct full ID per view detector")
        if not isinstance(self.raw_dem, str) or (
            self.decomposed_dem is not None and not isinstance(self.decomposed_dem, str)
        ):
            raise TypeError("DEM artifacts must be serialized text, or None for an optional DEM")
        object.__setattr__(self, "num_detectors", detectors)
        object.__setattr__(self, "num_observables", observables)
        object.__setattr__(self, "detector_map", detector_map)
        if self.matrix_model is not None:
            model = self.matrix_model
            if not isinstance(model, DemMatrixModel):
                raise TypeError("matrix_model must be a DemMatrixModel")
            if (model.num_detectors, model.num_observables, model.detector_map) != (
                detectors,
                observables,
                detector_map,
            ):
                raise ValueError("matrix_model dimensions or detector map do not match the view")
            selected = self.raw_dem if model.spec.input_dem == "raw" else self.decomposed_dem
            if (
                selected is None
                or hashlib.sha256(selected.encode()).hexdigest() != model.input_dem_sha256
            ):
                raise ValueError("matrix_model input DEM does not match the view")

    def __setstate__(self, state: list) -> None:
        # Older positional pickle states omit the optional case matrix model.
        self.__init__(*state)


@dataclass(frozen=True, slots=True)
class SamplingIdentity:
    """Reproducibility fields for fixed-size, independently seeded Stim DEM blocks."""

    sample_model_hash: str
    root_seed: int
    stim_version: str
    backend: str = "dem"
    block_size: int = _SAMPLING_BLOCK_SIZE
    seed_scheme_version: int = 1

    def __post_init__(self) -> None:
        _identity(self.sample_model_hash, "sample_model_hash")
        _identity(self.stim_version, "stim_version")
        seed = _integer(self.root_seed, name="root_seed")
        if seed >= 2**64:
            raise ValueError("root_seed must fit in an unsigned 64-bit integer")
        if (
            self.backend != "dem"
            or _integer(self.seed_scheme_version, name="seed_scheme_version") != 1
            or _integer(self.block_size, name="block_size") != _SAMPLING_BLOCK_SIZE
        ):
            raise ValueError("v1 requires DEM sampling with seed scheme 1 and 256-shot blocks")
        object.__setattr__(self, "root_seed", seed)
        object.__setattr__(self, "block_size", int(self.block_size))
        object.__setattr__(self, "seed_scheme_version", int(self.seed_scheme_version))


@dataclass(frozen=True, slots=True, eq=False)
class SampleBlock:
    """Valid rows of a full-model sampling block, before decoder evaluation."""

    sample_set_id: str
    block_id: int
    shot_start: int
    packed_detectors: NDArray[np.uint8]
    actual_obs_value: NDArray[np.bool_]

    def __post_init__(self) -> None:
        _identity(self.sample_set_id, "sample_set_id")
        block_id = _integer(self.block_id, name="block_id")
        shot_start = _integer(self.shot_start, name="shot_start")
        packed = _owned_array(
            self.packed_detectors, name="packed_detectors", dtype=np.dtype("uint8"), ndim=2
        )
        truth = _owned_array(
            self.actual_obs_value, name="actual_obs_value", dtype=np.dtype(bool), ndim=2
        )
        if not truth.shape[0] or not truth.shape[1] or len(packed) != len(truth):
            raise ValueError("packed_detectors and actual_obs_value must share nonempty shot rows")
        if shot_start != block_id * _SAMPLING_BLOCK_SIZE or len(truth) > _SAMPLING_BLOCK_SIZE:
            raise ValueError(
                "sample block must begin at its fixed offset and contain at most 256 shots"
            )
        if shot_start + len(truth) - 1 > _MAX_SHOT_ID:
            raise ValueError("shot IDs must fit in signed 64-bit integers")
        object.__setattr__(self, "block_id", block_id)
        object.__setattr__(self, "shot_start", shot_start)
        object.__setattr__(self, "packed_detectors", packed)
        object.__setattr__(self, "actual_obs_value", truth)

    def __reduce__(self) -> tuple:
        return type(self), (
            self.sample_set_id,
            self.block_id,
            self.shot_start,
            self.packed_detectors,
            self.actual_obs_value,
        )

    @property
    def count(self) -> int:
        return len(self.actual_obs_value)

    @property
    def shot_stop(self) -> int:
        return self.shot_start + self.count

    @property
    def nbytes(self) -> int:
        return self.packed_detectors.nbytes + self.actual_obs_value.nbytes


@dataclass(frozen=True, slots=True, eq=False)
class EvaluatedBatch:
    """A contiguous range from one sample set and decoder case, including truth."""

    sample_set_id: str
    decoder_case_id: str
    shot_start: int
    decoder: DecoderBatch
    actual_obs_value: NDArray[np.bool_]

    def __post_init__(self) -> None:
        _identity(self.sample_set_id, "sample_set_id")
        _identity(self.decoder_case_id, "decoder_case_id")
        shot_start = _integer(self.shot_start, name="shot_start")
        truth = _owned_array(
            self.actual_obs_value, name="actual_obs_value", dtype=np.dtype(bool), ndim=2
        )
        if not len(truth) or truth.shape != self.decoder.estimated_obs_value.shape:
            raise ValueError("actual_obs_value and estimated_obs_value must share nonempty (B, K)")
        if shot_start + len(truth) - 1 > _MAX_SHOT_ID:
            raise ValueError("shot IDs must fit in signed 64-bit integers")
        object.__setattr__(self, "shot_start", shot_start)
        object.__setattr__(self, "actual_obs_value", truth)

    def __reduce__(self) -> tuple:
        return type(self), (
            self.sample_set_id,
            self.decoder_case_id,
            self.shot_start,
            self.decoder,
            self.actual_obs_value,
        )

    @property
    def count(self) -> int:
        return self.decoder.count

    @property
    def shot_stop(self) -> int:
        return self.shot_start + self.count

    @property
    def shot_id(self) -> NDArray[np.int64]:
        return np.arange(self.count, dtype=np.int64) + self.shot_start

    @property
    def logical_mismatch(self) -> NDArray[np.bool_]:
        return self.decoder.estimated_obs_value != self.actual_obs_value

    @property
    def nbytes(self) -> int:
        return self.decoder.nbytes + self.actual_obs_value.nbytes


@dataclass(frozen=True, slots=True)
class DecoderDescriptor:
    """Scientific output schema and execution capability declared by a decoder."""

    correction_weight: CorrectionWeightSpec
    metadata_schema: MetadataSchema = MetadataSchema()
    dem_kind: Literal["raw", "decomposed"] = "raw"
    batch_invariant: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.correction_weight, CorrectionWeightSpec):
            raise TypeError("correction_weight must be a CorrectionWeightSpec")
        if not isinstance(self.metadata_schema, MetadataSchema):
            raise TypeError("metadata_schema must be a MetadataSchema")
        if self.dem_kind not in ("raw", "decomposed"):
            raise ValueError("dem_kind must be raw or decomposed")
        if type(self.batch_invariant) is not bool:
            raise ValueError("batch_invariant must be a boolean")


class Decoder(Protocol):
    """A prepared decoder consumes only an unpacked detector batch."""

    @property
    def descriptor(self) -> DecoderDescriptor: ...

    def decode_batch(self, detectors: NDArray[np.bool_]) -> DecoderBatch: ...


class DecoderFactory(Protocol):
    """Importable entry point for constructing a decoder inside a worker."""

    def __call__(self, view: PreparedView, parameters: Mapping[str, object]) -> Decoder: ...
