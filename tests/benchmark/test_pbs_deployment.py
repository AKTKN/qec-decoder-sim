"""Exercise PBS discovery and launcher behavior without a cluster."""

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from textwrap import dedent
from unittest.mock import Mock

import pytest

from qec_decoder_sim.benchmark.runtime import pbs

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "scripts/cluster/cluster_run_simulation.sh"


def _executable(path, body):
    path.write_text(dedent(body).lstrip(), encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize(
    ("value", "size"),
    [
        ("2b", 2),
        ("512kb", 512 * 1024),
        (" 7 MB ", 7 * 1024**2),
        ("128gb", 128 * 1024**3),
        ("2tb", 2 * 1024**4),
        ("0kb", None),
        ("5.5gb", None),
        ("128", None),
        ("64GiB", None),
        ("-8gb", None),
        (None, None),
    ],
)
def test_pbs_memory_units(value, size):
    assert pbs.memory_bytes(value) == size


def test_pbs_pro_queries_once_and_ignores_nodefile_slots(tmp_path, monkeypatch):
    qstat = tmp_path / "qstat"
    _executable(
        qstat,
        r"""
        #!/usr/bin/env bash
        set -eu
        printf '%s\n' "$*" >> "$QSTAT_TRACE"
        printf '%s\n' "$QSTAT_RESULT"
        """,
    )
    trace = tmp_path / "qstat.log"
    nodefile = tmp_path / "nodefile"
    nodefile.write_text("node-a\n" * 2, encoding="utf-8")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.defpath}")
    monkeypatch.setenv("QSTAT_TRACE", str(trace))
    monkeypatch.setenv(
        "QSTAT_RESULT",
        json.dumps(
            {
                "Jobs": {
                    "23.mock": {
                        "Resource_List": {
                            "select": "1:ncpus=96:mpiprocs=2:mem=128gb",
                            "ncpus": 96,
                            "mem": "120gb",
                            "nodect": 1,
                        },
                        "schedselect": "1:ncpus=80:mem=96gb:mpiprocs=2",
                        "resources_used": {"ncpus": 2, "mem": "30kb"},
                    }
                },
            }
        ),
    )
    cpu, memory = pbs.pbs_limits(
        {
            "PBS_JOBID": "23",
            "PBS_NP": "2",
            "PBS_NODEFILE": str(nodefile),
        }
    )
    assert dict(cpu) == {
        "PBS.Resource_List.ncpus": 96,
        "PBS.select.ncpus": 96,
        "PBS.schedselect.ncpus": 80,
    }
    assert dict(memory) == {
        "PBS.Resource_List.mem": 120 * 1024**3,
        "PBS.select.mem": 128 * 1024**3,
        "PBS.schedselect.mem": 96 * 1024**3,
    }
    assert trace.read_text().splitlines() == ["-f -F json 23"]


@pytest.mark.parametrize(
    "response", ["permission denied", '{"Jobs":{"67.other":{"Resource_List":[]}}}']
)
def test_qstat_unusable_output_keeps_torque_fallback(tmp_path, monkeypatch, response):
    nodefile = tmp_path / "nodefile"
    nodefile.write_text("node-a\n" * 10, encoding="utf-8")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=response))
    monkeypatch.setattr(pbs.subprocess, "run", run)
    env = {"PBS_JOBID": "67.other", "PBS_NODEFILE": str(nodefile), "PBS_NP": "10"}
    assert pbs.pbs_limits(env) == ([("PBS_NP", 10)], [])
    run.assert_called_once()


def test_missing_qstat_never_assumes_host_capacity(tmp_path, monkeypatch):
    nodefile = tmp_path / "nodefile"
    nodefile.write_text("node-a\n", encoding="utf-8")
    run = Mock(side_effect=FileNotFoundError)
    monkeypatch.setattr(pbs.subprocess, "run", run)
    assert pbs.pbs_limits({"PBS_NP": "96"}) == ([], [])
    run.assert_not_called()
    env = {"PBS_JOBID": "25.mock", "PBS_NODEFILE": str(nodefile)}
    assert pbs.pbs_limits(env) == ([("PBS_cpu_allocation_unknown_safe_serial", 1)], [])
    with pytest.raises(ValueError, match="single-node allocation could not be verified"):
        pbs.pbs_limits({"PBS_JOBID": "25.mock", "PBS_NP": "96"})


