"""Detector error models and their sparse mechanism representation."""

from __future__ import annotations

from types import MappingProxyType

import stim

from ..decoders.adapters._raw_dem import DemMatrices, dem_matrices

__all__ = ["DemMatrices", "STRICT_DEM_OPTIONS", "dem_matrices", "strict_dem"]

STRICT_DEM_OPTIONS = MappingProxyType(
    {
        "ignore_decomposition_failures": False,
        "approximate_disjoint_errors": False,
        "allow_gauge_detectors": False,
        "flatten_loops": False,
    }
)


def strict_dem(circuit: stim.Circuit, *, decompose_errors: bool) -> stim.DetectorErrorModel:
    """Analyze without approximations, preserving Stim's normal loop folding."""
    return circuit.detector_error_model(
        decompose_errors=decompose_errors,
        **STRICT_DEM_OPTIONS,
    )
