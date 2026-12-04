"""Identify the installed files used by the public BeamSearch binding."""

from __future__ import annotations

import base64
import hashlib
import json
import platform
import re
import subprocess
import sysconfig
from importlib import import_module, metadata
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

PACKAGE = "beam_search_decoder"
NATIVE = f"{PACKAGE}._beam_search_decoder"
_INSTALL = (
    "Use the public IonQ source build registered in the selected environment's site-packages."
)


def _origin(module) -> Path:
    path = getattr(module, "__file__", None)
    if not path:
        raise ImportError(f"Cannot identify the loaded file for {module.__name__}")
    return Path(path).resolve(strict=True)


def _binding_origins() -> dict[str, Path]:
    try:
        package = import_module(PACKAGE)
        native = import_module(NATIVE)
    except ImportError as error:
        raise ImportError(f"Cannot load public BeamSearch. {_INSTALL} {error}") from error
    if hasattr(native, "NATIVE_CONTRACT_VERSION"):
        raise ImportError(
            "The installed patched BeamSearch binding shadows the public binding. "
            f"Select an environment without the historical wheel. {_INSTALL}"
        )
    wrapper_path, binary_path = _origin(package), _origin(native)
    implementation = getattr(native, "BeamSearchDecoder", None)
    if (
        implementation is None
        or getattr(package, "BeamSearchDecoder", None) is not implementation
        or wrapper_path.name != "__init__.py"
        or binary_path.parent != wrapper_path.parent
        or not any(binary_path.name.endswith(suffix) for suffix in EXTENSION_SUFFIXES)
    ):
        raise ImportError("BeamSearch wrapper and native module do not share one public origin")
    return {PACKAGE: wrapper_path, NATIVE: binary_path}


def _digest(path: Path, algorithm: str = "sha256") -> bytes:
    hasher = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.digest()


def _matching_inventory(distribution, paths):
    """Find the installed inventory members for the actual loaded files."""
    names = {path.name for path in paths}
    return {
        Path(member.locate()).resolve(): member
        for member in (distribution.files or ())
        if member.name in names
    }


def _dependency_records(label, origins, *, import_only=False):
    candidates = list(metadata.distributions(name=label))
    if import_only and not candidates:
        # A packaging build may choose a distribution name different from the import name.
        canonical = re.sub(r"[-_.]+", "-", label).lower()
        aliases = {
            re.sub(r"[-_.]+", "-", name).lower()
            for name in metadata.packages_distributions().get(PACKAGE, ())
        }
        candidates = [
            distribution
            for alias in sorted(aliases - {canonical})
            for distribution in metadata.distributions(name=alias)
        ]
    owners = []
    actual = set(origins.values())
    for candidate in candidates:
        inventory = _matching_inventory(candidate, actual)
        if actual <= inventory.keys():
            owners.append((candidate, inventory))
    if import_only and not candidates:
        selected, inventory = None, {}
    elif len(owners) == 1:
        selected, inventory = owners[0]
    else:
        raise ImportError(
            f"{label} distribution metadata does not uniquely own the actual loaded files. "
            "Select a clean environment with one matching installation."
        )
    direct = json.loads(selected.read_text("direct_url.json") or "{}") if selected else {}
    records = []
    for module, path in origins.items():
        sha = _digest(path)
        member = inventory.get(path)
        if member is not None and member.hash is not None:
            expected = member.hash
            actual_hash = sha if expected.mode == "sha256" else _digest(path, expected.mode)
            if base64.urlsafe_b64encode(actual_hash).decode("ascii").rstrip("=") != expected.value:
                raise ImportError(f"The loaded {module} differs from its installed distribution")
        records.append(
            {
                "distribution": selected.metadata["Name"] if selected else None,
                "module": module,
                "version": selected.version if selected else None,
                "sha256": sha.hex(),
                "source_commit": direct.get("vcs_info", {}).get("commit_id"),
                "archive_sha256": direct.get("archive_info", {}).get("hashes", {}).get("sha256"),
            }
        )
    return records


def _dependency_origins() -> tuple[tuple[str, dict[str, Path]], ...]:
    helper = import_module("ldpc.helpers.scipy_helpers")
    convert = getattr(helper, "convert_to_binary_sparse", None)
    if convert is None:
        raise ImportError("The selected LDPC package does not provide convert_to_binary_sparse")
    if not callable(convert):
        raise TypeError("The selected LDPC convert_to_binary_sparse is not callable")
    # The binding imports NumPy's C API, converts through LDPC, and invokes
    # SciPy's sparse conversion and zero-elimination code.
    groups = (
        ("ldpc", ("ldpc", "ldpc.helpers", helper.__name__, convert.__module__)),
        ("numpy", ("numpy", "numpy._core._multiarray_umath")),
        (
            "scipy",
            (
                "scipy",
                "scipy.sparse",
                "scipy.sparse._base",
                "scipy.sparse._compressed",
                "scipy.sparse._coo",
                "scipy.sparse._csr",
                "scipy.sparse._sparsetools",
            ),
        ),
    )
    return tuple(
        (label, {name: _origin(import_module(name)) for name in dict.fromkeys(names)})
        for label, names in groups
    )


def _git(directory: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(directory), *args],
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=5,
    ).rstrip("\n")


def _checkout_witness(wrapper: Path, native: Path) -> dict | None:
    try:
        root = Path(_git(wrapper.parent, "rev-parse", "--show-toplevel"))
        wrapper_relative = wrapper.relative_to(root).as_posix()
        native_relative = native.relative_to(root).as_posix()
        _git(root, "ls-files", "--error-unmatch", "--", wrapper_relative)
        commit = _git(root, "rev-parse", "HEAD")
        paths = (wrapper.parent.relative_to(root).parent.as_posix(), "requirements.txt")
        changes = _git(root, "status", "--porcelain=v1", "--untracked-files=no", "--", *paths)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return {
        "root": str(root),
        "head": commit,
        "wrapper_relative_path": wrapper_relative,
        "binary_relative_path": native_relative,
        "tracked_build_tree_changes": changes.splitlines(),
        "binary_source_verified": False,
    }


def stock_dependencies(*, include_checkout: bool = True) -> tuple[list[dict], dict[str, str], dict]:
    """Fingerprint the public binding and its dependencies in the calling interpreter."""
    binding = _binding_origins()
    records = _dependency_records("beam-search-decoder", binding, import_only=True)
    origins = dict(binding)
    for label, paths in _dependency_origins():
        records.extend(_dependency_records(label, paths))
        origins.update(paths)
    provenance = {}
    if include_checkout:
        provenance = {
            "checkout": _checkout_witness(binding[PACKAGE], binding[NATIVE]),
            "python_abi": sysconfig.get_config_var("SOABI"),
            "platform": platform.platform(),
        }
    return (
        sorted(records, key=lambda record: record["module"]),
        {module: str(path) for module, path in origins.items()},
        provenance,
    )
