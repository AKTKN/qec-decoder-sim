"""Exercise selected dataset execution, verification and legacy CLI dispatch."""

import json
import os
import signal
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml

from qec_decoder_sim.benchmark import __main__ as cli
from qec_decoder_sim.benchmark.__main__ import main
from qec_decoder_sim.benchmark.config import GENERATOR, NOISE_KNOBS
from qec_decoder_sim.benchmark.dataset import runner


@pytest.fixture
def dataset_config(tmp_path):
    config = tmp_path / "sweep.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "schema_version": 3,
                "experiment": {
                    "name": "dataset_cli",
                    "circuit": {
                        "provider": GENERATOR,
                        "provider_version": 1,
                        "parameters": {
                            "distances": [3, 5],
                            "rounds": "distance",
                            "p_values": [0.001, 0.002],
                            "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                        },
                    },
                },
                "sampling": {
                    "max_shots": 300,
                    "max_errors": 1,
                    "target_relative_ci_half_width": 0.99,
                    "root_seed": 14,
                },
                "decoders": [
                    {"id": "matching", "adapter": "pymatching", "views": ["xyz", "z_only"]}
                ],
                "execution": {"cpus": 1},
                "storage": {"path": "dataset"},
            }
        ),
        encoding="utf-8",
    )
    return str(config), tmp_path / "dataset"


def _one_payload(capsys):
    [line] = capsys.readouterr().out.splitlines()
    return json.loads(line)


def test_preflight_selection_and_overrides_do_not_create_output(
    dataset_config, capsys, monkeypatch
):
    config, output = dataset_config
    prepared = []
    original = runner.prepare_dataset_point

    def record_prepared(spec, point):
        prepared.append((point.distance, point.p))
        return original(spec, point)

    monkeypatch.setattr(runner, "prepare_dataset_point", record_prepared)
    assert (
        main(
            [
                "preflight",
                config,
                "--distance",
                "3",
                "--distance",
                "5",
                "--p",
                "1e-3",
                "--mode",
                "z_only",
                "--max-shots",
                "257",
                "--max-errors",
                "none",
                "--target-relative-ci-half-width",
                "none",
                "--memory-limit",
                "auto",
            ]
        )
        == 0
    )
    report = _one_payload(capsys)
    assert prepared == [(3, 0.001), (5, 0.001)]
    assert report["configured_points"] == 4 and report["selected_points"] == 2
    assert report["max_additional_decoder_rows"] == 2 * 257
    assert not output.exists()
    for point in report["points"]:
        [case] = point["cases"]
        assert case["alias"] == "matching:z_only"
        assert case["status"] == "missing"
        assert case["policy"]["max_shots"] == 257
        assert case["policy"]["max_errors"] is None
        assert case["policy"]["target_relative_ci_half_width"] is None


@pytest.mark.parametrize(
    "override",
    [
        ["--distance", "3", "--distance", "7"],
        ["--p", "0.007"],
        ["--mode", "x_only"],
        ["--max-shots", "0"],
        ["--max-errors", "0"],
        ["--target-relative-ci-half-width", "1.001"],
        ["--target-relative-ci-half-width", "1e-1000"],
        ["--target-relative-ci-half-width", "NaN"],
        ["--memory-limit", "23MB"],
    ],
)
def test_invalid_cli_values_fail_before_data_creation(dataset_config, override, capsys):
    config, output = dataset_config
    with pytest.raises(SystemExit) as status:
        main(["run", config, *override])
    assert status.value.code != 0
    assert "qec-benchmark" in capsys.readouterr().err
    assert not output.exists()


