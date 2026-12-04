"""Read and publish immutable prepared inputs without resolving their recipes."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from ._models import PreparedCircuitInput, PreparedDemInput, PreparedInput, _digest, _json


def _artifact_path(directory: Path, relative: str) -> Path:
    if not isinstance(relative, str) or "\\" in relative:
        raise ValueError("Prepared artifact path must be a relative POSIX path")
    name = PurePosixPath(relative)
    if name.is_absolute() or not name.parts or ".." in name.parts or str(name) != relative:
        raise ValueError(f"Invalid prepared artifact path {relative!r}")
    path = directory.joinpath(*name.parts)
    if not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError(f"Prepared artifact escapes its bundle: {relative}")
    return path


def _write_once(path: Path, data: bytes) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
                try:
                    os.link(temporary, path)
                    return
                except FileExistsError:
                    pass
            finally:
                temporary.unlink()
    if path.read_bytes() != data:
        raise ValueError(f"Prepared artifact already exists with different content: {path}")


def export_input(source: PreparedInput, directory: str | Path) -> Path:
    """Publish a versioned input manifest and all digest-addressed artifacts."""
    directory = Path(directory)
    files = {source._payload_file: source.payload, **dict(source._assets)}
    manifest = {
        "schema_version": 1,
        "source": source.record,
        "payload": source._payload_file,
        "files": {name: _digest(data) for name, data in files.items()},
    }
    envelope = {**manifest, "manifest_sha256": _digest(_json(manifest))}
    for name, data in files.items():
        _write_once(_artifact_path(directory, name), data)
    path = directory / "input.json"
    _write_once(path, _json(envelope) + b"\n")
    return path


def load_input(path: str | Path) -> PreparedInput:
    """Verify the portable input's complete content and restore its source."""
    path = Path(path)
    manifest = json.loads(path.read_bytes())
    if not isinstance(manifest, dict):
        raise TypeError(f"Malformed prepared input manifest: {path}")
    expected = manifest.pop("manifest_sha256", None)
    if expected != _digest(_json(manifest)):
        raise ValueError(f"Prepared input manifest checksum mismatch: {path}")
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise ValueError(f"Unsupported prepared input manifest version: {path}")
    record, names, payload_file = (
        manifest.get("source"),
        manifest.get("files"),
        manifest.get("payload"),
    )
    if (
        not isinstance(record, dict)
        or not isinstance(names, dict)
        or not isinstance(payload_file, str)
        or payload_file not in names
    ):
        raise ValueError(f"Malformed prepared input artifact inventory: {path}")
    try:
        variant = {"circuit": PreparedCircuitInput, "dem": PreparedDemInput}[
            record.get("input_kind")
        ]
    except (KeyError, TypeError) as error:
        raise ValueError(f"Unknown prepared input kind: {record.get('input_kind')!r}") from error
    files = {}
    for name, checksum in names.items():
        source_path = _artifact_path(path.parent, name)
        data = source_path.read_bytes()
        if checksum != _digest(data):
            raise ValueError(f"Prepared input artifact checksum mismatch: {source_path}")
        files[name] = data
    return variant(
        files.pop(payload_file),
        record=record,
        _payload_file=payload_file,
        _assets=tuple(files.items()),
    )
