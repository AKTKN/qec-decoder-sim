"""Prepare canonical sampling artifacts and independent decoder views."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

import stim

from .adapters import DecoderRequirements, decoder_requirements
from .config import MODES, PAPER_PROVIDER, CircuitSpec, DecoderCase, PhysicalPoint
from .dem import STRICT_DEM_OPTIONS, strict_dem
from .models import PreparedView
from .providers import CircuitArtifact, build_circuit
from .providers.stim_surface import z_only_view

_RAW_MODEL_RECIPE = {
    "stim": {**STRICT_DEM_OPTIONS, "decompose_errors": False},
    "variables": "ordered_flattened_raw_error_instructions.v1",
}
_PROJECTION_POLICY = "annotation_projection_preserve_repeats.v1"
_PAPER_PROJECTION_POLICY = "relay_filter_flatten_before_detector_projection.v1"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ViewSpec:
    mode: str

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"Unknown detector view {self.mode!r}")


@dataclass(frozen=True, slots=True)
class SamplingModel:
    raw_dem: str
    num_detectors: int
    num_observables: int
    model_hash: str


@dataclass(frozen=True, slots=True)
class PreparedPoint:
    """A canonical full-model sampler and the requested detector views."""

    artifact: CircuitArtifact
    sampling_model: SamplingModel
    views: Mapping[str, PreparedView]
    z_circuit: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "views", MappingProxyType(dict(self.views)))

    @property
    def point(self) -> CircuitSpec | PhysicalPoint:
        return self.artifact.spec

    @property
    def circuit(self) -> str:
        return self.artifact.circuit

    @property
    def sample_model_hash(self) -> str:
        return self.sampling_model.model_hash

    def __reduce__(self) -> tuple:
        return type(self), (self.artifact, self.sampling_model, dict(self.views), self.z_circuit)

    def artifact_text(self) -> dict[str, str]:
        artifacts = {"circuit.stim": self.circuit}
        if self.z_circuit is not None:
            artifacts["z_circuit.stim"] = self.z_circuit
        if isinstance(self.point, CircuitSpec):
            artifacts["sampling.raw.dem"] = self.sampling_model.raw_dem
            artifacts["circuit_metadata.json"] = json.dumps(
                {
                    **self.artifact.metadata(),
                    "preparation": {
                        "canonical_raw_sampling": _RAW_MODEL_RECIPE,
                        "view_projection": _PAPER_PROJECTION_POLICY
                        if self.point.provider == PAPER_PROVIDER
                        else _PROJECTION_POLICY,
                        "decomposed_views": sorted(
                            mode
                            for mode, view in self.views.items()
                            if view.decomposed_dem is not None
                        ),
                    },
                },
                sort_keys=True,
            )
        elif "xyz" not in self.views:
            artifacts["xyz.raw.dem"] = self.sampling_model.raw_dem
        for mode, view in self.views.items():
            if mode != "xyz" or isinstance(self.point, PhysicalPoint):
                artifacts[f"{mode}.raw.dem"] = view.raw_dem
            if view.decomposed_dem is not None:
                artifacts[f"{mode}.decomposed.dem"] = view.decomposed_dem
            artifacts[f"{mode}.detector_map.json"] = json.dumps(view.detector_map)
        return artifacts

    def artifact_hashes(self) -> dict[str, str]:
        return {name: _sha256(text) for name, text in self.artifact_text().items()}


def project_annotations(circuit: stim.Circuit, keep: Sequence[bool]) -> stim.Circuit:
    """Remove detector annotations while preserving gates, shifts, and repeats."""
    if len(keep) != circuit.num_detectors:
        raise ValueError("Detector projection mask must match the complete circuit width")
    result = stim.Circuit()
    cursor = 0
    for inst in circuit:
        if isinstance(inst, stim.CircuitRepeatBlock):
            body = inst.body_copy()
            width = body.num_detectors
            representative = tuple(keep[cursor : cursor + width])
            if width and any(
                tuple(keep[start : start + width]) != representative
                for start in range(cursor + width, cursor + width * inst.repeat_count, width)
            ):
                raise ValueError(
                    "Detector projection must repeat identically in every loop iteration"
                )
            result.append(
                stim.CircuitRepeatBlock(
                    inst.repeat_count, project_annotations(body, representative)
                )
            )
            cursor += width * inst.repeat_count
        elif inst.name != "DETECTOR":
            result.append(inst)
        else:
            if keep[cursor]:
                result.append(inst)
            cursor += 1
    return result


def _view(
    artifact: CircuitArtifact,
    mode: str,
    circuit: stim.Circuit,
    detector_map: tuple[int, ...],
    raw_dem: str,
    requirements: DecoderRequirements,
) -> PreparedView:
    if circuit.num_observables != len(artifact.observables) or circuit.num_detectors != len(
        detector_map
    ):
        raise ValueError(f"Detector view {mode} changed the declared dimensions")
    colored = all(
        len(record.coordinates) >= 4
        and record.color in ("red", "green", "blue")
        and record.coordinates[3]
        == ("red", "green", "blue").index(record.color) + (3 if record.basis == "Z" else 0)
        for record in (artifact.detectors[index] for index in detector_map)
    )
    if colored and detector_map:
        observed = circuit.get_detector_coordinates()
        colored = all(
            tuple(observed.get(local_id, ())) == artifact.detectors[full_id].coordinates
            for local_id, full_id in enumerate(detector_map)
        )
    if requirements.color_coordinates and (not detector_map or not colored):
        raise ValueError(f"View {mode} requires authoritative Chromobius basis/color coordinates")
    decomposed = None
    if requirements.decomposed:
        try:
            decomposed = str(strict_dem(circuit, decompose_errors=True))
        except ValueError as error:
            raise ValueError(
                f"Required strict decomposition failed for {artifact.spec.to_dict()}, view {mode}: {error}"
            ) from error
    identity = json.dumps(
        [
            "stim-dem-view/v1",
            mode,
            detector_map,
            _sha256(raw_dem),
            _sha256(decomposed) if decomposed is not None else None,
        ]
    )
    return PreparedView(
        mode,
        circuit.num_detectors,
        circuit.num_observables,
        detector_map,
        raw_dem,
        decomposed,
        _sha256(identity),
        color_coordinates=bool(detector_map) and colored,
    )


_RAW_ONLY = DecoderRequirements()


def prepare_circuit(
    artifact: CircuitArtifact,
    views: Sequence[ViewSpec] = (ViewSpec("xyz"),),
    requirements: DecoderRequirements | Mapping[str, DecoderRequirements] = _RAW_ONLY,
) -> PreparedPoint:
    """Build the canonical sampler and derive only the selected decoder views."""
    names = tuple(view.mode for view in views)
    if not names or len(set(names)) != len(names):
        raise ValueError("Requested detector views must be nonempty and unique")
    if isinstance(requirements, Mapping) and set(requirements) - set(names):
        raise ValueError("Decoder requirements refer to a view that was not requested")
    circuit = artifact.to_stim()
    raw = str(strict_dem(circuit, decompose_errors=False))
    material = ["stim-dem-sampling/v1", artifact.spec.id, _sha256(artifact.circuit), _sha256(raw)]
    surface = isinstance(artifact.spec, PhysicalPoint)
    if not surface:
        material.append(_sha256(json.dumps(artifact.metadata(), sort_keys=True)))
        material.append(_RAW_MODEL_RECIPE)
    sampling = SamplingModel(
        raw, circuit.num_detectors, circuit.num_observables, _sha256(json.dumps(material))
    )
    result = {}
    z_circuit = None
    for mode in names:
        required = (
            requirements.get(mode, DecoderRequirements())
            if isinstance(requirements, Mapping)
            else requirements
        )
        if mode == "xyz":
            view_circuit, detector_map, view_raw = circuit, tuple(range(circuit.num_detectors)), raw
        else:
            bases = tuple(record.basis for record in artifact.detectors)
            if surface:
                # Preserve the accepted v1 surface annotation/loop representation.
                view_circuit, detector_map = z_only_view(circuit, bases)
            else:
                keep = tuple(basis == "Z" for basis in bases)
                projection_source = (
                    circuit.flattened() if artifact.spec.provider == PAPER_PROVIDER else circuit
                )
                view_circuit = project_annotations(projection_source, keep)
                detector_map = tuple(index for index, retained in enumerate(keep) if retained)
            view_raw = str(strict_dem(view_circuit, decompose_errors=False))
            z_circuit = str(view_circuit)
        result[mode] = _view(artifact, mode, view_circuit, detector_map, view_raw, required)
    return PreparedPoint(artifact, sampling, result, z_circuit)


def prepare_point(
    point: CircuitSpec | PhysicalPoint, cases: Sequence[DecoderCase] | None = None
) -> PreparedPoint:
    """Prepare selected evaluation cases or the original surface convenience views."""
    if cases is None:
        required = DecoderRequirements(decomposed=isinstance(point, PhysicalPoint))
        return prepare_circuit(
            build_circuit(point), tuple(ViewSpec(mode) for mode in MODES), required
        )
    requirements = {}
    for case in cases:
        previous = requirements.get(case.mode, DecoderRequirements())
        current = decoder_requirements(case)
        requirements[case.mode] = DecoderRequirements(
            previous.decomposed or current.decomposed,
            previous.color_coordinates or current.color_coordinates,
        )
    return prepare_circuit(
        build_circuit(point), tuple(ViewSpec(mode) for mode in requirements), requirements
    )