def test_cli_select_resume_extend_verify_and_export(dataset_config, capsys, tmp_path):
    config, output = dataset_config
    picks = ["--distance", "3", "--p", ".001", "--mode", "z_only"]
    fixed = ["--max-errors", "none", "--target-relative-ci-half-width", "none"]
    invocation = ["run", config, *picks, *fixed, "--max-shots", "3", "--log-level", "off"]
    assert main(invocation) == 0
    first = _one_payload(capsys)
    assert first["path"] == str(output)
    assert first["complete"] and first["decoder_rows"] == 3
    assert first["configured_points"] == 4 and first["selected_points"] == 1
    assert first["configured_cases_per_point"] == 2 and first["selected_cases_per_point"] == 1
    [point] = list((output / "points").iterdir())
    before = (point / "progress.json").read_bytes()
    assert not list(point.glob("runtime_*"))

    assert main(invocation) == 0
    assert _one_payload(capsys) == first
    assert (point / "progress.json").read_bytes() == before
    with pytest.raises(SystemExit) as status:
        main(["run", config, *picks, "--max-shots", "2"])
    assert status.value.code == 1
    assert "below the committed prefix" in capsys.readouterr().err
    assert (point / "progress.json").read_bytes() == before

    assert main(["preflight", config, *picks, *fixed, "--max-shots", "6"]) == 0
    planned = _one_payload(capsys)
    assert planned["points"][0]["cases"][0]["status"] == "reopened"
    assert planned["max_additional_decoder_rows"] == 3
    assert (point / "progress.json").read_bytes() == before
    assert main(["run", config, *picks, *fixed, "--max-shots", "6", "--log-level", "off"]) == 0
    extended = _one_payload(capsys)
    assert extended["dataset_id"] == first["dataset_id"] and extended["decoder_rows"] == 6
    assert list((output / "points").iterdir()) == [point]

    assert main(["summarize", str(output), "--distance", "3", "--decoder", "matching"]) == 0
    [case] = _one_payload(capsys)["cases"]
    assert case["shots"] == 6 and case["stop_reason"] == "max_shots"
    assert (
        main(
            [
                "verify",
                str(output),
                "--sample-set-id",
                case["sample_set_id"],
                "--rows-per-batch",
                "2",
            ]
        )
        == 0
    )
    report = _one_payload(capsys)
    assert report["verified_cases"] == 1 and report["decoder_rows"] == 6
    export = tmp_path / "portable.parquet"
    assert main(["summarize", str(output), "--output", str(export), "--mode", "z_only"]) == 0
    assert _one_payload(capsys)["output"] == str(export)
    assert pq.read_table(export)["shots"].to_pylist() == [6]


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("completed_during_drain", [False, True])
def test_cli_returns_130_for_a_graceful_signal(
    dataset_config, capsys, monkeypatch, signum, completed_during_drain
):
    config, output = dataset_config
    previous = signal.getsignal(signum)

    def interrupted(spec, *, stop_requested, **kwargs):
        os.kill(os.getpid(), signum)
        assert stop_requested()
        points = (
            (runner.PointOutcome("point", ("case",), True, 3, 2),)
            if completed_during_drain
            else ()
        )
        return runner.DatasetRunResult(spec.storage.path, None, points, 1, 4, 1, 2, True)

    monkeypatch.setattr(runner, "run_dataset", interrupted)
    assert main(["run", config, "--distance", "3"]) == 130
    report = _one_payload(capsys)
    assert report["interrupted"] and report["complete"] is completed_during_drain
    assert not output.exists()
    assert signal.getsignal(signum) is previous


def test_legacy_cli_retains_json_contract_and_rejects_adaptive_flags(tmp_path, capsys, monkeypatch):
    path = tmp_path / "legacy.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "experiment": {
                    "name": "legacy",
                    "generator": GENERATOR,
                    "distances": [3],
                    "rounds": "distance",
                    "p_values": [0.001],
                    "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                    "modes": ["z_only"],
                },
                "sampling": {"backend": "dem", "root_seed": 1, "shots_per_point": 2},
                "decoders": [{"id": "matching", "adapter": "pymatching"}],
                "execution": {"cpus": 1},
                "storage": {"path": "legacy"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as status:
        main(["run", str(path), "--distance", "3"])
    assert status.value.code == 1 and "schema_version 3" in capsys.readouterr().err
    assert not (tmp_path / "legacy").exists()
    assert main(["run", str(path), "--log-level", "off"]) == 0
    output = _one_payload(capsys)
    assert set(output) == {"complete", "decoder_rows", "path", "run_id"}
    assert output["complete"] and output["decoder_rows"] == 2
    assert not list(Path(output["path"]).glob("runtime_*"))

    legacy_run = cli.run

    def interrupt_after_completed_run(spec, **kwargs):
        result = legacy_run(spec, **kwargs)
        os.kill(os.getpid(), signal.SIGTERM)
        assert kwargs["stop_requested"]()
        return result

    monkeypatch.setattr(cli, "run", interrupt_after_completed_run)
    assert main(["run", str(path), "--log-level", "off"]) == 130
    assert _one_payload(capsys) == output
