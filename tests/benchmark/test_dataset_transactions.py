"""Durable adaptive prefixes and counts through real storage failures and replay."""

import hashlib
import json
from dataclasses import asdict, replace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from qec_decoder_sim.benchmark.dataset.identity import case_science, identity_digest
from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
from qec_decoder_sim.benchmark.models import (
    DecoderBatch,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
)
from qec_decoder_sim.benchmark.statistics import CaseCounts, stopping_decision
from qec_decoder_sim.benchmark.storage import coordinator, dataset
from qec_decoder_sim.benchmark.storage.codec import BatchLayout
from qec_decoder_sim.benchmark.storage.coordinator import load_progress, run_lock
from qec_decoder_sim.benchmark.storage.dataset import (
    CaseRegistration,
    DatasetStore,
    audit_dataset_segments,
    dataset_states,
)

SAMPLE = "2" * 64
POINT = "3" * 64
CONVERGED = "relay_bp.converged"
LAYOUT = BatchLayout(12, MetadataSchema((MetadataField(CONVERGED, "bool"),)))
ANALYSIS = {
    "metric": "sinter_piece_error_per_round",
    "confidence_level": 0.95,
    "interval": "wilson",
}
PROVENANCE = {"job_id": "synthetic", "revision": "fixture"}


class InjectedFailure(RuntimeError):
    pass


def _inject_at(target):
    def fault(event):
        if event == target:
            raise InjectedFailure(event)

    return fault


def _registration(policy, *, label="relay", variant=0, layout=LAYOUT):
    artifacts = {"detector_map.json": "a" * 64, "view.raw.dem": "b" * 64}
    model = {
        "decoder": label,
        "adapter": "relay_bp",
        "mode": "xyz",
        "parameters": {"seed": variant},
        "descriptor": {"metadata_schema": asdict(layout.metadata_schema)},
        "view": {
            "detector_map_sha256": artifacts["detector_map.json"],
            "raw_dem_sha256": artifacts["view.raw.dem"],
            "num_observables": layout.num_observables,
        },
        "implementation": {},
        "artifacts": artifacts,
    }
    case_id = identity_digest("decoder-case", case_science(model))
    return CaseRegistration({**model, "decoder_case_id": case_id}, layout, policy, ANALYSIS)


def _batch(registration, start, stop, *, changed=False):
    indices = np.arange(start, stop)
    width = registration.layout.num_observables
    actual = np.repeat((indices % 11 == 0)[:, None], width, axis=1)
    predicted = actual.copy()
    predicted[:, 0] ^= indices % 5 == 0
    predicted[:, -1] ^= indices % 7 == 0
    meta = (
        {CONVERGED: indices % 3 != 0}
        if CONVERGED in registration.layout.metadata_schema.names
        else {}
    )
    return EvaluatedBatch(
        SAMPLE,
        registration.record["decoder_case_id"],
        start,
        DecoderBatch(predicted, indices.astype("float64") + changed, meta),
        actual,
    )


def _expected(shots):
    per_obs = [0] * 12
    per_obs[0] = sum(i % 5 == 0 for i in range(shots))
    per_obs[-1] = sum(i % 7 == 0 for i in range(shots))
    mismatch = sum(i % 5 == 0 or i % 7 == 0 for i in range(shots))
    nonconverged = sum(i % 3 == 0 for i in range(shots))
    union = sum(i % 5 == 0 or i % 7 == 0 or i % 3 == 0 for i in range(shots))
    return CaseCounts(shots, mismatch, nonconverged, tuple(per_obs), union)


def _store(path, **overrides):
    return DatasetStore(
        path,
        POINT,
        SAMPLE,
        **{
            "writer_bytes": 256 * 1024,
            "row_group_bytes": 4 * 1024,
            "segment_bytes": 128 * 1024,
            "checkpoint_seconds": 600,
            **overrides,
        },
    )


def _audit(path):
    with run_lock(path, exclusive=False, dataset=True):
        progress = load_progress(path, dataset=True)
        states = dataset_states(progress, POINT, SAMPLE)
        assert audit_dataset_segments(path, progress, states, rows_per_batch=13) == {
            case_id: state.counts for case_id, state in states.items()
        }
        return progress, states