def test_multiple_nodefile_hosts_and_invalid_job_do_not_query_qstat(tmp_path, monkeypatch):
    nodefile = tmp_path / "nodefile"
    nodefile.write_text("node-a\nnode-b\n", encoding="utf-8")
    run = Mock()
    monkeypatch.setattr(pbs.subprocess, "run", run)
    with pytest.raises(ValueError, match="single PBS host"):
        pbs.pbs_limits({"PBS_JOBID": "23.mock", "PBS_NODEFILE": str(nodefile)})
    with pytest.raises(ValueError, match="Invalid PBS_JOBID"):
        pbs.pbs_limits({"PBS_JOBID": "--evil", "PBS_NODEFILE": str(nodefile)})
    run.assert_not_called()


@pytest.mark.parametrize("select", ["2:ncpus=96", "1:ncpus=4+1:ncpus=6"])
def test_multichunk_allocation_refused_even_with_single_nodefile(tmp_path, monkeypatch, select):
    nodefile = tmp_path / "nodefile"
    nodefile.write_text("node-a\n", encoding="utf-8")
    monkeypatch.setattr(pbs, "_query", lambda _: {"Resource_List": {"select": select, "ncpus": 96}})
    with pytest.raises(ValueError, match="single PBS select chunk"):
        pbs.pbs_limits({"PBS_JOBID": "23.mock", "PBS_NODEFILE": str(nodefile)})


@pytest.fixture
def fake_cluster(tmp_path):
    fake_bin = tmp_path / "fake bin"
    fake_bin.mkdir()
    workdir = tmp_path / "checkout with spaces"
    (workdir / "configs").mkdir(parents=True)
    config = "configs/local pilot.yaml"
    (workdir / config).write_text("execution:\n  cpus: 2\n", encoding="utf-8")
    conda_base = tmp_path / "conda base"
    conda_sh = conda_base / "etc/profile.d/conda.sh"
    conda_sh.parent.mkdir(parents=True)
    conda_sh.write_text(
        dedent(r"""
        conda() {
            [[ "$1" == activate && "$#" == 2 ]] || return 78
            printf '%s\n' "$2" >> "$FAKE_ACTIVATION"
        }
    """),
        encoding="utf-8",
    )
    _executable(
        fake_bin / "conda",
        r"""
        #!/usr/bin/env bash
        set -eu
        [[ "$*" == 'info --base' ]] || exit 78
        printf '%s\n' "$FAKE_CONDA_BASE"
        """,
    )
    _executable(
        fake_bin / "activate",
        r"""
        [[ "$*" == qec-decoder-sim ]] || return 78
        printf '%s\n' "$1" >> "$FAKE_WRAPPER_ACTIVATION"
        """,
    )
    _executable(
        fake_bin / "qsub",
        r"""
        #!/usr/bin/env bash
        set -eu
        export PBS_JOBID=345.mock PBS_NP=96
        if [[ "${1:-}" == -v ]]; then
            export "$2"
            shift 2
        fi
        printf '%s\n' "$$" > "$FAKE_JOB_PID"
        exec bash "$1"
        """,
    )
    _executable(
        fake_bin / "python",
        """
        #!/usr/bin/env python3
        import json
        import os
        import signal
        import sys
        import time

        argv = sys.argv[1:]
        module_index = argv.index("-m")
        module = argv[module_index + 1]
        args = argv[module_index + 2:]
        if module not in {"qec_decoder_sim.benchmark", "qec_decoder_sim.benchmark.deployment"}:
            sys.exit(78)
        running = module == "qec_decoder_sim.benchmark" and args[0] == "run"
        if "FAKE_WAIT" in os.environ and running:
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(130))
        with open(os.environ["FAKE_TRACE"], "a", encoding="utf-8") as handle:
            print(json.dumps({"module": module, "args": args, "cwd": os.getcwd(),
                "pid": os.getpid(), "vars": {key: os.environ.get(key) for key in (
                    "PYTHONPATH", "PYTHONNOUSERSITE", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
                    "RAYON_NUM_THREADS")}}), file=handle, flush=True)
        if module.endswith(".deployment"):
            if int(os.environ.get("FAKE_VERIFY_STATUS", "0")) != 0:
                sys.exit(int(os.environ["FAKE_VERIFY_STATUS"]))
            print("a" * 40)
        elif running:
            if "FAKE_WAIT" in os.environ:
                time.sleep(30)
            sys.exit(int(os.environ["FAKE_STATUS"]))
        """,
    )
    for program in ("pip", "pip3", "curl", "wget", "ssh"):
        _executable(
            fake_bin / program,
            r"""
            #!/usr/bin/env bash
            printf '%s\n' "$0" >> "$FAKE_FORBIDDEN"
            exit 78
            """,
        )
    env = {
        "PATH": f"{fake_bin}:{os.defpath}",
        "PBS_O_WORKDIR": str(workdir),
        "PYTHONPATH": "stale-editable-path",
        "OMP_NUM_THREADS": "99",
        "FAKE_TRACE": str(tmp_path / "trace.jsonl"),
        "FAKE_ACTIVATION": str(tmp_path / "activation.log"),
        "FAKE_WRAPPER_ACTIVATION": str(tmp_path / "wrapper-activation.log"),
        "FAKE_JOB_PID": str(tmp_path / "job.pid"),
        "FAKE_FORBIDDEN": str(tmp_path / "forbidden.log"),
        "FAKE_CONDA_BASE": str(conda_base),
        "FAKE_STATUS": "0",
    }
    return env, config


