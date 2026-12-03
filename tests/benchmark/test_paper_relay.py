import hashlib
import json
import math

import numpy as np
import pytest
import stim
from relay_bp import RelayDecoderF64
from scipy.sparse import csc_matrix

from qec_decoder_sim.benchmark.adapters.paper_relay import create_paper_relay, paper_check_matrices
from qec_decoder_sim.benchmark.models import PreparedView


def _view(raw, decomposed=None):
    model = stim.DetectorErrorModel(raw)
    return PreparedView(
        "xyz",
        model.num_detectors,
        model.num_observables,
        tuple(range(model.num_detectors)),
        raw,
        decomposed,
        hashlib.sha256(raw.encode()).hexdigest(),
    )


def test_paper_relay_edge_factor_graph_preserves_separator_mapping_and_order():
    # In the edge model each graph edge receives the odd parity of its source
    # mechanisms. The ^ pairs originate from one correlated event.
    raw = "error(.08) D1 D0 L0\nerror(.11) D1\nerror(.21) D0 L0"
    decomposed = "error(.08) D1 ^ D0 L0\nerror(.11) D1\nerror(.21) D0 L0"
    view = _view(raw, decomposed)
    matrices = paper_check_matrices(stim.DetectorErrorModel(decomposed))
    assert matrices.route == "independent_graph_edges"
    np.testing.assert_array_equal(matrices.checks.toarray(), [[0, 1], [1, 0]])
    np.testing.assert_array_equal(matrices.observables.toarray(), [[0, 1]])
    expected = [0.08 * 0.89 + 0.92 * 0.11, 0.08 * 0.79 + 0.92 * 0.21]
    np.testing.assert_allclose(matrices.original_priors, expected, rtol=0, atol=1e-16)
    np.testing.assert_array_equal(matrices.decoder_priors, matrices.original_priors)

    adapter = create_paper_relay(view, {"input_dem": "decomposed"})
    raw_adapter = create_paper_relay(view, {"input_dem": "raw"})
    assert adapter.descriptor.dem_kind == "decomposed"
    assert adapter.weight_artifact["num_mechanisms"] == 2
    assert raw_adapter.weight_artifact["num_mechanisms"] == 3
    assert adapter.descriptor != raw_adapter.descriptor
    artifact = json.dumps(adapter.weight_artifact, sort_keys=True, separators=(",", ":"))
    assert (
        adapter.descriptor.correction_weight.model_hash
        == hashlib.sha256(artifact.encode()).hexdigest()
    )


def test_paper_relay_hyperedge_fallback_uses_xor_duplicates_and_keeps_logical_only():
    raw = "error(.2) D2 D0 D1 L0\nerror(.3) D0 D1 D2 L0\nerror(.1) D3 L1\nerror(.8) L1"
    matrices = paper_check_matrices(stim.DetectorErrorModel(raw))
    assert matrices.route == "merged_hyperedges"
    np.testing.assert_array_equal(
        matrices.checks.toarray(), [[1, 0, 0], [1, 0, 0], [1, 0, 0], [0, 1, 0]]
    )
    np.testing.assert_array_equal(matrices.observables.toarray(), [[1, 0, 0], [0, 1, 1]])
    np.testing.assert_allclose(matrices.original_priors, [0.38, 0.1, 0.8], rtol=0, atol=1e-16)
    adapter = create_paper_relay(_view(raw), {"input_dem": "raw"})
    batch = adapter.decode_batch(np.array([[False, False, False, False]], dtype=np.bool_))
    np.testing.assert_array_equal(batch.estimated_obs_value, [[False, True]])
    assert batch.correction_weight[0] == pytest.approx(math.log(0.2 / 0.8))


