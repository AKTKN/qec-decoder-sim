"""Adapt established simulator providers to immutable source snapshots."""

from pathlib import Path

from ._models import CHROMOBIUS_COORDINATES, PreparedCircuitInput, SourceSpec


def prepare_builtin(spec: SourceSpec) -> PreparedCircuitInput:
    from ..benchmark.config import (
        COLOR_PROVIDER,
        GENERATOR,
        NOISE_KNOBS,
        PAPER_PROVIDER,
        CircuitSpec,
        PhysicalPoint,
        _int,
        _mapping,
        _probability,
    )
    from ..benchmark.providers import build_circuit

    parameters = spec.parameters
    if spec.provider == GENERATOR:
        if spec.provider_version != 1:
            raise ValueError(f"Unsupported surface provider_version {spec.provider_version}")
        parameters = _mapping(
            parameters, "surface parameters", required=("distance", "rounds", "p", "noise")
        )
        distance = _int(parameters["distance"], "distance", low=3)
        if distance % 2 == 0:
            raise ValueError("Surface distance must be odd")
        rounds = _int(parameters["rounds"], "rounds")
        p = _probability(parameters["p"], "p")
        noise = _mapping(parameters["noise"], "noise", required=NOISE_KNOBS)
        point = PhysicalPoint(
            distance,
            p,
            rounds,
            {
                key: p if value == "p" else _probability(value, f"noise.{key}")
                for key, value in noise.items()
            },
        )
        labels = {
            "construction": "rotated_memory_z",
            "n": distance**2,
            "code_k": 1,
            "memory_basis": "Z",
            "noise_profile": None,
            "parameters": point.to_dict(),
        }
    else:
        artifact_path = None
        if spec.provider == PAPER_PROVIDER:
            relative = parameters.pop("artifact_path", None)
            if not isinstance(relative, str) or not relative:
                raise ValueError("A Relay paper input needs its pinned artifact_path")
            artifact_path = Path(relative).resolve()
        point = CircuitSpec(spec.provider, parameters, spec.provider_version, artifact_path)
        labels = {
            "construction": point.construction,
            "n": point.n,
            "code_k": point.k,
            "memory_basis": point.parameters["memory_basis"],
            "noise_profile": point.parameters["noise_profile"],
            "parameters": point.to_dict()["parameters"],
        }

    artifact = build_circuit(point)
    metadata = artifact.metadata()
    record = {
        **labels,
        "source_kind": "builtin",
        "provider": spec.provider,
        "provider_version": spec.provider_version,
        "distance": point.distance,
        "rounds": point.rounds,
        "p": point.p,
        "provenance": metadata["provenance"],
        "detectors": metadata["detectors"],
        "observables": [
            {
                "observable_id": item["observable_id"],
                "basis": item["basis"],
                "label": item["logical_id"],
                "support": item["support"],
            }
            for item in metadata["observables"]
        ],
        "builtin_point": point.to_dict(),
        "builtin_metadata": metadata,
    }
    if spec.provider == COLOR_PROVIDER:
        record["detector_coordinate_convention"] = CHROMOBIUS_COORDINATES
    return PreparedCircuitInput(artifact.circuit.encode("utf-8"), record=record)
