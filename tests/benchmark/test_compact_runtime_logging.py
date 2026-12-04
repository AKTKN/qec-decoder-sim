"""Check runtime evidence independently of worker scheduling and storage."""

import json

import pytest

from qec_decoder_sim.benchmark.dataset.policy import LoggingSpec
from qec_decoder_sim.benchmark.runtime import observations
from qec_decoder_sim.benchmark.runtime.observations import RuntimeRecorder


def _task(**fields):
    return {
        "event": "completed",
        "start": 4,
        "stop": 7,
        "case_ids": ("left", "right"),
        "decoder_seconds": {"left": 0.25, "right": 0.5},
        "sampling_seconds": 0.25,
        "writer_seconds": 0.125,
        "worker_pid": 129,
        "worker_package_origin": "/tmp/installed/qec_decoder_sim/__init__.py",
        "in_flight": 3,
        "reserved_bytes": 2000,
        "peak_rss_bytes": 4000,
        **fields,
    }


@pytest.mark.parametrize("mode,expected", [("summary", 1), ("off", 0)])
def test_compact_mode_no_serialization_or_files(tmp_path, monkeypatch, mode, expected):
    seen = []

    def unexpected(*args, **kwargs):
        pytest.fail("compact mode serialized a runtime event")

    monkeypatch.setattr(observations.json, "dumps", unexpected)
    recorder = RuntimeRecorder(tmp_path, LoggingSpec(level=mode), summary_notify=seen.append)
    for _ in range(1000):
        recorder(_task())
        recorder({"event": "commit"})
    assert len(seen) == expected
    assert not tuple(tmp_path.iterdir())
    summary = recorder.summary({"generation": 3, "segments": [{"size": 180, "rows": 64}]})
    assert summary["computed_decoder_rows"] == 6000
    assert summary["completed_tasks"] == 1000
    assert summary["decoder_seconds"] == 750
    assert summary["worker_pids"] == [129]
    assert summary["durable_decoder_rows"] == 64
    assert summary["durable_parquet_bytes"] == 180


def test_interval_and_public_progress_are_independent(tmp_path, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(observations, "monotonic", lambda: now[0])
    public, compact = [], []
    recorder = RuntimeRecorder(
        tmp_path, LoggingSpec(), public.append, summary_notify=compact.append
    )
    events = [
        (0, "point_start"),
        (1, "completed"),
        (5, "commit"),
        (7, "completed"),
        (55, "commit"),
        (65, "commit"),
        (70, "point_end"),
    ]
    for elapsed, kind in events:
        now[0] = 1000 + elapsed
        recorder({"event": kind})
    assert [(e["elapsed_seconds"], e["event"]) for e in public] == events
    assert [(e["elapsed_seconds"], e["event"]) for e in compact] == [
        (0, "point_start"),
        (5, "commit"),
        (65, "commit"),
        (70, "point_end"),
    ]


def test_debug_rotates_bytes_and_drops_overlarge_events(tmp_path):
    logging = LoggingSpec(level="debug", max_file_bytes=256, max_files=3)
    first = RuntimeRecorder(tmp_path, logging)
    for index in range(100):
        first({"event": "submitted", "index": index, "value": "β" * 30})
    second = RuntimeRecorder(tmp_path, logging)
    second({"event": "too_large", "value": "β" * 500})
    second({"event": "point_end"})
    files = sorted(tmp_path.iterdir())
    assert [p.name for p in files] == [
        "runtime_events.jsonl",
        "runtime_events.jsonl.1",
        "runtime_events.jsonl.2",
    ]
    assert all(0 < p.stat().st_size <= 256 for p in files)
    records = [
        json.loads(line) for p in files for line in p.read_text(encoding="utf-8").splitlines()
    ]
    assert any(record["event"] == "point_end" for record in records)
    assert all(record["event"] != "too_large" for record in records)
    assert second.summary({"generation": 0, "segments": []})["debug_records_dropped"] == 1


def test_debug_resume_preserves_historical_legacy_events(tmp_path):
    (tmp_path / "runtime_plan.json").write_text("{}")
    historical = tmp_path / "runtime_events.jsonl"
    original = b"x" * 500
    historical.write_bytes(original)
    recorder = RuntimeRecorder(tmp_path, LoggingSpec(level="debug", max_file_bytes=128))
    recorder({"event": "point_end"})
    assert historical.read_bytes() == original
    assert (tmp_path / "runtime_events.debug.jsonl").is_file()


def test_cumulative_scope_and_witnesses_are_bounded(tmp_path):
    first = RuntimeRecorder(tmp_path, LoggingSpec(level="off"))
    initial = {"generation": 1, "segments": [{"size": 121, "rows": 31}]}
    for pid in range(40):
        first(_task(worker_pid=pid, discarded_rows=2))
    previous = first.summary(initial)
    # A progress snapshot created before the IPC diagnostics can be resumed.
    del previous["backpressure_counts"], previous["ordered_wait_seconds"]
    second = RuntimeRecorder(tmp_path, LoggingSpec(level="off"))
    second(_task(worker_pid=555, discarded_rows=3, reserved_bytes=1000, ordered_wait_seconds=0.25))
    second({"event": "backpressure_totals", "counts": {"fixed_task_capacity": 7}})
    final = second.summary({"generation": 2, "segments": []}, previous)
    assert final["attempts"] == 2
    assert final["completed_tasks"] == 41
    assert final["discarded_decoder_rows"] == 83
    assert final["peak_reserved_result_bytes"] == 2000
    assert final["worker_package_origins"] == previous["worker_package_origins"]
    assert final["worker_pids"][0] == 555
    assert len(final["worker_pids"]) == 8
    assert final["durable_generation"] == 2
    assert final["durable_parquet_bytes"] == 0
    assert final["ordered_wait_seconds"] == 0.25
    assert final["backpressure_counts"] == {"fixed_task_capacity": 7}
    third = RuntimeRecorder(tmp_path, LoggingSpec(level="off"))
    third({"event": "backpressure_totals", "counts": {"fixed_task_capacity": 3}})
    assert third.summary(initial, final)["backpressure_counts"] == {"fixed_task_capacity": 10}


def test_debug_resume_removes_unfinished_log_line_with_single_file_retention(tmp_path):
    logging = LoggingSpec(level="debug", max_file_bytes=1024, max_files=1)
    log = tmp_path / "runtime_events.jsonl"
    log.write_bytes(b'{"event":"done"}\n{"event":"partial')
    stale_archive = tmp_path / "runtime_events.jsonl.4"
    stale_archive.write_text("outdated retention")
    recorder = RuntimeRecorder(tmp_path, logging)
    recorder({"event": "point_end"})
    assert tuple(tmp_path.iterdir()) == (log,)
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert lines[0]["event"] == "done"
    assert lines[1]["event"] == "point_end"
