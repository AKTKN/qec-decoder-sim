"""Validate and record the installed PBS benchmark wheel against a Git checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
from importlib import import_module, metadata
from pathlib import Path
from urllib.request import urlopen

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
    "benchmark/providers/GONG_LICENSE.txt",
    "benchmark/providers/_color_vendor/LICENSE",
    "benchmark/providers/_color_vendor/SOURCES.json",
)
_RELAY = "5eb5b8fc61b2169066962ef90e4a6826024b5565"
_CHROMOBIUS = "1332b24387d3fca0fe9788201594ed6b0ae65345"
_RECORDED_CHROMOBIUS_ARCHIVE = "b0997b8962e3026d7a2ad98fe19aed245b936023bcc4c28c10398d7f2cb144af"
_RECORDED_CHROMOBIUS_BINARY = "2fec6bc1a2ae3eaf8485e5b20b04603657cc14380725c1ce3c439ab35cdcf353"
_EMBEDDED_SOURCES = {
    "STIM": (
        "quantumlib/Stim",
        "1320ad7eac7de34d2e9c70daa44fbc6d84174450",
        "5c1cb841d465e3a60787ff91ea20e984276ed39ac9cdfebf64086a37311aebc0",
    ),
    "PYMATCHING": (
        "oscarhiggott/PyMatching",
        "08f4f03fc876bd3e13351b677241fc2e160b8b38",
        "59ddde0e95b58b53f82cea9f7e37b62b6799a71a5a14f1df64637b9fe3364527",
    ),
    "GOOGLETEST": (
        "google/googletest",
        "58d77fa8070e8cec2dc1ed015d66b454c8d78850",
        "c6ab3b6b33f51ef7465921f8f8c10c15d7cbc510761a15a18ad85babf6d73278",
    ),
    "PYBIND11": (
        "pybind/pybind11",
        "95d943ae0ebdf609bbd650d119fda539509929b6",
        "83e3236452409fc9bb333a7a8545ed05c4af8b7ed0b1cbf42724e2a59d0c0003",
    ),
}


def _git(checkout: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(checkout), *args])


def _file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _release_path(name: str) -> bool:
    return name.startswith(_SOURCE_DIR) or Path(name).suffix in _RELEASE_SUFFIXES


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


def _is_vcs_pin(direct: dict, owner_project: str, revision: str) -> bool:
    return (
        direct.get("url", "").removesuffix(".git").casefold()
        == f"https://github.com/{owner_project}".casefold()
        and direct.get("vcs_info", {}).get("vcs") == "git"
        and direct.get("vcs_info", {}).get("commit_id") == revision
    )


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
        dist = None
    elif component == "relay":
        dist = metadata.distribution("relay-bp")
        if not _is_vcs_pin(_direct_url(dist), "trmue/relay", _RELAY):
            raise ValueError(f"Relay-BP requires a VCS install pinned to {_RELAY}")
        if not callable(getattr(import_module("relay_bp"), "RelayDecoderF64", None)):
            raise ValueError("Relay-BP is missing RelayDecoderF64")
        versions = {"relay-bp": dist.version}
        modules = {"relay-bp": "relay_bp._relay_bp"}
        revision = _RELAY
    elif component == "chromobius":
        dist = metadata.distribution("chromobius")
        module = import_module("chromobius")
        if dist.version != "1.1.1" or getattr(module, "original_prior_api_version", None) != 1:
            raise ValueError("Chromobius requires fork version 1.1.1 with original-prior API 1")
        versions = {"chromobius": dist.version}
        modules = {"chromobius": "chromobius"}
        revision = _CHROMOBIUS
    else:
        raise ValueError(f"invalid native component: {component}")

    binaries = {}
    for name, module_name in modules.items():
        path = Path(import_module(module_name).__file__).resolve()
        if not path.is_relative_to(prefix):
            raise ValueError(f"{name} imported outside the environment {prefix}: {path}")
        binaries[name] = {"origin": str(path), "sha256": _file_hash(path)}
    if component == "chromobius":
        direct = _direct_url(dist)
        known_archive = (
            _archive_hash(direct) == _RECORDED_CHROMOBIUS_ARCHIVE
            and binaries["chromobius"]["sha256"] == _RECORDED_CHROMOBIUS_BINARY
        )
        if not _is_vcs_pin(direct, "AKTKN/chromobius", _CHROMOBIUS) and not known_archive:
            raise ValueError(f"Chromobius requires a known wheel or VCS pin {_CHROMOBIUS}")
    return {
        "versions": versions,
        "source_revision": revision,
        "binaries": binaries,
        "wheel_sha256": _archive_hash(_direct_url(dist)) if dist else None,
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
    previous = saved["checkout_files"]
    if previous != source:
        difference = sorted(
            k for k in previous.keys() | source.keys() if previous.get(k) != source.get(k)
        )
        raise ValueError(f"checkout differs from the cluster install receipt: {difference[:8]}")
    if _identity(prefix, source) != saved["installed"]:
        raise ValueError("installed wheel or native packages changed after bootstrap")
    return commit


def prepare_chromobius_sources(destination: Path) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    args = []
    for name, (repo, commit, expected) in _EMBEDDED_SOURCES.items():
        url = f"https://codeload.github.com/{repo}/tar.gz/{commit}"
        archive = destination / f"{name.lower()}.tar.gz"
        if not archive.exists():
            with urlopen(url, timeout=60) as response, archive.open("xb") as out:
                while chunk := response.read(1024**2):
                    out.write(chunk)
        if _file_hash(archive) != expected:
            raise ValueError(f"embedded source checksum mismatch: {archive}")
        with tarfile.open(archive, "r:gz") as tar:
            roots = {member.name.split("/", 1)[0] for member in tar}
            if len(roots) != 1:
                raise ValueError(f"expected one source tree in {archive}")
            tar.extractall(destination, filter="data")
        [source_root] = roots
        args.append(f"-DFETCHCONTENT_SOURCE_DIR_{name}={destination / source_root}")
    return args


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
    sources = commands.add_parser("prepare-chromobius-sources")
    sources.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check-checkout":
            print(checkout_identity(args.checkout.resolve())[0])
            return 0
        prefix = _require_environment()
        if args.command == "check-native":
            print(json.dumps(_native_identity(args.component, prefix), sort_keys=True))
        elif args.command == "prepare-chromobius-sources":
            print(" ".join(prepare_chromobius_sources(args.destination.resolve())))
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
