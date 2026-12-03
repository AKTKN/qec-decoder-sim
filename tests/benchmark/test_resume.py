from pathlib import Path

import numpy as np
import yaml

from qec_decoder_sim.benchmark.config import ExperimentSpec
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.runtime import execute_point
from qec_decoder_sim.benchmark.runtime.resources import case_resources, plan_resources
from qec_decoder_sim.benchmark.serial import PointExecutor, PointPlan
from qec_decoder_sim.benchmark.storage.codec import BatchLayout
from qec_decoder_sim.benchmark.storage.coordinator import (
    CaseLayout,
    ParquetStore,
    pending_ranges,
    read_batches,
    run_lock,
)

TEMPLATE = Path(__file__).resolve().parents[2] / "docs/architecture/baseline_10k.template.yaml"


def test_native_resume_with_different_work_partition(tmp_path):
    config = yaml.safe_load(TEMPLATE.read_text())
    config["experiment"].update(distances=[3], p_values=[0.003])
    config["sampling"]["shots_per_point"] = 268
    config["execution"] = {
        "cpus": 2,
        "tuning": {"task_shots": 51, "decoder_microbatch_shots": 8},
    }
    spec = ExperimentSpec.from_mapping(config)
    plan = PointPlan(prepare_point(spec.points[0]), spec.sampling, spec.cases)
    engine = PointExecutor(plan)
    descriptors = engine.descriptors
    layouts = {
        (plan.sample_set_id, case.id): CaseLayout(
            BatchLayout(1, descriptors[case.id].metadata_schema), 268
        )
        for case in plan.cases
    }
    all_ids = tuple(case.id for case in plan.cases)
    expected = {batch.decoder_case_id: batch for batch in engine.evaluate(0, 268).batches}

    def store(writer_bytes):
        return ParquetStore(
            tmp_path,
            "native-fixture",
            layouts,
            writer_bytes=writer_bytes,
            row_group_bytes=65536,
            segment_bytes=262144,
            checkpoint_seconds=300,
        )

    with run_lock(tmp_path, exclusive=True):
        writer = store(262144)
        writer.put(engine.evaluate(220, 262, case_ids=all_ids[:2]).batches)
        writer.put(engine.evaluate(0, 37, case_ids=all_ids[2:]).batches)
        writer.flush()

    runtime = plan_resources(spec.execution, task_profiles=case_resources(plan, descriptors))
    with run_lock(tmp_path, exclusive=True):
        writer = store(196608)
        spans = pending_ranges(writer.committed_coverage, plan.sample_set_id, all_ids, 268)
        execute_point(
            plan,
            runtime,
            spans,
            lambda answer: writer.put(answer.batches),
            expected_descriptors=descriptors,
        )
        writer.flush()

    seen = {ident: np.zeros(268, dtype=bool) for ident in all_ids}
    for row in read_batches(tmp_path):
        ids = row.shot_id
        reference = expected[row.decoder_case_id]
        assert not seen[row.decoder_case_id][ids].any()
        seen[row.decoder_case_id][ids] = True
        np.testing.assert_array_equal(row.actual_obs_value, reference.actual_obs_value[ids])
        np.testing.assert_array_equal(
            row.decoder.estimated_obs_value, reference.decoder.estimated_obs_value[ids]
        )
        np.testing.assert_array_equal(
            row.decoder.correction_weight, reference.decoder.correction_weight[ids]
        )
        for key, column in row.decoder.metadata.items():
            np.testing.assert_array_equal(column, reference.decoder.metadata[key][ids])
    assert all(values.all() for values in seen.values())