@pytest.mark.parametrize(
    ("event", "committed"),
    [
        ("before_row_group_write", False),
        ("after_row_group_write", False),
        ("before_segment_rename", False),
        ("after_segment_rename", False),
        ("before_checkpoint_manifest", False),
        ("after_checkpoint_manifest", True),
    ],
)
def test_row_count_and_stop_decision_recover_together(tmp_path, event, committed):
    registration = _registration(StoppingPolicy(256, max_errors=1))
    case = registration.record["decoder_case_id"]
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, fault=_inject_at(event))
        store.configure([registration], provenance=PROVENANCE)
        store.put((_batch(registration, 0, 256),))
        assert store.state(case).decision.stop_reason == "max_errors"
        assert store.progress["coverage"] == []
        with pytest.raises(InjectedFailure, match=event):
            store.flush()
        assert store.tainted
        with pytest.raises(RuntimeError, match="reopened"):
            store.put((_batch(registration, 0, 256),))
    _, persisted = _audit(tmp_path)
    assert persisted[case].counts == _expected(256 if committed else 0)
    assert persisted[case].decision.stop_reason == ("max_errors" if committed else None)
    with run_lock(tmp_path, exclusive=True, dataset=True):
        reopened = _store(tmp_path)
        reopened.put(
            (_batch(registration, 0, 256),)
        )  # Replay is idempotent after both failure paths.
        reopened.flush()
    progress, persisted = _audit(tmp_path)
    assert persisted[case].counts == _expected(256)
    assert len(list((tmp_path / "segments").glob("*.parquet"))) == len(progress["segments"]) == 1


@pytest.mark.parametrize("commit", [False, True])
def test_empty_registry_and_policy_only_transactions(tmp_path, commit):
    registration = _registration(StoppingPolicy(257))
    case = registration.record["decoder_case_id"]
    stage = "after" if commit else "before"
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, fault=_inject_at(f"{stage}_registration_manifest"))
        with pytest.raises(InjectedFailure):
            store.configure([registration], provenance=PROVENANCE)
    _, states = _audit(tmp_path)
    assert (case in states) is commit
    assert not states or states[case].counts.n == 0

    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([registration], provenance=PROVENANCE)
        store.put((_batch(registration, 0, 256), _batch(registration, 256, 257)))
        store.flush()
    relaxed = replace(registration, policy=StoppingPolicy(513, max_errors=1))
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, fault=_inject_at(f"{stage}_policy_manifest"))
        with pytest.raises(InjectedFailure):
            store.configure([relaxed], provenance=PROVENANCE)
    _, states = _audit(tmp_path)
    assert states[case].counts == _expected(257)
    assert states[case].policy == (relaxed.policy if commit else registration.policy)
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([relaxed], provenance=PROVENANCE)
        generation = store.progress["generation"]
        store.configure([relaxed], provenance={**PROVENANCE, "job_id": "repeat"})
        assert store.progress["generation"] == generation
        lower = replace(registration, policy=StoppingPolicy(256))
        with pytest.raises(ValueError, match="below the committed prefix"):
            store.configure([lower], provenance=PROVENANCE)
        assert store.progress["generation"] == generation
    _, states = _audit(tmp_path)
    assert [epoch["prefix"] for epoch in states[case].epochs] == [0, 257]
    assert states[case].epochs[-1]["reason"] == "satisfied_by_prior_data"


def test_pre_add_flush_partial_overlap_and_policy_extension(tmp_path):
    registration = _registration(StoppingPolicy(257))
    case = registration.record["decoder_case_id"]
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, writer_bytes=128 * 1024)
        store.configure([registration], provenance=PROVENANCE)
        with pytest.raises(ValueError, match="decision range"):
            store.put((_batch(registration, 1, 256),))
        assert store.state(case).counts.n == 0
        store.put((_batch(registration, 0, 256), _batch(registration, 256, 257)))
        store.flush()
        extended = replace(registration, policy=StoppingPolicy(769))
        store.configure([extended], provenance=PROVENANCE)
        store.put((_batch(extended, 255, 512),))
        store.put((_batch(extended, 512, 768),))  # Forces a checkpoint of just the previous atom.
        checkpoint = load_progress(tmp_path, dataset=True)
        assert dataset_states(checkpoint, POINT, SAMPLE)[case].counts == _expected(512)
        assert store.state(case).counts == _expected(768)
        with pytest.raises(ValueError, match="Conflicting retry"):
            store.put((_batch(extended, 256, 512, changed=True),))
        store.put((_batch(extended, 768, 769),))
        runtime = {"peak_rss": 10, "workers": 2}
        store.set_runtime(runtime)
        generation = store.progress["generation"]
        store.set_runtime(runtime)
        assert store.progress["generation"] == generation
    progress, states = _audit(tmp_path)
    assert states[case].counts == _expected(769)
    assert states[case].decision.stop_reason == "max_shots"
    assert progress["runtime"] == runtime


@pytest.mark.parametrize("commit", [False, True])
def test_compaction_preserves_counts_and_generation_on_recovery(tmp_path, commit):
    registration = _registration(StoppingPolicy(768))
    stage = "after" if commit else "before"
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([registration], provenance=PROVENANCE)
        for start in (0, 256, 512):
            store.put((_batch(registration, start, start + 256),))
            store.flush()
    before, values = _audit(tmp_path)
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, fault=_inject_at(f"{stage}_compaction_manifest"))
        with pytest.raises(InjectedFailure):
            store.compact()
    after, state = _audit(tmp_path)
    assert after["generation"] == before["generation"] + commit
    assert state == values
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        if not commit:
            assert store.compact()
        assert len(list((tmp_path / "segments").glob("*.parquet"))) == 1


