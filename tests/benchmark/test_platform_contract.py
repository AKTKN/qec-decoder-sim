"""Contract vectors frozen before the platform implementation."""

import numpy as np
import pytest


@pytest.mark.parametrize(
    "requested,sample_set_id,stream,effective",
    [
        (0, "00" * 32, "mero", 4691206150900801915),
        (2**64 - 1, "ff" * 32, "🔬", 12120256067147895992),
        (42, "0123456789abcdef" * 4, "mero-platform-smoke-v1", 1557150922960248779),
    ],
)
def test_mero_seed_vector(requested, sample_set_id, stream, effective):
    from qec_decoder_sim.decoder_api import derive_mero_seed

    assert derive_mero_seed(requested, sample_set_id, stream) == effective


def test_decode_context_keeps_distinct_global_shot_ids():
    from qec_decoder_sim.decoder_api import DecodeContext, RngIdentity, validate_detector_batch

    ids = np.asarray([291, 45], dtype=np.int64)
    context = DecodeContext("12" * 32, ids, RngIdentity("fixture"))
    ids[:] = 0
    assert context.shot_ids.tolist() == [291, 45]
    assert not context.shot_ids.flags.writeable
    np.testing.assert_array_equal(
        validate_detector_batch([[0], [0]], 1, context=context),
        np.zeros((2, 1), dtype=bool),
    )
    with pytest.raises(ValueError):
        validate_detector_batch([[0]], 1, context=context)
    with pytest.raises(ValueError):
        validate_detector_batch([[2], [0]], 1, context=context)


def test_syndrome_role_stats_and_stopping_use_declared_columns():
    from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
    from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch
    from qec_decoder_sim.benchmark.statistics import count_batch, stopping_decision

    estimates = np.array([[False], [True], [False]])
    metadata = {
        "fixture.check": np.array([True, True, False]),
        "fixture.native": np.array([False, True, False]),
    }
    batch = EvaluatedBatch(
        "sample",
        "case",
        0,
        DecoderBatch(estimates, np.zeros(3), metadata),
        np.zeros_like(estimates),
    )
    policy = StoppingPolicy(
        10,
        max_errors=2,
        error_metric="logical_or_syndrome_inconsistent",
        version=2,
    )
    bindings = {"syndrome_consistent": "fixture.check", "native_converged": "fixture.native"}
    counts = count_batch(batch, roles=bindings)
    assert (counts.k, counts.syndrome_inconsistent_count, counts.native_nonconverged_count) == (
        1,
        1,
        2,
    )
    assert counts.logical_or_syndrome_inconsistent_count == 2
    assert counts.nonconverged_count is None
    decision = stopping_decision(counts, policy)
    assert decision.metric_errors == 2 and decision.stop_reason == "max_errors"
    with pytest.raises(ValueError, match="syndrome_inconsistent"):
        stopping_decision(count_batch(batch, roles={}), policy)
