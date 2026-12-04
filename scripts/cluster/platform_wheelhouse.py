#!/usr/bin/env python3
"""Build, lock, install and verify an offline schema-4 platform wheelhouse."""

from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import fcntl
import hashlib
import importlib
import importlib.metadata
import io
import json
import os
import platform
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_bytes())


def write_once(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"Existing release file has different contents: {path}")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent) as stage:
        stage.write(content)
        stage.flush()
        os.fsync(stage.fileno())
        try:
            os.link(stage.name, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise ValueError(f"Existing release file has different contents: {path}") from None


def publish_json(path: Path, value: dict) -> None:
    write_once(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode())


def wheel_inventory(bundle: Path) -> dict:
    entries = {}
    for wheel in sorted((bundle / "wheelhouse").glob("*.whl")):
        with ZipFile(wheel) as archive:
            names = archive.namelist()
            [info] = [name for name in names if name.endswith(".dist-info/METADATA")]
            metadata = BytesParser().parsebytes(archive.read(info))
            wheel_info = BytesParser().parsebytes(archive.read(info.rsplit("/", 1)[0] + "/WHEEL"))
        name = re.sub(r"[-_.]+", "-", metadata["Name"]).lower()
        if name in entries:
            raise ValueError(f"Expected one wheel for distribution {name}")
        entries[name] = {
            "file": wheel.name,
            "version": metadata["Version"],
            "sha256": digest(wheel),
            "wheel_tags": sorted(wheel_info.get_all("Tag", [])),
            "requires_python": metadata["Requires-Python"],
        }
    if not entries:
        raise ValueError(f"Empty wheelhouse at {bundle}")
    return {"schema_version": 1, "distributions": entries}


def requirements(wheels: dict) -> bytes:
    return "".join(
        f"{name}=={record['version']} --hash=sha256:{record['sha256']}\n"
        for name, record in sorted(wheels["distributions"].items())
    ).encode()


def lock_wheels(bundle: Path) -> None:
    wheels = wheel_inventory(bundle)
    settings = read_json(bundle / "release-spec.json")
    absent = set(settings["required_distributions"]) - wheels["distributions"].keys()
    if absent:
        raise ValueError(f"Missing selected distributions: {', '.join(sorted(absent))}")
    publish_json(bundle / "receipts/wheels.json", wheels)
    write_once(bundle / "requirements.txt", requirements(wheels))


def check_bundle(bundle: Path) -> dict:
    frozen = read_json(bundle / "receipts/wheels.json")
    if wheel_inventory(bundle) != frozen or (
        bundle / "requirements.txt"
    ).read_bytes() != requirements(frozen):
        raise ValueError(
            "Wheelhouse files do not match the frozen requirements and SHA-256 receipt"
        )
    return frozen


def build_source(bundle: Path, repository: Path, revision: str, distribution: str) -> None:
    """Build a recorded wheel in a fresh tree from the exact Git revision."""
    git = ("git", "-C", str(repository))
    commit = subprocess.check_output(
        (*git, "rev-parse", f"{revision}^{{commit}}"), text=True
    ).strip()
    tree = subprocess.check_output((*git, "rev-parse", f"{commit}^{{tree}}"), text=True).strip()
    epoch = subprocess.check_output((*git, "show", "-s", "--format=%ct", commit), text=True).strip()
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    environment.update(SOURCE_DATE_EPOCH=epoch, PIP_NO_INDEX="1", PYTHONNOUSERSITE="1")
    with tempfile.TemporaryDirectory(prefix="platform-wheel-", dir=bundle.parent) as directory:
        session = Path(directory)
        source = session / "source"
        source.mkdir()
        archive = session / "source.tar"
        with archive.open("wb") as stream:
            subprocess.run((*git, "archive", "--format=tar", commit), stdout=stream, check=True)
        with tarfile.open(archive) as stream:
            stream.extractall(source, filter="data")
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "-o",
                str(session / "dist"),
            ],
            cwd=source,
            env=environment,
            check=True,
        )
        [wheel] = list((session / "dist").glob("*.whl"))
        write_once(bundle / "wheelhouse" / wheel.name, wheel.read_bytes())
        publish_json(
            bundle / "receipts" / f"{distribution}.source.json",
            {
                "schema_version": 1,
                "distribution": distribution,
                "source_commit": commit,
                "source_tree": tree,
                "source_archive_sha256": digest(archive),
                "source_date_epoch": int(epoch),
                "wheel": wheel.name,
                "wheel_sha256": digest(wheel),
            },
        )


def _require_host(bundle: Path) -> dict:
    settings = read_json(bundle / "release-spec.json")
    host = settings["host"]
    if (
        platform.system() != host["system"]
        or platform.machine() != host["machine"]
        or sys.implementation.cache_tag != host["python_abi"]
    ):
        raise ValueError(f"Bundle needs {host['python_abi']} on {host['system']} {host['machine']}")
    name, version = platform.libc_ver()
    if "glibc_min" in host and (
        name != "glibc"
        or tuple(map(int, version.split("."))) < tuple(map(int, host["glibc_min"].split(".")))
    ):
        raise ValueError(f"Bundle needs glibc {host['glibc_min']} or newer")
    if host.get("libstdcxx_symbols"):
        library = ctypes.CDLL("libstdc++.so.6")
        lookup = ctypes.CDLL(None).dlvsym
        lookup.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p)
        lookup.restype = ctypes.c_void_p
        for symbol, version in host["libstdcxx_symbols"]:
            if not lookup(library._handle, symbol.encode(), version.encode()):
                raise ValueError(f"Loaded libstdc++ lacks required symbol version {version}")
    return settings


