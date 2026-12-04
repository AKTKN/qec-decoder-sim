"""Canonical identities for durable dataset science and replay compatibility."""

from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from importlib import import_module, metadata, util
from inspect import getsourcefile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import stim

from ..adapters import _MatrixCache, _with_matrix_model, decoder_requirements, resolve_factory
from ..config import (
    CHROMOBIUS_STOCK,
    GENERATOR,
    MATRIX_RELAY,
    PAPER_PROVIDER,
    PAPER_RELAY,
    DecoderCase,
    _paper_relay,
    _relay,
)
from ..models import Decoder, PreparedView
from ..prepare import _PAPER_PROJECTION_POLICY, _PROJECTION_POLICY, _RAW_MODEL_RECIPE

if TYPE_CHECKING:
    from ..serial import PointPlan

_FORMAT_VERSION = 1
_FULL_DIGEST = re.compile(r"[0-9a-f]{64}")
_BENCHMARK_ROOT = Path(__file__).resolve().parents[1]
_MATRIX_CONVERTER_FILES = ("identity.py", "matrices.py", "mechanisms.py", "models.py")
_CASE_KEYS = (
    "adapter",
    "mode",
    "parameters",
    "descriptor",
    "view",
    "implementation",
    "artifacts",
)
_BUILTIN_NATIVE = {
    "pymatching": ("pymatching", "pymatching._cpp_pymatching"),
    "relay_bp": ("relay-bp", "relay_bp._relay_bp"),
    MATRIX_RELAY: ("relay-bp", "relay_bp._relay_bp"),
    PAPER_RELAY: ("relay-bp", "relay_bp._relay_bp"),
    "chromobius": ("chromobius", "chromobius"),
    CHROMOBIUS_STOCK: ("chromobius", "chromobius"),
}
_NATIVE_WRAPPERS = {
    "pymatching": ("pymatching", "pymatching.matching"),
    "relay-bp": ("relay_bp",),
}


def canonical_json(record: object) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def content_digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def identity_digest(domain: str, record: Mapping[str, Any]) -> str:
    prefix = f"qec-decoder-sim/dataset/{domain}/v{_FORMAT_VERSION}\0".encode()
    return content_digest(prefix + canonical_json(record))


def full_digest(value: object, field: str) -> str:
    if not isinstance(value, str) or not _FULL_DIGEST.fullmatch(value):
        raise ValueError(f"{field} must be a full lowercase SHA-256 digest")
    return value


def id_prefix(value: object) -> str:
    return full_digest(value, "identity")[:12]


def point_store_id(physical_point_id: str, sample_set_id: str) -> str:
    return identity_digest(
        "point-store",
        {"physical_point_id": physical_point_id, "sample_set_id": sample_set_id},
    )


def case_science(record: Mapping[str, Any]) -> dict:
    """Select immutable case fields. Decoder labels do not define the model."""
    try:
        return {key: record[key] for key in _CASE_KEYS}
    except KeyError as error:
        raise ValueError(f"Incomplete decoder case identity: missing {error.args[0]}") from error


@dataclass(frozen=True, slots=True)
class PointIdentity:
    physical_point_id: str
    sample_set_id: str
    point_store_id: str
    physical_identity: dict
    sampling_identity: dict
    sampler_fingerprint: dict
    files: dict[str, bytes]

    @property
    def point(self) -> dict:
        return self.physical_identity["point"]


@dataclass(frozen=True, slots=True)
class CaseIdentity:
    decoder_case_id: str
    record: dict
    files: dict[str, bytes]


def sampler_fingerprint() -> dict:
    """Identify the active Stim extension, including runtime architecture selection."""
    extension = import_module(stim.DetectorErrorModel.__module__)
    architecture = import_module("stim._detect_machine_architecture")
    return {
        "stim_version": stim.__version__,
        "native_module": extension.__name__,
        "native_sha256": file_digest(Path(extension.__file__)),
        "loader_sha256": file_digest(Path(stim.__file__)),
        "architecture_detector_sha256": file_digest(Path(architecture.__file__)),
        "architecture": architecture._UNSTABLE_detect_march(),
        "system": platform.system(),
        "machine": platform.machine(),
        "byteorder": sys.byteorder,
    }


