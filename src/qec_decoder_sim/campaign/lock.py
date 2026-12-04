"""Prepare portable campaign artifacts and verify them before opening execution."""

from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath

from threadpoolctl import threadpool_limits

from ..benchmark.config import DecoderCase, SamplingSpec, _plain
from ..benchmark.dataset.identity import (
    CaseIdentity,
    build_case_identity,
    build_source_point_identity,
    canonical_json,
    content_digest,
    file_digest,
    full_digest,
    sampler_fingerprint,
)
from ..benchmark.dataset.planning import PreparedDatasetPoint
from ..benchmark.dataset.policy import StoppingPolicy
from ..benchmark.dataset.repository import _read_object, _write_once
from ..benchmark.prepare import SamplingModel
from ..benchmark.serial import PointPlan, PreparedCase
from ..benchmark.statistics import CaseCounts, stopping_decision
from ..benchmark.storage.codec import BatchLayout
from ..benchmark.storage.dataset import _count_schema
from ..decoder_api import (
    DecoderDescriptor,
    DecoderDescriptorV2,
    DecoderPointContext,
    PreparedView,
    ResourceEstimate,
)
from ..decoders import (
    ResolvedDecoderSpec,
    compile_resolved_decoder,
    decoder_requirements,
    estimate_resources,
    resolve_decoder,
)
from ..decoders.registry import verify_implementation_installation
from ..dem_manager import DemMatrixSpec, build_dem_matrices
from ..inputs import export_input, load_input, prepare_input, prepare_source, prepare_view
from .spec import CampaignSpec, load_campaign_spec


@dataclass(frozen=True, slots=True)
class ResolvedCampaign:
    """A verified lock and its immutable plan, with path-independent scientific content."""

    path: Path
    sha256: str
    name: str
    root_seed: int
    policy: StoppingPolicy
    _plan_bytes: bytes
    _installation_bytes: bytes = field(default=b"{}", compare=False, repr=False)

    @property
    def points(self) -> tuple[dict, ...]:
        return tuple(json.loads(self._plan_bytes)["points"])

    @property
    def installation(self) -> dict:
        """Report the selected implementations verified in the current interpreter."""
        return json.loads(self._installation_bytes)


