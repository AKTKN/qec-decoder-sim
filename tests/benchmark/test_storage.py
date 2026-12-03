import json

import numpy as np
import pyarrow.parquet as pq
import pytest

from qec_decoder_sim.benchmark.models import (
    DecoderBatch,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
)
from qec_decoder_sim.benchmark.storage.codec import BatchLayout
from qec_decoder_sim.benchmark.storage.coordinator import (
    CaseLayout,
    ParquetStore,
    load_progress,
    pending_ranges,
    read_batches,
    run_lock,
)

MATCH = "matching:xyz"
RELAY = "relay:z_only"
LAYOUTS = {
    ("sample", MATCH): CaseLayout(BatchLayout(1, MetadataSchema()), 1000),
    ("sample", RELAY): CaseLayout(
        BatchLayout(1, MetadataSchema((MetadataField("relay.converged", "bool"),))), 1000
    ),
}


def make_store(path, *, fault=None, run_id="science", writer_bytes=256 * 1024, **kwargs):
    return ParquetStore(
        path,
        run_id,
        LAYOUTS,
        writer_bytes=writer_bytes,
        row_group_bytes=512,
        segment_bytes=128 * 1024,
        checkpoint_seconds=300,
        fault=fault,
        **kwargs,
    )


def batch(case, start, stop, *, cost_delta=0):
    shots = np.arange(start, stop)
    actual = shots[:, None] % 3 == 0
    predicted = shots[:, None] % 5 == 0
    metadata = {"relay.converged": (shots % 7 != 0)} if case == RELAY else {}
    return EvaluatedBatch(
        "sample",
        case,
        start,
        DecoderBatch(predicted, shots.astype(float) * 0.5 + cost_delta, metadata),
        actual,
    )


def rows(path):
    result = {}
    for item in read_batches(path, rows_per_batch=6):
        for offset, shot_id in enumerate(item.shot_id):
            key = (item.decoder_case_id, int(shot_id))
            assert key not in result
            result[key] = (
                item.actual_obs_value[offset, 0],
                item.decoder.estimated_obs_value[offset, 0],
                item.decoder.correction_weight[offset],
                tuple(v[offset].item() for v in item.decoder.metadata.values()),
            )
    return result


def make_range(start, stop):
    return batch(MATCH, start, stop), batch(RELAY, start, stop)


def test_coalescing_and_out_of_order_retries(tmp_path):
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path, scratch_directory=tmp_path / "work")
        for start in reversed(range(0, 80, 4)):
            store.put(make_range(start, start + 4))
        store.put(make_range(3, 17))
        with pytest.raises(ValueError, match="Conflicting retry"):
            store.put((batch(RELAY, 10, 13, cost_delta=1),))
        assert store.peak_buffered_bytes <= store.writer_bytes
        assert store.progress["segments"] == []
        store.flush()
        assert store.progress["generation"] == 1
        store.put(make_range(3, 17))
        store.flush()
        assert store.progress["generation"] == 1
    assert not list((tmp_path / "work").rglob("*.tmp"))
    segments = list((tmp_path / "segments").glob("*.parquet"))
    assert len(segments) == 2
    assert all(pq.ParquetFile(path).num_row_groups > 1 for path in segments)
    obtained = rows(tmp_path)
    assert len(obtained) == 160
    assert obtained[RELAY, 7] == (False, False, 3.5, (False,))
    assert obtained[MATCH, 15] == (True, True, 7.5, ())
    assert all(item.decoder_case_id == MATCH for item in read_batches(tmp_path, cases={MATCH}))


def test_incomplete_case_ranges_reuse_matching_overlap(tmp_path):
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        store.put((batch(MATCH, 0, 4), batch(RELAY, 6, 10)))
        store.flush()
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        assert list(pending_ranges(store.committed_coverage, "sample", (MATCH, RELAY), 10)) == [
            (0, 4, (RELAY,)),
            (4, 6, (MATCH, RELAY)),
            (6, 10, (MATCH,)),
        ]
        store.put(make_range(0, 10))
        store.flush()
    assert len(rows(tmp_path)) == 20


@pytest.mark.parametrize(
    ("failure", "committed"),
    [
        ("before_row_group_write", False),
        ("before_segment_rename", False),
        ("before_checkpoint_manifest", False),
        ("after_checkpoint_manifest", True),
    ],
)
def test_interrupted_transaction_starts_from_durable_coverage(tmp_path, failure, committed):
    class Abort(Exception):
        pass

    def inject(event):
        if event == failure:
            raise Abort

    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path, fault=inject)
        store.put(make_range(0, 4))
        with pytest.raises(Abort):
            store.flush()
        assert store.tainted
        with pytest.raises(RuntimeError, match="reopened"):
            store.put(make_range(4, 8))
    assert len(rows(tmp_path)) == (8 if committed else 0)
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path, writer_bytes=192 * 1024)
        store.put(make_range(0, 4))
        store.flush()
    assert len(rows(tmp_path)) == 8
    assert len(list((tmp_path / "segments").iterdir())) == 2


def test_bad_science_or_segment_contents_are_rejected(tmp_path):
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        store.put(make_range(0, 4))
        store.flush()
        with pytest.raises(ValueError, match="identity changed"):
            make_store(tmp_path, run_id="different")
    file = next((tmp_path / "segments").glob("*.parquet"))
    with file.open("ab") as handle:
        handle.write(b"corrupted")
    with pytest.raises(ValueError, match="Corrupt committed segment"):
        list(read_batches(tmp_path))
    with (
        run_lock(tmp_path, exclusive=True),
        pytest.raises(ValueError, match="Corrupt committed segment"),
    ):
        make_store(tmp_path)


def test_compaction_does_not_discard_old_generation_before_publish(tmp_path):
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        for start in range(0, 24, 4):
            store.put(make_range(start, start + 4))
            store.flush()
        with pytest.raises(RuntimeError, match="already"), run_lock(tmp_path, exclusive=True):
            pass

    expected = rows(tmp_path)
    before = load_progress(tmp_path)
    segment_paths = {tmp_path / "segments" / item["name"] for item in before["segments"]}
    assert len(segment_paths) == 12

    def inject(event):
        if event == "before_compaction_manifest":
            raise RuntimeError("injected compaction failure")

    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path, fault=inject)
        with pytest.raises(RuntimeError, match="injected"):
            store.compact()
    assert load_progress(tmp_path) == before
    assert rows(tmp_path) == expected
    assert all(item.exists() for item in segment_paths)

    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        store.put(make_range(24, 28))
        store.flush()
        assert store.compact()
        assert len(store.progress["segments"]) == 2
        assert store.progress["generation"] == before["generation"] + 2
    after = rows(tmp_path)
    assert {key: after[key] for key in expected} == expected
    assert len(after) == 56
    assert not any(item.exists() for item in segment_paths)


def test_resume_does_not_trust_inconsistent_progress_rows(tmp_path):
    with run_lock(tmp_path, exclusive=True):
        store = make_store(tmp_path)
        store.put((batch(MATCH, 0, 4),))
        store.flush()
    target = tmp_path / "progress.json"
    manifest = json.loads(target.read_text())
    claimed = [["sample", MATCH, 4, 8]]
    manifest["segments"][0]["coverage"] = claimed
    manifest["coverage"] = claimed
    target.write_text(json.dumps(manifest))
    with (
        run_lock(tmp_path, exclusive=True),
        pytest.raises(ValueError, match="Parquet rows disagree"),
    ):
        make_store(tmp_path)