def build_point_identity(plan: PointPlan) -> PointIdentity:
    prepared = plan.prepared
    return _builtin_identity(
        plan, prepared.point.to_dict(), prepared.circuit.encode(), prepared.artifact.metadata()
    )


def build_source_point_identity(plan: PointPlan, source) -> PointIdentity:
    """Use the established builtin identity and a tagged identity for generic sources."""
    source_record = source.record
    if source_record["source_kind"] == "builtin":
        return _builtin_identity(
            plan, source_record["builtin_point"], source.payload, source_record["builtin_metadata"]
        )

    point = {
        key: source_record.get(key)
        for key in (
            "provider", "provider_version", "construction", "distance", "rounds", "p",
            "n", "code_k", "memory_basis", "noise_profile",
        )
    }
    point.update(
        input_kind=source.input_kind,
        source_id=source.source_id,
        parameters=source_record["parameters"],
        num_observables=source.num_observables,
        observables=source_record["observables"],
    )
    filename = "circuit.stim" if source.input_kind == "circuit" else "source.dem"
    return _point_identity(plan, point, source_record["provenance"], {
        filename: source.payload,
        "source.json": canonical_json(source_record),
        "sampling.raw.dem": plan.sampling_model.raw_dem.encode(),
    })


def _builtin_identity(
    plan: PointPlan, spec: Mapping, circuit: bytes, metadata: Mapping
) -> PointIdentity:
    metadata_record = json.loads(canonical_json(metadata))
    if "provider" not in spec:
        point = {
            "provider": GENERATOR,
            "provider_version": 1,
            "parameters": dict(spec),
            "construction": "rotated_memory_z",
            "distance": spec["distance"],
            "rounds": spec["rounds"],
            "p": spec["p"],
            "n": spec["distance"] ** 2,
            "k": plan.sampling_model.num_observables,
            "memory_basis": "Z",
            "noise_profile": None,
        }
    else:
        point = {**spec, "memory_basis": spec["parameters"]["memory_basis"]}
    point["observables"] = metadata_record["observables"]
    metadata_record["preparation"] = {"canonical_raw_sampling": _RAW_MODEL_RECIPE}
    files = {
        "circuit.stim": circuit,
        "circuit_metadata.json": canonical_json(metadata_record),
        "sampling.raw.dem": plan.sampling_model.raw_dem.encode(),
    }
    return _point_identity(plan, point, metadata_record["provenance"], files)


def _point_identity(plan: PointPlan, point: dict, provenance: dict, files: dict) -> PointIdentity:
    physical = {
        "point": point,
        "provenance": provenance,
        "artifacts": {name: content_digest(content) for name, content in files.items()},
    }
    physical_id = identity_digest("physical-point", physical)
    sample_id = plan.sample_set_id
    return PointIdentity(
        physical_id,
        sample_id,
        point_store_id(physical_id, sample_id),
        physical,
        asdict(plan.sampling_identity),
        sampler_fingerprint(),
        files,
    )


def view_for_case(
    plan: PointPlan, case: DecoderCase, *, matrix_cache: _MatrixCache | None = None
) -> PreparedView:
    """Expose exactly the model derivatives this case requests to its factory."""
    view = plan.prepared.views[case.mode]
    needs = (
        decoder_requirements(case)
        if case.preprocessing is not None or view.decomposed_dem is not None
        else None
    )
    if view.decomposed_dem is not None and needs is not None and not needs.decomposed:
        # Retain the existing raw-only identity when another case needs decomposition.
        identity = json.dumps(
            [
                "stim-dem-view/v1",
                view.mode,
                view.detector_map,
                content_digest(view.raw_dem.encode()),
                None,
            ]
        )
        view = replace(view, decomposed_dem=None, model_hash=content_digest(identity.encode()))
    return _with_matrix_model(view, case.preprocessing, cache=matrix_cache)


