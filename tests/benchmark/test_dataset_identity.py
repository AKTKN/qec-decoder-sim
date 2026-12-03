import hashlib
import importlib
import json
import multiprocessing
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from qec_decoder_sim.benchmark.adapters import create_decoder
from qec_decoder_sim.benchmark.config import (
    NOISE_KNOBS,
    RELAY_METADATA,
    DecoderCase,
    PhysicalPoint,
    SamplingSpec,
)
from qec_decoder_sim.benchmark.dataset import identity, repository
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.serial import PointPlan
from qec_decoder_sim.benchmark.storage.coordinator import run_lock

_RAW = DecoderCase("relay:xyz", "relay", "relay_bp", "xyz", {}, RELAY_METADATA)
_MATCH = DecoderCase("matching:xyz", "matching", "pymatching", "xyz", {}, ())


def _plan(*, distance=3, p=0.001, seed=0, budget=257, cases=(_RAW,)):
    point = PhysicalPoint(distance, p, distance, dict.fromkeys(NOISE_KNOBS, p))
    return PointPlan(prepare_point(point, cases), SamplingSpec(budget, seed), cases)


def _case(plan, case=_RAW):
    return identity.build_case_identity(
        plan, case, create_decoder(case, identity.view_for_case(plan, case))
    )


def _store(root, dataset, bundle, *, snapshot=None, revision=None):
    path = repository.store_path(root, bundle)
    path.mkdir(exist_ok=True)
    with run_lock(path, exclusive=True):
        manifest = repository.initialize_store(
            path, dataset, bundle, snapshot or {"sampling": {"max_shots": 257}}, revision
        )
    return path, manifest


def _initialize_process(root, start, distance, output):
    start.wait(timeout=30)
    dataset = repository.initialize_dataset(root, "concurrent_dataset")
    bundle = identity.build_point_identity(_plan(distance=distance))
    path, manifest = _store(root, dataset, bundle)
    output.put((path, manifest["dataset_id"], manifest["point_store_id"]))


def test_store_science_is_independent_of_policy_selection_alias_and_revision(tmp_path):
    isolated = _plan(p=float("0.001"), budget=257)
    combined = _plan(p=float("1e-3"), budget=4096, cases=(_RAW, _MATCH))
    assert combined.prepared.views["xyz"].decomposed_dem is not None
    assert identity.view_for_case(combined, _RAW) == isolated.prepared.views["xyz"]
    bundle = identity.build_point_identity(isolated)
    assert identity.build_point_identity(combined) == bundle
    assert bundle.sample_set_id == isolated.sample_set_id
    assert bundle.point["observables"][0]["logical_id"] == "surface-logical-z:0"
    assert (
        identity.build_point_identity(_plan(p=0.002)).physical_point_id != bundle.physical_point_id
    )
    new_seed = identity.build_point_identity(_plan(seed=1))
    assert new_seed.physical_point_id == bundle.physical_point_id
    assert new_seed.sample_set_id != bundle.sample_set_id
    assert new_seed.point_store_id != bundle.point_store_id
    original = _case(isolated)
    renamed = replace(_RAW, id="another:xyz", decoder="another")
    renamed_case = _case(combined, renamed)
    assert original.decoder_case_id == renamed_case.decoder_case_id
    assert original.files == renamed_case.files
    assert original.record["parameters"]["pre_iter"] > 0
    assert original.record["implementation"]["native_builds"]["relay-bp"]["source_commit"] == (
        "5eb5b8fc61b2169066962ef90e4a6826024b5565"
    )

    dataset = repository.initialize_dataset(tmp_path, "dataset", "before")
    path, manifest = _store(tmp_path, dataset, bundle, revision="before")
    alternate = {"sampling": {"max_shots": 4096}}
    assert _store(tmp_path, dataset, bundle, snapshot=alternate, revision="after") == (
        path,
        manifest,
    )
    assert re.fullmatch(r"d003_r003_p0p001--[a-f0-9]{12}", path.name)
    assert path.name.endswith(bundle.point_store_id[:12])
    with run_lock(path, exclusive=True):
        assert repository.save_case_artifacts(path, original)["decoder"] == "relay"
        assert repository.save_case_artifacts(path, renamed_case)["decoder"] == "another"
    cases = list((path / "artifacts" / "cases").iterdir())
    assert len(cases) == 1
    assert cases[0].name == original.decoder_case_id[:12]
    stored = json.loads((cases[0] / "identity.json").read_bytes())
    assert stored["decoder_case_id"] == original.decoder_case_id
    assert repository.read_case(path, renamed_case.record) == renamed_case.record


