"""Exercise verified dataset snapshots, filtered streams and local reader locks."""

import csv
import json
import multiprocessing
from dataclasses import asdict

import numpy as np
import pyarrow.parquet as pq
import pytest
import sinter

from qec_decoder_sim.benchmark.dataset import identity, reader, repository
from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from qec_decoder_sim.benchmark.dataset.reader import SUMMARY_SCHEMA, open_dataset
from qec_decoder_sim.benchmark.models import (
    DecoderBatch,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
    SamplingIdentity,
)
from qec_decoder_sim.benchmark.sampling import sample_set_id
from qec_decoder_sim.benchmark.storage.codec import BatchLayout
from qec_decoder_sim.benchmark.storage.coordinator import load_progress, run_lock
from qec_decoder_sim.benchmark.storage.dataset import CaseRegistration, DatasetStore


def _store(root, *, distance=5, p=0.001, seed=0, width=1):
    dataset = repository.initialize_dataset(root, "reader_fixture")
    fixture = {
        "provider": "synthetic.memory",
        "provider_version": 1,
        "construction": "synthetic",
        "memory_basis": "Z",
        "parameters": {"distance": distance, "p": p, "width": width},
        "distance": distance,
        "rounds": distance,
        "p": p,
        "k": width,
        "n": None,
        "observables": [
            {"observable_id": i, "basis": "Z", "logical_id": f"synthetic:{i}"} for i in range(width)
        ],
    }
    files = {
        "circuit.stim": b"# synthetic reader storage fixture\n",
        "circuit_metadata.json": identity.canonical_json(fixture),
        "sampling.raw.dem": b"error(0.1) D0 L0\n",
    }
    physical = {
        "point": fixture,
        "provenance": {"source_commit": "synthetic_reader_fixture"},
        "artifacts": {name: identity.content_digest(data) for name, data in files.items()},
    }
    model_hash = identity.identity_digest("fixture-sample-model", physical)
    fingerprint = identity.sampler_fingerprint()
    sampler = SamplingIdentity(model_hash, seed, fingerprint["stim_version"])
    physical_id, sample_id = (
        identity.identity_digest("physical-point", physical),
        sample_set_id(sampler),
    )
    point = identity.PointIdentity(
        physical_id,
        sample_id,
        identity.point_store_id(physical_id, sample_id),
        physical,
        asdict(sampler),
        fingerprint,
        files,
    )
    path = repository.store_path(root, point)
    path.mkdir(exist_ok=True)
    with run_lock(path, exclusive=True, dataset=True):
        repository.initialize_store(path, dataset, point, {})
    return path, point


def _registration(
    point, policy, *, label="readable_decoder", mode="xyz", variant=0, interval="wilson"
):
    width = point.point["k"]
    relay = width > 1
    schema = (
        MetadataSchema((MetadataField("relay_bp.converged", "bool"),))
        if relay
        else MetadataSchema()
    )
    files = {"detector_map.json": b"[0]", "view.raw.dem": point.files["sampling.raw.dem"]}
    hashes = {name: identity.content_digest(data) for name, data in files.items()}
    record = {
        "decoder": label,
        "adapter": "relay_bp" if relay else "synthetic",
        "mode": mode,
        "parameters": {"variant": variant},
        "descriptor": {"metadata_schema": json.loads(identity.canonical_json(asdict(schema)))},
        "view": {
            "detector_map_sha256": hashes["detector_map.json"],
            "raw_dem_sha256": hashes["view.raw.dem"],
            "num_observables": width,
        },
        "implementation": {"fixture": "reader_only"},
        "artifacts": hashes,
    }
    case_id = identity.identity_digest("decoder-case", identity.case_science(record))
    case = identity.CaseIdentity(case_id, {**record, "decoder_case_id": case_id}, files)
    metric = "sinter_piece_error_per_round" if relay else "logical_bit_parity_per_round"
    analysis = {"metric": metric, "interval": interval, "confidence_level": 0.95}
    return case, CaseRegistration(case.record, BatchLayout(width, schema), policy, analysis)


