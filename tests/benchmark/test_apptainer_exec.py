import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


HELPER = Path(__file__).resolve().parents[2] / "scripts/cluster/qec-exec.example"


def test_clean_container_cli_keeps_arguments_and_allows_selected_environment(tmp_path):
    image = tmp_path / "python image.sif"
    image.touch()
    venv = tmp_path / "venv as seen by Apptainer"
    venv.mkdir()
    (venv / "pyvenv.cfg").touch()
    extra = tmp_path / "extra data"
    extra.mkdir()
    fake = tmp_path / "fake apptainer"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps([sys.argv[1:], dict(os.environ)]))\n"
        "raise SystemExit(37)\n"
    )
    fake.chmod(0o755)
    env = os.environ | {
        "HOME": str(tmp_path),
        "QEC_IMAGE": str(image),
        "QEC_VENV": str(venv),
        "QEC_APPTAINER": str(fake),
        "QEC_BIND_PATHS": str(extra),
        "QEC_BENCHMARK_CATALOG_CACHE": "cache, with spaces",
        "MERO_MAX_WORKSPACE_BYTES": "1024",
        "APPTAINERENV_PBS_JOBID": "injected",
        "PBS_JOBID": "123.site",
        "PYTHONPATH": "host-path",
    }
    completed = subprocess.run(
        [str(HELPER), "qec-benchmark", "run", "data with spaces", "$(echo unexpanded)"],
        cwd=tmp_path, env=env, text=True, capture_output=True, timeout=5,
    )
    assert completed.returncode == 37, completed.stderr
    argv, host_env = json.loads(completed.stdout)
    assert argv[:10] == [
        "exec", "--cleanenv", "--bind", f"{tmp_path}:{tmp_path}", "--pwd", str(tmp_path),
        "--bind", f"{extra}:{extra}", str(image), "/usr/bin/env",
    ]
    assert argv[-4:] == [
        str(venv / "bin/qec-benchmark"), "run", "data with spaces", "$(echo unexpanded)",
    ]
    for name in ("OMP", "OPENBLAS", "MKL", "NUMEXPR", "BLIS", "VECLIB_MAXIMUM", "RAYON"):
        assert f"{name}_NUM_THREADS=1" in argv or f"{name}_THREADS=1" in argv
    assert "QEC_BENCHMARK_CATALOG_CACHE=cache, with spaces" in argv
    assert "MERO_MAX_WORKSPACE_BYTES=1024" in argv
    assert not {"PBS_JOBID", "APPTAINERENV_PBS_JOBID", "PYTHONPATH"} & host_env.keys()
    for key in ("PBS_JOBID", "PBS_NP", "PBS_NODEFILE", "PYTHONPATH", "PYTHONHOME"):
        assert [argv[argv.index(key) - 1], key] == ["-u", key]


@pytest.mark.parametrize(
    ("nodes", "cpus", "memory", "status"),
    [("1", "96", "350gb", 0), ("1", "4", "350gb", 2), ("1", "96", "349gb", 2),
     ("2", "96", "350gb", 2), ("1", "96", "358400mb", 0)],
)
def test_host_check_reads_pbs_allocation_instead_of_mpi_slots(tmp_path, nodes, cpus, memory, status):
    fake = tmp_path / "fake qstat"
    fake.write_text(
        "#!/bin/sh\n"
        "test \"$*\" = '-f 100.site' || exit 3\n"
        f"printf '%s\\n' '    Resource_List.nodect = {nodes}' "
        f"'    Resource_List.ncpus = {cpus}' '    Resource_List.mem = {memory}'\n"
    )
    fake.chmod(0o755)
    env = os.environ | {"PBS_JOBID": "100.site", "PBS_NP": "192", "QEC_QSTAT": str(fake)}
    completed = subprocess.run(
        [str(HELPER), "--check-pbs", "96", "350"],
        env=env, text=True, capture_output=True, timeout=5,
    )
    assert completed.returncode == status, completed.stdout + completed.stderr
