"""Derive model views while keeping the full physical sampler independent."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from numbers import Integral

import stim

from ..benchmark.config import GENERATOR, PAPER_PROVIDER
from ..benchmark.dem import strict_dem
from ..benchmark.models import PreparedView
from ..benchmark.prepare import _RAW_MODEL_RECIPE, SamplingModel, project_annotations
from ..benchmark.providers.stim_surface import z_only_view
from ..dem_manager import DemMatrixSpec, build_dem_matrices
from ..dem_manager.mechanisms import _flattened_events
from ._models import CHROMOBIUS_COORDINATES, PreparedCircuitInput, PreparedInput, _digest, _json

_COLORS = ("red", "green", "blue")


def _model_hash(source: PreparedInput, raw_dem: str) -> str:
    record = source.record
    payload_hash = record["payload_sha256"]
    raw_hash = _digest(raw_dem.encode())
    if record.get("source_kind") == "builtin":
        # Preserve the existing builtin physical sampler and its seeded stream.
        point = record["builtin_point"]
        values = ["stim-dem-sampling/v1", _digest(_json(point)), payload_hash, raw_hash]
        if record["provider"] != GENERATOR:
            metadata = json.dumps(record["builtin_metadata"], sort_keys=True).encode()
            values.extend((_digest(metadata), _RAW_MODEL_RECIPE))
        return _digest(json.dumps(values).encode())
    transform = _RAW_MODEL_RECIPE if source.input_kind == "circuit" else "delivered-dem/v1"
    return _digest(_json(["source-dem-sampling/v1", source.source_id, raw_hash, transform]))


def prepare_input(source: PreparedInput) -> SamplingModel:
    """Use strict circuit conversion or the exact delivered DEM for sampling."""
    if isinstance(source, PreparedCircuitInput):
        raw_dem = str(strict_dem(source.to_stim(), decompose_errors=False))
    else:
        raw_dem = source.payload.decode("utf-8")
    return SamplingModel(
        raw_dem, source.num_detectors, source.num_observables, _model_hash(source, raw_dem)
    )


def _detector_map(
    source: PreparedInput, mode: str, requested: Iterable[int] | None
) -> tuple[int, ...]:
    if mode not in ("xyz", "z_only", "explicit"):
        raise ValueError(f"Unknown detector view {mode!r}")
    count = source.num_detectors
    if requested is not None:
        if not isinstance(requested, Iterable) or isinstance(
            requested, (str, bytes, Mapping, AbstractSet)
        ):
            raise TypeError("detector_map must be an ordered iterable of detector IDs")
        items = tuple(requested)
        if any(
            isinstance(i, bool) or not isinstance(i, Integral) or not 0 <= i < count for i in items
        ):
            raise ValueError("detector_map contains an invalid full detector ID")
        mapping = tuple(int(i) for i in items)
        if len(set(mapping)) != len(mapping):
            raise ValueError("detector_map IDs must be unique")
        if mode == "xyz" and mapping != tuple(range(count)):
            raise ValueError("The full detector view requires all detectors in source order")
        if mode == "z_only":
            selected = set(mapping)
            if any(
                item.basis is not None and (item.basis == "Z") != (item.detector_id in selected)
                for item in source.detector_annotations
            ):
                raise ValueError("The explicit map contradicts an established detector basis")
        return mapping
    if mode == "xyz":
        return tuple(range(count))
    if mode == "explicit":
        raise ValueError("An explicit detector view requires a detector_map")
    if any(item.basis is None for item in source.detector_annotations):
        raise ValueError("z_only requires complete detector basis annotations or an explicit map")
    return tuple(item.detector_id for item in source.detector_annotations if item.basis == "Z")


def _project_delivered_dem(dem: stim.DetectorErrorModel, mapping: tuple[int, ...]) -> str:
    """Normalize whole Bernoulli events, preserving a column for every source event."""
    result = stim.DetectorErrorModel()
    inverse = {full: local for local, full in enumerate(mapping)}
    for prior, detectors, observables in _flattened_events(dem, allow_separators=True):
        targets = [
            stim.target_relative_detector_id(index)
            for index in sorted(inverse[detector] for detector in detectors if detector in inverse)
        ]
        targets.extend(stim.target_logical_observable_id(index) for index in sorted(observables))
        result.append(stim.DemInstruction("error", [prior], targets))
    coordinates = dem.get_detector_coordinates(mapping)
    for local, full in enumerate(mapping):
        result.append("detector", coordinates[full], [stim.target_relative_detector_id(local)])
    if dem.num_observables:
        result.append(
            "logical_observable", [], [stim.target_logical_observable_id(dem.num_observables - 1)]
        )
    return str(result)


def _permute_dem(dem: stim.DetectorErrorModel, inverse: dict[int, int]) -> stim.DetectorErrorModel:
    """Reorder detector labels in a projected circuit DEM, keeping its separators."""
    result = stim.DetectorErrorModel()
    for instruction in dem.flattened():
        targets = [
            stim.target_relative_detector_id(inverse[target.val])
            if target.is_relative_detector_id()
            else target
            for target in instruction.targets_copy()
        ]
        result.append(
            stim.DemInstruction(
                instruction.type, instruction.args_copy(), targets, tag=instruction.tag
            )
        )
    if inverse and result.num_detectors < len(inverse):
        result.append("detector", [], [stim.target_relative_detector_id(len(inverse) - 1)])
    return result


def _project_circuit(
    source: PreparedCircuitInput,
    sampling_model: SamplingModel,
    mapping: tuple[int, ...],
    *,
    decomposed: bool,
    legacy_projection: bool,
) -> tuple[str, str | None, dict]:
    circuit = source.to_stim()
    canonical = tuple(sorted(mapping))
    full = len(mapping) == source.num_detectors
    if not full:
        provider = source.record.get("provider")
        if legacy_projection and provider == GENERATOR:
            circuit, _ = z_only_view(
                circuit, tuple(item.basis for item in source.detector_annotations)
            )
        else:
            selected = set(mapping)
            keep = tuple(index in selected for index in range(source.num_detectors))
            if legacy_projection and provider == PAPER_PROVIDER:
                circuit = circuit.flattened()
            try:
                circuit = project_annotations(circuit, keep)
            except ValueError:
                if legacy_projection:
                    raise
                # A repeat may contain detector selections that vary by iteration.
                circuit = project_annotations(circuit.flattened(), keep)
    raw_dem = sampling_model.raw_dem if full else str(strict_dem(circuit, decompose_errors=False))
    decomposed_dem = str(strict_dem(circuit, decompose_errors=True)) if decomposed else None
    coordinates = circuit.get_detector_coordinates()
    if mapping != canonical:
        forward = dict(zip(mapping, range(len(mapping))))
        inverse = {local: forward[original] for local, original in enumerate(canonical)}
        raw_dem = str(_permute_dem(stim.DetectorErrorModel(raw_dem), inverse))
        if decomposed_dem is not None:
            decomposed_dem = str(_permute_dem(stim.DetectorErrorModel(decomposed_dem), inverse))
        coordinates = {inverse[index]: value for index, value in coordinates.items()}
    return raw_dem, decomposed_dem, coordinates


def _has_color(source: PreparedInput, mapping: tuple[int, ...], coordinates: dict) -> bool:
    if not mapping or source.record.get("detector_coordinate_convention") != CHROMOBIUS_COORDINATES:
        return False
    for local, full in enumerate(mapping):
        row = source.detector_annotations[full]
        actual = coordinates.get(local, ())
        if (
            tuple(actual) != row.coordinates
            or len(actual) < 4
            or row.basis not in ("X", "Z")
            or row.color not in _COLORS
            or actual[3] != _COLORS.index(row.color) + (3 if row.basis == "Z" else 0)
        ):
            return False
    return True


def prepare_view(
    source: PreparedInput,
    mode: str,
    *,
    decomposed: bool = False,
    color_coordinates: bool = False,
    preprocessing: DemMatrixSpec | None = None,
    sampling_model: SamplingModel | None = None,
    detector_map: Iterable[int] | None = None,
    preserve_full_dem: bool = False,
) -> PreparedView:
    """Project decoder inputs while retaining the full sampled physical model."""
    mode = "xyz" if mode == "full" else mode
    mapping = _detector_map(source, mode, detector_map)
    if preprocessing is not None and not isinstance(preprocessing, DemMatrixSpec):
        raise TypeError("preprocessing must be a DemMatrixSpec")
    needs_decomposition = decomposed or (
        preprocessing is not None and preprocessing.input_dem == "decomposed"
    )
    if sampling_model is None:
        sampling_model = prepare_input(source)
    elif (
        sampling_model.num_detectors != source.num_detectors
        or sampling_model.num_observables != source.num_observables
        or sampling_model.model_hash != _model_hash(source, sampling_model.raw_dem)
    ):
        raise ValueError("Sampling model identity does not match the prepared source")
    legacy_projection = source.record.get("source_kind") == "builtin" and detector_map is None
    if isinstance(source, PreparedCircuitInput):
        raw_dem, decomposed_dem, coordinates = _project_circuit(
            source,
            sampling_model,
            mapping,
            decomposed=needs_decomposition,
            legacy_projection=legacy_projection,
        )
        transform = "stim-dem-view/v1" if legacy_projection else "stim-circuit-dem-view/v2"
        colored = _has_color(source, mapping, coordinates)
    else:
        if needs_decomposition:
            raise ValueError("Circuit-to-DEM decomposition requires a circuit source")
        if preserve_full_dem and mapping == tuple(range(source.num_detectors)):
            raw_dem = sampling_model.raw_dem
            transform = "delivered-dem-view/v1"
        else:
            raw_dem = _project_delivered_dem(source.to_stim(), mapping)
            transform = "whole-event-dem-projection/v1"
        decomposed_dem = None
        colored = False
    if color_coordinates and not colored:
        raise ValueError(f"View {mode} requires authoritative Chromobius basis/color coordinates")
    identity = json.dumps(
        [
            transform,
            mode,
            mapping,
            _digest(raw_dem.encode()),
            _digest(decomposed_dem.encode()) if decomposed_dem is not None else None,
        ]
    )
    view = PreparedView(
        mode,
        len(mapping),
        source.num_observables,
        mapping,
        raw_dem,
        decomposed_dem,
        _digest(identity.encode()),
        color_coordinates=colored,
    )
    if preprocessing is None:
        return view
    matrix_dem = raw_dem if preprocessing.input_dem == "raw" else decomposed_dem
    return replace(
        view, matrix_model=build_dem_matrices(matrix_dem, spec=preprocessing, detector_map=mapping)
    )
