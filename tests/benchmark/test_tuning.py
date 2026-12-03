"""Deterministic runtime-only timing feedback and calibration tests."""

import pytest

from qec_decoder_sim.benchmark.runtime.tuning import MicrobatchCalibrator, TaskSizer


def test_task_sizes_adapt_between_half_and_double_per_update():
    sizer = TaskSizer(initial=16, target_seconds=1.0)

    def plan():
        return sizer.next_shots(1000, capacity_shots=1000, case_ids=("case",))

    assert plan() == 16
    sizer.observe(16, {"case": 0.01})
    assert plan() == 32
    sizer.observe(32, {"case": 0.01})
    assert plan() == 64
    sizer.observe(64, {"case": 1000.0})
    assert plan() == 32
    for size in (16, 8, 4, 2, 1, 1):
        sizer.observe(1, {"case": 1000.0})
        assert plan() == size


def test_case_timing_and_sampling_feedback_are_separate():
    sizer = TaskSizer(initial=24)
    sizer.observe(24, {"fast": 0.05, "slow": 8.0})
    assert sizer.next_shots(500, capacity_shots=500, case_ids=("fast",)) == 48
    assert sizer.next_shots(500, capacity_shots=500, case_ids=("slow",)) == 12
    assert sizer.next_shots(500, capacity_shots=500, case_ids=("slow", "fast")) == 12
    sizer.observe(24, {"fast": 0.05}, sampling_seconds=24.0)
    assert sizer.next_shots(500, capacity_shots=500, case_ids=("fast",)) == 24


def test_task_cap_precedes_time_target_and_tail_reserves_work_for_other_workers():
    sizer = TaskSizer(initial=1024)
    assert sizer.next_shots(10_000, capacity_shots=999) == 768
    assert sizer.next_shots(10_000, capacity_shots=12) == 12
    assert sizer.next_shots(17, capacity_shots=12, available_workers=3) == 6
    assert sizer.next_shots(1, capacity_shots=1, available_workers=8) == 1
    assert sizer.next_shots(0, capacity_shots=0) == 0
    with pytest.raises(ValueError, match="single shot"):
        sizer.next_shots(1, capacity_shots=0)


def test_fixed_task_sizes_only_shrink_at_tail():
    sizer = TaskSizer(fixed=64)
    sizer.observe(64, {"slow": 100.0})
    assert sizer.next_shots(1000, capacity_shots=100, available_workers=3) == 64
    assert sizer.next_shots(12, capacity_shots=100, available_workers=3) == 12
    with pytest.raises(ValueError, match="fixed task size"):
        sizer.next_shots(1000, capacity_shots=32)


def test_calibration_ignores_stale_results_and_selects_earliest_near_best():
    tuning = MicrobatchCalibrator((1, 4, 16, 32, 64))
    assert tuning.size == 1
    tuning.observe(8, 0.5, size=1)  # 16 shots/s
    assert tuning.size == 4
    tuning.observe(256, 0.001, size=1)  # an in-flight result from a previous candidate
    tuning.observe(3, 0.001, size=4)  # cannot contain a full candidate
    assert tuning.size == 4
    tuning.observe(16, 0.18, size=4)  # ~89 shots/s
    tuning.observe(32, 0.33, size=16)  # ~97 shots/s
    tuning.observe(64, 0.64, size=32)  # 100 shots/s
    tuning.observe(64, 0.65, size=64)  # ~98 shots/s
    assert tuning.complete
    assert tuning.size == 16
    tuning.observe(128, 0.001, size=16)
    assert tuning.size == 16


def test_single_candidate_needs_no_production_calibration():
    fixed = MicrobatchCalibrator((7,))
    assert fixed.size == 7 and fixed.complete
    with pytest.raises(ValueError, match="strictly increasing"):
        MicrobatchCalibrator((4, 1))
