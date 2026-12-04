"""Construct benchmark decoders from importable factories."""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from ..config import (
    CHROMOBIUS_STOCK,
    PAPER_RELAY,
    RELAY_METADATA,
    DecoderCase,
    _freeze,
    _paper_relay,
)
from ..models import Decoder, DecoderDescriptor, DecoderFactory, PreparedView

_BUILTINS = {
    "pymatching": "qec_decoder_sim.benchmark.adapters.pymatching:create_pymatching",
    "relay_bp": "qec_decoder_sim.benchmark.adapters.relay:create_relay",
    "chromobius": "qec_decoder_sim.benchmark.adapters.chromobius:create_chromobius",
    CHROMOBIUS_STOCK: "qec_decoder_sim.benchmark.adapters.chromobius_stock:create_chromobius_stock",
    PAPER_RELAY: "qec_decoder_sim.benchmark.adapters.paper_relay:create_paper_relay",
}


@dataclass(frozen=True, slots=True)
class DecoderRequirements:
    decomposed: bool = False
    color_coordinates: bool = False


@dataclass(frozen=True, slots=True)
class DecoderSpec:
    """Resolved native adapter parameters, independent of the circuit and scheduler."""

    adapter: str
    parameters: Mapping[str, object] = field(default_factory=dict)
    metadata: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.adapter, str) or not self.adapter:
            raise ValueError("Decoder adapter must be a nonempty name")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Decoder parameters must be a mapping")
        object.__setattr__(self, "parameters", _freeze(self.parameters, "decoder parameters"))
        if self.metadata is not None:
            object.__setattr__(self, "metadata", tuple(self.metadata))


_REQUIREMENTS = {
    "pymatching": DecoderRequirements(decomposed=True),
    "relay_bp": DecoderRequirements(),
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
    if spec.adapter == PAPER_RELAY:
        params = _paper_relay(spec.parameters, PAPER_RELAY)
        return DecoderRequirements(decomposed=params["input_dem"] == "decomposed")
    if spec.adapter in _REQUIREMENTS:
        return _REQUIREMENTS[spec.adapter]
    # Existing external factories received both artifacts. Explicit requirements opt into raw-only.
    provided = getattr(
        resolve_factory(spec.adapter), "requirements", DecoderRequirements(decomposed=True)
    )
    if not isinstance(provided, DecoderRequirements):
        raise TypeError(f"Invalid preparation requirements from {spec.adapter!r}")
    return provided


def compile_decoder(spec: DecoderSpec, view: PreparedView) -> Decoder:
    """Compile a reusable decoder against a fixed view without access to truth."""
    requirements = decoder_requirements(spec)
    if requirements.decomposed and view.decomposed_dem is None:
        raise ValueError(f"{spec.adapter} requires a strict decomposed DEM for view {view.mode}")
    if requirements.color_coordinates and not view.color_coordinates:
        raise ValueError(f"{spec.adapter} requires basis/color coordinates in view {view.mode}")
    decoder = resolve_factory(spec.adapter)(view, spec.parameters)
    descriptor = getattr(decoder, "descriptor", None)
    if not isinstance(descriptor, DecoderDescriptor) or not callable(
        getattr(decoder, "decode_batch", None)
    ):
        raise TypeError(f"Decoder {spec.adapter} must supply a DecoderDescriptor and decode_batch")
    requested = spec.metadata
    if requested is None and spec.adapter in _BUILTINS:
        requested = RELAY_METADATA if spec.adapter in ("relay_bp", PAPER_RELAY) else ()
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
    return compile_decoder(DecoderSpec(case.adapter, case.parameters, case.metadata), view)
