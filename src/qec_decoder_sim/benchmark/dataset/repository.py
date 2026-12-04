"""Atomic creation and validation of dataset and point science records."""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import shutil
import stat
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from ..config import _matrix_spec
from ..models import SamplingIdentity, _matrix_correction_weight
from ..sampling import sample_set_id
from ..storage.coordinator import _sync_directory, atomic_write, run_lock
from .identity import (
    CaseIdentity,
    PointIdentity,
    canonical_json,
    case_science,
    content_digest,
    file_digest,
    full_digest,
    id_prefix,
    identity_digest,
    point_store_id,
)

_STORE_VERSION = 1
_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_NONCE = re.compile(r"[0-9a-f]{32}")
_STORE_LABEL = re.compile(r"(?:d[0-9]+_r[0-9]+_p[0-9epm]+|point)--[0-9a-f]{12}")
_CASE_STAGING = re.compile(r"\.case-init-[0-9a-f]{32}")
_BASE_ARTIFACTS = frozenset(("circuit.stim", "circuit_metadata.json", "sampling.raw.dem"))
_CASE_REQUIRED = frozenset(("detector_map.json", "view.raw.dem"))
_CASE_OPTIONAL = frozenset(
    ("view.decomposed.dem", "projection.stim", "weight.json", "transport.dem", "transport.json",
     "native.json")
)
_POINT_MANIFEST = "run_manifest.json"
_INITIALIZATION = ".point-init.json"
_CONFIG = "resolved_config.yaml"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _directory(path: Path, *, create: bool = False) -> None:
    if create:
        path.mkdir(exist_ok=True)
        _sync_directory(path.parent)
    if not _present(path) or not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"Expected a regular dataset directory: {path}")


def _dataset_root(path: Path) -> None:
    missing = []
    cursor = path
    while not _present(cursor):
        missing.append(cursor)
        cursor = cursor.parent
    for directory in reversed(missing):
        _directory(directory, create=True)
    _directory(path)


