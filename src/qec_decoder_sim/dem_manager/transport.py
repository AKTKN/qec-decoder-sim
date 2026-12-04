"""Serialize an immutable matrix model without changing its variables."""

from __future__ import annotations

import hashlib

import stim

from .models import DemMatrixModel


def serialize_matrix_dem(model: DemMatrixModel) -> tuple[str, dict]:
    """Return canonical transport text and a column-index and dimension receipt."""
    if not isinstance(model, DemMatrixModel):
        raise TypeError("DEM transport requires a DemMatrixModel")
    checks = model.H.tocsc()
    observables = model.O.tocsc()
    dem = stim.DetectorErrorModel()
    for column, prior in enumerate(model.priors):
        start, stop = checks.indptr[column : column + 2]
        targets = [
            stim.target_relative_detector_id(int(detector))
            for detector in checks.indices[start:stop]
        ]
        start, stop = observables.indptr[column : column + 2]
        targets.extend(
            stim.target_logical_observable_id(int(observable))
            for observable in observables.indices[start:stop]
        )
        dem.append(stim.DemInstruction("error", [float(prior)], targets))

    # No coordinate convention is inferred from the raw model. Declare the
    # final IDs explicitly so unused rows survive native parsing.
    if model.num_detectors:
        dem.append("detector", [], [stim.target_relative_detector_id(model.num_detectors - 1)])
    if model.num_observables:
        dem.append(
            "logical_observable", [], [stim.target_logical_observable_id(model.num_observables - 1)]
        )
    text = str(dem)
    return text, {
        "schema_version": 1,
        "transport_policy": "stim-matrix-column-dem/v1",
        "coordinate_policy": "index-only/v1",
        "model_hash": model.model_hash,
        "dem_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "dimensions": {
            "num_detectors": model.num_detectors,
            "num_observables": model.num_observables,
            "num_mechanisms": model.num_mechanisms,
        },
        "transport_error_to_model_column": "ordinal-identity/v1",
    }
