"""Compatibility helpers for the historical benchmark decoder entry points."""

from __future__ import annotations

from ...decoder_api import Decoder, PreparedView
from ...decoders import (
    DecoderRequirements as DecoderRequirements,
)
from ...decoders import (
    DecoderSpec as DecoderSpec,
)
from ...decoders._compile import _MatrixCache as _MatrixCache
from ...decoders._compile import with_matrix_model
from ...decoders.registry import (
    compile_legacy_decoder,
)
from ...decoders.registry import (
    decoder_requirements as _registry_requirements,
)
from ...decoders.registry import (
    resolve_factory as resolve_factory,
)
from ...dem_manager import DemMatrixSpec, build_dem_matrices
from ..config import DecoderCase


def decoder_requirements(spec: DecoderSpec | DecoderCase) -> DecoderRequirements:
    return _registry_requirements(spec, _legacy=True)


def _with_matrix_model(
    view: PreparedView, preprocessing: DemMatrixSpec | None, *, cache: _MatrixCache | None = None
) -> PreparedView:
    return with_matrix_model(view, preprocessing, cache=cache, build=build_dem_matrices)


def compile_decoder(spec: DecoderSpec, view: PreparedView) -> Decoder:
    """Compile the protocol-1 standalone compatibility API."""
    return compile_legacy_decoder(spec, view, _with_matrix_model)


def create_decoder(case: DecoderCase, view: PreparedView) -> Decoder:
    """Build one historical evaluation case against its selected view."""
    if case.mode != view.mode:
        raise ValueError(f"Decoder case {case.id} requires view {case.mode}, found {view.mode}")
    return compile_decoder(
        DecoderSpec(case.adapter, case.parameters, case.metadata, case.preprocessing), view
    )