def _member(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative:
        raise ValueError("Expected a relative campaign artifact path")
    candidate = PurePosixPath(relative)
    path = root.joinpath(*candidate.parts)
    if (
        candidate.is_absolute()
        or candidate.as_posix() != relative
        or ".." in candidate.parts
        or not path.resolve().is_relative_to(root)
    ):
        raise ValueError(f"Campaign artifact escapes the portable directory: {relative}")
    return path


def _reference(root: Path, path: Path) -> dict:
    return {"path": path.relative_to(root).as_posix(), "sha256": file_digest(path)}


def _verified(root: Path, reference: Mapping) -> Path:
    if not isinstance(reference, Mapping) or reference.keys() != {"path", "sha256"}:
        raise ValueError("Invalid campaign artifact reference")
    path = _member(root, reference["path"])
    expected = full_digest(reference["sha256"], "campaign artifact SHA-256")
    if not path.is_file():
        raise FileNotFoundError(f"Missing campaign artifact {path}")
    if file_digest(path) != expected:
        raise ValueError(f"Campaign checksum mismatch for {path}")
    return path


def _artifact(root: Path, content: bytes, extension: str) -> dict:
    digest = content_digest(content)
    path = root / "models" / f"{digest}.{extension}"
    _write_once(path, content)
    return {"path": path.relative_to(root).as_posix(), "sha256": digest}


def _stage_point(root: Path, spec: CampaignSpec, selection, source, input_ref: dict) -> dict:
    sampling = prepare_input(source)
    analysis = spec.analysis[selection.id]
    if not sampling.num_observables:
        raise ValueError(f"Source {selection.id!r} has no tracked observables")
    if analysis.metric == "logical_bit_parity_per_round" and sampling.num_observables != 1:
        raise ValueError(f"Source {selection.id!r} needs one observable for the parity metric")
    if analysis.metric != "logical_endpoint" and source.record.get("rounds") is None:
        raise ValueError(f"Source {selection.id!r} has no established round count for its metric")
    plan = PointPlan(sampling, SamplingSpec(spec.policy.max_shots, spec.root_seed), ())
    point = build_source_point_identity(plan, source)
    cached_views = {}
    cases = []
    for decoder in spec.decoders:
        if selection.id not in decoder.sources:
            continue
        requirements = decoder_requirements(decoder.spec)
        preprocessing = decoder.spec.preprocessing
        if preprocessing is None and requirements.matrix_input:
            preprocessing = DemMatrixSpec()
        requested = replace(decoder.spec, preprocessing=preprocessing)
        for mode in decoder.views:
            key = (mode, requirements, preprocessing)
            try:
                if key not in cached_views:
                    cached_views[key] = prepare_view(
                        source,
                        mode,
                        decomposed=requirements.decomposed
                        or (preprocessing is not None and preprocessing.input_dem == "decomposed"),
                        color_coordinates=requirements.color_coordinates,
                        preprocessing=preprocessing,
                        sampling_model=sampling,
                        preserve_full_dem=requirements.preserve_full_dem,
                    )
                view = cached_views[key]
                context = DecoderPointContext(
                    point.sample_set_id,
                    source.source_id,
                    point.physical_point_id,
                    view.model_hash,
                    source.parameters,
                )
                resolved = resolve_decoder(
                    requested,
                    view,
                    point=context,
                    randomness=decoder.randomness,
                    profile=decoder.profile,
                )
                instance = compile_resolved_decoder(resolved, view)
                resources = getattr(instance, "resource_estimate", None)
                if resources is None:
                    resources = estimate_resources(resolved, view)
                local_id = f"{decoder.id}_{mode}"
                case = DecoderCase(
                    local_id,
                    decoder.id,
                    resolved.adapter,
                    mode,
                    resolved.parameters,
                    instance.descriptor.metadata_schema.names,
                    resolved.preprocessing,
                )
                case_plan = replace(
                    plan,
                    prepared_cases={
                        local_id: PreparedCase(view, resolved, resources),
                    },
                )
                try:
                    identity = build_case_identity(case_plan, case, instance, view=view)
                finally:
                    close = getattr(instance, "close", None)
                    if close is not None:
                        close()
                installation = getattr(instance, "installation_witness", None)
                del instance
                layout = BatchLayout(
                    sampling.num_observables, _descriptor(identity.record).metadata_schema
                )
                stopping_decision(
                    CaseCounts.empty(
                        sampling.num_observables, **_count_schema(identity.record, layout)
                    ),
                    spec.policy,
                )
                cases.append(
                    {
                        "local_id": local_id,
                        "record": identity.record,
                        "resolved": resolved.to_dict(),
                        "requested": {
                            "adapter": decoder.spec.adapter,
                            "parameters": _plain(decoder.spec.parameters),
                            "profile": decoder.profile,
                            "randomness": decoder.randomness,
                        },
                        **({"installation_witness": installation} if installation is not None else {}),
                        "resources": asdict(resources),
                        "matrix_bytes": view.matrix_model.nbytes
                        if view.matrix_model is not None
                        else 0,
                        "files": {
                            name: _artifact(root, content, Path(name).suffix[1:])
                            for name, content in identity.files.items()
                        },
                    }
                )
            except (TypeError, RuntimeError, ValueError, ImportError) as error:
                raise ValueError(
                    f"Source {selection.id} {source.parameters}, case {decoder.id}/{mode}: {error}"
                ) from error
    return {
        "source": selection.id,
        "source_id": source.source_id,
        "input": input_ref,
        "physical_point_id": point.physical_point_id,
        "sample_set_id": point.sample_set_id,
        "point_store_id": point.point_store_id,
        "sampling_identity": point.sampling_identity,
        "sampling": {
            "num_detectors": sampling.num_detectors,
            "num_observables": sampling.num_observables,
            "model_hash": sampling.model_hash,
            "artifact": _artifact(root, sampling.raw_dem.encode(), "dem"),
        },
        "analysis": asdict(analysis),
        "cases": cases,
    }


def prepare_campaign(
    spec: str | Path | Mapping, *, output: str | Path, offline: bool = False
) -> ResolvedCampaign:
    """Resolve scientific inputs once, then publish the prepared lock after its members."""
    settings = load_campaign_spec(spec)
    target = Path(output).resolve()
    if target.exists():
        raise FileExistsError(f"Prepared campaign already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".qec-prepare-", dir=target.parent) as temporary:
        root = Path(temporary)
        (root / "models").mkdir()
        points = []
        with threadpool_limits(limits=1):
            for selection in settings.sources:
                source = prepare_source(selection.spec, offline=offline)
                directory = root / "inputs" / source.source_id
                path = directory / "input.json"
                if not path.exists():
                    path = export_input(source, directory)
                points.append(
                    _stage_point(root, settings, selection, source, _reference(root, path))
                )
        if len({point["point_store_id"] for point in points}) != len(points):
            raise ValueError("Campaign contains duplicate prepared physical points")
        (root / "plan.json").write_bytes(canonical_json({"schema_version": 1, "points": points}))
        (root / "implementations.json").write_bytes(
            canonical_json(
                {
                    "schema_version": 1,
                    "sampler": sampler_fingerprint(),
                    "points": {
                        point["point_store_id"]: {
                            case["local_id"]: case["resolved"]["implementation"]
                            for case in point["cases"]
                        }
                        for point in points
                    },
                }
            )
        )
        manifest = {
            "schema_version": 1,
            "campaign_schema_version": 4,
            "experiment": settings.name,
            "root_seed": settings.root_seed,
            "policy": settings.policy.to_dict(),
            "plan": _reference(root, root / "plan.json"),
            "implementations": _reference(root, root / "implementations.json"),
        }
        for path in sorted(root.rglob("*")):
            if path.is_file():
                destination = _member(target.parent, path.relative_to(root).as_posix())
                if destination.exists():
                    if file_digest(destination) != file_digest(path):
                        raise ValueError(
                            f"Different prepared artifact already exists: {destination}"
                        )
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.link(path, destination)
        _write_once(target, canonical_json(manifest))
    return load_campaign_lock(target)


def load_campaign_lock(path: str | Path) -> ResolvedCampaign:
    """Read and authenticate the immutable lock and all of its portable members."""
    path = Path(path).resolve()
    manifest = _read_object(path)
    if manifest.get("schema_version") != 1 or manifest.get("campaign_schema_version") != 4:
        raise ValueError(f"Unsupported campaign lock version: {path}")
    plan_path = _verified(path.parent, manifest["plan"])
    receipt_path = _verified(path.parent, manifest["implementations"])
    contents = _read_object(plan_path)
    receipt = _read_object(receipt_path)
    if contents.get("schema_version") != 1 or receipt.get("schema_version") != 1:
        raise ValueError("Unsupported plan or implementation receipt version")
    if receipt["sampler"] != sampler_fingerprint():
        raise ValueError("Loaded Stim does not match the prepared sampling implementation")
    points = contents["points"]
    if not points or len({point["point_store_id"] for point in points}) != len(points):
        raise ValueError("Prepared campaign lacks unique physical points")
    seen_inputs = set()
    seen_files = set()
    installations = {}
    for point in points:
        identifier = full_digest(point["point_store_id"], "point_store_id")
        input_path = _verified(path.parent, point["input"])
        if input_path not in seen_inputs:
            source = load_input(input_path)
            if source.source_id != point["source_id"]:
                raise ValueError("Prepared source does not match its campaign point")
            seen_inputs.add(input_path)
        _verified(path.parent, point["sampling"]["artifact"])
        for case in point["cases"]:
            implementation = case["resolved"]["implementation"]
            if receipt["points"][identifier][case["local_id"]] != implementation:
                raise ValueError("Prepared case disagrees with its implementation receipt")
            digest = canonical_json(implementation)
            if digest not in installations:
                resolved = ResolvedDecoderSpec.from_dict(case["resolved"])
                installations[digest] = {
                    "adapter": resolved.adapter,
                    "implementation": implementation,
                    **verify_implementation_installation(resolved),
                }
            for reference in case["files"].values():
                key = reference["path"], reference["sha256"]
                if key not in seen_files:
                    _verified(path.parent, reference)
                    seen_files.add(key)
    sampler = receipt["sampler"]
    installation = {
        "schema_version": 1,
        "python": sys.executable,
        "python_version": platform.python_version(),
        "abi": sys.implementation.cache_tag,
        "system": platform.system(),
        "machine": platform.machine(),
        "libc": platform.libc_ver(),
        "sampler": {
            **sampler,
            "native_origin": str(Path(sys.modules[sampler["native_module"]].__file__).resolve()),
        },
        "decoders": list(installations.values()),
    }
    return ResolvedCampaign(
        path,
        file_digest(path),
        manifest["experiment"],
        manifest["root_seed"],
        StoppingPolicy(**manifest["policy"]),
        canonical_json(contents),
        canonical_json(installation),
    )


def _descriptor(record: Mapping) -> DecoderDescriptor:
    from ..decoder_api import CorrectionWeightSpec, MetadataField, MetadataSchema

    science = dict(record["descriptor"])
    schema = science["metadata_schema"]
    science["correction_weight"] = CorrectionWeightSpec(**science["correction_weight"])
    science["metadata_schema"] = MetadataSchema(
        tuple(MetadataField(**field) for field in schema["fields"]),
        version=schema["version"],
    )
    descriptor = DecoderDescriptorV2 if "protocol_version" in science else DecoderDescriptor
    return descriptor(**science)


def point_from_lock(
    plan: ResolvedCampaign, point: dict, policy: StoppingPolicy, *, matrices: bool
) -> PreparedDatasetPoint:
    """Open one point's artifacts and optionally reconstruct its shared sparse models."""
    root = plan.path.parent
    sample = point["sampling"]
    sampling = SamplingModel(
        _verified(root, sample["artifact"]).read_text(encoding="utf-8"),
        sample["num_detectors"],
        sample["num_observables"],
        sample["model_hash"],
    )
    source = load_input(_verified(root, point["input"]))
    execution = PointPlan(sampling, SamplingSpec(policy.max_shots, plan.root_seed), ())
    identity = build_source_point_identity(execution, source)
    for name in ("physical_point_id", "sample_set_id", "point_store_id", "sampling_identity"):
        if getattr(identity, name) != point[name]:
            raise ValueError(f"Prepared point has incompatible {name}")
    cases, prepared, identities, descriptors, layouts, matrix_resources = [], {}, {}, {}, {}, {}
    shared = {}
    for case in point["cases"]:
        name, record = case["local_id"], case["record"]
        resolved = ResolvedDecoderSpec.from_dict(case["resolved"])
        if resolved.sample_set_id not in (None, point["sample_set_id"]):
            raise ValueError(f"{name} resolved a different sample set")
        view_record = record["view"]
        files = {key: _verified(root, ref).read_bytes() for key, ref in case["files"].items()}
        if {key: content_digest(raw) for key, raw in files.items()} != record["artifacts"]:
            raise ValueError(f"{name} artifacts disagree with the decoder case record")
        descriptor = _descriptor(record)
        raw = files["view.raw.dem"].decode()
        decomposed = (
            files["view.decomposed.dem"].decode() if "view.decomposed.dem" in files else None
        )
        detector_map = tuple(json.loads(files["detector_map.json"]))
        matrix = None
        if resolved.preprocessing is not None:
            model_hash = view_record["matrix_model_hash"]
            model_record = json.loads(files["weight.json"])
            matrix_resources[name] = (case["matrix_bytes"], model_record["num_mechanisms"])
            if matrices:
                if model_hash not in shared:
                    selected = raw if resolved.preprocessing.input_dem == "raw" else decomposed
                    model = build_dem_matrices(
                        selected, spec=resolved.preprocessing, detector_map=detector_map
                    )
                    if model.model_hash != model_hash or model.nbytes != case["matrix_bytes"]:
                        raise ValueError(
                            f"{name} matrix model does not match its preparation receipt"
                        )
                    shared[model_hash] = model
                matrix = shared[model_hash]
        view = PreparedView(
            record["mode"],
            view_record["num_detectors"],
            view_record["num_observables"],
            detector_map,
            raw,
            decomposed,
            view_record["model_hash"],
            view_record["color_coordinates"],
            matrix,
        )
        cases.append(
            DecoderCase(
                name,
                record["decoder"],
                resolved.adapter,
                record["mode"],
                resolved.parameters,
                descriptor.metadata_schema.names,
                resolved.preprocessing,
            )
        )
        native_sha256 = record["artifacts"].get("native.json")
        transport_dem = files.get("transport.dem") if native_sha256 is not None else None
        prepared[name] = PreparedCase(
            view,
            resolved,
            ResourceEstimate(**case["resources"]),
            native_artifacts=(
                (native_sha256, transport_dem.decode() if transport_dem is not None else None)
                if native_sha256 is not None
                else None
            ),
        )
        identities[name] = CaseIdentity(record["decoder_case_id"], record, files)
        descriptors[name] = descriptor
        layouts[name] = BatchLayout(sampling.num_observables, descriptor.metadata_schema)
    execution = replace(execution, cases=tuple(cases), prepared_cases=prepared)
    snapshot = {
        "schema_version": 4,
        "name": plan.name,
        "point": identity.point,
        "analysis": point["analysis"],
        "policy": policy.to_dict(),
        "lock_sha256": plan.sha256,
    }
    return PreparedDatasetPoint(
        execution, identity, descriptors, identities, layouts, matrix_resources, snapshot
    )
