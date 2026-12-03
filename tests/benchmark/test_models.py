import inspect
import pickle
from dataclasses import replace
from multiprocessing.reduction import ForkingPickler

import numpy as np
import pytest

from qec_decoder_sim.benchmark.models import (
    CorrectionWeightSpec,
    Decoder,
    DecoderBatch,
    DecoderDescriptor,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
    PreparedView,
    SampleBlock,
    SamplingIdentity,
)


@pytest.mark.parametrize(
    ("predictions", "weights", "field"),
    [
        (np.zeros(2, dtype=bool), np.zeros(2), "estimated_obs_value"),
        (np.zeros((2, 1), dtype=np.uint8), np.zeros(2), "estimated_obs_value"),
        (np.zeros((2, 1), dtype=bool), np.zeros((2, 1)), "correction_weight"),
        (np.zeros((2, 1), dtype=bool), np.zeros(2, dtype=np.float32), "correction_weight"),
        (np.zeros((2, 1), dtype=bool), np.zeros(1), "share B"),
        (np.zeros((2, 0), dtype=bool), np.zeros(2), "at least one observable"),
        (np.zeros((2, 1), dtype=bool), np.array([0, np.nan]), "NaN"),
    ],
)
def test_decoder_batch_rejects_shape_dtype_and_invalid_cost(predictions, weights, field):
    with pytest.raises(ValueError, match=field):
        DecoderBatch(predictions, weights)


def test_decoder_batch_owns_arrays_across_buffer_reuse_and_ipc():
    predictions = np.array([[True, False], [False, True]])
    weights = np.array([0.25, -1.5])
    metadata = {"relay_bp.iterations": np.array([5, 2], dtype=np.uint32)}
    batch = DecoderBatch(predictions, weights, metadata)
    assert batch.nbytes == 28

    predictions.fill(False)
    weights.fill(0)
    metadata["relay_bp.iterations"].fill(0)
    metadata.clear()

    for result in (batch, pickle.loads(ForkingPickler.dumps(batch))):
        np.testing.assert_array_equal(result.estimated_obs_value, [[True, False], [False, True]])
        np.testing.assert_array_equal(result.correction_weight, [0.25, -1.5])
        np.testing.assert_array_equal(result.metadata["relay_bp.iterations"], [5, 2])
        assert result.estimated_obs_value.flags.owndata
        assert not result.estimated_obs_value.flags.writeable
        assert not result.correction_weight.flags.writeable
        assert not result.metadata["relay_bp.iterations"].flags.writeable
        with pytest.raises(TypeError):
            result.metadata["relay_bp.converged"] = np.ones(2, dtype=bool)


def test_schema_validates_exact_fields_shape_dtype_and_shot_rows():
    schema = MetadataSchema(
        (
            MetadataField("lab.path", "uint32", (2,), description="two fixed counters"),
            MetadataField("lab.success", "bool"),
        ),
        version=2,
    )
    predictions = np.zeros((3, 1), dtype=bool)
    weights = np.zeros(3)
    path = np.zeros((3, 2), dtype=np.uint32)
    success = np.array([True, False, True])
    batch = DecoderBatch(predictions, weights, {"lab.path": path, "lab.success": success})
    batch.validate(schema, num_observables=1, count=3)
    assert schema.bytes_per_shot == 9
    with pytest.raises(ValueError, match="2 observables"):
        batch.validate(schema, num_observables=2)
    with pytest.raises(ValueError, match="expected 2"):
        batch.validate(schema, num_observables=1, count=2)
    with pytest.raises(ValueError, match="missing=.*lab.success"):
        schema.validate(DecoderBatch(predictions, weights, {"lab.path": path}))
    with pytest.raises(ValueError, match="unexpected=.*lab.other"):
        schema.validate(
            DecoderBatch(
                predictions,
                weights,
                {"lab.path": path, "lab.success": success, "lab.other": success},
            )
        )
    for invalid_path in (path.astype(np.int32), path[:, 0], path.reshape(3, 2, 1)):
        with pytest.raises(ValueError, match="lab.path: expected dtype uint32 and shape"):
            schema.validate(
                DecoderBatch(
                    predictions, weights, {"lab.path": invalid_path, "lab.success": success}
                )
            )


