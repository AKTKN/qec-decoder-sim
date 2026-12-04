"""Validate and record the installed PBS benchmark wheel against a Git checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from importlib import import_module, metadata
from pathlib import Path

_DISTRIBUTION = "qec-decoder-sim"
_PACKAGE = "qec_decoder_sim"
_SOURCE_DIR = f"src/{_PACKAGE}/"
_RECEIPT = Path("share/qec-benchmark/cluster-install.json")
_RELEASE_PATHS = (
    "src/qec_decoder_sim",
    "pyproject.toml",
    "environment.yml",
    "requirements",
    "scripts/cluster",
    "reproduction",
)
_RELEASE_SUFFIXES = {".csv", ".json", ".py", ".sh", ".toml", ".txt", ".yaml", ".yml"}
_REQUIRED_RESOURCES = (
    "benchmark/legacy_dem_manager_sources.json",
    "benchmark/providers/GONG_LICENSE.txt",
    "benchmark/providers/_color_vendor/LICENSE",
    "benchmark/providers/_color_vendor/SOURCES.json",
    "dem_manager/LICENSE.beliefmatching",
    "dem_manager/SOURCES.json",
)
RELAY_RELEASE = "0.3.0"
RELAY_RELEASE_COMMIT = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
CHROMOBIUS_RELEASE = "1.1.1"
CHROMOBIUS_RELEASE_COMMIT = "efae0325e4a8fc13be981434d38e499aa06b989f"
# SHA-256 of the extension inside each official CPython 3.12 wheel, in
# Linux x86-64, Linux arm64, macOS x86-64 and macOS arm64 order. Index installs
# do not carry direct_url.json, so the binary distinguishes the released wheel
# from a source or fork install with the same version.
_PYPI_NATIVE_BINARIES = {
    ("relay-bp", RELAY_RELEASE): (
        "fa0c27b05cbe777764e0d87623f6dde8a44a1ea62313995e409c1b64b3e08453",
        "b13025961bc0fa5ec888e3dbf4728ae249204429bedace6467e8892cc3015021",
        "5200660a43848c86a36f7f1059e39821c05dcc6eb9b5ec51eaeaafae4ec628eb",
        "298aa2ddc08470e3ecaf5d6686671ea5d74554e17ece7d8d3bc56996c6eb0016",
    ),
    ("chromobius", CHROMOBIUS_RELEASE): (
        "b22d4ca6c19675f06cca08a84daf2c12f173d89bb430ca47a3cff237ef6c6500",
        "435bfbf6236de1bcf0e83a96a64b9e5fde476d90401ddadcb3357e856625ab10",
        "5d8fcb034dddfa2e4a60d8e1cd5c91a7dd61a6ab39c0de8188293c5275d6a921",
        "aa49eea8d219eaa0024a52a6eeaa16ee062b6889374a46842e4690f5cd6bccc0",
    ),
}


def _git(checkout: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(checkout), *args])


def _file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _release_path(name: str) -> bool:
    suffix = Path(name).suffix
    if name.startswith("reproduction/") and suffix in {".yaml", ".yml"}:
        return False
    return name.startswith(_SOURCE_DIR) or suffix in _RELEASE_SUFFIXES


def checkout_identity(checkout: Path) -> tuple[str, dict[str, str]]:
    """Hash committed executable inputs and reject local edits in those inputs."""
    if Path(os.fsdecode(_git(checkout, "rev-parse", "--show-toplevel").strip())) != checkout:
        raise ValueError(f"expected the Git checkout root, got {checkout}")
    sha = _git(checkout, "rev-parse", "HEAD").decode().strip()
    algorithm = _git(checkout, "rev-parse", "--show-object-format").decode().strip()
    files = {}
    for row in _git(checkout, "ls-tree", "-rz", sha, "--", *_RELEASE_PATHS).split(b"\0"):
        if not row:
            continue
        info, raw_name = row.split(b"\t", 1)
        mode, _, git_hash = info.decode().split()
        name = os.fsdecode(raw_name)
        if not _release_path(name):
            continue
        path = checkout / name
        if mode not in {"100644", "100755"} or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"expected a regular release file: {name}")
        if not path.resolve().is_relative_to(checkout):
            raise ValueError(f"release file escapes the checkout: {name}")
        data = path.read_bytes()
        blob = hashlib.new(algorithm, f"blob {len(data)}\0".encode() + data).hexdigest()
        if blob != git_hash:
            raise ValueError(f"checkout file differs from {sha[:12]}: {name}")
        files[name] = hashlib.sha256(data).hexdigest()
    if f"{_SOURCE_DIR}__init__.py" not in files:
        raise ValueError(f"no tracked benchmark source at {checkout}")
    return sha, files


def _direct_url(dist: metadata.Distribution) -> dict:
    return json.loads(dist.read_text("direct_url.json") or "{}")


def _archive_hash(direct: dict) -> str | None:
    return direct.get("archive_info", {}).get("hashes", {}).get("sha256")


def pypi_native_source(package: str, version: str, digest: str) -> str | None:
    """Resolve the source tag behind a pinned PyPI native binary."""
    if digest not in _PYPI_NATIVE_BINARIES.get((package, version), ()):
        return None
    return {"relay-bp": RELAY_RELEASE_COMMIT, "chromobius": CHROMOBIUS_RELEASE_COMMIT}[package]


def _package_files(prefix: Path, source: dict[str, str]) -> tuple[metadata.Distribution, dict]:
    dist = metadata.distribution(_DISTRIBUTION)
    if _direct_url(dist).get("dir_info", {}).get("editable"):
        raise ValueError(f"{_DISTRIBUTION} is editable. Install the cluster wheel first.")
    origin = Path(import_module(_PACKAGE).__file__).resolve()
    package_dir = Path(dist.locate_file(_PACKAGE)).resolve()
    if origin != package_dir / "__init__.py" or not package_dir.is_relative_to(prefix):
        raise ValueError(f"benchmark imported outside the wheel in {prefix}: {origin}")
    owned = {
        Path(*f.parts[1:]).as_posix()
        for f in dist.files or ()
        if f.parts[0] == _PACKAGE and f.suffix != ".pyc"
    }
    required = {
        name.removeprefix(_SOURCE_DIR)
        for name in source
        if name.startswith(_SOURCE_DIR) and name.endswith(".py")
    }
    resources = set(_REQUIRED_RESOURCES)
    resources.update(
        name.removeprefix(_SOURCE_DIR)
        for name in source
        if name.startswith(f"{_SOURCE_DIR}benchmark/adapters/_paper_relay_vendor/")
        and (Path(name).name.startswith("LICENSE") or Path(name).name == "SOURCES.json")
    )
    missing = (required | resources) - owned
    if missing:
        raise ValueError(f"wheel is missing tracked package files: {sorted(missing)}")
    actual = {
        f.relative_to(package_dir).as_posix()
        for f in package_dir.rglob("*")
        if f.is_file() and f.suffix != ".pyc"
    }
    if actual != owned:
        raise ValueError(f"wheel package inventory differs from disk: {sorted(actual ^ owned)}")
    for name in sorted(owned):
        path = package_dir / name
        if not path.resolve().is_relative_to(package_dir):
            raise ValueError(f"wheel package file escapes its directory: {name}")
        if _file_hash(path) != source.get(_SOURCE_DIR + name):
            raise ValueError(f"installed wheel differs from checkout: {name}")
    return dist, {"version": dist.version, "file_count": len(owned), "origin": str(origin)}


def _native_identity(component: str, prefix: Path) -> dict:
    if component == "runtime":
        versions = {"stim": "1.16.0", "sinter": "1.16.0", "pymatching": "2.4.0"}
        for name, expected in versions.items():
            if metadata.version(name) != expected:
                raise ValueError(f"expected {name}=={expected}")
        for package in ("sinter", "pyarrow", "psutil", "threadpoolctl"):
            path = Path(import_module(package).__file__).resolve()
            if not path.is_relative_to(prefix):
                raise ValueError(f"{package} imported outside the environment {prefix}: {path}")
            versions[package] = metadata.version(package)
        stim = import_module("stim")
        modules = {
            "stim": stim.Circuit.__module__,
            "pymatching": "pymatching._cpp_pymatching",
        }
        revision = None
    elif component == "relay":
        if not callable(getattr(import_module("relay_bp"), "RelayDecoderF64", None)):
            raise ValueError("Relay-BP is missing RelayDecoderF64")
        versions = {"relay-bp": RELAY_RELEASE}
        modules = {"relay-bp": "relay_bp._relay_bp"}
        revision = RELAY_RELEASE_COMMIT
    elif component == "chromobius":
        versions = {"chromobius": CHROMOBIUS_RELEASE}
        modules = {"chromobius": "chromobius"}
        revision = CHROMOBIUS_RELEASE_COMMIT
    else:
        raise ValueError(f"invalid native component: {component}")

    binaries = {}
    for name, module_name in modules.items():
        version = versions[name]
        path = Path(import_module(module_name).__file__).resolve()
        if not path.is_relative_to(prefix):
            raise ValueError(f"{name} imported outside the environment {prefix}: {path}")
        digest = _file_hash(path)
        if component != "runtime" and (
            metadata.version(name) != version or pypi_native_source(name, version, digest) is None
        ):
            raise ValueError(f"{name} requires the official PyPI wheel for {name}=={version}")
        binaries[name] = {"origin": str(path), "sha256": digest}
    return {
        "versions": versions,
        "source_revision": revision,
        "binaries": binaries,
    }


def _identity(prefix: Path, source: dict[str, str]) -> dict:
    dist, project = _package_files(prefix, source)
    wheel_hash = _archive_hash(_direct_url(dist))
    if not wheel_hash:
        raise ValueError(f"installed {_DISTRIBUTION} has no wheel archive SHA-256 metadata")
    project["wheel_sha256"] = wheel_hash
    return {
        "project": project,
        "native": {
            name: _native_identity(name, prefix) for name in ("runtime", "relay", "chromobius")
        },
        "python": sys.version.split()[0],
        "platform": sys.platform,
    }


def _require_environment() -> Path:
    prefix = Path(sys.prefix).resolve()
    if prefix.name != _DISTRIBUTION or sys.version_info[:2] != (3, 12):
        raise ValueError(f"activate the {_DISTRIBUTION} Conda environment with Python 3.12")
    if not (prefix / "conda-meta").is_dir():
        raise ValueError(f"expected a Conda installation in {prefix}")
    return prefix


def _write_receipt(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(data, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def record(checkout: Path, prefix: Path, wheel: Path) -> dict:
    commit, source = checkout_identity(checkout)
    installed = _identity(prefix, source)
    if installed["project"]["wheel_sha256"] != _file_hash(wheel):
        raise ValueError(f"installed project SHA-256 does not match {wheel}")
    _write_receipt(
        prefix / _RECEIPT,
        {
            "schema_version": 1,
            "built_revision": commit,
            "checkout_files": source,
            "installed": installed,
        },
    )
    return {"built_revision": commit, **installed}


def verify(checkout: Path, prefix: Path) -> str:
    commit, source = checkout_identity(checkout)
    path = prefix / _RECEIPT
    if not path.is_file():
        raise ValueError(f"cluster install receipt is missing: {path}")
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved.get("schema_version") != 1:
        raise ValueError(f"unknown cluster install receipt version in {path}")
    # Older receipts included the editable reproduction YAML files.
    previous = {
        name: digest for name, digest in saved["checkout_files"].items() if _release_path(name)
    }
    if previous != source:
        difference = sorted(
            k for k in previous.keys() | source.keys() if previous.get(k) != source.get(k)
        )
        raise ValueError(f"checkout differs from the cluster install receipt: {difference[:8]}")
    if _identity(prefix, source) != saved["installed"]:
        raise ValueError("installed wheel or native packages changed after bootstrap")
    return commit


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("check-checkout", "record", "verify"):
        subparser = commands.add_parser(command)
        subparser.add_argument("--checkout", type=Path, required=True)
        if command == "record":
            subparser.add_argument("--wheel", type=Path, required=True)
        elif command == "verify":
            subparser.add_argument("--log-identity", action="store_true")
    native = commands.add_parser("check-native")
    native.add_argument("component", choices=("runtime", "relay", "chromobius"))
    args = parser.parse_args(argv)
    try:
        if args.command == "check-checkout":
            print(checkout_identity(args.checkout.resolve())[0])
            return 0
        prefix = _require_environment()
        if args.command == "check-native":
            print(json.dumps(_native_identity(args.component, prefix), sort_keys=True))
        elif args.command == "record":
            print(json.dumps(record(args.checkout.resolve(), prefix, args.wheel), sort_keys=True))
        else:
            revision = verify(args.checkout.resolve(), prefix)
            if args.log_identity:
                receipt = json.loads((prefix / _RECEIPT).read_text(encoding="utf-8"))
                print(
                    json.dumps(
                        {
                            "checkout_revision": revision,
                            "built_revision": receipt["built_revision"],
                            "installed": receipt["installed"],
                        },
                        sort_keys=True,
                    ),
                    file=sys.stderr,
                )
            print(revision)
    except (
        ValueError,
        RuntimeError,
        ImportError,
        OSError,
        TypeError,
        KeyError,
        subprocess.CalledProcessError,
    ) as ex:
        parser.exit(1, f"cluster deployment: {ex}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
