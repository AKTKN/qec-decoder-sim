"""Historical six-field conversion and independent legacy wrapper checks."""

import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import stim
from scipy.sparse import csc_matrix

import qec_decoder_sim
from qec_decoder_sim.dem_manager import (
    DemMatrixSpec,
    beliefmatching_check_matrices,
    build_dem_matrices,
)
from qec_decoder_sim.utils.dem_utils import detector_error_model_to_check_matrices as legacy_wrapper

MATRIX_FIELDS = (
    "check_matrix",
    "observables_matrix",
    "edge_check_matrix",
    "edge_observables_matrix",
    "hyperedge_to_edge_matrix",
)
GRAPHLIKE = """\
error(0.125) D2 L1 ^ D1 D0 L0
error(0.25) D0 D1 L0
error(0.375) D1 D0 L0 ^ D2 L1
error(0.5) L2
detector D4
logical_observable L4
"""
PARTIAL = """\
error(0.125) D0 D1 D2 L0 ^ D3 L1 ^ L2
error(0.25) D0 D1 D2 L0
"""


def _assert_csc(actual, expected):
    assert isinstance(actual, csc_matrix)
    expected = csc_matrix(expected, dtype=np.uint8)
    assert actual.shape == expected.shape
    assert actual.dtype == expected.dtype
    assert actual.has_canonical_format
    assert actual.data.flags.writeable
    for attr in ("indptr", "indices", "data"):
        np.testing.assert_array_equal(getattr(actual, attr), getattr(expected, attr))


def _assert_same_fields(actual, expected):
    for name in MATRIX_FIELDS:
        _assert_csc(getattr(actual, name), getattr(expected, name))
    assert actual.priors.dtype == expected.priors.dtype == np.float64
    assert actual.priors.tobytes() == expected.priors.tobytes()


def test_graphlike_edges_and_merged_hyperedges_keep_distinct_source_orders():
    model = beliefmatching_check_matrices(stim.DetectorErrorModel(GRAPHLIKE))
    _assert_csc(
        model.check_matrix,
        [
            [1, 1, 0],
            [1, 1, 0],
            [1, 0, 0],
            [0, 0, 0],
            [0, 0, 0],
        ],
    )
    _assert_csc(
        model.observables_matrix,
        [
            [1, 1, 0],
            [1, 0, 0],
            [0, 0, 1],
            [0, 0, 0],
            [0, 0, 0],
        ],
    )
    _assert_csc(
        model.edge_check_matrix,
        [
            [0, 1, 0],
            [0, 1, 0],
            [1, 0, 0],
            [0, 0, 0],
            [0, 0, 0],
        ],
    )
    _assert_csc(
        model.edge_observables_matrix,
        [
            [0, 1, 0],
            [1, 0, 0],
            [0, 0, 1],
            [0, 0, 0],
            [0, 0, 0],
        ],
    )
    _assert_csc(model.hyperedge_to_edge_matrix, [[1, 0, 0], [1, 1, 0], [0, 0, 1]])
    np.testing.assert_array_equal(model.priors, [0.40625, 0.25, 0.5])
    assert model.priors.dtype == np.float64 and model.priors.flags.writeable
    for edges, full in (
        (model.edge_check_matrix, model.check_matrix),
        (model.edge_observables_matrix, model.observables_matrix),
    ):
        parity = (edges @ model.hyperedge_to_edge_matrix).toarray() % 2
        np.testing.assert_array_equal(parity, full.toarray())


def test_historical_hyperedge_alias_uses_last_observable_and_first_decomposition():
    source = stim.DetectorErrorModel("error(0.125) D0 L0 ^ D1\nerror(0.25) D0 D1 L1")
    model = beliefmatching_check_matrices(source)
    _assert_csc(model.check_matrix, [[1], [1]])
    _assert_csc(model.observables_matrix, [[0], [1]])
    _assert_csc(model.edge_check_matrix, [[1, 0, 1], [0, 1, 1]])
    _assert_csc(model.edge_observables_matrix, [[1, 0, 0], [0, 0, 1]])
    _assert_csc(model.hyperedge_to_edge_matrix, [[1], [1], [0]])
    np.testing.assert_array_equal(model.priors, [0.3125])
    exact = build_dem_matrices(source, spec=DemMatrixSpec(input_dem="decomposed"))
    assert exact.H.shape == (2, 2)
    np.testing.assert_array_equal(exact.O.toarray(), np.eye(2, dtype=np.uint8))


def test_historical_edge_alias_replaces_observable_but_keeps_incidence_order():
    source = stim.DetectorErrorModel("error(0.125) D0 L0 ^ D1\nerror(0.25) D0 ^ D2 L1")
    model = beliefmatching_check_matrices(source)
    _assert_csc(model.observables_matrix, [[1, 0], [0, 1]])
    _assert_csc(model.edge_check_matrix, np.eye(3, dtype=np.uint8))
    _assert_csc(model.edge_observables_matrix, [[0, 0, 0], [0, 0, 1]])
    _assert_csc(model.hyperedge_to_edge_matrix, [[1, 1], [1, 0], [0, 1]])