def _offline_pip(bundle: Path) -> None:
    def prohibit_socket(event, _args):
        if event.startswith("socket."):
            raise RuntimeError(
                f"Network access is disabled during wheelhouse installation ({event})"
            )

    sys.addaudithook(prohibit_socket)
    os.environ.update(
        PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1"
    )
    sys.argv = [
        "pip",
        "install",
        "--no-index",
        "--no-cache-dir",
        "--only-binary=:all:",
        "--require-hashes",
        "--find-links",
        str(bundle / "wheelhouse"),
        "-r",
        str(bundle / "requirements.txt"),
    ]
    runpy.run_module("pip", run_name="__main__", alter_sys=True)


def install(bundle: Path, environment: Path) -> None:
    _require_host(bundle)
    check_bundle(bundle)
    runner = environment / "bin/python"
    owner = environment / ".qec-wheelhouse"
    lock_hash = digest(bundle / "receipts/wheels.json").encode()
    if environment.exists() and not owner.is_file() and any(environment.iterdir()):
        raise ValueError(f"Select a fresh wheelhouse environment: {environment}")
    write_once(owner, lock_hash)
    with owner.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        initialized = environment / ".qec-venv-initialized"
        if not initialized.is_file() or not runner.is_file():
            subprocess.run(
                [sys.executable, "-I", "-m", "venv", "--copies", str(environment)], check=True
            )
            write_once(initialized, b"")
        script = Path(__file__).resolve()
        subprocess.run([str(runner), "-I", str(script), "_offline-pip", str(bundle)], check=True)
        subprocess.run([str(runner), "-I", "-m", "pip", "check"], check=True)


def _installed_files(bundle: Path, name: str, expected: dict, prefix: Path) -> dict:
    distribution = importlib.metadata.distribution(name)
    if distribution.version != expected["version"]:
        raise ValueError(f"Installed {name} version differs from the locked wheel")
    installed = {str(member): member for member in distribution.files or ()}
    files = {}
    with ZipFile(bundle / "wheelhouse" / expected["file"]) as wheel:
        [record] = [member for member in wheel.namelist() if member.endswith(".dist-info/RECORD")]
        with wheel.open(record) as archive:
            lines = list(csv.reader(io.TextIOWrapper(archive, encoding="utf-8")))
    for name_in_wheel, fingerprint, _size in lines:
        parts = Path(name_in_wheel).parts
        if parts[0].endswith(".data"):
            if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                continue
            label = Path(*parts[2:])
        else:
            label = Path(*parts)
        library = label.suffix in (".py", ".so", ".pyd", ".dylib") or ".so." in label.name
        first_party = name in ("qec-decoder-sim", "qec-benchmark-catalog", "mero-bp")
        if not library and not (first_party and not parts[0].endswith(".dist-info")):
            continue
        member = label.as_posix()
        if not fingerprint.startswith("sha256=") or member not in installed:
            raise ValueError(f"Missing installed wheel file {name}/{member}")
        candidate = Path(distribution.locate_file(installed[member])).resolve()
        if not candidate.is_relative_to(prefix):
            raise ValueError(f"Installed wheel file lies outside the environment: {candidate}")
        actual = digest(candidate)
        expected_hash = base64.urlsafe_b64decode(fingerprint[7:] + "=").hex()
        if actual != expected_hash:
            raise ValueError(f"Installed file differs from the approved wheel: {name}/{member}")
        files[member] = actual
    if not files:
        raise ValueError(f"No verified Python or native files for {name}")
    return {"version": distribution.version, "files": files}


def installed_receipt(bundle: Path, output: Path) -> None:
    settings = _require_host(bundle)
    wheels = check_bundle(bundle)
    prefix = Path(sys.prefix).resolve()
    distributions = {
        name: _installed_files(bundle, name, expected, prefix)
        for name, expected in wheels["distributions"].items()
    }
    origins = {}
    for name in settings["required_modules"]:
        path = Path(importlib.import_module(name).__file__).resolve()
        if not path.is_relative_to(prefix):
            raise ValueError(f"Loaded {name} outside the wheelhouse environment: {path}")
        origins[name] = {"path": str(path), "sha256": digest(path)}
    publish_json(
        output,
        {
            "schema_version": 1,
            "python_abi": sys.implementation.cache_tag,
            "build_python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            "distributions": distributions,
        },
    )
    print(json.dumps({"python": sys.executable, "module_origins": origins}, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "lock", "install", "record", "_offline-pip"):
        action = actions.add_parser(name)
        action.add_argument("bundle", type=Path)
        if name == "build":
            action.add_argument("repository", type=Path)
            action.add_argument("revision")
            action.add_argument("distribution")
        elif name == "install":
            action.add_argument("environment", type=Path)
        elif name == "record":
            action.add_argument("output", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    if args.command == "build":
        build_source(bundle, args.repository.resolve(), args.revision, args.distribution)
    elif args.command == "lock":
        lock_wheels(bundle)
    elif args.command == "install":
        install(bundle, args.environment.resolve())
    elif args.command == "record":
        installed_receipt(bundle, args.output.resolve())
    else:
        _offline_pip(bundle)


if __name__ == "__main__":
    main()