def test_compatibility_mismatch_refuses_existing_prefix(tmp_path):
    bundle = identity.build_point_identity(_plan())
    dataset = repository.initialize_dataset(tmp_path, "dataset")
    path, manifest = _store(tmp_path, dataset, bundle)
    incompatible = replace(
        bundle,
        sampler_fingerprint={**bundle.sampler_fingerprint, "native_sha256": "0" * 64},
    )
    with (
        run_lock(path, exclusive=True),
        pytest.raises(ValueError, match="Incompatible native sampler"),
    ):
        repository.initialize_store(path, dataset, incompatible, {})
    assert repository.read_store(path, dataset) == manifest


def test_injected_display_prefix_collisions_fail_without_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(repository, "id_prefix", lambda value: "0" * 12)
    dataset = repository.initialize_dataset(tmp_path, "dataset")
    plan = _plan()
    point = identity.build_point_identity(plan)
    path, manifest = _store(tmp_path, dataset, point)
    other = identity.build_point_identity(_plan(seed=123))
    assert repository.store_path(tmp_path, other) == path
    with run_lock(path, exclusive=True):
        with pytest.raises(ValueError, match="point store identity collision"):
            repository.initialize_store(path, dataset, other, {})
        first = _case(plan)
        changed = replace(_RAW, parameters={"pre_iter": first.record["parameters"]["pre_iter"] + 1})
        second = _case(plan, changed)
        assert first.decoder_case_id != second.decoder_case_id
        repository.save_case_artifacts(path, first)
        with pytest.raises(ValueError, match="decoder case identity collision"):
            repository.save_case_artifacts(path, second)
    assert repository.read_store(path, dataset) == manifest
    assert repository.read_case(path, first.record) == first.record


def test_dataset_root_initialization_converges_for_two_processes(tmp_path):
    root = tmp_path / "new" / "dataset"
    processes = multiprocessing.get_context("spawn")
    start = processes.Barrier(2)
    output = processes.Queue()
    workers = [
        processes.Process(target=_initialize_process, args=(root, start, distance, output))
        for distance in (3, 5)
    ]
    for worker in workers:
        worker.start()
    try:
        results = [output.get(timeout=30) for _ in workers]
    finally:
        for worker in workers:
            worker.join(timeout=10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
        output.close()
        output.join_thread()
    assert [worker.exitcode for worker in workers] == [0, 0]
    dataset = repository.read_dataset(root)
    assert {result[1] for result in results} == {dataset["dataset_id"]}
    assert len({result[2] for result in results}) == 2
    assert {
        repository.read_store(path, dataset)["physical_identity"]["point"]["distance"]
        for path, _, _ in results
    } == {3, 5}


def test_immutable_point_initialization_recovers_before_manifest_publish(tmp_path, monkeypatch):
    dataset = repository.initialize_dataset(tmp_path, "dataset")
    bundle = identity.build_point_identity(_plan())
    path = repository.store_path(tmp_path, bundle)
    path.mkdir()
    assert not repository.is_point_store_candidate(path)
    write = repository.atomic_write

    def interrupted(target, content):
        if target.name == "run_manifest.json":
            raise RuntimeError("interrupted point initialization")
        return write(target, content)

    with run_lock(path, exclusive=True):
        assert repository.is_point_store_candidate(path)
        with monkeypatch.context() as patch:
            patch.setattr(repository, "atomic_write", interrupted)
            with pytest.raises(RuntimeError, match="interrupted point initialization"):
                repository.initialize_store(path, dataset, bundle, {"max_shots": 10})
        with pytest.raises(FileNotFoundError, match="initialization is incomplete"):
            repository.read_store(path, dataset)
        assert (path / "artifacts" / "sampling.raw.dem").is_file()
        durable = repository.initialize_store(path, dataset, bundle, {"max_shots": 11})
    assert not (path / ".point-init.json").exists()
    assert "max_shots: 11" in (path / "resolved_config.yaml").read_text()
    assert repository.read_store(path, dataset) == durable


def test_incompatible_names_bad_paths_and_corrupt_records_are_rejected(tmp_path):
    for invalid in ("../dataset", "Uppercase", "some/thing", "x" * 65):
        with pytest.raises(ValueError, match="name"):
            repository.initialize_dataset(tmp_path / "new", invalid)
        assert not (tmp_path / "new").exists()
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "run_manifest.json").touch()
    with pytest.raises(ValueError, match="legacy run"):
        repository.initialize_dataset(legacy, "dataset")

    root = tmp_path / "dataset"
    dataset = repository.initialize_dataset(root, "dataset")
    trailing = repository.initialize_dataset(tmp_path / "trailing", "dataset_-")
    assert trailing["name"] == "dataset_-"
    with pytest.raises(ValueError, match="already named"):
        repository.initialize_dataset(root, "distinct")
    path, manifest = _store(root, dataset, identity.build_point_identity(_plan()))
    renamed = path.with_name(f"renamed--{path.name.rsplit('--', 1)[-1]}")
    path.rename(renamed)
    assert repository.is_point_store_candidate(renamed)
    with pytest.raises(ValueError, match="Noncanonical point store path"):
        repository.read_store(renamed, dataset)
    renamed.rename(path)
    target = path / "run_manifest.json"
    target.write_bytes(identity.canonical_json({**manifest, "revision": "altered"}))
    with pytest.raises(ValueError, match="manifest checksum mismatch"):
        repository.read_store(path, dataset)
    target.write_bytes(identity.canonical_json(manifest))
    target = path / "artifacts" / "sampling.raw.dem"
    original = target.read_bytes()
    target.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="artifact checksum mismatch"):
        repository.read_store(path, dataset)
    target.write_bytes(original)
    backing = tmp_path / "outside.dem"
    target.rename(backing)
    target.symlink_to(backing)
    with pytest.raises(ValueError, match="non-regular dataset file"):
        repository.read_store(path, dataset)


