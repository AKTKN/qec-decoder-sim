import json
import os
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark import ExperimentSpec, open_run, run
from qec_decoder_sim.benchmark.runtime.resources import discover_resources

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples" / "surface_memory_z"


def _fixture(tmp_path):
    source = yaml.safe_load((EXAMPLES / "small.yaml").read_text())
    source["storage"]["path"] = str(tmp_path)
    source["execution"] = {
        "cpus": 1,
        "tuning": {"task_shots": 5, "decoder_microbatch_shots": 4},
    }
    return source


def _scientific_rows(result):
    rows = {}
    for item in result.iter_shots():
        key = item.sample_set_id, item.decoder_case_id, item.shot_id
        assert key not in rows
        rows[key] = (
            item.actual_obs_value.tobytes(),
            item.estimated_obs_value.tobytes(),
            item.correction_weight,
            {name: value.item() for name, value in item.metadata.items()},
        )
    return rows


def test_public_resume_and_reader_are_science_invariant(tmp_path):
    path = tmp_path / "interrupted"
    source = _fixture(path)
    spec = ExperimentSpec.from_mapping(source)
    stopped = False

    def after_first_result(event):
        nonlocal stopped
        if event["event"] == "completed":
            stopped = True

    result = run(
        spec,
        revision="phase-test",
        on_progress=after_first_result,
        stop_requested=lambda: stopped,
    )
    assert not result.summary["complete"]
    assert result.summary["decoder_rows"] == 20
    assert len(_scientific_rows(open_run(path))) == 20

    cpus = min(2, discover_resources().cpu_limit)
    resumed = run(
        replace(
            spec,
            execution=replace(
                spec.execution,
                cpus=cpus,
                tuning=replace(
                    spec.execution.tuning,
                    task_shots=8,
                ),
            ),
        ),
        revision="later-same-source",
    )
    fresh = run(ExperimentSpec.from_mapping(_fixture(tmp_path / "fresh")))
    assert resumed.manifest["run_id"] == fresh.manifest["run_id"]
    assert resumed.manifest["revision"] == "phase-test"
    assert resumed.summary["complete"] and fresh.summary["complete"]
    assert _scientific_rows(resumed) == _scientific_rows(fresh)
    relay_z = list(resumed.iter_batches(decoder="relay_bp", mode="z_only"))
    assert sum(part.count for part in relay_z) == 32
    assert all(part.decoder.metadata["relay_bp.iterations"].dtype == np.uint32 for part in relay_z)

    with pytest.raises(ValueError, match="identity changed"):
        run(replace(spec, sampling=replace(spec.sampling, root_seed=0)))


def test_shell_cli_and_public_reader(tmp_path):
    config = tmp_path / "test.yaml"
    source = _fixture(tmp_path / "output")
    config.write_text(yaml.safe_dump(source))
    process = subprocess.run(
        ["bash", str(EXAMPLES / "run.sh"), str(config), "--cpus", "1", "--revision", "test"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    final = json.loads(process.stdout.splitlines()[-1])
    result = open_run(final["path"])
    assert final["decoder_rows"] == result.summary["decoder_rows"] == 128
    assert final["complete"]
    assert {item["mode"] for item in result.summary["cases"]} == {"xyz", "z_only"}
    assert {item["n"] for item in result.summary["cases"]} == {32}
    assert result.manifest["revision"] == "test"


def test_reader_rejects_unrelated_progress_and_tampered_config(tmp_path):
    result = run(ExperimentSpec.from_mapping(_fixture(tmp_path)))
    manifest_path = result.path / "run_manifest.json"
    progress_path = result.path / "progress.json"
    original_progress = progress_path.read_bytes()
    progress = json.loads(original_progress)
    progress_path.write_text(json.dumps({**progress, "run_id": "different"}))
    with pytest.raises(ValueError, match="different run"):
        open_run(result.path)
    progress_path.write_bytes(original_progress)
    manifest = result.manifest
    manifest["configuration"]["sampling"]["root_seed"] += 1
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="configuration does not match"):
        open_run(result.path)


def test_legacy_rebuilds_torn_summary_without_persisting_task_logs(tmp_path):
    path = tmp_path / "legacy"
    spec = ExperimentSpec.from_mapping(_fixture(path))
    first = run(spec)
    expected = _scientific_rows(first)
    (path / "summary.json").write_text("{", encoding="utf-8")

    resumed = run(spec)

    assert resumed.summary["complete"]
    assert _scientific_rows(resumed) == expected
    assert not list(path.glob("runtime_*"))
    assert resumed.summary["runtime"]["observations"]["durable_decoder_rows"] == len(expected)
