import hashlib
import json
import pickle
from dataclasses import FrozenInstanceError, replace

import numpy as np
import pytest
import stim
from scipy.sparse import csr_matrix

from qec_decoder_sim.dem_manager import DemMatrixModel, DemMatrixSpec, build_dem_matrices


def test_model_owns_sparse_and_vector_buffers_across_copies_and_pickle():
    dem = stim.DetectorErrorModel("error(0.25) D1 D0 L0\nerror(0.125) D1")
    mapping = np.array([8, 6])
    original = build_dem_matrices(dem, detector_map=mapping)
    initial_hash = original.model_hash

    mapping[:] = [0, 1]
    dem.append("error", 0.75, [stim.target_logical_observable_id(1)])
    detached = original.manifest()
    detached["detector_map"][:] = [1, 0]
    detached["spec"]["version"] = 99

    for matrix in (original.H, original.O):
        assert isinstance(matrix, csr_matrix)
        assert matrix.dtype == np.uint8
        assert matrix.has_canonical_format
        assert all(not a.flags.writeable for a in (matrix.data, matrix.indices, matrix.indptr))
        matrix.tocsc().data[:] = 0
        matrix.copy().data[:] = 0
        matrix.data = np.zeros(matrix.nnz, dtype=np.uint8)

    for vector in (original.priors, original.source_to_column):
        with pytest.raises(ValueError, match="WRITEABLE"):
            vector.setflags(write=True)
        vector.copy()[:] = 0

    restored = pickle.loads(pickle.dumps(original))
    assert restored == original
    assert hash(restored) == hash(original)
    assert restored.model_hash == initial_hash
    assert restored.detector_map == (8, 6)
    assert restored.manifest()["spec"]["version"] == 1
    assert not restored.H.data.flags.writeable
    assert not restored.priors.flags.writeable
    assert not restored.source_to_column.flags.writeable
    assert original.nbytes >= sum(
        array.nbytes
        for array in (
            original.H.data,
            original.H.indices,
            original.H.indptr,
            original.O.data,
            original.O.indices,
            original.O.indptr,
            original.priors,
            original.source_to_column,
        )
    )
    np.testing.assert_array_equal(restored.H.toarray(), [[1, 0], [1, 1]])
    np.testing.assert_array_equal(restored.O.toarray(), [[1, 0]])
    np.testing.assert_array_equal(restored.priors, [0.25, 0.125])
    np.testing.assert_array_equal(restored.source_to_column, [0, 1])


def test_manifest_covers_policy_and_map_provenance_with_equal_arrays():
    dem = "error(0.25) D0 L0"
    model = build_dem_matrices(dem)
    record = model.manifest()
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert model.model_hash == hashlib.sha256(encoded).hexdigest()
    assert model.input_dem_sha256 == hashlib.sha256(dem.encode()).hexdigest()

    explicit = build_dem_matrices(dem, detector_map=(0,))
    unmerged = build_dem_matrices(dem, spec=DemMatrixSpec(merge_policy="none"))
    assert explicit.manifest()["detector_map_kind"] == "explicit"
    assert record["detector_map_kind"] == "local_identity"
    assert len({model.model_hash, explicit.model_hash, unmerged.model_hash}) == 3
    for candidate in (explicit, unmerged):
        for key in (
            "check_matrix_sha256",
            "observable_matrix_sha256",
            "priors_sha256",
            "source_to_column_sha256",
        ):
            assert candidate.manifest()[key] == record[key]

    with pytest.raises(TypeError, match="build_dem_matrices"):
        DemMatrixModel()
    with pytest.raises(TypeError):
        replace(model, detector_map=(5,))
    with pytest.raises(FrozenInstanceError):
        model.spec.version = 2


def test_last_wins_counts_each_observable_change_and_warns_once():
    dem = "error(0.125) D0 L0\nerror(0.25) D0 L1\nerror(0.25) D0 L1\nerror(0.25) D0"
    with pytest.raises(ValueError, match=r"Source error 0.*Source error 1"):
        build_dem_matrices(dem, spec=DemMatrixSpec(merge_policy="detector_only"))
    with pytest.warns(UserWarning, match="last_wins") as caught:
        model = build_dem_matrices(
            dem,
            spec=DemMatrixSpec(merge_policy="detector_only", observable_conflicts="last_wins"),
        )
    assert len(caught) == 1
    assert model.observable_conflict_count == 2
    assert model.manifest()["observable_conflict_count"] == 2
    assert not model.manifest()["joint_distribution_preserved"]
    assert model.num_mechanisms == 1
    assert model.num_source_mechanisms == 4
    assert model.O.nnz == 0
    np.testing.assert_array_equal(model.source_to_column, [0, 0, 0, 0])


def test_correction_parity_with_more_than_255_incident_columns():
    dem = "\n".join(["error(0.5) L0"] * 257)
    model = build_dem_matrices(dem, spec=DemMatrixSpec(merge_policy="none"))
    corrections = np.ones((2, 257), dtype=np.uint8)
    corrections[1, -1] = 0
    prediction, cost = model.evaluate_corrections(corrections)
    assert prediction.dtype == np.bool_
    assert cost.dtype == np.float64
    np.testing.assert_array_equal(prediction, [[True], [False]])
    np.testing.assert_array_equal(cost, [0.0, 0.0])
