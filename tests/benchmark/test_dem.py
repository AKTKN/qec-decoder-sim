import numpy as np
import pytest
import stim
from scipy.sparse import csr_matrix

from qec_decoder_sim.benchmark.dem import dem_matrices, strict_dem
from qec_decoder_sim.benchmark.providers.stim_surface import z_only_view


def test_mechanism_columns_match_native_error_samples_and_repeat_offsets():
    model = stim.DetectorErrorModel(
        """
        repeat 2 {
            error(0.125) D0 D0 D1 L1
            error(0.25) D0 D1
            shift_detectors 2
        }
        error(0.375) L2
        error(0) D4
        detector D5
        logical_observable L4
        """
    )
    matrices = dem_matrices(str(model))
    assert isinstance(matrices.H, csr_matrix)
    assert isinstance(matrices.O, csr_matrix)
    assert matrices.H.shape == (10, 6)
    assert matrices.O.shape == (5, 6)
    assert matrices.H.dtype == matrices.O.dtype == np.uint8
    assert matrices.priors.dtype == np.float64
    np.testing.assert_array_equal(matrices.priors, [0.125, 0.25, 0.125, 0.25, 0.375, 0.0])
    assert matrices.H[:, 0].nonzero()[0].tolist() == [1]
    assert matrices.H[:, 2].nonzero()[0].tolist() == [3]
    assert matrices.H[:, 4].nnz == 0
    assert matrices.O[:, 4].nonzero()[0].tolist() == [2]
    assert matrices.H[:, 5].nonzero()[0].tolist() == [8]
    detectors, observables, errors = model.compile_sampler(seed=421).sample(
        shots=256, return_errors=True
    )
    np.testing.assert_array_equal((matrices.H @ errors.T).T % 2, detectors)
    np.testing.assert_array_equal((matrices.O @ errors.T).T % 2, observables)


def test_projection_preserves_detectorless_logical_error():
    full = stim.Circuit(
        "R 0 1\nX_ERROR(0.125) 0\nX_ERROR(0.25) 1\nM 0 1\n"
        "DETECTOR rec[-2]\nOBSERVABLE_INCLUDE(0) rec[-1] rec[-2]"
    )
    z_view, projection = z_only_view(full, ("X",))
    assert projection == ()
    full_matrices = dem_matrices(strict_dem(full, decompose_errors=False))
    projected = dem_matrices(strict_dem(z_view, decompose_errors=False))
    assert full_matrices.H.shape == (1, 2)
    assert full_matrices.H.nnz == 1
    np.testing.assert_array_equal(full_matrices.O.toarray(), [[1, 1]])
    assert projected.H.shape == (0, 1)
    np.testing.assert_array_equal(projected.O.toarray(), [[1]])
    # XOR of the two independent logical flips: one occurs and the other doesn't.
    np.testing.assert_array_equal(projected.priors, [0.125 * 0.75 + 0.875 * 0.25])


def test_raw_mechanism_conversion_rejects_correlated_component_separators():
    model = stim.DetectorErrorModel("error(0.25) D0 L0 ^ D1 D2")
    with pytest.raises(ValueError, match="decomposition separators"):
        dem_matrices(model)


def test_noiseless_mechanism_arrays_keep_declared_dimensions():
    model = stim.DetectorErrorModel("detector D2\nlogical_observable L1")
    matrices = dem_matrices(model)
    assert matrices.H.shape == (3, 0)
    assert matrices.O.shape == (2, 0)
    assert matrices.priors.shape == (0,)
