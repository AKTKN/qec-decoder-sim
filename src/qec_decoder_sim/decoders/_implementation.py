"""Fingerprint precisely the code and loaded native files one adapter consumes."""

from __future__ import annotations

import hashlib
import inspect
import json
import platform
import sys
from importlib import import_module, metadata
from pathlib import Path

from ..decoder_api import ImplementationDependency


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as content:
        for chunk in iter(lambda: content.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _module_file(module: str) -> Path:
    loaded = import_module(module)
    origin = getattr(loaded, "__file__", None)
    if origin is None:
        raise ValueError(f"Implementation module {module!r} has no installed file")
    return Path(origin).resolve(strict=True)


def implementation_record(
    factory, *, sources: tuple[str, ...], dependencies: tuple[ImplementationDependency, ...]
) -> tuple[dict, dict[str, str]]:
    try:
        file = inspect.getsourcefile(factory)
        name = factory.__qualname__
    except (AttributeError, TypeError) as error:
        raise ValueError("A decoder factory requires an importable source identity") from error
    if file is None or "<" in name or getattr(factory, "__closure__", None):
        raise ValueError("A decoder factory requires a stable top-level source definition")
    source_paths = {module: _module_file(module) for module in sources}
    source_paths[factory.__module__] = Path(file).resolve(strict=True)
    sources_by_name = {module: _file_hash(path) for module, path in source_paths.items()}
    origins = {module: str(path) for module, path in source_paths.items()}

    libraries = []
    for dependency in sorted(dependencies, key=lambda item: (item.distribution, item.module)):
        dist = metadata.distribution(dependency.distribution)
        path = _module_file(dependency.module)
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        libraries.append(
            {
                "distribution": dependency.distribution,
                "module": dependency.module,
                "version": dist.version,
                "sha256": _file_hash(path),
                "source_commit": direct.get("vcs_info", {}).get("commit_id"),
                "archive_sha256": direct.get("archive_info", {}).get("hashes", {}).get("sha256"),
            }
        )
        origins[dependency.module] = str(path)

    return {
        "version": 1,
        "factory": f"{factory.__module__}:{name}",
        "sources": sources_by_name,
        "dependencies": libraries,
        "python": platform.python_version(),
        "abi": sys.implementation.cache_tag,
        "system": platform.system(),
        "machine": platform.machine(),
        "byteorder": sys.byteorder,
        "numerical_packages": {
            package: metadata.version(package) for package in ("numpy", "scipy", "stim")
        },
    }, origins