def test_historical_intra_component_repeats_are_deduplicated_before_xor():
    source = stim.DetectorErrorModel("error(0.125) D0 D0 L1 L1")
    historical = beliefmatching_check_matrices(source)
    _assert_csc(historical.check_matrix, [[1]])
    _assert_csc(historical.observables_matrix, [[0], [1]])
    exact = build_dem_matrices(source)
    assert exact.H.shape == (1, 1) and exact.H.nnz == 0
    assert exact.O.shape == (2, 1) and exact.O.nnz == 0


def test_historical_edge_relation_stores_a_repeated_component_once():
    source = stim.DetectorErrorModel("error(0.125) D0 L0 ^ D0 L0")
    model = beliefmatching_check_matrices(source)
    _assert_csc(model.check_matrix, [[0]])
    _assert_csc(model.observables_matrix, [[0]])
    _assert_csc(model.edge_check_matrix, [[1]])
    _assert_csc(model.edge_observables_matrix, [[1]])
    _assert_csc(model.hyperedge_to_edge_matrix, [[1]])


def test_partially_undecomposed_terms_keep_their_usable_edges_if_allowed():
    source = stim.DetectorErrorModel(PARTIAL)
    with pytest.raises(ValueError, match="not decomposed"):
        beliefmatching_check_matrices(source)
    model = beliefmatching_check_matrices(source, allow_undecomposed_hyperedges=True)
    _assert_csc(model.check_matrix, [[1, 1], [1, 1], [1, 1], [1, 0]])
    _assert_csc(model.observables_matrix, [[1, 1], [1, 0], [1, 0]])
    _assert_csc(model.edge_check_matrix, [[0, 0], [0, 0], [0, 0], [1, 0]])
    _assert_csc(model.edge_observables_matrix, [[0, 0], [1, 0], [0, 1]])
    _assert_csc(model.hyperedge_to_edge_matrix, [[1, 0], [1, 0]])
    np.testing.assert_array_equal(model.priors, [0.125, 0.25])
    _assert_same_fields(legacy_wrapper(source), model)
    with pytest.raises(ValueError, match="not decomposed"):
        legacy_wrapper(source, decompose_errors=True, allow_undecomposed_hyperedges=False)


@pytest.mark.parametrize("decompose", [False, True])
def test_legacy_wrapper_exposes_the_stim_circuit_decomposition_option(decompose):
    circuit = stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=3,
        rounds=3,
        after_clifford_depolarization=0.01,
    )
    dem = circuit.detector_error_model(decompose_errors=decompose)
    expected = beliefmatching_check_matrices(dem, allow_undecomposed_hyperedges=not decompose)
    actual = legacy_wrapper(
        circuit,
        decompose_errors=decompose,
        allow_undecomposed_hyperedges=not decompose,
    )
    _assert_same_fields(actual, expected)
    with pytest.raises(TypeError, match="ignore_decomposition_failures"):
        legacy_wrapper(circuit, ignore_decomposition_failures=True)


def test_prior_tilt_equations_on_alias_free_whole_event_supports():
    source = stim.DetectorErrorModel(GRAPHLIKE)
    exact = build_dem_matrices(source, spec=DemMatrixSpec(input_dem="decomposed"))
    detector_groups = build_dem_matrices(
        source,
        spec=DemMatrixSpec(
            input_dem="decomposed",
            merge_policy="detector_only",
            observable_conflicts="last_wins",
        ),
    )
    groups = ((0.125, 0.375), (0.25,), (0.5,))
    priors = [(1 - math.prod(1 - 2 * prior for prior in group)) / 2 for group in groups]
    for model in (exact, detector_groups):
        assert model.joint_distribution_preserved
        assert model.detector_map == tuple(range(5))
        np.testing.assert_array_equal(model.source_to_column, [0, 1, 0, 2])
        _assert_csc(model.H.tocsc(), [[1, 1, 0], [1, 1, 0], [1, 0, 0], [0, 0, 0], [0, 0, 0]])
        _assert_csc(model.O.tocsc(), [[1, 1, 0], [1, 0, 0], [0, 0, 1], [0, 0, 0], [0, 0, 0]])
        np.testing.assert_array_equal(model.priors, priors)


def test_legacy_wrapper_imports_and_converts_with_decoder_packages_blocked(tmp_path):
    package_parent = Path(qec_decoder_sim.__file__).resolve().parents[1]
    script = """\
import importlib.abc
import sys

sys.path.insert(0, sys.argv[1])
blocked = {'beliefmatching', 'ldpc', 'pymatching', 'chromobius', 'relay_bp'}
assert blocked.isdisjoint(sys.modules)

class BlockDecoders(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in blocked:
            raise AssertionError(f'Unexpected decoder import {fullname}')
        return None

sys.meta_path.insert(0, BlockDecoders())
import stim
from qec_decoder_sim.utils.dem_utils import detector_error_model_to_check_matrices

circuit = stim.Circuit('R 0\\nX_ERROR(0.125) 0\\nM 0\\nDETECTOR rec[-1]\\nOBSERVABLE_INCLUDE(0) rec[-1]')
for source in (circuit, circuit.detector_error_model()):
    model = detector_error_model_to_check_matrices(source)
    assert model.check_matrix.toarray().tolist() == [[1]]
    assert model.observables_matrix.toarray().tolist() == [[1]]
    assert model.priors.tolist() == [0.125]
assert blocked.isdisjoint(sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(package_parent)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
