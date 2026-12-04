"""Contract vectors frozen before the platform implementation."""

import numpy as np
import pytest


@pytest.mark.parametrize(
    "requested,sample_set_id,stream,effective",
    [
        (0, "00" * 32, "mero", 4691206150900801915),
        (2**64 - 1, "ff" * 32, "🔬", 12120256067147895992),
        (42, "0123456789abcdef" * 4, "mero-platform-smoke-v1", 1557150922960248779),
    ],
)
def test_mero_seed_vector(requested, sample_set_id, stream, effective):
    from qec_decoder_sim.decoder_api import derive_mero_seed

    assert derive_mero_seed(requested, sample_set_id, stream) == effective


def test_decode_context_keeps_distinct_global_shot_ids():
    from qec_decoder_sim.decoder_api import DecodeContext, RngIdentity, validate_detector_batch

    ids = np.asarray([291, 45], dtype=np.int64)
    context = DecodeContext("12" * 32, ids, RngIdentity("fixture"))
    ids[:] = 0
    assert context.shot_ids.tolist() == [291, 45]
    assert not context.shot_ids.flags.writeable
    np.testing.assert_array_equal(
        validate_detector_batch([[0], [0]], 1, context=context),
        np.zeros((2, 1), dtype=bool),
    )
    with pytest.raises(ValueError):
        validate_detector_batch([[0]], 1, context=context)
    with pytest.raises(ValueError):
        validate_detector_batch([[2], [0]], 1, context=context)