@pytest.mark.parametrize(
    "unsupported_column",
    [np.zeros(2, dtype=object), np.zeros(2, dtype=complex), np.uint32(1), np.zeros(3)],
)
def test_decoder_rejects_untyped_or_misaligned_metadata(unsupported_column):
    with pytest.raises(ValueError, match="lab.metric: expected a typed NumPy array with B rows"):
        DecoderBatch(np.zeros((2, 1), dtype=bool), np.zeros(2), {"lab.metric": unsupported_column})


def test_schema_declarations_require_unique_names_and_supported_fixed_width_types():
    with pytest.raises(ValueError, match="namespace"):
        MetadataField("iterations", "uint32")
    with pytest.raises(ValueError, match="unsupported dtype"):
        MetadataField("relay_bp.iterations", "object")
    with pytest.raises(ValueError, match="trailing dimension"):
        MetadataField("relay_bp.iterations", "uint32", (0,))
    with pytest.raises(ValueError, match="description and unit must be text"):
        MetadataField("relay_bp.iterations", "uint32", unit=3)
    field = MetadataField("relay_bp.iterations", "uint32")
    with pytest.raises(ValueError, match="unique"):
        MetadataSchema((field, field))
    with pytest.raises(ValueError, match="schema version"):
        MetadataSchema((field,), version=True)


def test_sample_and_evaluated_envelopes_keep_truth_and_shot_ranges_aligned():
    detectors = np.array([[1, 16], [2, 32], [4, 64]], dtype=np.uint8)
    truth = np.array([[False, True], [True, False], [False, False]])
    sample = SampleBlock("sample", 1, 256, detectors, truth)
    with pytest.raises(ValueError, match="fixed offset"):
        replace(sample, shot_start=257)
    weights = np.array([0.0, 1.0, 2.0])
    original_prediction = np.array([[False, False], [True, False], [True, True]])
    batch = EvaluatedBatch(
        sample.sample_set_id,
        "decoder-xyz",
        sample.shot_start,
        DecoderBatch(original_prediction, weights),
        sample.actual_obs_value,
    )
    detectors[:] = 0
    truth[:] = False
    assert sample.nbytes == 12
    assert sample.count == batch.count == 3
    assert sample.shot_stop == batch.shot_stop == 259
    restored_sample = pickle.loads(pickle.dumps(sample))
    restored_batch = pickle.loads(pickle.dumps(batch))
    np.testing.assert_array_equal(restored_sample.packed_detectors, [[1, 16], [2, 32], [4, 64]])
    assert not restored_sample.packed_detectors.flags.writeable
    assert not restored_batch.actual_obs_value.flags.writeable
    np.testing.assert_array_equal(restored_batch.shot_id, [256, 257, 258])
    np.testing.assert_array_equal(
        restored_batch.logical_mismatch, [[False, True], [False, False], [True, True]]
    )
    with pytest.raises(ValueError, match=r"share nonempty \(B, K\)"):
        replace(batch, actual_obs_value=truth[:, :1])
    with pytest.raises(ValueError, match="share nonempty shot rows"):
        replace(sample, packed_detectors=detectors[:-1])


def test_view_descriptor_and_sampling_identity_keep_scientific_domains_explicit():
    view = PreparedView("z_only", 2, 1, [1, 4], "raw", "decomposed", "view-hash")
    assert view.detector_map == (1, 4)
    with pytest.raises(ValueError, match="distinct full ID"):
        replace(view, detector_map=(1, 1))
    with pytest.raises(ValueError, match="detector_map index"):
        replace(view, detector_map=(1, -1))
    weight = CorrectionWeightSpec(
        "prior_log_odds_sum", "matching_graph_edge", "pre_correlation_graph", "graph-hash"
    )
    descriptor = DecoderDescriptor(weight, dem_kind="decomposed", batch_invariant=True)
    assert descriptor.correction_weight.model_hash == "graph-hash"
    assert descriptor.metadata_schema.fields == ()
    with pytest.raises(ValueError, match="pre_correlation_graph"):
        replace(weight, probability_source="raw_dem")
    with pytest.raises(ValueError, match="log-odds in base e"):
        replace(weight, log_base="10")
    sampling = SamplingIdentity("sample-model-hash", 2**64 - 1, "1.16.0")
    assert (sampling.backend, sampling.seed_scheme_version, sampling.block_size) == ("dem", 1, 256)
    with pytest.raises(ValueError, match="256-shot blocks"):
        replace(sampling, block_size=128)
    with pytest.raises(ValueError, match="unsigned 64-bit"):
        replace(sampling, root_seed=2**64)
    assert tuple(inspect.signature(Decoder.decode_batch).parameters) == ("self", "detectors")
