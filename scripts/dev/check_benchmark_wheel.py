#!/usr/bin/env python3
"""Run a shipped external benchmark client against an isolated wheel installation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from importlib import import_module, metadata, resources
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

_DISTRIBUTION = "qec-decoder-sim"
_CLIENT_DISTRIBUTION = "qec-benchmark-external-client-fixture"
_PROBE = "--_isolated-probe"
_FIXTURES = {
    "surface": ("surface_memory_z", "small.yaml"),
    "relay-color": ("relay_color", "bounded.yaml"),
    "cluster-native": ("surface_memory_z", "small.yaml"),
}
_CLIENT_PROJECT = f"""
[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "{_CLIENT_DISTRIBUTION}"
version = "1.0.0"
dependencies = ["{_DISTRIBUTION}"]

[tool.setuptools]
py-modules = ["external_client"]
"""


def _workspace() -> Path:
    return Path(__file__).resolve().parent


def _assert_import_origins(repo: Path, role: str) -> None:
    wheel_site = _workspace() / "wheel-site"
    assert sys.flags.isolated and sys.flags.no_site, sys.flags
    assert "PYTHONPATH" not in os.environ
    assert not Path.cwd().resolve().is_relative_to(repo)
    search_paths = [Path(entry).resolve() for entry in sys.path]
    source_paths = (repo, _workspace() / "client-source")
    assert not any(
        path.is_relative_to(source) for path in search_paths for source in source_paths
    ), sys.path
    package = import_module("qec_decoder_sim")
    benchmark = import_module("qec_decoder_sim.benchmark")
    external = import_module("external_client")
    package_path = Path(package.__file__).resolve()
    benchmark_path = Path(benchmark.__file__).resolve()
    external_path = Path(external.__file__).resolve()
    assert package_path.is_relative_to(wheel_site), package_path
    assert benchmark_path.is_relative_to(wheel_site), benchmark_path
    assert external_path.is_relative_to(wheel_site), external_path
    print(
        f"{role} PID {os.getpid()} imported {package_path}, {benchmark_path}, {external_path}",
        flush=True,
    )
    for distribution in (_DISTRIBUTION, _CLIENT_DISTRIBUTION):
        dist = metadata.distribution(distribution)
        dist_root = Path(dist.locate_file("")).resolve()
        assert dist_root == wheel_site, dist_root
        wheel_metadata = [
            record for record in (dist.files or ()) if str(record).endswith(".dist-info/WHEEL")
        ]
        assert len(wheel_metadata) == 1, wheel_metadata
        wheel_info = Path(dist.locate_file(wheel_metadata[0])).resolve()
        assert wheel_info.is_file() and wheel_info.is_relative_to(wheel_site), wheel_info
        print(f"{role} distribution {distribution} {dist.version} from {wheel_info}", flush=True)


def _assert_color_resources() -> None:
    wheel_site = _workspace() / "wheel-site"
    vendor = resources.files("qec_decoder_sim.benchmark.providers._color_vendor")
    for name in ("SOURCES.json", "LICENSE"):
        resource = Path(str(vendor.joinpath(name))).resolve()
        assert resource.is_file() and resource.is_relative_to(wheel_site), resource
        print(f"Color provider resource {resource}")
    assert not {"gen", "clorco"}.intersection(sys.modules)


def _probe(repo: Path, fixture: str) -> None:
    workspace = _workspace()
    paths = sysconfig.get_paths()
    dependency_sites = list(dict.fromkeys(paths[name] for name in ("purelib", "platlib")))
    # Explicit search entries expose dependencies without executing any .pth file.
    sys.path[:0] = [str(workspace / "wheel-site"), *dependency_sites]
    _assert_import_origins(repo, "coordinator")

    import numpy as np

    from qec_decoder_sim.benchmark import open_run

    external = import_module("external_client")
    _, config_name = _FIXTURES[fixture]
    config = workspace / config_name
    output = workspace / "result"
    if fixture == "cluster-native":
        external.run_cluster(config, output)
        _assert_color_resources()
        gong_license = resources.files("qec_decoder_sim.benchmark.providers") / "GONG_LICENSE.txt"
        assert gong_license.is_file(), gong_license
        print(f"Gong provider resource {gong_license}")
        return
    relay_color = fixture == "relay-color"
    if relay_color:
        path, count = external.run_external(config, output, wheel_probe=True)
        _assert_color_resources()
        decoder = "relay_bp"
    else:
        path, count = external.run_external(config, output)
        decoder = "external"
    assert count == 64, count
    result = open_run(path)
    assert result.path == output, result.path
    assert result.summary["complete"] and result.summary["decoder_rows"] == 64, result.summary
    truth = {}
    sample_sets = set()
    has_nontrivial_result = False
    surface_detector_counts = {"xyz": 120, "z_only": 72}
    for mode in ("xyz", "z_only"):
        seen: dict[int, bool] = {}
        for batch in result.iter_batches(decoder=decoder, mode=mode):
            sample_sets.add(batch.sample_set_id)
            columns = batch.decoder.metadata
            if relay_color:
                assert set(columns) == {"relay_bp.iterations", "relay_bp.converged"}
                iterations = columns["relay_bp.iterations"]
                assert iterations.dtype == np.uint32 and iterations.shape == (batch.count,)
                assert np.all(iterations > 0)
                converged = columns["relay_bp.converged"]
                assert converged.dtype == np.bool_ and converged.shape == (batch.count,)
                estimates = batch.decoder.estimated_obs_value
                assert estimates.dtype == np.bool_ and estimates.shape == (batch.count, 1)
                weights = batch.decoder.correction_weight
                assert weights.dtype == np.float64 and weights.shape == (batch.count,)
                assert np.all(np.isfinite(weights))
                has_nontrivial_result |= bool(weights.any())
            else:
                assert set(columns) == {"external.syndrome_weight"}
                column = columns["external.syndrome_weight"]
                assert column.dtype == np.uint32 and column.shape == (batch.count,)
                assert np.all(column <= surface_detector_counts[mode])
                assert not batch.decoder.estimated_obs_value.any()
                assert not batch.decoder.correction_weight.any()
                has_nontrivial_result |= bool(column.any())
            assert batch.actual_obs_value.dtype == np.bool_
            assert batch.actual_obs_value.shape == (batch.count, 1)
            for shot, bit in zip(batch.shot_id, batch.actual_obs_value[:, 0], strict=True):
                assert int(shot) not in seen, (mode, shot)
                seen[int(shot)] = bool(bit)
        assert sorted(seen) == list(range(32)), (mode, sorted(seen))
        truth[mode] = seen
    assert len(sample_sets) == 1, sample_sets
    assert truth["xyz"] == truth["z_only"]
    assert has_nontrivial_result

    events = [json.loads(line) for line in (path / "runtime_events.jsonl").read_text().splitlines()]
    worker_pids = {event["worker_pid"] for event in events if event["event"] == "completed"}
    assert worker_pids and os.getpid() not in worker_pids, worker_pids
    print(f"External fixture {external.__file__}")
    if relay_color:
        native = import_module("relay_bp")
        print(f"Native Relay {metadata.version('relay-bp')} from {native.__file__}")
        print("Standalone Relay decoding matched Parquet outputs and shared truth in both views")
    columns = "uint32 iterations and boolean convergence" if relay_color else "uint32 metadata"
    print(f"64 committed rows across both modes with {columns}, worker PIDs {sorted(worker_pids)}")
    print(f"External run {path}")


def main() -> None:
    if len(sys.argv) == 4 and sys.argv[1] == _PROBE:
        _probe(Path(sys.argv[2]), sys.argv[3])
        return
    repo = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--fixture", choices=_FIXTURES, default="surface")
    parser.add_argument("--example-dir", type=Path)
    args = parser.parse_args()
    if Path(sys.prefix).name != _DISTRIBUTION:
        parser.error(f"Run in the {_DISTRIBUTION} Conda environment, found {sys.prefix}")
    wheel = args.wheel.resolve()
    if not wheel.is_file() or wheel.suffix != ".whl":
        parser.error(f"Expected a built wheel, found {wheel}")
    example_name, config_name = _FIXTURES[args.fixture]
    example_dir = args.example_dir or repo / "examples" / example_name
    client_source = example_dir / "external_client.py"
    if args.fixture == "cluster-native":
        client_source = Path(__file__).with_name("cluster_native_client.py")
    clean_env = os.environ.copy()
    clean_env.pop("PYTHONPATH", None)
    print(f"Wheel {wheel}, SHA256 {hashlib.sha256(wheel.read_bytes()).hexdigest()}", flush=True)
    temp_base = Path(gettempdir()).resolve()
    if temp_base.is_relative_to(repo):
        temp_base = Path("/tmp").resolve()
    with TemporaryDirectory(prefix="qec-decoder-sim-wheel-", dir=temp_base) as temporary:
        workspace = Path(temporary).resolve()
        if workspace.is_relative_to(repo):
            parser.error(f"Temporary directory {workspace} must be outside the source checkout")
        wheel_site = workspace / "wheel-site"
        client = workspace / "client-source"
        client.mkdir()
        shutil.copyfile(client_source, client / "external_client.py")
        shutil.copyfile(example_dir / config_name, workspace / config_name)
        (client / "pyproject.toml").write_text(_CLIENT_PROJECT, encoding="utf-8")
        client_dist = workspace / "client-dist"
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(client_dist),
            ],
            cwd=client,
            env=clean_env,
            check=True,
        )
        [client_wheel] = client_dist.glob("*.whl")
        probe = workspace / Path(__file__).name
        shutil.copyfile(__file__, probe)
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "install",
                "--no-index",
                "--no-deps",
                "--target",
                str(wheel_site),
                str(wheel),
                str(client_wheel),
            ],
            cwd=workspace,
            env=clean_env,
            check=True,
        )
        subprocess.run(
            [sys.executable, "-I", "-S", str(probe), _PROBE, str(repo), args.fixture],
            cwd=workspace,
            env=clean_env,
            check=True,
        )


if __name__ == "__main__":
    main()
elif __name__ == "__mp_main__" and len(sys.argv) == 4 and sys.argv[1] == _PROBE:
    # Spawn forwards the isolated interpreter flags, argv and the explicit
    # module search path assembled by the coordinator.
    _assert_import_origins(Path(sys.argv[2]), "spawn worker")
