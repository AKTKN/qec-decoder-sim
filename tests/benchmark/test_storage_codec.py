import json
from dataclasses import replace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from qec_decoder_sim.benchmark.models import (
    DecoderBatch,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
)
from qec_decoder_sim.benchmark.storage.codec import BatchLayout

FIELDS = (
    MetadataField(
        "external.iterations", "uint32", description="Total iterations", unit="iterations"
    ),
    MetadataField("external.trajectory", "float32", (2, 2), "Two values per stage"),
    MetadataField("external.converged", "bool"),
    MetadataField("external.flags", "bool", (3,)),
)
SCHEMA = MetadataSchema(FIELDS, version=3)


def _sample_batch(sample_id="surface-γ", case_id="外部", start=7):
    return EvaluatedBatch(
        sample_id,
        case_id,
        start,
        DecoderBatch(
            np.array([[False, True], [True, True], [False, False]]),
            np.array([3.0, -1.5, 0.0]),
            {
                "external.iterations": np.array([0, 2**32 - 1, 8], dtype=np.uint32),
                "external.trajectory": np.array(
                    [[[1, 2], [3, 4]], [[5, np.nan], [7, 8]], [[9, 10], [11, 12]]],
                    dtype=np.float32,
                ),
                "external.converged": np.array([True, False, True]),
                "external.flags": np.array(
                    [[True, True, False], [False, True, False], [False, False, True]]
                ),
            },
        ),
        np.array([[True, True], [False, False], [True, False]]),
    )


def _compare_result(observed, expected, selection=slice(None)):
    assert observed.sample_set_id == expected.sample_set_id
    assert observed.decoder_case_id == expected.decoder_case_id
    np.testing.assert_array_equal(observed.shot_id, expected.shot_id[selection])
    np.testing.assert_array_equal(observed.actual_obs_value, expected.actual_obs_value[selection])
    np.testing.assert_array_equal(observed.logical_mismatch, expected.logical_mismatch[selection])
    columns = {
        "estimated_obs_value": observed.decoder.estimated_obs_value,
        "correction_weight": observed.decoder.correction_weight,
        **observed.decoder.metadata,
    }
    expected_columns = {
        "estimated_obs_value": expected.decoder.estimated_obs_value,
        "correction_weight": expected.decoder.correction_weight,
        **expected.decoder.metadata,
    }
    assert columns.keys() == expected_columns.keys()
    for name, values in columns.items():
        assert values.dtype == expected_columns[name].dtype
        assert not values.flags.writeable
        np.testing.assert_array_equal(values, expected_columns[name][selection])


def test_parquet_round_trip_preserves_static_metadata_and_typed_arrays(tmp_path):
    layout = BatchLayout(2, SCHEMA)
    original = _sample_batch()
    record = layout.encode(original)
    assert (
        record.num_rows
        * layout.estimated_bytes_per_row(original.sample_set_id, original.decoder_case_id)
        >= record.get_total_buffer_size()
    )
    assert record.schema.field("estimated_obs_value").type == pa.list_(
        pa.field("element", pa.bool_(), nullable=False), 2
    )
    path = tmp_path / "segment.parquet"
    pq.write_table(pa.Table.from_batches([record]), path, row_group_size=2)
    with pq.ParquetFile(path) as file:
        loaded = BatchLayout.from_schema(file.schema_arrow)
        assert loaded.schema_key == layout.schema_key
        assert loaded.metadata_schema == layout.metadata_schema
        assert loaded.arrow_schema.equals(layout.arrow_schema, check_metadata=True)
        decoded = [batch for chunk in file.iter_batches() for batch in loaded.decode(chunk)]
    assert len(decoded) == 1
    _compare_result(decoded[0], original)


def test_arrow_slice_preserves_offsets_of_nested_values():
    layout = BatchLayout(2, SCHEMA)
    original = _sample_batch()
    sliced = layout.encode(original).slice(1, 2)
    assert sliced["external.trajectory"].offset == 1
    (result,) = layout.decode(sliced)
    _compare_result(result, original, slice(1, 3))


