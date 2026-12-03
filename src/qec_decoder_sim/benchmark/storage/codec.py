"""Arrow layout and conversion for typed benchmark result ranges."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
from numpy.typing import NDArray

from ..models import DecoderBatch, EvaluatedBatch, MetadataField, MetadataSchema

_LAYOUT_KEY = b"qec_decoder_sim.batch_layout"
_LAYOUT_VERSION = 1
_MAX_LIST_WIDTH = 2**31 - 1


def _fixed_list(element: pa.DataType, width: int) -> pa.FixedSizeListType:
    if not 1 <= width <= _MAX_LIST_WIDTH:
        raise ValueError("Arrow fixed-size list width must fit in a positive signed 32-bit integer")
    # Use the name emitted by the Parquet compliant nested representation.
    return pa.list_(pa.field("element", element, nullable=False), width)


def _encode_array(values: NDArray, arrow_type: pa.DataType) -> pa.Array:
    if pa.types.is_fixed_size_list(arrow_type):
        flat = pa.array(values.reshape(-1), type=arrow_type.value_type, from_pandas=False)
        return pa.FixedSizeListArray.from_arrays(flat, type=arrow_type)
    return pa.array(values, type=arrow_type, from_pandas=False)


def _decode_array(column: pa.Array, shape: tuple[int, ...], name: str) -> NDArray:
    if column.null_count:
        raise ValueError(f"benchmark column {name!r} contains null rows")
    if shape:
        # .flatten() respects a batch slice's parent offset.
        values = column.flatten()
        if values.null_count:
            raise ValueError(f"benchmark column {name!r} contains null elements")
        return values.to_numpy(zero_copy_only=False).reshape(len(column), *shape)
    return column.to_numpy(zero_copy_only=False)


@dataclass(frozen=True, slots=True)
class BatchLayout:
    """Schema identity and row encoding shared by all cases with the same layout."""

    num_observables: int
    metadata_schema: MetadataSchema
    schema_key: str = field(init=False)
    arrow_schema: pa.Schema = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if type(self.num_observables) is not int or self.num_observables < 1:
            raise ValueError("num_observables must be a positive integer")
        if not isinstance(self.metadata_schema, MetadataSchema):
            raise TypeError("metadata_schema must be a MetadataSchema")
        schema = MetadataSchema(
            tuple(sorted(self.metadata_schema.fields, key=lambda item: item.name)),
            version=self.metadata_schema.version,
        )
        object.__setattr__(self, "metadata_schema", schema)
        layout = json.dumps(
            {
                "layout_version": _LAYOUT_VERSION,
                "num_observables": self.num_observables,
                "metadata_version": schema.version,
                "metadata_fields": [asdict(item) for item in schema.fields],
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        object.__setattr__(self, "schema_key", hashlib.sha256(layout).hexdigest())

        observables = _fixed_list(pa.bool_(), self.num_observables)
        columns = [
            pa.field("sample_set_id", pa.string(), nullable=False),
            pa.field("decoder_case_id", pa.string(), nullable=False),
            pa.field("shot_id", pa.int64(), nullable=False),
            pa.field("estimated_obs_value", observables, nullable=False),
            pa.field("actual_obs_value", observables, nullable=False),
            pa.field("correction_weight", pa.float64(), nullable=False),
        ]
        for item in schema.fields:
            arrow_type = pa.from_numpy_dtype(np.dtype(item.dtype))
            if item.trailing_shape:
                arrow_type = _fixed_list(arrow_type, math.prod(item.trailing_shape))
            columns.append(pa.field(item.name, arrow_type, nullable=False))
        object.__setattr__(self, "arrow_schema", pa.schema(columns, metadata={_LAYOUT_KEY: layout}))

    @classmethod
    def from_schema(cls, schema: pa.Schema) -> BatchLayout:
        """Open a persisted layout and reject incompatible schema declarations."""
        try:
            layout = json.loads((schema.metadata or {})[_LAYOUT_KEY])
            if layout["layout_version"] != _LAYOUT_VERSION:
                raise ValueError("unsupported benchmark batch layout version")
            result = cls(
                layout["num_observables"],
                MetadataSchema(
                    tuple(MetadataField(**item) for item in layout["metadata_fields"]),
                    version=layout["metadata_version"],
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid benchmark batch layout metadata: {exc}") from exc
        if not result.arrow_schema.equals(schema, check_metadata=True):
            raise ValueError("Arrow schema differs from the declared benchmark batch layout")
        return result

    def estimated_bytes_per_row(self, sample_set_id: str, case_id: str) -> int:
        """Conservative encoded-buffer size including both identity strings."""
        id_bytes = len(sample_set_id.encode("utf-8")) + len(case_id.encode("utf-8"))
        string_offsets = 2 * 2 * np.dtype(np.int32).itemsize
        shot_and_weight = np.dtype(np.int64).itemsize + np.dtype(np.float64).itemsize
        return (
            id_bytes
            + string_offsets
            + shot_and_weight
            + 2 * self.num_observables
            + self.metadata_schema.bytes_per_shot
        )

    def encode(self, batch: EvaluatedBatch) -> pa.RecordBatch:
        """Encode a single contiguous case range with no per-shot objects."""
        batch.decoder.validate(
            self.metadata_schema, num_observables=self.num_observables, count=batch.count
        )
        columns = [
            pa.repeat(pa.scalar(batch.sample_set_id, type=pa.string()), batch.count),
            pa.repeat(pa.scalar(batch.decoder_case_id, type=pa.string()), batch.count),
            pa.array(batch.shot_id, type=pa.int64()),
            _encode_array(
                batch.decoder.estimated_obs_value,
                self.arrow_schema.field("estimated_obs_value").type,
            ),
            _encode_array(batch.actual_obs_value, self.arrow_schema.field("actual_obs_value").type),
            _encode_array(batch.decoder.correction_weight, pa.float64()),
        ]
        columns.extend(
            _encode_array(
                batch.decoder.metadata[item.name], self.arrow_schema.field(item.name).type
            )
            for item in self.metadata_schema.fields
        )
        return pa.RecordBatch.from_arrays(columns, schema=self.arrow_schema)

    def decode(self, record: pa.RecordBatch) -> Iterator[EvaluatedBatch]:
        """Read contiguous ranges, splitting on identities or a discontinuous shot index."""
        if not self.arrow_schema.equals(record.schema, check_metadata=True):
            raise ValueError("Arrow record batch schema differs from the benchmark layout")
        record.validate(full=True)
        if any(column.null_count for column in record.columns):
            raise ValueError("benchmark record batch contains null rows")
        if not len(record):
            return

        sample_ids = record["sample_set_id"]
        case_ids = record["decoder_case_id"]
        shot_ids = record["shot_id"].to_numpy()
        if np.any(shot_ids < 0):
            raise ValueError("benchmark shot IDs must be nonnegative")
        breaks = np.diff(shot_ids) != 1
        for ids in (sample_ids, case_ids):
            changed = pc.not_equal(ids.slice(1), ids.slice(0, len(record) - 1))
            breaks |= changed.to_numpy(zero_copy_only=False)
        starts = [0, *(np.flatnonzero(breaks) + 1).tolist()]

        obs_shape = (self.num_observables,)
        predictions = _decode_array(record["estimated_obs_value"], obs_shape, "estimated_obs_value")
        weight = _decode_array(record["correction_weight"], (), "correction_weight")
        truth = _decode_array(record["actual_obs_value"], obs_shape, "actual_obs_value")
        metadata = {
            item.name: _decode_array(record[item.name], item.trailing_shape, item.name)
            for item in self.metadata_schema.fields
        }
        for start, stop in zip(starts, [*starts[1:], len(record)], strict=True):
            yield EvaluatedBatch(
                sample_ids[start].as_py(),
                case_ids[start].as_py(),
                int(shot_ids[start]),
                DecoderBatch(
                    predictions[start:stop],
                    weight[start:stop],
                    {name: values[start:stop] for name, values in metadata.items()},
                ),
                truth[start:stop],
            )
