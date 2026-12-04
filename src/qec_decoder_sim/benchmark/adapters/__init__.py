"""Construct benchmark decoders from importable factories."""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from ...dem_manager import DemMatrixModel, DemMatrixSpec, build_dem_matrices
from ..config import (
    CHROMOBIUS_STOCK,
    MATRIX_RELAY,
    PAPER_RELAY,
    RELAY_ADAPTERS,
    RELAY_METADATA,
    DecoderCase,
    _digest,
    _freeze,
    _paper_relay,
    _validate_matrix_relay_preprocessing,
)
from ..models import (
    Decoder,
    DecoderDescriptor,
    DecoderFactory,
    PreparedView,
    _matrix_correction_weight,
)

_BUILTINS = {
    "pymatching": "qec_decoder_sim.benchmark.adapters.pymatching:create_pymatching",
    "relay_bp": "qec_decoder_sim.benchmark.adapters.relay:create_relay",
    MATRIX_RELAY: "qec_decoder_sim.benchmark.adapters.relay_matrix:create_relay_matrix",
    "chromobius": "qec_decoder_sim.benchmark.adapters.chromobius:create_chromobius",
    CHROMOBIUS_STOCK: "qec_decoder_sim.benchmark.adapters.chromobius_stock:create_chromobius_stock",
    PAPER_RELAY: "qec_decoder_sim.benchmark.adapters.paper_relay:create_paper_relay",
}


@dataclass(frozen=True, slots=True)
class DecoderRequirements:
    decomposed: bool = False
    color_coordinates: bool = False
    matrix_input: bool = False

    def __post_init__(self) -> None:
        if type(self.matrix_input) is not bool:
            raise TypeError("matrix_input must be a boolean")

    def __setstate__(self, state: list) -> None:
        self.__init__(*state)


@dataclass(frozen=True, slots=True)
class DecoderSpec:
    """Resolved adapter parameters and optional independent DEM preprocessing."""

    adapter: str
    parameters: Mapping[str, object] = field(default_factory=dict)
    metadata: tuple[str, ...] | None = None
    preprocessing: DemMatrixSpec | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.adapter, str) or not self.adapter:
            raise ValueError("Decoder adapter must be a nonempty name")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Decoder parameters must be a mapping")
        object.__setattr__(self, "parameters", _freeze(self.parameters, "decoder parameters"))
        if self.metadata is not None:
            object.__setattr__(self, "metadata", tuple(self.metadata))
        if self.preprocessing is not None and not isinstance(self.preprocessing, DemMatrixSpec):
            raise TypeError("preprocessing must be a DemMatrixSpec")

    def __setstate__(self, state: list) -> None:
        self.__init__(*state)


_REQUIREMENTS = {
    "pymatching": DecoderRequirements(decomposed=True),
    "relay_bp": DecoderRequirements(),
    MATRIX_RELAY: DecoderRequirements(matrix_input=True),
    "chromobius": DecoderRequirements(color_coordinates=True),
    CHROMOBIUS_STOCK: DecoderRequirements(color_coordinates=True),
}


def resolve_factory(adapter: str) -> DecoderFactory:
    module_name, separator, name = _BUILTINS.get(adapter, adapter).partition(":")
    if not (module_name and separator and name):
        raise ValueError(
            f"Unknown decoder adapter {adapter!r}; expected a builtin or module:factory"
        )
    module = importlib.import_module(module_name)
    factory = getattr(module, name, None)
    if not callable(factory):
        raise TypeError(f"Decoder factory {adapter!r} does not resolve to a callable")
    return factory


def decoder_requirements(spec: DecoderSpec | DecoderCase) -> DecoderRequirements:
    """Describe required model derivatives before compiling a decoder."""
    if spec.adapter == MATRIX_RELAY:
        _validate_matrix_relay_preprocessing(spec.preprocessing)
    if spec.adapter == PAPER_RELAY:
        params = _paper_relay(spec.parameters, PAPER_RELAY)
        provided = DecoderRequirements(decomposed=params["input_dem"] == "decomposed")
    elif spec.adapter in _REQUIREMENTS:
        provided = _REQUIREMENTS[spec.adapter]
    else:
        # Existing external factories receive both artifacts by default.
        provided = getattr(
            resolve_factory(spec.adapter), "requirements", DecoderRequirements(decomposed=True)
        )
    if not isinstance(provided, DecoderRequirements):
        raise TypeError(f"Invalid preparation requirements from {spec.adapter!r}")
    if spec.preprocessing is not None:
        if not provided.matrix_input:
            raise ValueError(f"{spec.adapter} does not support matrix preprocessing")
        if spec.preprocessing.input_dem == "decomposed":
            return replace(provided, decomposed=True)
    return provided