def test_paper_relay_same_solution_cost_scores_before_clamp_and_applies_bias():
    raw = """
        error(.2) D1 L0
        error(.3) D1 L0
        error(0) D2
        error(1) D0 L1
        error(.499999) D3 L0
        error(.8) L1
    """
    matrices = paper_check_matrices(stim.DetectorErrorModel(raw))
    assert (matrices.fixed_zero, matrices.fixed_one) == (1, 1)
    expected_h = csc_matrix([[0, 0, 0], [1, 0, 0], [0, 0, 0], [0, 1, 0]], dtype=np.uint8)
    expected_o = np.array([[1, 1, 0], [0, 0, 1]], dtype=np.uint8)
    np.testing.assert_array_equal(matrices.checks.toarray(), expected_h.toarray())
    np.testing.assert_array_equal(matrices.observables.toarray(), expected_o)
    np.testing.assert_array_equal(matrices.syndrome_bias, [1, 0, 0, 0])
    np.testing.assert_array_equal(matrices.observables_bias, [False, True])
    np.testing.assert_allclose(matrices.decoder_priors, [0.38, 0.49999, 0.8], atol=1e-16)
    np.testing.assert_allclose(matrices.original_priors, [0.38, 0.499999, 0.8], atol=1e-16)
    params = {"pre_iter": 3, "num_sets": 2, "set_max_iter": 2}
    paper = create_paper_relay(_view(raw), {"input_dem": "raw", **params})
    native = RelayDecoderF64(expected_h, matrices.decoder_priors, **params)
    detectors = np.array([[1, 1, 0, 1], [1, 0, 0, 0], [0, 0, 0, 0]], dtype=np.bool_)
    actual = paper.decode_batch(detectors)
    actual.validate(paper.descriptor.metadata_schema, num_observables=2, count=3)
    for i, syndrome in enumerate(detectors):
        shifted = syndrome.astype(np.uint8) ^ np.array([1, 0, 0, 0], dtype=np.uint8)
        result = native.decode_detailed(shifted)
        np.testing.assert_array_equal(
            actual.estimated_obs_value[i], ((expected_o @ result.decoding) & 1) ^ [0, 1]
        )
        cost = math.fsum(
            math.log((1 - prior) / prior)
            for prior in matrices.original_priors[result.decoding != 0]
        )
        assert actual.correction_weight[i] == pytest.approx(cost, abs=1e-14)
        assert actual.metadata["relay_bp.iterations"][i] == result.iterations
        assert actual.metadata["relay_bp.converged"][i] == result.success
    assert actual.metadata["relay_bp.converged"].tolist() == [True, True, False]
    assert paper.weight_artifact["fixed_one_mechanisms"] == 1
    assert paper.weight_artifact["cost_conditioning"] == "fixed_variables_define_bias_only"
    assert (
        paper.weight_artifact["ordered_float64_le_priors_sha256"]
        != (paper.weight_artifact["ordered_float64_le_decoder_priors_sha256"])
    )


@pytest.mark.parametrize(
    "dem,message",
    [
        ("error(.1) D0 L0\nerror(.2) D0", "equal syndromes"),
        ("error(.1) L0\nerror(.2) L1", "equal syndromes"),
        ("error(.1) D0 D0 L0", "repeated targets"),
        ("error(.1) D0 L0 ^ D1\nerror(.2) D0 ^ D2 L0", "equal edge syndromes"),
    ],
)
def test_paper_relay_rejects_lossy_dem_aliases(dem, message):
    with pytest.raises(ValueError, match=message):
        paper_check_matrices(stim.DetectorErrorModel(dem))


def test_paper_relay_requires_declared_input_model_and_preserves_noiseless_batches():
    view = _view("detector(0, 0, 0) D0\nlogical_observable L0")
    with pytest.raises(ValueError, match="input_dem"):
        create_paper_relay(view, {})
    with pytest.raises(ValueError, match="requires its selected decomposed DEM"):
        create_paper_relay(view, {"input_dem": "decomposed"})

    adapter = create_paper_relay(view, {"input_dem": "raw"})
    empty = adapter.decode_batch(np.empty((0, 1), dtype=np.bool_))
    empty.validate(adapter.descriptor.metadata_schema, num_observables=1, count=0)
    batch = adapter.decode_batch(np.zeros((3, 1), dtype=np.bool_))
    np.testing.assert_array_equal(batch.estimated_obs_value, [[False], [False], [False]])
    np.testing.assert_array_equal(batch.correction_weight, [0.0, 0.0, 0.0])
    np.testing.assert_array_equal(batch.metadata["relay_bp.converged"], [True, True, True])