def _native_identity(package: str, module_name: str) -> dict:
    from ..deployment import pypi_native_source

    dist = metadata.distribution(package)
    native = import_module(module_name)
    origin = json.loads(dist.read_text("direct_url.json") or "{}")
    record = {
        "version": dist.version,
        "module": module_name,
        "binary_sha256": file_digest(Path(native.__file__)),
        "source_commit": origin.get("vcs_info", {}).get("commit_id"),
        "source_archive_sha256": origin.get("archive_info", {}).get("hashes", {}).get("sha256"),
        "wrapper_sha256": {
            wrapper: file_digest(Path(import_module(wrapper).__file__))
            for wrapper in _NATIVE_WRAPPERS.get(package, ())
        },
    }
    pypi_source = pypi_native_source(package, dist.version, record["binary_sha256"])
    if pypi_source is not None:
        record.update(source_commit=pypi_source, release_channel="pypi")
    elif package == "chromobius" and getattr(native, "original_prior_api_version", None) == 1:
        from ..adapters.chromobius import CHROMOBIUS_FORK_COMMIT

        record.update(
            {
                "fork_source": CHROMOBIUS_FORK_COMMIT,
                "original_prior_api_version": native.original_prior_api_version,
                "embedded_pymatching": "08f4f03fc876bd3e13351b677241fc2e160b8b38",
                "embedded_stim": "1320ad7eac7de34d2e9c70daa44fbc6d84174450",
            }
        )
    return record


def builtin_source_hashes(adapter: str) -> dict[str, str]:
    """Fingerprint the model-building code used by a built-in decoder."""
    if adapter not in _BUILTIN_NATIVE:
        raise ValueError(f"No built-in scientific source record for {adapter!r}")
    from ...decoders._legacy import moved_source_hashes, verified_legacy_source

    legacy = verified_legacy_source(adapter, resolve_factory(adapter))
    return moved_source_hashes(adapter) if legacy is None else legacy["source_hashes"]


def _factory_identity(case: DecoderCase) -> dict:
    factory = resolve_factory(case.adapter)
    try:
        source_name = getsourcefile(factory)
        name = factory.__qualname__
    except (AttributeError, TypeError) as error:
        raise ValueError(f"Factory {case.adapter!r} requires verifiable static source") from error
    if source_name is None or "<" in name or getattr(factory, "__closure__", None):
        raise ValueError(f"Factory {case.adapter!r} requires verifiable static source")
    source = Path(source_name)
    if not source.is_file():
        raise ValueError(f"Factory {case.adapter!r} requires readable source")
    record = {
        "factory": f"{factory.__module__}:{name}",
        "factory_sha256": file_digest(source),
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "packages": {package: metadata.version(package) for package in ("numpy", "scipy", "stim")},
        "native_builds": {},
        "source_hashes": {},
    }
    if case.adapter in _BUILTIN_NATIVE:
        package, module = _BUILTIN_NATIVE[case.adapter]
        record["native_builds"][package] = _native_identity(package, module)
        from ...decoders._legacy import moved_source_hashes, verified_legacy_source

        legacy = verified_legacy_source(case.adapter, factory)
        if legacy is None:
            record["source_hashes"] = moved_source_hashes(case.adapter)
        else:
            record.update(legacy)
    else:
        # Verify local/package code without including a checkout or install path.
        # External code loaded by the factory from outside its package remains
        # the factory author's responsibility and belongs in its model identity.
        module_root = factory.__module__.partition(".")[0]
        module_spec = util.find_spec(module_root)
        if module_spec is None:
            raise ValueError(f"Factory {case.adapter!r} requires an importable source package")
        for index, location in enumerate(module_spec.submodule_search_locations or ()):
            directory = Path(location)
            for path in sorted(directory.rglob("*")):
                if path.is_file() and path.suffix in (".py", ".so", ".pyd", ".dylib"):
                    record["source_hashes"][f"{index}/{path.relative_to(directory).as_posix()}"] = (
                        file_digest(path)
                    )
        record["packages"].update(
            {
                dist: metadata.version(dist)
                for dist in metadata.packages_distributions().get(module_root, ())
            }
        )
    if case.preprocessing is not None:
        for name in _MATRIX_CONVERTER_FILES:
            path = _BENCHMARK_ROOT.parent / "dem_manager" / name
            record["source_hashes"][f"dem_manager/{name}"] = file_digest(path)
    return record


def _case_parameters(case: DecoderCase) -> dict:
    if case.adapter == PAPER_RELAY:
        parameters = _paper_relay(case.parameters, PAPER_RELAY)
    elif case.adapter in ("relay_bp", MATRIX_RELAY):
        parameters = _relay(case.parameters, case.adapter)
    elif case.adapter == "pymatching":
        parameters = {"enable_correlations": case.mode == "xyz", **case.parameter_dict()}
    else:
        parameters = case.parameter_dict()
    return json.loads(canonical_json(parameters))


