"""Bridge verified catalog circuit and DEM bundles into simulator inputs."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..inputs._models import (
    CHROMOBIUS_COORDINATES,
    PreparedCircuitInput,
    PreparedDemInput,
    PreparedInput,
    SourceSpec,
    _digest,
)
from ..inputs._portable import _artifact_path

_CLORCO_COORDINATE_SOURCE = "c407dd3c8cbac1ace62dcf39d42b7df364461673"
_CLORCO_COORDINATE_SEMANTICS = "Source flow coordinate 3 encodes color plus basis: 0..2=X, 3..5=Z; listed in detector ID order."
_LEE_TRI_OPTIMAL_COORDINATE_SOURCE = "0eb35935c1e5ff30ba3db9def30a9d35bca2f16d"
_COLORS = ("red", "green", "blue")


def _record(metadata: dict, model) -> dict:
    identity, provenance, structure, code, experiment, parameters = (
        metadata[name]
        for name in ("identity", "provenance", "structure", "code", "experiment", "parameters")
    )
    lee_tri_optimal_coordinates = (
        identity["recipe_id"] == "color/666/color-code-stim-tri-optimal"
        and identity["source_id"] == "color_code_stim"
        and provenance["provider_id"] == "color_code_stim_tri_optimal"
        and provenance["source"].get("revision") == _LEE_TRI_OPTIMAL_COORDINATE_SOURCE
        and structure.get("detector_coordinate_convention") == CHROMOBIUS_COORDINATES
    )
    convention = None
    if (
        identity["source_id"] == "clorco"
        and provenance["provider_id"] == "clorco"
        and provenance["source"].get("revision") == _CLORCO_COORDINATE_SOURCE
        and structure.get("detector_semantics") == _CLORCO_COORDINATE_SEMANTICS
    ) or lee_tri_optimal_coordinates:
        convention = CHROMOBIUS_COORDINATES
    coordinates = model.get_detector_coordinates()
    bases = structure["detector_bases"]
    labels = structure["observable_labels"]
    if bases is not None and len(bases) != model.num_detectors:
        raise ValueError("Catalog detector classifications do not match its payload")
    if labels is not None and len(labels) != model.num_observables:
        raise ValueError("Catalog observable labels do not match its payload")
    detectors = []
    for index in range(model.num_detectors):
        coords = coordinates.get(index, ())
        basis = bases[index] if bases is not None else None
        color = None
        if convention is not None:
            offset = 0 if basis == "X" else 3
            if (
                basis not in ("X", "Z")
                or len(coords) < 4
                or (lee_tri_optimal_coordinates and len(coords) != 4)
                or coords[3] not in range(offset, offset + 3)
            ):
                raise ValueError("Catalog detector contradicts declared Chromobius coordinates")
            color = _COLORS[int(coords[3]) % 3]
        detectors.append(
            {"detector_id": index, "basis": basis, "coordinates": coords, "color": color}
        )
    return {
        "source_kind": "catalog",
        "provider": provenance["provider_id"],
        "provider_version": provenance["provider_version"],
        "recipe": identity["recipe_id"],
        "parameters": parameters,
        "provenance": provenance,
        "catalog_metadata": metadata,
        "construction": code.get("construction_id"),
        "n": code.get("n"),
        "code_k": code.get("k"),
        "distance": parameters.get("distance", code.get("d")),
        "rounds": experiment.get("rounds"),
        "round_unit": experiment.get("round_unit"),
        "p": parameters.get("p", metadata["noise"].get("p")),
        "memory_basis": experiment.get("memory_basis"),
        "noise_profile": metadata["noise"].get("id"),
        "detector_coordinate_convention": convention,
        "detectors": detectors,
        "observables": [
            {"observable_id": i, "label": labels[i] if labels is not None else None}
            for i in range(model.num_observables)
        ],
    }


def prepare_catalog_source(
    spec: SourceSpec, *, offline: bool = False, cache_dir: str | Path | None = None
) -> PreparedInput:
    """Resolve a named recipe or verify the original bytes of a catalog lock."""
    try:
        from qec_benchmark_catalog import Catalog, DemBundle
    except ModuleNotFoundError as error:
        raise RuntimeError(
            f"Catalog sources require qec-benchmark-catalog and its dependencies: {error.name}"
        ) from error

    catalog = Catalog.open(
        spec.snapshot, offline=offline or spec.kind == "portable_bundle", cache_dir=cache_dir
    )

    def load(lock_path: Path) -> PreparedInput:
        lock_bytes = lock_path.read_bytes()
        if spec.lock_sha256 is not None and _digest(lock_bytes) != spec.lock_sha256:
            raise ValueError(f"Catalog lock SHA-256 mismatch: {lock_path}")
        bundle = catalog.load_lock(lock_path)
        if lock_path.read_bytes() != lock_bytes:
            raise ValueError(f"Catalog lock changed during preparation: {lock_path}")
        is_dem = isinstance(bundle, DemBundle)
        model = bundle.dem if is_dem else bundle.circuit
        variant = PreparedDemInput if is_dem else PreparedCircuitInput
        metadata = bundle.metadata.to_dict()
        payload_name = bundle.lock["dem_file" if is_dem else "circuit_file"]
        metadata_name = bundle.lock["metadata_file"]
        assets = {"catalog/lock.json": lock_bytes}
        if bundle.source_bytes is not None:
            assets["catalog/source.dem" if is_dem else "catalog/source.stim"] = bundle.source_bytes
        payload_file = f"catalog/{payload_name}"
        metadata_file = f"catalog/{metadata_name}"
        if payload_file == metadata_file or assets.keys() & {payload_file, metadata_file}:
            raise ValueError(f"Conflicting artifact paths in catalog lock: {lock_path}")
        for name, digest in (
            (payload_name, bundle.lock["dem_sha256" if is_dem else "circuit_sha256"]),
            (metadata_name, bundle.lock["metadata_sha256"]),
        ):
            data = _artifact_path(lock_path.parent, name).read_bytes()
            if _digest(data) != digest:
                raise ValueError(f"Catalog artifact changed during preparation: {name}")
            assets[f"catalog/{name}"] = data
        # Source identity is based on payload and scientific metadata. The exact
        # catalog lock and its file inventory remain archived as provenance.
        if json.loads(assets[metadata_file]) != metadata:
            raise ValueError(f"Catalog artifact metadata differs from verified bundle: {lock_path}")
        return variant(
            assets.pop(payload_file),
            record=_record(metadata, model),
            _payload_file=payload_file,
            _assets=tuple(assets.items()),
        )

    if spec.kind == "portable_bundle":
        return load(spec.lock)
    request = catalog.resolve(spec.recipe, **spec.parameters)
    bundle = catalog.materialize(request)
    with TemporaryDirectory(prefix="qec-prepared-catalog-") as directory:
        return load(bundle.export(directory))