def test_case_aliases_variants_and_union_schema(tmp_path):
    relay = _registration(StoppingPolicy(17), label="original")
    alias = _registration(relay.policy, label="alias")
    different = _registration(relay.policy, label="original", variant=7)
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([relay, alias], provenance=PROVENANCE)
        case = relay.record["decoder_case_id"]
        assert store.state(case).aliases == ("alias", "original")
        store.put((_batch(relay, 0, 17),))
        store.flush()
        store.configure([different], provenance=PROVENANCE)
        assert store.state(case).counts == _expected(17)
        assert store.state(different.record["decoder_case_id"]).counts == _expected(0)
        unavailable = _registration(
            StoppingPolicy(17, error_metric="logical_or_nonconverged"),
            layout=BatchLayout(12, MetadataSchema()),
        )
        with pytest.raises(ValueError, match="per-shot boolean convergence"):
            store.configure([unavailable], provenance=PROVENANCE)
        assert len(store.progress["cases"]) == 2


def test_ordinary_reopen_uses_footers_and_validates_counts_checksum(tmp_path, monkeypatch):
    registration = _registration(StoppingPolicy(768))
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path, scratch_directory=tmp_path / "scratch")
        store.configure([registration], provenance=PROVENANCE)
        for start in (0, 256, 512):
            store.put((_batch(registration, start, start + 256),))
        store.flush()

    def disallowed(*args, **kwargs):
        raise AssertionError("ordinary resume must not decode historical scientific rows")

    with monkeypatch.context() as patch:
        patch.setattr(coordinator, "_read_segment", disallowed)
        patch.setattr(dataset, "_read_segment", disallowed)
        with run_lock(tmp_path, exclusive=True, dataset=True):
            assert _store(tmp_path).state(
                registration.record["decoder_case_id"]
            ).counts == _expected(768)
    progress, states = _audit(tmp_path)
    checkpoint = tmp_path / "progress.json"
    original = checkpoint.read_text()
    checkpoint.write_text('{"version":2,' + original[1:])
    with pytest.raises(ValueError, match="Duplicate key in dataset progress manifest"):
        load_progress(tmp_path, dataset=True)
    case, state = next(iter(states.items()))
    forged = CaseCounts.empty(12, convergence=True)
    forged = replace(forged, n=state.counts.n)
    progress["cases"][case]["counts"] = asdict(forged)
    progress["cases"][case]["decision"] = asdict(stopping_decision(forged, state.policy))
    checkpoint.write_text(json.dumps(progress))
    with pytest.raises(ValueError, match="manifest checksum mismatch"):
        load_progress(tmp_path, dataset=True)
    progress["progress_sha256"] = coordinator._progress_digest(progress)
    checkpoint.write_text(json.dumps(progress))
    with pytest.raises(ValueError, match="streaming recount"):
        _audit(tmp_path)


def test_audit_rejects_duplicate_actual_rows_even_with_valid_footer_and_receipts(tmp_path):
    registration = _registration(StoppingPolicy(8))
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([registration], provenance=PROVENANCE)
        store.put((_batch(registration, 0, 8),))
        store.flush()
    progress = load_progress(tmp_path, dataset=True)
    [segment] = progress["segments"]
    file = tmp_path / "segments" / segment["name"]
    first_half = LAYOUT.encode(_batch(registration, 0, 4))
    pq.write_table(pa.Table.from_batches([first_half, first_half]), file, compression="zstd")
    segment["size"] = file.stat().st_size
    segment["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
    progress["progress_sha256"] = coordinator._progress_digest(progress)
    (tmp_path / "progress.json").write_text(json.dumps(progress))
    with run_lock(tmp_path, exclusive=True, dataset=True):
        _store(tmp_path)  # Metadata and checksum alone cannot prove actual ID coverage.
    with pytest.raises(ValueError, match="Duplicate Parquet"):
        _audit(tmp_path)


def test_dataset_lock_and_segment_files_refuse_symlinks(tmp_path):
    lock = tmp_path / ".coordinator.lock"
    target = tmp_path / "disallowed"
    lock.symlink_to(target)
    with (
        pytest.raises(ValueError, match="regular dataset file"),
        run_lock(tmp_path, exclusive=True, dataset=True),
    ):
        pass
    assert not target.exists()
    lock.unlink()
    registration = _registration(StoppingPolicy(10))
    with run_lock(tmp_path, exclusive=True, dataset=True):
        store = _store(tmp_path)
        store.configure([registration], provenance=PROVENANCE)
        store.put((_batch(registration, 0, 10),))
        store.flush()
    segment = next((tmp_path / "segments").glob("*.parquet"))
    segment.rename(target)
    segment.symlink_to(target)
    with pytest.raises(ValueError, match="regular dataset file"):
        _audit(tmp_path)