def test_consecutive_batches_split_at_id_changes_and_shot_gaps():
    layout = BatchLayout(2, SCHEMA)
    batches = (
        _sample_batch("set", "arm", 0),
        _sample_batch("set", "arm", 3),
        _sample_batch("set", "arm", 10),
        _sample_batch("set", "arm2", 13),
        _sample_batch("new_set", "arm2", 16),
    )
    record = pa.Table.from_batches([layout.encode(batch) for batch in batches]).combine_chunks()
    decoded = list(layout.decode(record.to_batches()[0]))
    assert [
        (row.sample_set_id, row.decoder_case_id, row.shot_start, row.count) for row in decoded
    ] == [
        ("set", "arm", 0, 6),
        ("set", "arm", 10, 3),
        ("set", "arm2", 13, 3),
        ("new_set", "arm2", 16, 3),
    ]
    np.testing.assert_array_equal(
        decoded[0].decoder.correction_weight, np.tile(batches[0].decoder.correction_weight, 2)
    )
    for observed, expected in zip(decoded[1:], batches[2:], strict=True):
        _compare_result(observed, expected)


def test_layout_key_is_normalized_and_tracks_scientific_schema():
    layout = BatchLayout(2, SCHEMA)
    assert layout.schema_key == BatchLayout(2, MetadataSchema(FIELDS[::-1], version=3)).schema_key
    assert layout.schema_key != BatchLayout(1, SCHEMA).schema_key
    assert layout.schema_key != BatchLayout(2, replace(SCHEMA, version=4)).schema_key
    reshaped = replace(FIELDS[1], trailing_shape=(4,))
    changed = BatchLayout(2, replace(SCHEMA, fields=(FIELDS[0], reshaped, *FIELDS[2:])))
    assert changed.arrow_schema.equals(layout.arrow_schema)
    assert changed.schema_key != layout.schema_key
    with pytest.raises(ValueError, match="expected dtype float32 and shape"):
        changed.encode(_sample_batch())


def test_rejects_corrupt_layout_metadata_and_physical_columns():
    layout = BatchLayout(2, SCHEMA)
    schema = layout.arrow_schema
    metadata = dict(schema.metadata)
    (key,) = metadata
    invalid_layout = json.loads(metadata[key])
    invalid_layout["layout_version"] = 200
    with pytest.raises(ValueError, match="unsupported benchmark batch layout version"):
        BatchLayout.from_schema(schema.with_metadata({key: json.dumps(invalid_layout).encode()}))
    with pytest.raises(ValueError, match="invalid benchmark batch layout metadata"):
        BatchLayout.from_schema(schema.remove_metadata())
    with pytest.raises(ValueError, match="Arrow schema differs"):
        BatchLayout.from_schema(schema.set(2, pa.field("shot_id", pa.uint64(), nullable=False)))
    with pytest.raises(ValueError, match="record batch schema differs"):
        list(layout.decode(layout.encode(_sample_batch()).replace_schema_metadata({})))


def _replace_column(record, column_name, column):
    columns = list(record.columns)
    columns[record.schema.get_field_index(column_name)] = column
    return pa.RecordBatch.from_arrays(columns, schema=record.schema)


def test_rejects_null_rows_and_elements_and_negative_shot_ids():
    layout = BatchLayout(2, SCHEMA)
    record = layout.encode(_sample_batch())
    bad_ids = _replace_column(record, "shot_id", pa.array([-1, 3, 4], type=pa.int64()))
    with pytest.raises(ValueError, match="shot IDs must be nonnegative"):
        list(layout.decode(bad_ids))
    bad_costs = _replace_column(record, "correction_weight", pa.array([1.0, None, 3.0]))
    with pytest.raises(ValueError, match="null rows"):
        list(layout.decode(bad_costs))
    flags = pa.FixedSizeListArray.from_arrays(
        pa.array([True] * 6 + [None, True, False]), type=record["external.flags"].type
    )
    bad_flags = _replace_column(record, "external.flags", flags)
    with pytest.raises(ValueError, match="external.flags.*null elements"):
        list(layout.decode(bad_flags))
    (valid_prefix,) = layout.decode(bad_flags.slice(0, 2))
    assert valid_prefix.count == 2


def test_single_row_and_highest_signed_id_round_trip():
    layout = BatchLayout(1, MetadataSchema())
    batch = EvaluatedBatch(
        "s", "c", 2**63 - 1, DecoderBatch(np.array([[False]]), np.array([0.0])), np.array([[True]])
    )
    record = layout.encode(batch)
    assert layout.estimated_bytes_per_row("s", "c") >= record.get_total_buffer_size()
    (result,) = layout.decode(record)
    _compare_result(result, batch)
    assert list(layout.decode(record.slice(0, 0))) == []
