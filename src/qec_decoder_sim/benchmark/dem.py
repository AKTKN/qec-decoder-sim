"""Detector error models and their sparse mechanism representation."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

import numpy as np
import stim
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

STRICT_DEM_OPTIONS = MappingProxyType(
    {
        "ignore_decomposition_failures": False,
        "approximate_disjoint_errors": False,
        "allow_gauge_detectors": False,
        "flatten_loops": False,
    }
)


@dataclass(frozen=True, slots=True, eq=False)
class DemMatrices:
    """Check, observable and prior arrays with one column per raw DEM error."""

    H: csr_matrix
    O: csr_matrix
    priors: NDArray[np.float64]


def strict_dem(circuit: stim.Circuit, *, decompose_errors: bool) -> stim.DetectorErrorModel:
    """Analyze without approximations, preserving Stim's normal loop folding."""
    return circuit.detector_error_model(
        decompose_errors=decompose_errors,
        **STRICT_DEM_OPTIONS,
    )


def dem_matrices(raw_dem: str | stim.DetectorErrorModel) -> DemMatrices:
    """Extract binary incidence and original priors from an undecomposed DEM.

    Repeat expansion resolves relative detector IDs without changing the
    underlying model. Repeated incidences within one error cancel mod two.
    A detectorless logical error keeps its column and its observable support.
    """
    model = stim.DetectorErrorModel(raw_dem) if isinstance(raw_dem, str) else raw_dem
    detectors: list[int] = []
    detector_columns: list[int] = []
    observables: list[int] = []
    observable_columns: list[int] = []
    priors = []
    for instruction in model.flattened():
        if instruction.type != "error":
            continue
        probability = instruction.args_copy()[0]
        if not 0.0 <= probability <= 1.0:
            raise ValueError(f"invalid raw DEM probability {probability}")
        support: set[stim.DemTarget] = set()
        for target in instruction.targets_copy():
            if target.is_separator():
                raise ValueError("raw DEM mechanisms must not contain decomposition separators (^)")
            support.symmetric_difference_update((target,))
        column = len(priors)
        for target in support:
            if target.is_relative_detector_id():
                detectors.append(target.val)
                detector_columns.append(column)
            elif target.is_logical_observable_id():
                observables.append(target.val)
                observable_columns.append(column)
            else:
                raise ValueError(f"unexpected raw DEM target {target}")
        priors.append(probability)
    columns = len(priors)
    H = csr_matrix(
        (np.ones(len(detectors), dtype=np.uint8), (detectors, detector_columns)),
        shape=(model.num_detectors, columns),
    )
    O = csr_matrix(
        (np.ones(len(observables), dtype=np.uint8), (observables, observable_columns)),
        shape=(model.num_observables, columns),
    )
    return DemMatrices(H, O, np.asarray(priors, dtype=np.float64))