def _regular_file(path: Path) -> None:
    if not _present(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Missing or non-regular dataset file: {path}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate dataset record key: {key}")
        result[key] = value
    return result


def _read_object(path: Path) -> dict:
    _regular_file(path)
    try:
        result = json.loads(path.read_bytes(), object_pairs_hook=_unique_object)
        if not isinstance(result, dict):
            raise TypeError("expected a mapping")
        canonical_json(result)  # Reject nonfinite JSON values on read as well as write.
    except (ValueError, TypeError) as error:
        raise ValueError(f"Malformed dataset record {path}: {error}") from error
    return result


def _write_object(path: Path, record: Mapping[str, Any]) -> None:
    atomic_write(path, canonical_json(dict(record)) + b"\n")


def _check_file(path: Path, digest: str) -> None:
    _regular_file(path)
    if file_digest(path) != digest:
        raise ValueError(f"Dataset artifact checksum mismatch: {path}")


def _write_once(path: Path, content: bytes) -> None:
    if _present(path):
        _check_file(path, content_digest(content))
    else:
        atomic_write(path, content)


def _slug(name: object) -> str:
    if not isinstance(name, str) or not _SLUG.fullmatch(name):
        raise ValueError("Dataset name must use 1–64 lowercase slug characters")
    return name


def _dataset_id(name: str, nonce: str) -> str:
    return identity_digest("collection", {"name": name, "nonce": nonce})


def _validate_dataset_record(record: Mapping[str, Any]) -> None:
    if type(record.get("version")) is not int or record["version"] != _STORE_VERSION:
        raise ValueError("Unsupported dataset format version")
    name = _slug(record.get("name"))
    nonce = record.get("nonce")
    if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
        raise ValueError("Invalid dataset creation nonce")
    if full_digest(record.get("dataset_id"), "dataset_id") != _dataset_id(name, nonce):
        raise ValueError("Stored dataset identity does not match its canonical inputs")
    if not isinstance(record.get("created_at"), str) or not record["created_at"]:
        raise ValueError("Missing dataset creation provenance")


def _reject_legacy(path: Path) -> None:
    if any(_present(path / name) for name in (_POINT_MANIFEST, "progress.json", "segments")):
        raise ValueError(f"A legacy run directory cannot be used as a dataset: {path}")


def read_dataset(path: Path) -> dict:
    """Read a committed dataset header without creating any filesystem state."""
    path = Path(path)
    _reject_legacy(path)
    if not _present(path / "dataset.json"):
        raise FileNotFoundError(f"No committed dataset at {path}")
    _directory(path)
    record = _read_object(path / "dataset.json")
    _validate_dataset_record(record)
    _directory(path / "points")
    return record


def initialize_dataset(path: Path, name: str, revision: str | None = None) -> dict:
    """Converge simultaneous first uses of the named collection on one header."""
    path = Path(path)
    _slug(name)
    _reject_legacy(path)
    _dataset_root(path)
    descriptor = os.open(path / ".dataset.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o666)
    with os.fdopen(descriptor, "r+b") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError(f"Expected a regular dataset initialization lock: {path}")
        fcntl.flock(handle, fcntl.LOCK_EX)
        _reject_legacy(path)
        if _present(path / "dataset.json"):
            record = read_dataset(path)
            if record["name"] != name:
                raise ValueError(f"Dataset is already named {record['name']!r}, requested {name!r}")
            return record
        # Reserve the root against a simultaneous schema-v1/v2 writer while
        # publishing its format. Existing dataset jobs never take this root lock.
        with run_lock(path, exclusive=True, dataset=True):
            _reject_legacy(path)
            _directory(path / "points", create=True)
            nonce = uuid4().hex
            record = {
                "version": _STORE_VERSION,
                "dataset_id": _dataset_id(name, nonce),
                "name": name,
                "nonce": nonce,
                "revision": revision,
                "created_at": _now(),
            }
            _write_object(path / "dataset.json", record)
            return record


def _store_name(point: Mapping[str, Any], digest: str) -> str:
    if "input_kind" in point:
        return f"point--{id_prefix(digest)}"
    distance, rounds, p = (point.get(key) for key in ("distance", "rounds", "p"))
    if any(type(value) is not int or value < 1 for value in (distance, rounds)):
        raise ValueError("Invalid distance or rounds in point identity")
    if type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError("Invalid probability in point identity")
    probability = f"{p:.8g}".replace(".", "p").replace("-", "m").replace("+", "")
    return f"d{distance:03d}_r{rounds:03d}_p{probability}--{id_prefix(digest)}"


def store_path(path: Path, bundle: PointIdentity) -> Path:
    """Compute the point store's display path without creating it."""
    parent = Path(path) / "points"
    result = parent / _store_name(bundle.point, bundle.point_store_id)
    if _present(parent):
        _directory(parent)
    if _present(result):
        _directory(result)
    return result


def is_point_store_candidate(path: Path) -> bool:
    """Distinguish point manifests and interrupted initialization from other folders."""
    if _present(path / _POINT_MANIFEST):
        return True
    if not _STORE_LABEL.fullmatch(path.name):
        return False
    return any(
        _present(path / name) for name in (_INITIALIZATION, ".coordinator.lock", "progress.json")
    )


def _validate_artifacts(record: object, required: frozenset, optional: frozenset) -> dict:
    if not isinstance(record, dict) or not required <= record.keys() <= required | optional:
        raise ValueError("Wrong dataset artifact inventory")
    for name, digest in record.items():
        full_digest(digest, f"artifact {name}")
    return record


def _verify_artifacts(path: Path, artifacts: Mapping[str, str]) -> None:
    _directory(path)
    for name, digest in artifacts.items():
        _check_file(path / name, digest)


def _check_point(point: object) -> None:
    if not isinstance(point, dict):
        raise TypeError("expected a resolved point mapping")
    kind = point.get("input_kind")
    if kind is None:
        for field in ("provider", "construction", "memory_basis"):
            if not isinstance(point.get(field), str) or not point[field]:
                raise ValueError(f"Malformed point identity field {field}")
        if type(point.get("provider_version")) is not int:
            raise ValueError("Malformed point provider identity")
        k = point.get("k")
    else:
        if kind not in ("circuit", "dem"):
            raise ValueError("Unknown prepared input kind")
        full_digest(point.get("source_id"), "source_id")
        k = point.get("num_observables")
    if not isinstance(point.get("parameters"), dict):
        raise ValueError("Malformed point provider parameters")
    n = point.get("n")
    if n is not None and (type(n) is not int or n < 1):
        raise ValueError("Malformed code size in point identity")
    observables = point.get("observables")
    if (
        type(k) is not int
        or k < 1
        or not isinstance(observables, list)
        or len(observables) != k
        or any(
            not isinstance(item, dict) or item.get("observable_id") != index
            for index, item in enumerate(observables)
        )
    ):
        raise ValueError("Malformed observable ordering in point identity")


def _check_sampler(fingerprint: object, sample: SamplingIdentity) -> None:
    if not isinstance(fingerprint, dict) or fingerprint.get("stim_version") != sample.stim_version:
        raise ValueError("Malformed sampler compatibility fingerprint")
    for key in ("native_sha256", "loader_sha256", "architecture_detector_sha256"):
        full_digest(fingerprint.get(key), f"sampler {key}")
    for key in ("native_module", "architecture", "machine", "system", "byteorder"):
        if not isinstance(fingerprint.get(key), str) or not fingerprint[key]:
            raise ValueError(f"Malformed sampler compatibility field {key}")


def _check_point_identity(path: Path, dataset_record: Mapping[str, Any], record: dict) -> dict:
    try:
        if type(record.get("version")) is not int or record["version"] != _STORE_VERSION:
            raise ValueError("Unsupported point store format version")
        if record["dataset_id"] != dataset_record["dataset_id"]:
            raise ValueError("Point store belongs to a different dataset identity")
        physical = record["physical_identity"]
        if not isinstance(physical, dict) or not isinstance(physical.get("provenance"), dict):
            raise TypeError("expected a physical point mapping with provenance")
        point = physical["point"]
        _check_point(point)
        kind = point.get("input_kind")
        if kind is None:
            required = _BASE_ARTIFACTS
        else:
            filename = "circuit.stim" if kind == "circuit" else "source.dem"
            required = frozenset((filename, "source.json", "sampling.raw.dem"))
        artifacts = _validate_artifacts(physical["artifacts"], required, frozenset())
        physical_id = full_digest(record["physical_point_id"], "physical_point_id")
        if physical_id != identity_digest("physical-point", physical):
            raise ValueError("Physical point digest does not match the stored model")
        sampling = record["sampling_identity"]
        sample = SamplingIdentity(**sampling)
        full_digest(sample.sample_model_hash, "sample model hash")
        sample_id = full_digest(record["sample_set_id"], "sample_set_id")
        if sample_id != sample_set_id(sample):
            raise ValueError("Sample set digest does not match the stored sampling identity")
        _check_sampler(record["sampler_fingerprint"], sample)
        store_id = full_digest(record["point_store_id"], "point_store_id")
        if store_id != point_store_id(physical_id, sample_id):
            raise ValueError("Point store digest does not match its physical and sample identities")
        if path.name != _store_name(point, store_id):
            raise ValueError(f"Noncanonical point store path for its full identity: {path}")
    except (KeyError, TypeError, OverflowError) as error:
        raise ValueError(f"Malformed point identity record at {path}: {error}") from error
    return artifacts


def _compare_point_identity(path: Path, record: Mapping[str, Any], expected: PointIdentity) -> None:
    if record["point_store_id"] != expected.point_store_id:
        raise ValueError(f"12-character point store identity collision at {path}")
    if record["sampler_fingerprint"] != expected.sampler_fingerprint:
        raise ValueError(f"Incompatible native sampler fingerprint for point store {path}")


def _point_manifest_digest(record: Mapping[str, Any]) -> str:
    return identity_digest(
        "point-manifest", {k: v for k, v in record.items() if k != "manifest_sha256"}
    )


def read_store(
    path: Path,
    dataset_record: Mapping[str, Any],
    *,
    expected: PointIdentity | None = None,
    verify_artifacts: bool = True,
) -> dict:
    """Read and verify immutable point science while the caller pins its lock."""
    _validate_dataset_record(dataset_record)
    _directory(path)
    target = path / _POINT_MANIFEST
    if not _present(target):
        if _present(path / "progress.json"):
            raise ValueError(f"Missing point manifest beside committed progress at {path}")
        raise FileNotFoundError(f"Point store initialization is incomplete: {path}")
    record = _read_object(target)
    artifacts = _check_point_identity(path, dataset_record, record)
    if record.get("manifest_sha256") != _point_manifest_digest(record):
        raise ValueError(f"Point manifest checksum mismatch at {path}")
    config_hash = full_digest(record.get("resolved_config_sha256"), "configuration snapshot")
    if expected is not None:
        _compare_point_identity(path, record, expected)
    if verify_artifacts:
        _verify_artifacts(path / "artifacts", artifacts)
        _check_file(path / _CONFIG, config_hash)
    return record


def initialize_store(
    path: Path,
    dataset_record: Mapping[str, Any],
    bundle: PointIdentity,
    config_snapshot: Mapping[str, Any],
    revision: str | None = None,
) -> dict:
    """Publish point science after syncing base files. The caller owns the point lock."""
    _validate_dataset_record(dataset_record)
    _directory(path)
    target = path / _POINT_MANIFEST
    pending = path / _INITIALIZATION
    if _present(target):
        record = read_store(path, dataset_record, expected=bundle)
    else:
        record = _initialize_point_files(path, dataset_record, bundle, config_snapshot, revision)
    if _present(pending):
        pending.unlink()
        _sync_directory(path)
    cases = path / "artifacts" / "cases"
    if _present(cases):
        _directory(cases)
        _collect_case_staging(cases)
    return record


def _initialize_point_files(
    path: Path,
    dataset_record: Mapping[str, Any],
    bundle: PointIdentity,
    config_snapshot: Mapping[str, Any],
    revision: str | None,
) -> dict:
    if _present(path / "progress.json"):
        raise ValueError(f"Missing point manifest beside committed progress at {path}")
    base = {
        "version": _STORE_VERSION,
        "dataset_id": dataset_record["dataset_id"],
        "physical_point_id": bundle.physical_point_id,
        "sample_set_id": bundle.sample_set_id,
        "point_store_id": bundle.point_store_id,
        "physical_identity": bundle.physical_identity,
        "sampling_identity": bundle.sampling_identity,
        "sampler_fingerprint": bundle.sampler_fingerprint,
    }
    hashes = _check_point_identity(path, dataset_record, base)
    if hashes != {name: content_digest(content) for name, content in bundle.files.items()}:
        raise ValueError("Point artifacts do not match their declared digests")
    _sync_directory(path.parent)
    pending = path / _INITIALIZATION
    if _present(pending):
        prior = _read_object(pending)
        _check_point_identity(path, dataset_record, prior)
        _compare_point_identity(path, prior, bundle)
    else:
        _write_object(pending, base)
    directory = path / "artifacts"
    _directory(directory, create=True)
    for name, content in bundle.files.items():
        _write_once(directory / name, content)
    config = yaml.safe_dump(dict(config_snapshot), sort_keys=True).encode()
    # A snapshot from an incomplete initialization was never referenced by a
    # manifest. The first successful initialization records its resolved input.
    if _present(path / _CONFIG):
        _regular_file(path / _CONFIG)
    atomic_write(path / _CONFIG, config)
    record = {
        **base,
        "resolved_config_sha256": content_digest(config),
        "revision": revision,
        "created_at": _now(),
    }
    record["manifest_sha256"] = _point_manifest_digest(record)
    _write_object(path / _POINT_MANIFEST, record)
    return record


def _validate_case(record: Mapping[str, Any]) -> dict:
    case_id = full_digest(record.get("decoder_case_id"), "decoder_case_id")
    material = case_science(record)
    hashes = _validate_artifacts(material["artifacts"], _CASE_REQUIRED, _CASE_OPTIONAL)
    view = material["view"]
    if not isinstance(view, dict) or any(
        view.get(key) != hashes.get(name)
        for key, name in (
            ("detector_map_sha256", "detector_map.json"),
            ("raw_dem_sha256", "view.raw.dem"),
            ("decomposed_dem_sha256", "view.decomposed.dem"),
            ("projection_sha256", "projection.stim"),
            ("transport_dem_sha256", "transport.dem"),
            ("transport_receipt_sha256", "transport.json"),
            ("native_receipt_sha256", "native.json"),
        )
    ):
        raise ValueError("Decoder case view does not match its artifact inventory")
    if not all(
        isinstance(material[key], dict) for key in ("parameters", "descriptor", "implementation")
    ):
        raise ValueError("Malformed resolved decoder case")
    modes = ("xyz", "z_only", "x_only", "y_only") if material["implementation"].get("version") == 2 else ("xyz", "z_only")
    if material["mode"] not in modes or not isinstance(material["adapter"], str):
        raise ValueError("Malformed decoder adapter or mode")
    if "preprocessing" in view or "matrix_model_hash" in view:
        spec = _matrix_spec(view.get("preprocessing"), "stored matrix preprocessing")
        model_hash = full_digest(view.get("matrix_model_hash"), "matrix_model_hash")
        descriptor = material["descriptor"]
        if (
            view["preprocessing"] != spec.to_dict()
            or f"view.{spec.input_dem}.dem" not in hashes
            or hashes.get("weight.json") != model_hash
            or descriptor.get("dem_kind") != spec.input_dem
            or descriptor.get("correction_weight") != asdict(_matrix_correction_weight(model_hash))
        ):
            raise ValueError("Decoder case preprocessing does not match its matrix model")
    if ("transport.dem" in hashes) != ("transport.json" in hashes) or (
        "transport.dem" in hashes and "matrix_model_hash" not in view
    ):
        raise ValueError("Decoder transport requires a complete matrix-linked receipt")
    if "native.json" in hashes and (
        hashes.get("weight.json") is None
        or material["descriptor"].get("correction_weight", {}).get("model_hash")
        != hashes["weight.json"]
    ):
        raise ValueError("Native decoder case weight does not match its model artifact")
    if case_id != identity_digest("decoder-case", material):
        raise ValueError("Decoder case digest does not match the stored model")
    return material


def _check_matrix_manifest(material: dict, content: bytes) -> None:
    view = material["view"]
    spec = view["preprocessing"]
    try:
        manifest = json.loads(content, object_pairs_hook=_unique_object)
        if not isinstance(manifest, dict) or canonical_json(manifest) != content:
            raise ValueError("matrix manifest must be a canonical JSON object")
    except (ValueError, TypeError) as error:
        raise ValueError(f"Malformed matrix manifest: {error}") from error
    if (
        manifest.get("spec") != spec
        or manifest.get("input_dem_sha256") != view[f"{spec['input_dem']}_dem_sha256"]
        or manifest.get("num_detectors") != view["num_detectors"]
        or manifest.get("num_observables") != view["num_observables"]
        or content_digest(canonical_json(manifest.get("detector_map"))) != view["detector_map_sha256"]
    ):
        raise ValueError("Matrix manifest does not match decoder case input and detector map")


def _check_transport_manifest(material: dict, content: bytes) -> None:
    receipt = json.loads(content, object_pairs_hook=_unique_object)
    view = material["view"]
    if (
        not isinstance(receipt, dict)
        or canonical_json(receipt) != content
        or receipt.get("model_hash") != view["matrix_model_hash"]
        or receipt.get("dem_sha256") != view["transport_dem_sha256"]
    ):
        raise ValueError("Decoder transport receipt does not identify its model and payload")


def _check_native_manifest(material: dict, content: bytes) -> None:
    receipt = json.loads(content, object_pairs_hook=_unique_object)
    view = material["view"]
    if (
        not isinstance(receipt, dict)
        or canonical_json(receipt) != content
        or receipt.get("schema_version") != 1
        or receipt.get("input_dem_sha256") != view.get("transport_dem_sha256", view["raw_dem_sha256"])
        or not isinstance(receipt.get("detector_orders"), list)
        or len(receipt["detector_orders"]) != receipt.get("num_detector_orders")
    ):
        raise ValueError("Native Tesseract receipt does not match its prepared input and orders")


def _case_parent(path: Path, *, create: bool = False) -> Path:
    artifacts = path / "artifacts"
    _directory(artifacts)
    cases = artifacts / "cases"
    _directory(cases, create=create)
    return cases


def _collect_case_staging(cases: Path) -> None:
    """Reclaim our unpublished case stages while holding the point writer lock."""
    removed = False
    for directory in cases.iterdir():
        if not _CASE_STAGING.fullmatch(directory.name):
            continue
        info = directory.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid():
            shutil.rmtree(directory)
            removed = True
    if removed:
        _sync_directory(cases)


def save_case_artifacts(path: Path, bundle: CaseIdentity) -> dict:
    """Sync a complete immutable case under the caller's exclusive point lock."""
    result = bundle.record
    material = _validate_case(result)
    case_id = result["decoder_case_id"]
    if case_id != bundle.decoder_case_id:
        raise ValueError("Decoder case bundle has inconsistent IDs")
    if material["artifacts"] != {
        name: content_digest(content) for name, content in bundle.files.items()
    }:
        raise ValueError("Decoder case artifacts do not match their declared digests")
    if "preprocessing" in material["view"]:
        _check_matrix_manifest(material, bundle.files["weight.json"])
    if "transport.json" in bundle.files:
        _check_transport_manifest(material, bundle.files["transport.json"])
    if "native.json" in bundle.files:
        _check_native_manifest(material, bundle.files["native.json"])
    cases = _case_parent(path, create=True)
    _collect_case_staging(cases)
    target = cases / id_prefix(case_id)
    if _present(target):
        return read_case(path, result)
    temporary = cases / f".case-init-{uuid4().hex}"
    temporary.mkdir(mode=0o700)
    try:
        for name, content in bundle.files.items():
            atomic_write(temporary / name, content)
        _write_object(temporary / "identity.json", {**material, "decoder_case_id": case_id})
        os.rename(temporary, target)
        _sync_directory(cases)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return result


def read_case(path: Path, record: Mapping[str, Any], *, verify_artifacts: bool = True) -> dict:
    """Resolve one committed case and reject a collision or altered artifact."""
    material = _validate_case(record)
    if not isinstance(record.get("decoder"), str) or not record["decoder"]:
        raise ValueError("Missing decoder label in registered case")
    case_id = record["decoder_case_id"]
    directory = _case_parent(path) / id_prefix(case_id)
    _directory(directory)
    stored = _read_object(directory / "identity.json")
    if full_digest(stored.get("decoder_case_id"), "stored decoder_case_id") != case_id:
        raise ValueError(f"12-character decoder case identity collision at {directory}")
    if _validate_case(stored) != material:
        raise ValueError(f"Mismatched committed decoder case identity at {directory}")
    if verify_artifacts:
        _verify_artifacts(directory, material["artifacts"])
        if "preprocessing" in material["view"]:
            _check_matrix_manifest(material, (directory / "weight.json").read_bytes())
        if "transport.json" in material["artifacts"]:
            _check_transport_manifest(material, (directory / "transport.json").read_bytes())
        if "native.json" in material["artifacts"]:
            _check_native_manifest(material, (directory / "native.json").read_bytes())
    return dict(record)
