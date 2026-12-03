from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pymatching
import pytest
import relay_bp
import stim
import yaml

from qec_decoder_sim.benchmark.config import ExperimentSpec
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.models import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    MetadataField,
    MetadataSchema,
)
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.sampling import DemSampler, unpack_detectors
from qec_decoder_sim.benchmark.serial import PointExecutor, PointPlan, iter_serial
from qec_decoder_sim.benchmark.statistics import aggregate

TEMPLATE = Path(__file__).resolve().parents[2] / "docs/architecture/baseline_10k.template.yaml"


@pytest.fixture
def data():
    data = yaml.safe_load(TEMPLATE.read_text())
    data["experiment"].update(distances=[3], p_values=[0.001])
    data["sampling"]["shots_per_point"] = 263
    return data


def test_serial_four_arms_match_native_oracles(data):
    spec = ExperimentSpec.from_mapping(data)
    plan = PointPlan(prepare_point(spec.points[0]), spec.sampling, spec.cases)
    executor = PointExecutor(plan)
    batches = executor.evaluate(250, 263, microbatch_shots=4).batches
    sampler = DemSampler(
        plan.prepared.views["xyz"].raw_dem, plan.sampling_identity, 263, cache_bytes=0
    )
    spans = list(sampler.spans(250, 263))
    truth = np.concatenate([block.actual_obs_value[slc] for block, slc in spans])
    packed = np.concatenate([block.packed_detectors[slc] for block, slc in spans])
    full = unpack_detectors(packed, plan.prepared.views["xyz"].num_detectors)
    assert len(batches) == 4
    for case, batch in zip(plan.cases, batches, strict=True):
        view = plan.prepared.views[case.mode]
        np.testing.assert_array_equal(batch.shot_id, np.arange(250, 263))
        np.testing.assert_array_equal(batch.actual_obs_value, truth)
        assert batch.sample_set_id == sampler.sample_set_id
        assert batch.decoder_case_id == case.id
        detectors = full[:, view.detector_map].astype(np.uint8)
        if case.adapter == "pymatching":
            corr = case.mode == "xyz"
            native = pymatching.Matching.from_detector_error_model(
                stim.DetectorErrorModel(view.decomposed_dem), enable_correlations=corr
            )
            predicted = native.decode_batch(detectors, enable_correlations=corr)
            edges = {
                (a, b if b is not None else -1): info["weight"] for a, b, info in native.edges()
            }
            weights = []
            for row in detectors:
                weight = 0.0
                for a, b in native.decode_to_edges_array(row, enable_correlations=corr):
                    key = (a, b) if (a, b) in edges else (b, a)
                    weight += edges[key]
                weights.append(weight)
        else:
            model = dem_matrices(view.raw_dem)
            native = relay_bp.RelayDecoderF64(model.H, model.priors)
            llrs = np.log((1 - model.priors) / model.priors)
            predictions, weights, iterations, successes = [], [], [], []
            for row in detectors:
                result = native.decode_detailed(row)
                estimate = result.decoding
                predictions.append((model.O @ estimate) % 2)
                weights.append(llrs[estimate.astype(bool)].sum())
                iterations.append(result.iterations)
                successes.append(result.success)
            predicted = np.asarray(predictions, dtype=bool)
            np.testing.assert_array_equal(batch.decoder.metadata["relay_bp.iterations"], iterations)
            np.testing.assert_array_equal(batch.decoder.metadata["relay_bp.converged"], successes)
        np.testing.assert_array_equal(batch.decoder.estimated_obs_value, predicted)
        np.testing.assert_allclose(batch.decoder.correction_weight, weights, rtol=1e-13)


def test_counts_invariant_to_serial_task_partition(data):
    spec = ExperimentSpec.from_mapping(data)
    whole = aggregate(iter_serial(spec, task_shots=263))
    split = aggregate(iter_serial(spec, task_shots=53, microbatch_shots=7))
    assert whole == split
    assert len(whole) == 4
    assert {entry.n for entry in whole.values()} == {263}


def spy_factory(view, parameters):
    assert not parameters
    assert view.mode in ("xyz", "z_only")

    def decode_batch(detectors):
        assert detectors.dtype == np.bool_
        assert detectors.shape == (1, view.num_detectors)
        detectors[:] = False
        return DecoderBatch(np.zeros((1, 1), dtype=bool), np.zeros(1))

    return SimpleNamespace(
        descriptor=DecoderDescriptor(
            CorrectionWeightSpec("prior_log_odds_sum", "test", "model", view.model_hash)
        ),
        decode_batch=decode_batch,
    )


def test_decoders_can_only_observe_isolated_detector_arrays(data):
    data["decoders"] = [{"id": "spy", "adapter": f"{__name__}:spy_factory"}]
    spec = ExperimentSpec.from_mapping(data)
    plan = PointPlan(prepare_point(spec.points[0]), spec.sampling, spec.cases)
    executor = PointExecutor(plan)
    original = executor.sampler.block(0).packed_detectors.copy()
    batches = executor.evaluate(0, 12).batches
    np.testing.assert_array_equal(executor.sampler.block(0).packed_detectors, original)
    assert len(batches) == 2
    np.testing.assert_array_equal(batches[0].actual_obs_value, batches[1].actual_obs_value)


def changing_schema_factory(view, parameters):
    def descriptor(width):
        return DecoderDescriptor(
            CorrectionWeightSpec("prior_log_odds_sum", "test", "model", view.model_hash),
            MetadataSchema((MetadataField("spy.values", "uint32", (width,)),)),
        )

    def decode_batch(detectors):
        decoder.descriptor = descriptor(1)
        count = len(detectors)
        return DecoderBatch(
            np.zeros((count, 1), dtype=bool),
            np.zeros(count),
            {"spy.values": np.zeros((count, 1), dtype=np.uint32)},
        )

    decoder = SimpleNamespace(descriptor=descriptor(2), decode_batch=decode_batch)
    return decoder


def test_schema_cannot_change_during_decode(data):
    data["decoders"] = [
        {
            "id": "spy",
            "adapter": f"{__name__}:changing_schema_factory",
            "metadata": ["spy.values"],
        }
    ]
    spec = ExperimentSpec.from_mapping(data)
    plan = PointPlan(prepare_point(spec.points[0]), spec.sampling, spec.cases)
    with pytest.raises(ValueError, match="spy.values: expected dtype uint32 and shape"):
        PointExecutor(plan).evaluate(0, 1)
