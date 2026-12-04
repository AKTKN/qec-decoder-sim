"""Bounded workspace estimates for native decoders without allocation telemetry."""

from __future__ import annotations

import stim

from ..decoder_api import ResourceEstimate

_MIB = 1024 * 1024


def _shape(view):
    """Dimensions of the input model without constructing a native decoder."""
    model = view.matrix_model
    if model is not None:
        checks, observables = model.H, model.O
        return model.num_mechanisms, checks.nnz + observables.nnz, model.nbytes
    dem = stim.DetectorErrorModel(view.decomposed_dem or view.raw_dem)
    return (
        dem.num_errors,
        sum(len(item.targets_copy()) for item in dem.flattened() if item.type == "error"),
        0,
    )


def matching_workspace(view, output_bytes: int) -> ResourceEstimate:
    events, targets, _ = _shape(view)
    retained = 16 * _MIB + 1024 * (events + targets + view.num_detectors)
    scratch = 32 * (events + view.num_detectors)
    return ResourceEstimate(retained, 2 * retained, output_bytes, scratch, "conservative")


def relay_workspace(view, output_bytes: int) -> ResourceEstimate:
    events, targets, model_bytes = _shape(view)
    retained = 16 * _MIB + model_bytes + 512 * targets + 256 * events
    scratch = 64 * events + 16 * view.num_detectors
    return ResourceEstimate(retained, 2 * retained, output_bytes, scratch, "conservative")


def chromobius_workspace(view, output_bytes: int) -> ResourceEstimate:
    events, targets, _ = _shape(view)
    retained = 16 * _MIB + 1024 * (events + targets + view.num_detectors)
    scratch = 64 * view.num_detectors
    return ResourceEstimate(retained, 2 * retained, output_bytes, scratch, "conservative")