def _commit(path, point, cases, *, rows=8, errors=2):
    with run_lock(path, exclusive=True, dataset=True):
        store = DatasetStore(
            path,
            point.point_store_id,
            point.sample_set_id,
            writer_bytes=256 * 1024,
            row_group_bytes=2048,
            segment_bytes=128 * 1024,
            checkpoint_seconds=600,
        )
        for case, _ in cases:
            repository.save_case_artifacts(path, case)
        registrations = [registration for _, registration in cases]
        store.configure(registrations, provenance={"job_id": "fixture"})
        if rows:
            for case, registration in cases:
                if store.state(case.decoder_case_id).counts.n:
                    continue  # Repeated alias of the same model.
                width = registration.layout.num_observables
                truth = np.zeros((rows, width), dtype=np.bool_)
                guesses = truth.copy()
                guesses[:errors, 0] = True
                metadata = {}
                if width > 1:
                    converged = np.ones(rows, dtype=np.bool_)
                    converged[errors - 1 : errors + 1] = False
                    metadata["relay_bp.converged"] = converged
                store.put(
                    (
                        EvaluatedBatch(
                            point.sample_set_id,
                            case.decoder_case_id,
                            0,
                            DecoderBatch(guesses, np.arange(rows, dtype=np.float64), metadata),
                            truth,
                        ),
                    )
                )
            store.flush()


def _hold_writer(path, ready, release):
    with run_lock(path, exclusive=True, dataset=True):
        ready.set()
        assert release.wait(20)


def test_summary_preserves_variants_and_applies_all_filters(tmp_path):
    path, first = _store(tmp_path, seed=2**64 - 1)
    identifier, case = _registration(first, StoppingPolicy(8, target_relative_ci_half_width=0.05))
    alias = _registration(first, case.policy, label="alternate")
    variant = _registration(first, case.policy, variant=1)
    _commit(path, first, [(identifier, case), alias, variant])
    # A distinct seed retains its own complete prefix without pooling with the other store.
    same_point_path, same_point = _store(tmp_path)
    _commit(same_point_path, same_point, [_registration(same_point, StoppingPolicy(8))])
    multi_path, multi = _store(tmp_path, distance=7, width=12)
    union = StoppingPolicy(8, max_errors=3, error_metric="logical_or_nonconverged")
    _commit(multi_path, multi, [_registration(multi, union, mode="z_only")])
    dataset = open_dataset(tmp_path)
    assert dataset.dataset_id == repository.read_dataset(tmp_path)["dataset_id"]
    table = dataset.summary()
    assert table.schema.equals(SUMMARY_SCHEMA, check_metadata=True)
    assert table.num_rows == 4
    assert len(dataset.summary(physical_point_id=first.physical_point_id)) == 3
    assert len(dataset.summary(point_store_id=first.point_store_id, seed=0)) == 0
    [selected] = dataset.summary(
        distance=5,
        p="1e-3",
        rounds=5,
        construction="synthetic",
        provider="synthetic.memory",
        mode="xyz",
        adapter="synthetic",
        decoder="alternate",
        seed=2**64 - 1,
        sample_set_id=first.sample_set_id,
        decoder_case_id=identifier.decoder_case_id,
    ).to_pylist()
    assert selected["aliases"] == ["alternate", "readable_decoder"]
    assert selected["shots"] == 8 and selected["errors"] == 2
    assert selected["complete"] and selected["precision_met"] is False
    assert selected["stop_reason"] == "max_shots"
    assert selected["per_round_rate"] == pytest.approx((1 - 0.5**0.2) / 2)
    assert selected["per_round_ci_high"] is None
    assert selected["per_round_interval_reason"] == "Raw interval exceeds 0.5"
    [many] = dataset.summary(adapter="relay_bp", mode="z_only").to_pylist()
    assert many["shots"] == 8 and many["errors"] == many["nonconverged_count"] == 2
    assert many["failure_count"] == many["stopping_errors"] == 3
    assert many["endpoint_ler"] == 0.25 and many["stopping_rate"] == 0.375
    assert many["per_observable_errors"] == [2] + [0] * 11
    assert many["satisfied_conditions"] == ["max_errors", "max_shots"]
    assert many["per_round_rate"] == pytest.approx(
        sinter.shot_error_rate_to_piece_error_rate(0.25, pieces=7, values=12)
    )


