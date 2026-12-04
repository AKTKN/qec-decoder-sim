"""Read historical schemas and resume a v3 prefix captured before platform integration."""

from dataclasses import replace
import hashlib
from importlib import metadata
import json
from pathlib import Path
import pickle
import platform
from zipfile import ZipFile

import pytest

from qec_decoder_sim.benchmark import (
    DatasetSpec,
    ExperimentSpec,
    PreparedView,
    open_dataset,
    open_run,
    run,
    run_dataset,
)
from qec_decoder_sim.benchmark.api import _environment
from qec_decoder_sim.benchmark.dataset.identity import _native_identity, sampler_fingerprint
from qec_decoder_sim.benchmark.runtime.resources import discover_resources

from platform_fixtures.generate import digest_rows


FIXTURES = Path(__file__).with_name("platform_fixtures")
RECEIPT = json.loads((FIXTURES / "receipt.json").read_bytes())


def _unpack(tmp_path, label):
    with ZipFile(FIXTURES / f"{label}.zip") as archive:
        archive.extractall(tmp_path)
    return RECEIPT[label]


def _assert_parquet_checksums(path, receipt):
    for name, expected in receipt["parquet_sha256"].items():
        assert hashlib.sha256((path / name).read_bytes()).hexdigest() == expected


@pytest.mark.parametrize("version", [1, 2, 3])
def test_historical_config_and_committed_rows(version, tmp_path):
    receipt = _unpack(tmp_path, f"schema{version}")
    _assert_parquet_checksums(tmp_path, receipt)
    spec_type, load = (ExperimentSpec, open_run) if version < 3 else (DatasetSpec, open_dataset)
    spec = spec_type.from_yaml(FIXTURES / f"schema{version}.yaml")
    config = spec.to_dict()
    del config["execution"], config["storage"]
    assert json.loads(json.dumps(config)) == receipt["configuration"]
    manifests = [
        json.loads(path.read_bytes()) for path in sorted(tmp_path.rglob("run_manifest.json"))
    ]
    assert [
        {key: value for key, value in manifest.items() if key in expected}
        for manifest, expected in zip(manifests, receipt["identities"], strict=True)
    ] == receipt["identities"]
    result = load(tmp_path)
    assert digest_rows(result) == receipt["row_digest"]
    if version < 3:
        assert result.summary["complete"]
    else:
        assert result.verify().num_rows == 2


def _require_archived_native_dependencies(cases):
    for case in cases:
        if sampler_fingerprint() != case.manifest["sampler_fingerprint"]:
            pytest.skip("Continuation requires the archived Stim native sampler fingerprint")
        implementation = case.state.record["implementation"]
        if (
            platform.python_version() != implementation["python"]
            or any(
                metadata.version(package) != expected
                for package, expected in implementation["packages"].items()
            )
        ):
            pytest.skip("Continuation requires the archived Python and numerical package versions")
        for package, native in implementation["native_builds"].items():
            try:
                current = _native_identity(package, native["module"])
            except (ImportError, metadata.PackageNotFoundError):
                pytest.skip(f"Continuation requires the archived {package} native build")
            if current != native:
                pytest.skip(f"Continuation requires the archived {package} native fingerprint")


def test_continue_historical_matrix_dataset(tmp_path):
    receipt = _unpack(tmp_path, "schema3")
    _require_archived_native_dependencies(open_dataset(tmp_path).iter_cases())
    initial = DatasetSpec.from_yaml(FIXTURES / "schema3.yaml")
    spec = replace(
        initial,
        storage=replace(initial.storage, path=tmp_path),
        policy=replace(initial.policy, max_shots=271),
        execution=replace(
            initial.execution,
            cpus=min(discover_resources().cpu_limit, 2),
            tuning=replace(initial.execution.tuning, task_shots=7),
        ),
    )
    result = run_dataset(spec)
    assert result.complete
    assert digest_rows(result) == RECEIPT["schema3_extended"]
    _assert_parquet_checksums(tmp_path, receipt)


def test_resume_historical_bb_run(tmp_path):
    receipt = _unpack(tmp_path, "schema2_partial")
    prefix = open_run(tmp_path)
    assert digest_rows(prefix) == receipt["row_digest"]
    assert not prefix.summary["complete"]
    initial = ExperimentSpec.from_yaml(FIXTURES / "schema2.yaml")
    try:
        current = _environment(initial.cases)
    except (ImportError, metadata.PackageNotFoundError):
        pytest.skip("Continuation requires the archived fixed-run native dependencies")
    if current != prefix.manifest["environment"]:
        pytest.skip("Continuation requires the archived fixed-run environment fingerprint")
    spec = replace(
        initial,
        storage=replace(initial.storage, path=tmp_path),
        execution=replace(
            initial.execution,
            cpus=min(discover_resources().cpu_limit, 2),
            tuning=replace(initial.execution.tuning, task_shots=7),
        ),
    )
    run_id = prefix.manifest["run_id"]
    result = run(spec)
    assert result.manifest["run_id"] == run_id
    assert result.summary["complete"]
    assert digest_rows(result) == RECEIPT["schema2"]["row_digest"]
    _assert_parquet_checksums(tmp_path, receipt)


def test_pre_matrix_positional_pickle_restores_original_prepared_view():
    content = (FIXTURES / "pre_matrix_view.pickle").read_bytes()
    assert hashlib.sha256(content).hexdigest() == (
        "fcef19ddbe033afc99b3032e9b72c2ff6e8388b4665e765e7bbeffc2d94c0322"
    )
    # This checked-in byte fixture was made in the predecessor checkout.
    view = pickle.loads(content)
    assert type(view) is PreparedView
    assert view == PreparedView(
        "xyz", 2, 1, (1, 3), "error(0.125) D0 D1 L0", None, "a" * 64,
    )
    assert view.matrix_model is None
