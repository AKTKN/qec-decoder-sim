"""Shared compiler checks and storage-independent decoder wrappers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from ..decoder_api import (
    DecoderBatch,
    DecoderDescriptor,
    DecoderDescriptorV2,
    MetadataSchema,
    PreparedView,
    matrix_correction_weight,
    validate_detector_batch,
)
from ..decoder_api._parameters import _digest
from ..dem_manager import DemMatrixModel, DemMatrixSpec, build_dem_matrices
from ._specs import DecoderRequirements, ResolvedDecoderSpec

_MatrixCache = dict[tuple[str, tuple[int, ...], DemMatrixSpec], DemMatrixModel]


def with_matrix_model(
    view: PreparedView,
    preprocessing: DemMatrixSpec | None,
    *,
    cache: _MatrixCache | None = None,
    build: Callable = build_dem_matrices,
) -> PreparedView:
    """Use the exact existing model when supplied or build it once for the point."""
    if preprocessing is None:
        return view if view.matrix_model is None else replace(view, matrix_model=None)
    if view.matrix_model is not None:
        if view.matrix_model.spec != preprocessing:
            raise ValueError("Prepared view matrix_model does not match the preprocessing spec")
        return view
    selected = view.raw_dem if preprocessing.input_dem == "raw" else view.decomposed_dem
    if selected is None:
        raise ValueError(f"Matrix preprocessing requires a strict decomposed DEM for {view.mode}")
    key = (selected, view.detector_map, preprocessing)
    model = cache.get(key) if cache is not None else None
    if model is None:
        model = build(selected, spec=preprocessing, detector_map=view.detector_map)
        if cache is not None:
            cache[key] = model
    return replace(view, matrix_model=model)


def validate_view(adapter: str, view: PreparedView, requirements: DecoderRequirements) -> None:
    if not isinstance(view, PreparedView):
        raise TypeError("view must be a PreparedView")
    if requirements.decomposed and view.decomposed_dem is None:
        raise ValueError(f"{adapter} requires a strict decomposed DEM for view {view.mode}")
    if requirements.color_coordinates and not view.color_coordinates:
        raise ValueError(f"{adapter} requires basis/color coordinates in view {view.mode}")


def validate_compiled(adapter: str, decoder, view: PreparedView) -> DecoderDescriptor:
    descriptor = getattr(decoder, "descriptor", None)
    if not isinstance(descriptor, DecoderDescriptor) or not callable(
        getattr(decoder, "decode_batch", None)
    ):
        raise TypeError(f"Decoder {adapter} must supply a DecoderDescriptor and decode_batch")
    model = view.matrix_model
    if model is not None:
        if descriptor.correction_weight != matrix_correction_weight(model.model_hash):
            raise ValueError(
                f"{adapter} correction_weight does not describe the prepared matrix model"
            )
        if descriptor.dem_kind != model.spec.input_dem:
            raise ValueError(f"{adapter} dem_kind does not match the prepared matrix input DEM")
        artifact = getattr(decoder, "weight_artifact", None)
        if artifact is not None and _digest(artifact) != model.model_hash:
            raise ValueError(
                f"{adapter} weight_artifact does not match the prepared matrix manifest"
            )
    return descriptor


class SelectedDecoder:
    """A legacy protocol decoder with explicit bounds on selected result columns."""

    def __init__(
        self,
        decoder,
        descriptor: DecoderDescriptor,
        view: PreparedView,
        resolved: ResolvedDecoderSpec,
    ) -> None:
        self._decoder = decoder
        self._native_descriptor = descriptor
        self._view = view
        self._resolved = resolved
        fields = {item.name: item for item in descriptor.metadata_schema.fields}
        names = resolved.metadata if resolved.metadata is not None else tuple(fields)
        unknown = set(names) - fields.keys()
        if unknown:
            raise ValueError(f"Decoder {resolved.adapter} does not supply {sorted(unknown)}")
        self.descriptor = replace(
            descriptor,
            metadata_schema=MetadataSchema(
                tuple(fields[name] for name in names),
                descriptor.metadata_schema.version,
            ),
        )

    @property
    def weight_artifact(self):
        return getattr(self._decoder, "weight_artifact", None)

    def working_memory_bytes(self) -> int | None:
        """Return native owned workspace bytes when the engine reports them."""
        telemetry = getattr(self._decoder, "working_memory_bytes", None)
        return telemetry() if telemetry is not None else None

    def _select(self, output: DecoderBatch, count: int) -> DecoderBatch:
        if not isinstance(output, DecoderBatch):
            raise TypeError(f"Decoder {self._resolved.adapter} must return a DecoderBatch")
        output.validate(
            self._native_descriptor.metadata_schema,
            num_observables=self._view.num_observables,
            count=count,
        )
        names = self.descriptor.metadata_schema.names
        if set(names) == output.metadata.keys():
            return output
        return DecoderBatch(
            output.estimated_obs_value,
            output.correction_weight,
            {name: output.metadata[name] for name in names},
        )

    def decode_batch(self, detectors) -> DecoderBatch:
        bits = validate_detector_batch(detectors, self._view.num_detectors)
        return self._select(self._decoder.decode_batch(bits), len(bits))


class ContextDecoder(SelectedDecoder):
    """Protocol 2 wrapper for built-ins and external context-aware compilers."""

    def __init__(
        self, decoder, descriptor, view, resolved, *, legacy_call=False, roles=(), units=()
    ) -> None:
        if isinstance(descriptor, DecoderDescriptorV2):
            roles = descriptor.metadata_roles
            units = descriptor.iteration_units
        elif not legacy_call:
            raise TypeError(f"Decoder {resolved.adapter} must supply DecoderDescriptorV2")
        native_descriptor = descriptor
        if isinstance(descriptor, DecoderDescriptorV2):
            descriptor = DecoderDescriptor(
                descriptor.correction_weight,
                descriptor.metadata_schema,
                descriptor.dem_kind,
                descriptor.batch_invariant,
            )
        super().__init__(decoder, descriptor, view, resolved)
        self._native_descriptor = native_descriptor
        self._legacy_call = legacy_call
        chosen = self.descriptor.metadata_schema
        fields = tuple(
            replace(item, unit=dict(units).get(item.name, item.unit)) for item in chosen.fields
        )
        self.descriptor = DecoderDescriptorV2(
            descriptor.correction_weight,
            MetadataSchema(fields, chosen.version),
            descriptor.dem_kind,
            descriptor.batch_invariant,
            metadata_roles=tuple((role, name) for role, name in roles if name in chosen.names),
            iteration_units=tuple((name, unit) for name, unit in units if name in chosen.names),
        )

    def decode_batch(self, detectors, context) -> DecoderBatch:
        if context is None:
            raise ValueError("protocol 2 requires a DecodeContext")
        bits = validate_detector_batch(detectors, self._view.num_detectors, context=context)
        if context.randomness != self._resolved.randomness or (
            self._resolved.sample_set_id is not None
            and context.sample_set_id != self._resolved.sample_set_id
        ):
            raise ValueError("DecodeContext does not match the resolved sampling or RNG identity")
        output = (
            self._decoder.decode_batch(bits)
            if self._legacy_call
            else self._decoder.decode_batch(bits, context)
        )
        return self._select(output, len(bits))