def test_no_recount_needed_for_summary_and_derived_exports(tmp_path, monkeypatch):
    path, point = _store(tmp_path)
    _commit(
        path, point, [_registration(point, StoppingPolicy(8), interval="clopper_pearson")], errors=0
    )
    (path / "summary.json").write_text("stale derived data")
    dataset = open_dataset(tmp_path)
    expected = dataset.verify(rows_per_batch=2)

    def no_rows(*args, **kwargs):
        raise AssertionError("summary must use committed counters and footers")

    monkeypatch.setattr(reader, "_read_segment", no_rows)
    monkeypatch.setattr(reader, "audit_dataset_segments", no_rows)
    assert dataset.summary().equals(expected, check_metadata=True)
    [row] = expected.to_pylist()
    assert row["endpoint_ci_low"] == 0
    assert row["endpoint_ci_high"] == pytest.approx(1 - 0.025 ** (1 / 8))
    assert row["per_round_ci_high"] > 0
    parquet = dataset.export_summary()
    assert pq.read_table(parquet).equals(expected, check_metadata=True)
    result = dataset.export_summary(tmp_path / "exports/summary.csv")
    with result.open(newline="") as stream:
        [csv_row] = list(csv.DictReader(stream))
    assert int(csv_row["shots"]) == 8
    assert json.loads(csv_row["per_observable_errors"]) == [0]
    assert csv_row["progress_sha256"] == row["progress_sha256"]
    with pytest.raises(ValueError, match="inside point stores"):
        dataset.export_summary(path / "summary.parquet")


def test_lazy_batches_keep_width_truth_and_point_context(tmp_path):
    path, point = _store(tmp_path)
    _commit(path, point, [_registration(point, StoppingPolicy(8))])
    other_path, other = _store(tmp_path, distance=7, width=12)
    _commit(other_path, other, [_registration(other, StoppingPolicy(8))])
    dataset = open_dataset(tmp_path)
    counts = {}
    for batch in dataset.iter_batches(rows_per_batch=3):
        assert batch.count <= 3
        width = 1 if batch.point_store_id == point.point_store_id else 12
        assert batch.actual_obs_value.shape == (batch.count, width)
        assert not batch.actual_obs_value.any()
        assert batch.decoder.estimated_obs_value.dtype == np.bool_
        key = (batch.point_store_id, batch.sample_set_id, batch.decoder_case_id)
        counts.setdefault(key, []).extend(batch.shot_id.tolist())
    assert len(counts) == 2 and all(indices == list(range(8)) for indices in counts.values())
    shots = dataset.iter_shots(point_store_id=point.point_store_id)
    first = next(shots)
    assert first.shot_id == 0 and first.estimated_obs_value[0]
    assert first.point_store_id == point.point_store_id and first.correction_weight == 0
    # The paused iterator owns the shared point lock.
    with (
        pytest.raises(RuntimeError, match="active coordinator or reader"),
        run_lock(path, exclusive=True, dataset=True),
    ):
        pass
    shots.close()
    with run_lock(path, exclusive=True, dataset=True):
        pass


