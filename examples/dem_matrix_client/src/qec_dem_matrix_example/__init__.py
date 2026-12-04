"""An external factory that consumes the simulator's prepared DEM matrices."""

from collections.abc import Mapping

import numpy as np
from numpy.typing import NDArray

from qec_decoder_sim.benchmark import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    DecoderRequirements,
    MetadataField,
    MetadataSchema,
    PreparedView,
)

_SYNDROME_WEIGHT = "example.syndrome_weight"


class EmptyCorrectionDecoder:
    """Select the empty correction and record the supplied syndrome weight."""

    def __init__(self, view: PreparedView) -> None:
        model = view.matrix_model
        if model is None:
            raise ValueError("The example requires explicit DEM matrix preprocessing")
        self.model = model
        self.descriptor = DecoderDescriptor(
            correction_weight=CorrectionWeightSpec(
                formula="prior_log_odds_sum",
                variable_domain="dem_matrix_variable",
                probability_source="dem_matrix_original_priors",
                model_hash=model.model_hash,
            ),
            metadata_schema=MetadataSchema(
                (
                    MetadataField(
                        _SYNDROME_WEIGHT, "uint32", description="Number of triggered view detectors"
                    ),
                )
            ),
            dem_kind=model.spec.input_dem,
            batch_invariant=True,
        )

    @property
    def weight_artifact(self) -> dict:
        return self.model.manifest()

    def decode_batch(self, detectors: NDArray[np.bool_]) -> DecoderBatch:
        # The zero correction has zero observable parity and an empty prior-cost sum.
        shots = len(detectors)
        return DecoderBatch(
            estimated_obs_value=np.zeros((shots, self.model.num_observables), dtype=np.bool_),
            correction_weight=np.zeros(shots, dtype=np.float64),
            metadata={_SYNDROME_WEIGHT: detectors.sum(axis=1, dtype=np.uint32)},
        )


def create_decoder(view: PreparedView, parameters: Mapping[str, object]) -> EmptyCorrectionDecoder:
    """Construct the reusable adapter on an already projected detector view."""
    if parameters:
        raise ValueError("The empty-correction example takes no decoder parameters")
    return EmptyCorrectionDecoder(view)


create_decoder.requirements = DecoderRequirements(decomposed=False, matrix_input=True)
