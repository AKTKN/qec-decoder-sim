from decimal import Decimal, localcontext

import numpy as np
import pytest

from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from qec_decoder_sim.benchmark.models import DecoderBatch, EvaluatedBatch
from qec_decoder_sim.benchmark.statistics import (
    CaseCounts,
    count_batch,
    stopping_decision,
    wilson,
)


@pytest.mark.parametrize(
    "n,k",
    [
        (1, 0),
        (1, 1),
        (100, 43),
        (10**8, 0),
        (10**8, 1537),
        (10**8, 1538),
        (10**8, 10**8),
        (2**63 - 1, 2),
    ],
)
def test_wilson_against_independent_decimal_score_formula(n, k):
    with localcontext() as ctx:
        ctx.prec = 60
        z = Decimal("1.95996398454005423552")
        p = Decimal(k) / n
        den = 1 + z**2 / n
        center = (p + z**2 / (2 * n)) / den
        half = z * (p * (1 - p) / n + z**2 / (4 * n**2)).sqrt() / den
        interval = wilson(n, k)
        assert interval.rate == float(p)
        assert interval.low == pytest.approx(
            float(max(Decimal(0), center - half)), rel=2e-14, abs=0
        )
        assert interval.high == pytest.approx(float(min(Decimal(1), center + half)), rel=2e-14)
        if k:
            assert interval.relative_half_width == pytest.approx(float(half / p), rel=2e-14)
        else:
            assert interval.relative_half_width is None


def test_stop_reasons_and_zero_errors():
    target = StoppingPolicy(10**8, target_relative_ci_half_width=0.05)
    assert not stopping_decision(CaseCounts(10**8 - 1, 1537, None), target).precision_met
    assert stopping_decision(CaseCounts(10**8 - 1, 1538, None), target).conditions == (
        "target_precision",
    )
    assert stopping_decision(
        CaseCounts(10**8, 1600, None), StoppingPolicy(10**8, 1600, 0.05)
    ).conditions == (
        "target_precision",
        "max_errors",
        "max_shots",
    )
    empty = stopping_decision(CaseCounts.empty(1, convergence=False), StoppingPolicy(257, 1, 0.1))
    assert empty.interval.rate is None and empty.interval.high is None
    assert empty.stop_reason is None and empty.precision_met is False
    cap = stopping_decision(CaseCounts(257, 0, None), StoppingPolicy(257, 1, 0.1))
    assert cap.conditions == ("max_shots",) and cap.interval.high > 0
    assert cap.precision_met is False
    with pytest.raises(ValueError, match="below the committed prefix"):
        stopping_decision(CaseCounts(257, 0, None), StoppingPolicy(256))


def test_joint_failure_for_twelve_ordered_observables():
    truth = np.zeros((4, 12), dtype=bool)
    estimate = np.array(truth, copy=True)
    estimate[0, [0, 11]] = True
    estimate[2, 11] = True
    batch = EvaluatedBatch(
        "sample",
        "case",
        0,
        DecoderBatch(estimate, np.ones(4), {"relay_bp.converged": np.array([1, 0, 0, 1], bool)}),
        truth,
    )
    counts = count_batch(batch)
    assert counts == CaseCounts(4, 2, 2, (1, *([0] * 10), 2), 3)
    counts.validate(12, convergence=True)
    policy = StoppingPolicy(257, 3, error_metric="logical_or_nonconverged")
    assert stopping_decision(counts, policy).stop_reason == "max_errors"
    assert stopping_decision(counts, policy).metric_errors == 3
    with pytest.raises(ValueError, match="convergence"):
        stopping_decision(CaseCounts.empty(12, convergence=False), policy)
