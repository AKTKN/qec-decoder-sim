import hashlib
import os
from dataclasses import replace

import numpy as np
import pytest

from qec_decoder_sim.benchmark import (
    CorrectionWeightSpec,
    DatasetSpec,
    DecoderBatch,
    DecoderDescriptor,
    DecoderRequirements,
    ExperimentSpec,
    run_dataset,
)
from qec_decoder_sim.benchmark.config import GENERATOR, NOISE_KNOBS
from qec_decoder_sim.benchmark.dataset.runner import preflight_dataset
from qec_decoder_sim.benchmark.runtime.resources import discover_resources
from qec_decoder_sim.benchmark.serial import iter_serial
from qec_decoder_sim.benchmark.storage.coordinator import load_progress, read_batches


class _ConstantDecoder:
    def __init__(self, prediction, offset, width, view_hash):
        self.prediction = prediction
        self.offset = offset
        self.width = width
        self.descriptor = DecoderDescriptor(
            CorrectionWeightSpec(
                "prior_log_odds_sum",
                "fixture",
                "fixture",
                hashlib.sha256(view_hash.encode()).hexdigest(),
            ),
            batch_invariant=True,
        )

    def decode_batch(self, detectors):
        assert detectors.ndim == 2 and detectors.dtype == bool
        return DecoderBatch(
            np.full((len(detectors), self.width), self.prediction, dtype=bool),
            detectors.sum(axis=1).astype(np.float64) + self.offset,
        )


def make_constant(view, parameters):
    return _ConstantDecoder(
        parameters["prediction"],
        parameters.get("offset", 0.0),
        view.num_observables,
        view.model_hash,
    )


make_constant.requirements = DecoderRequirements()