_MatrixCache = dict[tuple[str, DemMatrixSpec], DemMatrixModel]


def _with_matrix_model(
    view: PreparedView, preprocessing: DemMatrixSpec | None, *, cache: _MatrixCache | None = None
) -> PreparedView:
    """Attach the requested representation using a cache scoped to one prepared point."""
    if preprocessing is None:
        return view if view.matrix_model is None else replace(view, matrix_model=None)
    if view.matrix_model is not None:
        if view.matrix_model.spec != preprocessing:
            raise ValueError("Prepared view matrix_model does not match the preprocessing spec")
        return view
    key = (view.mode, preprocessing)
    model = cache.get(key) if cache is not None else None
    if model is None:
        selected = view.raw_dem if preprocessing.input_dem == "raw" else view.decomposed_dem
        if selected is None:
            raise ValueError(
                f"Matrix preprocessing requires a strict decomposed DEM for {view.mode}"
            )
        model = build_dem_matrices(selected, spec=preprocessing, detector_map=view.detector_map)
        if cache is not None:
            cache[key] = model
    return replace(view, matrix_model=model)


def _check_matrix_decoder(
    adapter: str, decoder: Decoder, descriptor: DecoderDescriptor, model: DemMatrixModel
) -> None:
    if descriptor.correction_weight != _matrix_correction_weight(model.model_hash):
        raise ValueError(f"{adapter} correction_weight does not describe the prepared matrix model")
    if descriptor.dem_kind != model.spec.input_dem:
        raise ValueError(f"{adapter} dem_kind does not match the prepared matrix input DEM")
    artifact = getattr(decoder, "weight_artifact", None)
    if artifact is not None and _digest(artifact) != model.model_hash:
        raise ValueError(f"{adapter} weight_artifact does not match the prepared matrix manifest")


def compile_decoder(spec: DecoderSpec, view: PreparedView) -> Decoder:
    """Compile a reusable decoder against a fixed view without access to truth."""
    requirements = decoder_requirements(spec)
    if requirements.decomposed and view.decomposed_dem is None:
        raise ValueError(f"{spec.adapter} requires a strict decomposed DEM for view {view.mode}")
    if requirements.color_coordinates and not view.color_coordinates:
        raise ValueError(f"{spec.adapter} requires basis/color coordinates in view {view.mode}")
    view = _with_matrix_model(view, spec.preprocessing)
    decoder = resolve_factory(spec.adapter)(view, spec.parameters)
    descriptor = getattr(decoder, "descriptor", None)
    if not isinstance(descriptor, DecoderDescriptor) or not callable(
        getattr(decoder, "decode_batch", None)
    ):
        raise TypeError(f"Decoder {spec.adapter} must supply a DecoderDescriptor and decode_batch")
    if view.matrix_model is not None:
        _check_matrix_decoder(spec.adapter, decoder, descriptor, view.matrix_model)
    requested = spec.metadata
    if requested is None and spec.adapter in _BUILTINS:
        requested = RELAY_METADATA if spec.adapter in RELAY_ADAPTERS else ()
    if requested is not None and set(descriptor.metadata_schema.names) != set(requested):
        raise ValueError(
            f"Decoder {spec.adapter} requested metadata {requested}, "
            f"but the factory declares {descriptor.metadata_schema.names}"
        )
    return decoder


def create_decoder(case: DecoderCase, view: PreparedView) -> Decoder:
    """Build one evaluation case against its selected view."""
    if case.mode != view.mode:
        raise ValueError(f"Decoder case {case.id} requires view {case.mode}, found {view.mode}")
    return compile_decoder(
        DecoderSpec(case.adapter, case.parameters, case.metadata, case.preprocessing), view
    )
