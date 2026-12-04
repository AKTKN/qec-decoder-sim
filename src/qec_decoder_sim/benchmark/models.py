"""Compatibility exports and evaluator-owned result contracts."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from ..decoder_api import (
    CHROMOBIUS_STOCK_WEIGHT,
    CorrectionWeightSpec,
    Decoder,
    DecoderBatch,
    DecoderDescriptor,
    DecoderFactory,
    MetadataField,
    MetadataSchema,
    PreparedView,
)
from ..decoder_api import matrix_correction_weight as _matrix_correction_weight
from ..decoder_api._types import _identity, _integer, _owned_array

__all__ = [
    "CHROMOBIUS_STOCK_WEIGHT",
    "CorrectionWeightSpec",
    "Decoder",
    "DecoderBatch",
    "DecoderDescriptor",
    "DecoderFactory",
    "EvaluatedBatch",
    "MetadataField",
    "MetadataSchema",
    "PreparedView",
    "SampleBlock",
    "SamplingIdentity",
    "_matrix_correction_weight",
]

_MAX_SHOT_ID = int(np.iinfo(np.int64).max)
_SAMPLING_BLOCK_SIZE = 256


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
