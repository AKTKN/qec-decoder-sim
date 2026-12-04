"""Standalone decoder registry and compiler with lazy optional native engines."""

from ._specs import DecoderRequirements, DecoderSpec, ResolvedDecoderSpec
from .registry import (
    adapter_ids,
    compile_decoder,
    compile_resolved_decoder,
    decoder_requirements,
    estimate_resources,
    resolve_decoder,
    verify_implementation,
)

__all__ = [
    "DecoderRequirements",
    "DecoderSpec",
    "ResolvedDecoderSpec",
    "adapter_ids",
    "compile_decoder",
    "compile_resolved_decoder",
    "decoder_requirements",
    "estimate_resources",
    "resolve_decoder",
    "verify_implementation",
]