def _mapping(path, *, shots=777, errors=7, task=7, workers=1, p=0.0):
    return {
        "schema_version": 3,
        "experiment": {
            "name": "example_dataset",
            "circuit": {
                "provider": GENERATOR,
                "provider_version": 1,
                "parameters": {
                    "distances": [3],
                    "rounds": 3,
                    "p_values": [p],
                    "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                },
            },
        },
        "sampling": {"max_shots": shots, "max_errors": errors, "root_seed": 442},
        "decoders": [
            {
                "id": label,
                "adapter": f"{__name__}:make_constant",
                "views": ["xyz"],
                "parameters": {"prediction": prediction},
            }
            for label, prediction in (("fast", True), ("slow", False))
        ],
        "execution": {
            "cpus": workers,
            "tuning": {"task_shots": task, "decoder_microbatch_shots": min(task, 4)},
        },
        "storage": {"path": str(path), "compaction": False},
    }


def _paths(result):
    return [p for p in (result.path / "points").iterdir() if p.is_dir()]


def _batches(path):
    return list(read_batches(path))


def _rows(path):
    rows = {}
    for batch in _batches(path):
        for i, shot in enumerate(batch.shot_id):
            key = batch.decoder_case_id, int(shot)
            assert key not in rows
            rows[key] = (
                tuple(batch.actual_obs_value[i]),
                tuple(batch.decoder.estimated_obs_value[i]),
                batch.decoder.correction_weight[i],
            )
    return rows


def _lookup(path):
    progress = load_progress(path)
    return {
        case["record"]["decoder"]: (case_id, case) for case_id, case in progress["cases"].items()
    }


def test_independent_stopping_serial_and_spawn_identical(tmp_path):
    cpus = min(3, discover_resources().cpu_limit)
    left = DatasetSpec.from_mapping(_mapping(tmp_path / "serial", task=7))
    right = DatasetSpec.from_mapping(_mapping(tmp_path / "spawn", task=333, workers=cpus))
    [sp] = _paths(run_dataset(left))
    events = []
    [pp] = _paths(run_dataset(right, on_progress=events.append))
    if cpus > 1:
        completed = [record for record in events if record["event"] == "completed"]
        assert any(record["worker_pid"] != os.getpid() for record in completed)
    assert sp.name == pp.name
    assert _rows(sp) == _rows(pp)
    cases = _lookup(pp)
    expected = {"fast": (256, 256, "max_errors"), "slow": (777, 0, "max_shots")}
    for name, (n, k, reason) in expected.items():
        ident, entry = cases[name]
        assert (entry["counts"]["n"], entry["counts"]["k"]) == (n, k)
        assert entry["decision"]["conditions"][0] == reason
        assert sorted(shot for case, shot in _rows(pp) if case == ident) == list(range(n))
    assert not list(pp.glob("runtime_*"))
    assert len(load_progress(pp)["segments"]) == 1


def test_partial_atom_replayed_and_policy_extension_keeps_prefix(tmp_path):
    spec = DatasetSpec.from_mapping(_mapping(tmp_path / "continued", shots=257, task=255)).select(
        decoders=["slow"],
    )
    stop = False

    def after_task(event):
        nonlocal stop
        if event["event"] == "completed":
            stop = True

    before = preflight_dataset(spec)
    assert not spec.storage.path.exists() and before["max_additional_decoder_rows"] == 257
    interrupted = run_dataset(spec, on_progress=after_task, stop_requested=lambda: stop)
    assert interrupted.interrupted and not interrupted.complete
    [path] = _paths(interrupted)
    assert not _rows(path)
    assert run_dataset(spec).complete
    prefix = _rows(path)
    assert len(prefix) == 257
    frozen_generation = load_progress(path)["generation"]
    assert run_dataset(spec).complete
    assert load_progress(path)["generation"] == frozen_generation
    (path / "summary.json").write_text("{", encoding="utf-8")
    assert run_dataset(spec).complete
    assert '"progress_generation"' in (path / "summary.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="below the committed prefix"):
        run_dataset(spec, policy=replace(spec.policy, max_shots=256))
    assert load_progress(path)["generation"] == frozen_generation
    done = run_dataset(spec, policy=replace(spec.policy, max_shots=513))
    assert done.complete and done.decoder_rows == 513
    assert {key: value for key, value in _rows(path).items() if key[1] < 257} == prefix
    assert (
        run_dataset(
            DatasetSpec.from_mapping(_mapping(spec.storage.path, shots=513, task=327)),
            decoders=["fast"],
        ).decoder_rows
        == 256
    )
    assert len(_rows(path)) == 513 + 256
    assert len(_paths(done)) == 1


def test_pinned_matching_uses_legacy_sample_prefix_and_original_cost(tmp_path):
    mapping = _mapping(tmp_path / "matching", shots=257, errors=None, task=45, p=0.012)
    mapping["execution"]["cpus"] = min(2, discover_resources().cpu_limit)
    del mapping["execution"]["tuning"]["decoder_microbatch_shots"]
    mapping["decoders"] = [{"id": "pymatching", "adapter": "pymatching", "views": ["z_only"]}]
    spec = DatasetSpec.from_mapping(mapping)
    legacy = ExperimentSpec(
        "legacy",
        spec.generator,
        spec.points,
        spec.cases,
        spec.sampling,
        spec.execution,
        spec.storage,
    )
    [path] = _paths(run_dataset(spec))
    actual = _batches(path)
    expected = list(iter_serial(legacy, task_shots=11, microbatch_shots=1))
    assert actual[0].sample_set_id == expected[0].sample_set_id
    for attr in ["actual_obs_value", "shot_id"]:
        np.testing.assert_array_equal(
            np.concatenate([getattr(batch, attr) for batch in actual]),
            np.concatenate([getattr(batch, attr) for batch in expected]),
        )
    for attr in ["estimated_obs_value", "correction_weight"]:
        np.testing.assert_array_equal(
            np.concatenate([getattr(batch.decoder, attr) for batch in actual]),
            np.concatenate([getattr(batch.decoder, attr) for batch in expected]),
        )


def test_partial_atom_rejects_missing_metadata_before_assembly():
    from types import SimpleNamespace

    from qec_decoder_sim.benchmark import EvaluatedBatch, MetadataField, MetadataSchema
    from qec_decoder_sim.benchmark.dataset.admission import OrderedAdmission
    from qec_decoder_sim.benchmark.dataset.policy import StoppingPolicy
    from qec_decoder_sim.benchmark.serial import TaskResult
    from qec_decoder_sim.benchmark.statistics import CaseCounts, stopping_decision
    from qec_decoder_sim.benchmark.storage.codec import BatchLayout

    schema = MetadataSchema((MetadataField("fixture.converged", "bool"),))
    descriptor = DecoderDescriptor(
        CorrectionWeightSpec("prior_log_odds_sum", "fixture", "fixture", "fixture"),
        schema,
    )
    policy = StoppingPolicy(257)
    counts = CaseCounts.empty(1, convergence=False)
    state = SimpleNamespace(
        layout=BatchLayout(1, schema),
        counts=counts,
        policy=policy,
        decision=stopping_decision(counts, policy),
    )
    store = SimpleNamespace(state=lambda case_id: state)
    admission = OrderedAdmission(store, {"local": "durable"}, {"local": descriptor})
    truth = np.zeros((7, 1), dtype=bool)
    missing = EvaluatedBatch("sample", "local", 0, DecoderBatch(truth, np.zeros(7)), truth)

    with pytest.raises(ValueError, match="metadata"):
        admission(TaskResult((missing,), 0, {"local": 0}))
    assert not admission.partial


def test_writer_atom_owns_split_rows_without_retaining_the_task():
    from qec_decoder_sim.benchmark import EvaluatedBatch
    from qec_decoder_sim.benchmark.dataset.admission import _rekey_slice

    truth = np.ones((1024, 1), dtype=bool)
    predicted = np.zeros_like(truth)
    weights = np.arange(1024, dtype=np.float64)
    metadata = {"fixture.count": np.arange(1024, dtype=np.int32)}
    batch = EvaluatedBatch("sample", "local", 0, DecoderBatch(predicted, weights, metadata), truth)
    atom = _rekey_slice(batch, "stored", 768, 1024)
    assert atom.decoder_case_id == "stored" and atom.count == 256
    for column, source in (
        (atom.actual_obs_value, truth),
        (atom.decoder.estimated_obs_value, predicted),
        (atom.decoder.correction_weight, weights),
        (atom.decoder.metadata["fixture.count"], metadata["fixture.count"]),
    ):
        assert not np.shares_memory(column, source)
        np.testing.assert_array_equal(column, source[768:])


def test_preflight_checks_committed_segments_before_reporting_completion(tmp_path):
    spec = DatasetSpec.from_mapping(_mapping(tmp_path / "corrupt", shots=7)).select(
        decoders=["slow"],
    )
    [path] = _paths(run_dataset(spec))
    assert preflight_dataset(spec)["points"][0]["cases"][0]["status"] == "complete"
    [segment] = (path / "segments").glob("*.parquet")
    segment.unlink()

    with pytest.raises(FileNotFoundError, match=segment.name):
        preflight_dataset(spec)
