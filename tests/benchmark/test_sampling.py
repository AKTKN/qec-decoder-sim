"""Stim DEM replay is stable across execution boundaries."""

from dataclasses import replace

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark.models import SamplingIdentity
from qec_decoder_sim.benchmark.sampling import (
    DemSampler,
    block_seed,
    sample_set_id,
    unpack_detectors,
)

DEM = """
error(0.125) D0 L0
error(0.25) D1 D2
error(0.1) L0
"""
IDENTITY = SamplingIdentity("demo", 20261203, stim.__version__)


def test_v1_seed_fixtures_and_sample_identity():
    assert [block_seed(IDENTITY, block) for block in range(3)] == [
        11177118756402982980,
        14747879699386102645,
        15738976251868403355,
    ]
    assert sample_set_id(IDENTITY) != sample_set_id(replace(IDENTITY, root_seed=0))
    assert sample_set_id(IDENTITY) != sample_set_id(replace(IDENTITY, sample_model_hash="else"))
    assert sample_set_id(IDENTITY) != sample_set_id(replace(IDENTITY, stim_version="old"))


def test_tail_matches_full_native_block_and_excludes_padding():
    sampler = DemSampler(DEM, IDENTITY, 262)
    tail = sampler.block(1)
    assert (tail.shot_start, tail.shot_stop, tail.count) == (256, 262, 6)
    detector, observable, errors = (
        stim.DetectorErrorModel(DEM)
        .compile_sampler(seed=14747879699386102645)
        .sample(shots=256, bit_packed=False, return_errors=False)
    )
    assert errors is None
    np.testing.assert_array_equal(unpack_detectors(tail.packed_detectors, 3), detector[:6])
    np.testing.assert_array_equal(tail.actual_obs_value, observable[:6])
    extended = DemSampler(DEM, IDENTITY, 512).block(1)
    np.testing.assert_array_equal(tail.packed_detectors, extended.packed_detectors[:6])
    np.testing.assert_array_equal(tail.actual_obs_value, extended.actual_obs_value[:6])
    with pytest.raises(ValueError, match="outside"):
        sampler.block(2)


def read_range(sampler, start, stop):
    spans = list(sampler.spans(start, stop))
    return (
        np.concatenate([block.packed_detectors[selection] for block, selection in spans]),
        np.concatenate([block.actual_obs_value[selection] for block, selection in spans]),
    )


def test_resized_reordered_tasks_and_eviction_replay():
    cached = DemSampler(DEM, IDENTITY, 623, cache_bytes=512)
    whole = read_range(cached, 0, 623)
    assert cached.cached_bytes <= 512
    uncached = DemSampler(DEM, IDENTITY, 623, cache_bytes=0)
    intervals = [(501, 623), (0, 13), (254, 501), (13, 254), (254, 290)]
    for start, stop in intervals:
        for expected, actual in zip(whole, read_range(uncached, start, stop)):
            np.testing.assert_array_equal(expected[start:stop], actual)
    assert uncached.cached_bytes == 0


def test_reject_mismatched_replay_environment():
    with pytest.raises(ValueError, match="requires Stim"):
        DemSampler(DEM, replace(IDENTITY, stim_version="other"), 10)
