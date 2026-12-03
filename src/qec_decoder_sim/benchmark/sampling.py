"""Deterministic, packed samples from fixed-size Stim DEM calls."""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import asdict

import numpy as np
import stim
from numpy.typing import NDArray

from .models import SampleBlock, SamplingIdentity


def sample_set_id(identity: SamplingIdentity) -> str:
    payload = json.dumps(asdict(identity), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(b"qec-decoder-sim/sample-set\0" + payload).hexdigest()


def block_seed(identity: SamplingIdentity, block_id: int) -> int:
    """Derive an unsigned 64-bit Stim seed without scheduler state."""
    if type(block_id) is not int or not 0 <= block_id < 2**64:
        raise ValueError("block_id must be an unsigned 64-bit integer")
    material = json.dumps(
        [identity.seed_scheme_version, identity.root_seed, identity.sample_model_hash, block_id],
        separators=(",", ":"),
    ).encode()
    return int.from_bytes(
        hashlib.sha256(b"qec-decoder-sim/block-seed\0" + material).digest()[:8], "big"
    )


def unpack_detectors(packed: NDArray[np.uint8], num_detectors: int) -> NDArray[np.bool_]:
    """Unpack only real detectors; Stim uses little-endian bits within each byte."""
    if packed.ndim != 2 or packed.dtype != np.uint8 or packed.shape[1] != (num_detectors + 7) // 8:
        raise ValueError("packed detector array does not match the full detector count")
    return np.unpackbits(packed, axis=1, count=num_detectors, bitorder="little").view(np.bool_)


class DemSampler:
    """A bounded worker cache of replayable physical samples."""

    def __init__(
        self, raw_dem: str, identity: SamplingIdentity, shots: int, *, cache_bytes: int = 256 * 1024
    ) -> None:
        if stim.__version__ != identity.stim_version:
            raise ValueError(
                f"Sampling identity requires Stim {identity.stim_version}, found {stim.__version__}"
            )
        if type(shots) is not int or not 0 < shots < 2**63:
            raise ValueError("shots must be a positive signed 64-bit integer")
        if type(cache_bytes) is not int or cache_bytes < 0:
            raise ValueError("cache_bytes must be a nonnegative integer")
        self.identity = identity
        self.sample_set_id = sample_set_id(identity)
        self.shots = shots
        self.dem = stim.DetectorErrorModel(raw_dem)
        self.cache_bytes = cache_bytes
        self.cached_bytes = 0
        self._cache: OrderedDict[int, SampleBlock] = OrderedDict()

    def block(self, block_id: int) -> SampleBlock:
        seed = block_seed(self.identity, block_id)
        size = self.identity.block_size
        start = block_id * size
        count = min(size, self.shots - start)
        if count <= 0:
            raise ValueError(f"Sampling block {block_id} is outside the shot budget")
        if block_id in self._cache:
            self._cache.move_to_end(block_id)
            return self._cache[block_id]

        sampler = self.dem.compile_sampler(seed=seed)
        packed, observable, _ = sampler.sample(shots=size, bit_packed=True, return_errors=False)
        truth = np.unpackbits(
            observable[:count], axis=1, count=self.dem.num_observables, bitorder="little"
        ).view(np.bool_)
        block = SampleBlock(self.sample_set_id, block_id, start, packed[:count], truth)
        if block.nbytes <= self.cache_bytes:
            while self.cached_bytes + block.nbytes > self.cache_bytes:
                _, old = self._cache.popitem(last=False)
                self.cached_bytes -= old.nbytes
            self._cache[block_id] = block
            self.cached_bytes += block.nbytes
        return block

    def spans(self, start: int, stop: int) -> Iterator[tuple[SampleBlock, slice]]:
        """Yield fixed sampling blocks with the valid slices required by a task."""
        if not 0 <= start <= stop <= self.shots:
            raise ValueError("shot range is outside the shot budget")
        size = self.identity.block_size
        while start < stop:
            block = self.block(start // size)
            end = min(stop, block.shot_stop)
            yield block, slice(start - block.shot_start, end - block.shot_start)
            start = end