@pytest.mark.parametrize(("selector", "override"), [("CONFIG_FILE", None), ("RESUME_CONFIG", "4")])
def test_launcher_fake_qsub_passes_args_env_and_exit_code(fake_cluster, selector, override):
    env, config = fake_cluster
    if override is not None:
        env["QEC_CPUS"] = override
        env["CONDA_BASE"] = env["FAKE_CONDA_BASE"]
    env["FAKE_STATUS"] = "130"
    completed = subprocess.run(
        ["qsub", "-v", f"{selector}={config}", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 130, completed.stderr
    trace = [json.loads(line) for line in Path(env["FAKE_TRACE"]).read_text().splitlines()]
    check, *_, run = trace
    assert check["module"] == "qec_decoder_sim.benchmark.deployment"
    assert check["args"] == ["verify", "--checkout", env["PBS_O_WORKDIR"], "--log-identity"]
    assert run["module"] == "qec_decoder_sim.benchmark"
    assert run["args"] == ["run", config, "--revision", "a" * 40] + (
        [f"--cpus={override}"] if override else []
    )
    assert run["pid"] == int(Path(env["FAKE_JOB_PID"]).read_text())
    assert all(call["cwd"] == env["PBS_O_WORKDIR"] for call in (check, run))
    assert run["vars"]["PYTHONPATH"] is None
    assert all(value == "1" for key, value in run["vars"].items() if key != "PYTHONPATH")
    assert Path(env["FAKE_ACTIVATION"]).read_text().splitlines() == ["qec-decoder-sim"]
    assert not Path(env["FAKE_FORBIDDEN"]).exists()
    assert "345.mock" in completed.stdout and config in completed.stdout


def test_submission_template_uses_container_and_matches_legacy_pilot(fake_cluster, tmp_path):
    env, _ = fake_cluster
    workdir = Path(env["PBS_O_WORKDIR"])
    config = "reproduction/surface_code/configs/pilot.yaml"
    (workdir / config).parent.mkdir(parents=True)
    (workdir / config).write_text("execution:\n  cpus: 8\n", encoding="utf-8")
    (workdir / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
    helper = tmp_path / "container launcher"
    _executable(
        helper,
        r"""
        #!/usr/bin/env bash
        set -eu
        if [[ $1 == --pbs-allocation ]]; then
            printf '8 8589934592\n'
            exit
        fi
        printf '%s\n' "$@" > "$FAKE_TRACE"
        printf '%s\n' "$$" >> "$FAKE_TRACE"
        exit 130
        """,
    )
    env["QEC_EXEC"] = str(helper)
    template = ROOT / "scripts/submit_cluster_simulation_template.sh"

    completed = subprocess.run(
        ["qsub", str(template)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert completed.returncode == 130, completed.stderr
    assert "ncpus=8:mem=8gb" in template.read_text()
    assert Path(env["FAKE_TRACE"]).read_text().splitlines() == [
        "python", "-I", str(workdir / "scripts/cluster/container_deployment.py"),
        "run", "--checkout", str(workdir), "--cpus", "8", "--memory-bytes", "8589934592",
        "--", config, Path(env["FAKE_JOB_PID"]).read_text().strip(),
    ]
    assert not Path(env["FAKE_ACTIVATION"]).exists()
    assert not Path(env["FAKE_FORBIDDEN"]).exists()


@pytest.mark.parametrize(
    "failure", ["no/job", "no/workdir", "no/config", "both/different", "bad/config"]
)
def test_launcher_refuses_invalid_context_before_conda(fake_cluster, failure):
    env, config = fake_cluster
    env.update(PBS_JOBID="345.mock", CONFIG_FILE=config)
    if failure == "no/job":
        del env["PBS_JOBID"]
    elif failure == "no/workdir":
        del env["PBS_O_WORKDIR"]
    elif failure == "no/config":
        del env["CONFIG_FILE"]
    elif failure == "both/different":
        env["RESUME_CONFIG"] = "other.yaml"
    else:
        env["CONFIG_FILE"] = "not-there.yaml"
    completed = subprocess.run(
        ["bash", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode != 0, completed.stdout
    assert not Path(env["FAKE_ACTIVATION"]).exists()


def test_launcher_exec_delivers_scheduler_sigterm(fake_cluster):
    env, config = fake_cluster
    env["FAKE_WAIT"] = "1"
    process = subprocess.Popen(
        ["qsub", "-v", f"CONFIG_FILE={config}", str(LAUNCHER)],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        trace = Path(env["FAKE_TRACE"])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and process.poll() is None:
            if trace.is_file() and '"args": ["run"' in trace.read_text():
                break
            time.sleep(0.02)
        else:
            pytest.fail("fake decoder did not start")
        process.send_signal(signal.SIGTERM)
        _, errors = process.communicate(timeout=5)
        assert process.returncode == 130, errors
        assert process.pid == int(Path(env["FAKE_JOB_PID"]).read_text())
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_dataset_launcher_keeps_directives_and_passes_pbs_overrides(fake_cluster, tmp_path):
    assert LAUNCHER.read_text().splitlines()[:6] == [
        "#!/usr/bin/env bash",
        "#PBS -N qec_benchmark",
        "#PBS -l select=1:ncpus=96",
        "#PBS -l walltime=24:00:00",
        "#PBS -o logs/qec_simulation.o",
        "#PBS -e logs/qec_simulation.e",
    ]
    env, config = fake_cluster
    marker = tmp_path / "shell-expansion"
    literal = f"$(touch {marker})"
    env.update(
        QEC_DISTANCE="5:19",
        QEC_P=f"0.001:2e-3:{literal}",
        QEC_MAX_SHOTS="1000000000",
        QEC_MAX_ERRORS="none",
        QEC_TARGET_RELATIVE_CI_HALF_WIDTH="0.035",
        QEC_MEMORY_LIMIT="90GiB",
        QEC_LOG_LEVEL="summary",
    )
    completed = subprocess.run(
        ["qsub", "-v", f"CONFIG_FILE={config}", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    assert not marker.exists()
    deployment, benchmark = [
        json.loads(line) for line in Path(env["FAKE_TRACE"]).read_text().splitlines()
    ]
    assert deployment["args"][0] == "verify"
    assert benchmark["args"] == [
        "run",
        config,
        "--revision",
        "a" * 40,
        "--distance=5",
        "--distance=19",
        "--p=0.001",
        "--p=2e-3",
        f"--p={literal}",
        "--max-shots=1000000000",
        "--max-errors=none",
        "--target-relative-ci-half-width=0.035",
        "--memory-limit=90GiB",
        "--log-level=summary",
    ]


@pytest.mark.parametrize("value", ["", "5:", ":5", "5::19", "5\n7", "5\r7"])
def test_dataset_launcher_refuses_invalid_selector_lists(fake_cluster, value):
    env, config = fake_cluster
    env["QEC_DISTANCE"] = value
    completed = subprocess.run(
        ["qsub", "-v", f"CONFIG_FILE={config}", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode != 0
    assert "QEC_DISTANCE" in completed.stderr
    assert not Path(env["FAKE_ACTIVATION"]).exists()
    assert not Path(env["FAKE_TRACE"]).exists()


def test_dataset_launcher_requires_verified_wheel_before_run(fake_cluster):
    env, config = fake_cluster
    env.update(QEC_DISTANCE="5", FAKE_VERIFY_STATUS="74")
    completed = subprocess.run(
        ["qsub", "-v", f"CONFIG_FILE={config}", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 74
    [check] = [json.loads(line) for line in Path(env["FAKE_TRACE"]).read_text().splitlines()]
    assert check["module"] == "qec_decoder_sim.benchmark.deployment"


def test_launcher_passes_a_dash_prefixed_config_as_a_path(fake_cluster):
    env, _ = fake_cluster
    config = "--dataset.yaml"
    (Path(env["PBS_O_WORKDIR"]) / config).write_text("schema_version: 3\n")
    completed = subprocess.run(
        ["qsub", "-v", f"CONFIG_FILE={config}", str(LAUNCHER)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    _, benchmark = [json.loads(line) for line in Path(env["FAKE_TRACE"]).read_text().splitlines()]
    assert benchmark["args"] == ["run", f"./{config}", "--revision", "a" * 40]