def test_case_artifact_transaction_is_recoverable_before_publish(tmp_path, monkeypatch):
    dataset = repository.initialize_dataset(tmp_path, "dataset")
    plan = _plan()
    point = identity.build_point_identity(plan)
    path, _ = _store(tmp_path, dataset, point)
    bundle = _case(plan)
    write = repository.atomic_write

    def interrupted(target, content):
        if target.name == "identity.json":
            raise RuntimeError("interrupted case initialization")
        return write(target, content)

    with run_lock(path, exclusive=True):
        with monkeypatch.context() as patch:
            patch.setattr(repository, "atomic_write", interrupted)
            with pytest.raises(RuntimeError, match="interrupted case initialization"):
                repository.save_case_artifacts(path, bundle)
        directory = path / "artifacts" / "cases"
        assert not list(directory.iterdir())
        saved = repository.save_case_artifacts(path, bundle)
        assert repository.read_case(path, saved) == bundle.record
        debris = directory / (".case-init-" + "0" * 32)
        unrelated = directory / ".case-init-unrelated"
        debris.mkdir()
        unrelated.mkdir()
        (debris / "view.raw.dem").touch()
        repository.initialize_store(path, dataset, point, {})
        assert not debris.exists()
        assert unrelated.is_dir()
        assert repository.read_case(path, saved) == bundle.record
        target = directory / bundle.decoder_case_id[:12] / "detector_map.json"
        target.write_bytes(b"[]")
        with pytest.raises(ValueError, match="artifact checksum mismatch"):
            repository.save_case_artifacts(path, bundle)


def test_external_factory_source_changes_its_fingerprint(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(tmp_path))
    source = tmp_path / "dataset_identity_factory_fixture.py"
    source.write_text("def create(view, parameters):\n    return parameters.get('decoder')\n")
    adapter = f"{source.stem}:create"
    case = replace(_RAW, adapter=adapter)
    factory = importlib.import_module(source.stem)
    try:
        saved = identity._factory_identity(case)
        source.write_text("def create(view, parameters):\n    return view\n")
        importlib.reload(factory)
        assert identity._factory_identity(case) != saved
        factory.create = lambda view, parameters: view
        with pytest.raises(ValueError, match="verifiable static source"):
            identity._factory_identity(case)
    finally:
        sys.modules.pop(source.stem, None)


def test_same_version_native_wrapper_changes_case_identity(monkeypatch):
    plan = _plan(cases=(_MATCH,))
    original = _case(plan, _MATCH)
    wrapper = Path(importlib.import_module("pymatching.matching").__file__)
    native = original.record["implementation"]["native_builds"]["pymatching"]
    assert (
        native["wrapper_sha256"]["pymatching.matching"]
        == hashlib.sha256(wrapper.read_bytes()).hexdigest()
    )
    real_digest = identity.file_digest
    changed_digest = hashlib.sha256(wrapper.read_bytes() + b"\n# changed wrapper\n").hexdigest()
    monkeypatch.setattr(
        identity,
        "file_digest",
        lambda target: changed_digest if target == wrapper else real_digest(target),
    )
    changed = _case(plan, _MATCH)
    changed_native = changed.record["implementation"]["native_builds"]["pymatching"]
    assert changed_native["version"] == native["version"]
    assert changed_native["binary_sha256"] == native["binary_sha256"]
    assert changed.decoder_case_id != original.decoder_case_id


def test_cross_schema_first_use_cannot_publish_two_root_formats(tmp_path):
    root = tmp_path / "one-format"
    root.mkdir()
    with run_lock(root, exclusive=True):
        with pytest.raises(RuntimeError, match="active coordinator"):
            repository.initialize_dataset(root, "one_format")
        assert not (root / "dataset.json").exists()
    assert repository.initialize_dataset(root, "one_format")["name"] == "one_format"
