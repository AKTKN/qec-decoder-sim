"""Construct benchmark decoders from importable factories."""

from __future__ import annotations

import importlib

from ..config import DecoderCase
from ..models import Decoder, DecoderDescriptor, DecoderFactory, PreparedView

_BUILTINS = {
    "pymatching": "qec_decoder_sim.benchmark.adapters.pymatching:create_pymatching",
    "relay_bp": "qec_decoder_sim.benchmark.adapters.relay:create_relay",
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


def create_decoder(case: DecoderCase, view: PreparedView) -> Decoder:
    """Build a decoder from fixed model artifacts without supplying sampled data."""
    if case.mode != view.mode:
        raise ValueError(f"Decoder case {case.id} requires view {case.mode}, found {view.mode}")
    decoder = resolve_factory(case.adapter)(view, case.parameters)
    descriptor = getattr(decoder, "descriptor", None)
    if not isinstance(descriptor, DecoderDescriptor) or not callable(
        getattr(decoder, "decode_batch", None)
    ):
        raise TypeError(f"Decoder case {case.id} must supply a DecoderDescriptor and decode_batch")
    if set(descriptor.metadata_schema.names) != set(case.metadata):
        raise ValueError(
            f"Decoder case {case.id} requested metadata {case.metadata}, "
            f"but the factory declares {descriptor.metadata_schema.names}"
        )
    return decoder