def test_artifact_snapshots_are_identity_checked_and_never_traverse(tmp_path):
    path, point = _store(tmp_path)
    _commit(path, point, [_registration(point, StoppingPolicy(8))])
    dataset = open_dataset(tmp_path)
    [case] = dataset.iter_cases(distance=5)
    assert case.dataset_id == dataset.dataset_id
    assert case.manifest["point_store_id"] == point.point_store_id
    assert case.read_point_artifact("sampling.raw.dem") == point.files["sampling.raw.dem"]
    assert case.read_case_artifact("detector_map.json") == b"[0]"
    assert case.progress_generation > 0 and len(case.progress_sha256) == 64
    with pytest.raises(ValueError, match="Unknown dataset artifact"):
        case.read_case_artifact("../identity.json")
    (path / "artifacts/sampling.raw.dem").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum mismatch"):
        case.read_point_artifact("sampling.raw.dem")
    with pytest.raises(ValueError, match="checksum mismatch"):
        list(dataset.iter_cases())


def test_reader_respects_independent_busy_store(tmp_path):
    path, point = _store(tmp_path)
    _commit(path, point, [_registration(point, StoppingPolicy(8))])
    other_path, other = _store(tmp_path, distance=7)
    _commit(other_path, other, [_registration(other, StoppingPolicy(8))])
    context = multiprocessing.get_context("spawn")
    ready, release = context.Event(), context.Event()
    process = context.Process(target=_hold_writer, args=(other_path, ready, release))
    process.start()
    try:
        assert ready.wait(15)
        dataset = open_dataset(tmp_path)
        assert len(dataset.summary(distance=5)) == 1
        with pytest.raises(RuntimeError, match="active coordinator or reader"):
            dataset.summary()
        with pytest.raises(RuntimeError, match="active coordinator or reader"):
            dataset.verify(distance=7)
    finally:
        release.set()
        process.join(15)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0


def test_incomplete_and_noncanonical_point_store_diagnostics(tmp_path):
    path, point = _store(tmp_path)
    dataset = open_dataset(tmp_path)
    with pytest.raises(ValueError, match="no committed progress"):
        dataset.summary()
    _commit(path, point, [_registration(point, StoppingPolicy(8))], rows=0)
    [row] = dataset.summary().to_pylist()
    assert row["status"] == "incomplete" and row["shots"] == 0
    assert row["endpoint_ler"] is None and row["stop_reason"] is None
    renamed = path.with_name("arbitrary_readable_label")
    path.rename(renamed)
    with pytest.raises(ValueError, match="Noncanonical point store path"):
        dataset.summary(distance=5)
    renamed.rename(path)
    unrelated = tmp_path / "points" / "arbitrary"
    unrelated.mkdir()
    (unrelated / "random.parquet").write_bytes(b"ignored")
    assert len(dataset.summary()) == 1
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "run_manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="legacy"):
        open_dataset(legacy)


def test_segment_body_corruption_refuses_stream_and_verify(tmp_path):
    path, point = _store(tmp_path)
    _commit(path, point, [_registration(point, StoppingPolicy(8))])
    progress = load_progress(path, dataset=True)
    [committed] = progress["segments"]
    file = path / "segments" / committed["name"]
    original = bytearray(file.read_bytes())
    original[8] ^= 0x42
    file.write_bytes(original)
    dataset = open_dataset(tmp_path)
    assert dataset.summary().to_pylist()[0]["shots"] == 8
    with pytest.raises(ValueError, match="Corrupt committed segment"):
        list(dataset.iter_batches())
    with pytest.raises(ValueError, match="Corrupt committed segment"):
        dataset.verify()


@pytest.mark.parametrize(
    "query",
    [
        {"unrecognized": None},
        {"distance": True},
        {"p": float("nan")},
        {"mode": "raw"},
        {"seed": -1},
        {"decoder_case_id": "e" * 12},
        {"point_store_id": "A" * 64},
        {"rounds": 0},
    ],
)
def test_invalid_filters_are_rejected_before_discovery(tmp_path, query):
    repository.initialize_dataset(tmp_path, "empty_fixture")
    dataset = open_dataset(tmp_path)
    with pytest.raises(ValueError):
        dataset.summary(**query)
    assert dataset.summary(distance=5).schema.equals(SUMMARY_SCHEMA, check_metadata=True)
