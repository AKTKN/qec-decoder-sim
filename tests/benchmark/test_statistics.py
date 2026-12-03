import numpy as np

from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch
from qec_decoder_sim.benchmark.statistics import CaseCounts, aggregate, count_batch


def test_multiple_observables_count_at_most_one_mismatch_per_shot():
    predicted = np.array([[False, True], [True, True], [True, False]])
    actual = np.array([[False, True], [False, False], [True, False]])
    output = DecoderBatch(
        predicted,
        np.ones(3),
        {
            "relay_bp.converged": np.array([False, False, True]),
        },
    )
    batch = EvaluatedBatch("samples", "relay:xyz", 0, output, actual)
    assert count_batch(batch) == CaseCounts(
        n=3, k=1, nonconverged_count=2, per_observable=(1, 1), failure_count=2
    )
    assert count_batch(batch).memory_error_rate == 1 / 3


def test_zero_failures_and_missing_convergence_are_distinct():
    output = DecoderBatch(np.zeros((2, 1), dtype=bool), np.zeros(2))
    left = EvaluatedBatch("samples", "matching:xyz", 0, output, output.estimated_obs_value)
    right = EvaluatedBatch("samples", "matching:xyz", 2, output, output.estimated_obs_value)
    counts = aggregate([right, left])
    assert counts["samples", "matching:xyz"] == CaseCounts(
        n=4, k=0, nonconverged_count=None, per_observable=(0,)
    )
    assert counts["samples", "matching:xyz"].memory_error_rate == 0