def build_case_identity(
    plan: PointPlan, case: DecoderCase, decoder: Decoder, *, view: PreparedView | None = None
) -> CaseIdentity:
    if view is None:
        if case.preprocessing is not None:
            raise ValueError("Matrix case identity requires the compiled decoder view")
        view = view_for_case(plan, case)
    model = view.matrix_model
    if (model.spec if model is not None else None) != case.preprocessing:
        raise ValueError(f"Prepared matrix model does not match preprocessing for {case.id}")
    descriptor = decoder.descriptor
    files = {
        "detector_map.json": canonical_json(view.detector_map),
        "view.raw.dem": view.raw_dem.encode(),
    }
    if view.decomposed_dem is not None:
        files["view.decomposed.dem"] = view.decomposed_dem.encode()
    resolved = plan.prepared_cases[case.id].resolved if plan.prepared_cases is not None else None
    projection = plan.prepared.z_circuit if resolved is None and view.mode == "z_only" else None
    if projection is not None:
        files["projection.stim"] = projection.encode()
    weight = model.manifest() if model is not None else getattr(decoder, "weight_artifact", None)
    if weight is not None:
        files["weight.json"] = canonical_json(weight)
        if content_digest(files["weight.json"]) != descriptor.correction_weight.model_hash:
            raise ValueError(f"Correction-weight artifact does not match its model for {case.id}")
    transport = getattr(decoder, "transport_artifact", None)
    if transport is not None:
        if resolved is None or model is None or transport.get("model_hash") != model.model_hash:
            raise ValueError(f"Decoder transport does not identify the common matrix for {case.id}")
        dem = decoder.transport_dem.encode("utf-8")
        if content_digest(dem) != transport.get("dem_sha256"):
            raise ValueError(f"Decoder transport digest changed for {case.id}")
        files.update({"transport.dem": dem, "transport.json": canonical_json(transport)})
    native = getattr(decoder, "native_artifact", None)
    if native is not None:
        native_input = files["transport.dem"] if transport is not None else files["view.raw.dem"]
        if content_digest(native_input) != native["input_dem_sha256"]:
            raise ValueError(f"Native configuration does not match its input DEM for {case.id}")
        files["native.json"] = canonical_json(native)
    hashes = {name: content_digest(content) for name, content in files.items()}
    projection_policy = None
    if projection is not None:
        provider = getattr(plan.prepared.point, "provider", GENERATOR)
        projection_policy = (
            _PAPER_PROJECTION_POLICY if provider == PAPER_PROVIDER else _PROJECTION_POLICY
        )
    record = {
        "decoder": case.decoder,
        "adapter": case.adapter,
        "mode": case.mode,
        "parameters": (
            _case_parameters(case) if resolved is None else resolved.to_dict()["parameters"]
        ),
        "descriptor": json.loads(canonical_json(asdict(descriptor))),
        "view": {
            "model_hash": view.model_hash,
            "num_detectors": view.num_detectors,
            "num_observables": view.num_observables,
            "color_coordinates": view.color_coordinates,
            "detector_map_sha256": hashes["detector_map.json"],
            "raw_dem_sha256": hashes["view.raw.dem"],
            "decomposed_dem_sha256": hashes.get("view.decomposed.dem"),
            "projection_sha256": hashes.get("projection.stim"),
            "projection_policy": projection_policy,
            "preprocessing_route": weight["route"] if case.adapter == PAPER_RELAY else None,
        },
        "implementation": _factory_identity(case) if resolved is None else {
            "version": 2,
            "protocol_version": resolved.protocol_version,
            "profile": resolved.profile,
            "rng": asdict(resolved.randomness),
            "receipt": resolved.to_dict()["implementation"],
        },
        "artifacts": hashes,
    }
    if model is not None:
        record["view"]["preprocessing"] = model.spec.to_dict()
        record["view"]["matrix_model_hash"] = model.model_hash
    if transport is not None:
        record["view"]["transport_dem_sha256"] = hashes["transport.dem"]
        record["view"]["transport_receipt_sha256"] = hashes["transport.json"]
    if native is not None:
        record["view"]["native_receipt_sha256"] = hashes["native.json"]
    case_id = identity_digest("decoder-case", case_science(record))
    return CaseIdentity(case_id, {**record, "decoder_case_id": case_id}, files)
