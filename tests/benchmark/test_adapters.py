from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from qec_decoder_sim.benchmark.adapters import create_decoder, resolve_factory
from qec_decoder_sim.benchmark.config import DecoderCase
from qec_decoder_sim.benchmark.models import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    MetadataField,
    MetadataSchema,
    PreparedView,
)

VIEW = PreparedView("xyz", 2, 1, (0, 1), "error(0.2) D0", "error(0.2) D0", "model")


def external_factory(view, parameters):
    descriptor = DecoderDescriptor(
        CorrectionWeightSpec("prior_log_odds_sum", "custom_variable", "external_model", "model"),
        MetadataSchema((MetadataField("external.any", "bool"),)),
    )

    def decode_batch(detectors):
        assert detectors.shape[1] == view.num_detectors
        value = detectors[:, :1]
        return DecoderBatch(
            value,
            np.full(len(value), parameters["cost"]),
            {
                "external.any": np.any(detectors, axis=1),
            },
        )

    return SimpleNamespace(descriptor=descriptor, decode_batch=decode_batch)


CASE = DecoderCase(
    "external:xyz",
    "external",
    f"{__name__}:external_factory",
    "xyz",
    {
        "cost": 2.5,
    },
    ("external.any",),
)


def test_importable_factory_gets_fixed_view_and_parameters():
    decoder = create_decoder(CASE, VIEW)
    result = decoder.decode_batch(np.array([[True, False], [False, False]]))
    np.testing.assert_array_equal(result.estimated_obs_value, [[True], [False]])
    np.testing.assert_array_equal(result.correction_weight, [2.5, 2.5])
    np.testing.assert_array_equal(result.metadata["external.any"], [True, False])


def test_preflight_rejects_wrong_factory_schema_and_view():
    with pytest.raises(ValueError, match="requires view"):
        create_decoder(CASE, replace(VIEW, mode="z_only"))
    with pytest.raises(ValueError, match="requested metadata"):
        create_decoder(replace(CASE, metadata=("external.other",)), VIEW)
    with pytest.raises(TypeError, match="callable"):
        resolve_factory(f"{__name__}:VIEW")
