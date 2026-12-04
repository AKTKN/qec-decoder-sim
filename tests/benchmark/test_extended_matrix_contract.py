"""Shared extended-decoder fixture and independent correction arithmetic."""

from pathlib import Path

import numpy as np
import pytest

from qec_decoder_sim.decoders.adapters._matrix_score import MatrixCorrectionScorer
from qec_decoder_sim.dem_manager import build_dem_matrices


def test_extended_matrix_aliases_and_shared_scoring():
    dem = Path(__file__).with_name("extended_fixtures") / "aliases.dem"
    model = build_dem_matrices(dem.read_text())
    assert (model.num_detectors, model.num_observables, model.num_mechanisms) == (3, 3, 6)
    with np.errstate(divide="raise", invalid="raise"):
        scorer = MatrixCorrectionScorer(model)
    selections = [
        np.zeros(model.num_mechanisms, dtype=np.uint8),
        *np.eye(model.num_mechanisms, dtype=np.uint8),
        np.ones(model.num_mechanisms, dtype=np.uint8),
    ]
    for selection in selections:
        syndrome = np.asarray(model.H.astype(np.int64) @ selection % 2, dtype=bool)
        obs, cost = model.evaluate_corrections(selection[None, :])
        predicted, weight, consistent = scorer.dense(selection, syndrome)
        np.testing.assert_array_equal(predicted, obs[0])
        assert weight == cost[0]
        assert consistent
    with pytest.raises(ValueError, match="repeated"):
        scorer.indices([0, 0], np.zeros(3, dtype=bool))
    with pytest.raises(ValueError, match="malformed"):
        scorer.dense(np.full(6, 2, dtype=np.uint8), np.zeros(3, dtype=bool))
