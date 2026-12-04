"""Independent probability oracles and Stim replay for the standalone DEM manager."""

import hashlib
import json
import math
import operator
import pickle
import subprocess
import sys
import warnings
from collections import defaultdict
from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext
from fractions import Fraction
from functools import reduce
from itertools import product
from pathlib import Path

import numpy as np
import pytest
import stim
from scipy.sparse import csr_matrix

import qec_decoder_sim
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

EXACT_DEM = """\
error(0.125) D0 D1 L0
error(0.25) D0 D1 L1
error(0.375) L1
error(0.25) D1 D0 L0
error(0.0625) D3 D3 L0 L0
error(0.125)
error(0.25) L0
error(0.4375) L1
detector D4
logical_observable L2
"""

NESTED_DECOMPOSED = """\
repeat 2 {
    repeat 2 {
        error(0.25) D0 D0 D2 L1 ^ D1 D2 L2 ^ L2
        error(0.125) D1 L1
        shift_detectors(0, 0, 1) 3
    }
    shift_detectors 1
}
error(0.5) L1 ^ L0 L0
error(0.25) D0 D0
detector D3
logical_observable L4
"""


def _mass(variables):
    """Enumerate joint outcomes with an exact rational weight for every error vector."""
    masses = defaultdict(Fraction)
    for choices in product((False, True), repeat=len(variables)):
        probability = math.prod(
            prior if take else 1 - prior
            for (prior, _), take in zip(variables, choices, strict=True)
        )
        parity = reduce(
            operator.xor,
            (mask for (_, mask), take in zip(variables, choices, strict=True) if take),
            0,
        )
        masses[parity] += probability
    assert sum(masses.values()) == 1
    return dict(masses)


def _model_mass(model):
    columns = np.vstack((model.H.toarray(), model.O.toarray())).T
    return _mass(
        [
            (Fraction(float(prior)), sum(int(bit) << row for row, bit in enumerate(column)))
            for prior, column in zip(model.priors, columns, strict=True)
        ]
    )


def _assert_csr_equal(actual, expected):
    assert isinstance(actual, csr_matrix) and actual.shape == expected.shape
    assert actual.dtype == expected.dtype == np.uint8
    assert actual.has_canonical_format
    for name in ("data", "indptr", "indices"):
        np.testing.assert_array_equal(getattr(actual, name), getattr(expected, name))
    assert np.all(actual.data == 1)


def _assert_replay(dem, model):
    syndrome, truth, errors = dem.compile_sampler(seed=61).sample(shots=256, return_errors=True)
    assert errors.shape == (256, len(model.source_to_column))
    assert errors.any()
    combined = np.zeros((len(errors), len(model.priors)), dtype=bool)
    for original, column in enumerate(model.source_to_column):
        combined[:, column] ^= errors[:, original]
    np.testing.assert_array_equal((model.H @ combined.T).T % 2, syndrome)
    np.testing.assert_array_equal((model.O @ combined.T).T % 2, truth)


def test_joint_distribution_keeps_aliases_logical_only_and_empty_support():
    model = build_dem_matrices(EXACT_DEM)
    assert model.H.shape == (5, 5)
    assert model.O.shape == (3, 5)
    d01, l0, l1 = 0b11, 1 << 5, 1 << 6
    expected = _mass(
        [
            (Fraction(1, 8), d01 | l0),
            (Fraction(1, 4), d01 | l1),
            (Fraction(3, 8), l1),
            (Fraction(1, 4), d01 | l0),
            (Fraction(1, 16), 0),
            (Fraction(1, 8), 0),
            (Fraction(1, 4), l0),
            (Fraction(7, 16), l1),
        ]
    )
    assert _model_mass(model) == expected
    np.testing.assert_array_equal(model.source_to_column, [0, 1, 2, 0, 3, 3, 4, 2])
    assert np.issubdtype(model.source_to_column.dtype, np.integer)
    np.testing.assert_array_equal(model.priors, [5 / 16, 1 / 4, 31 / 64, 11 / 64, 1 / 4])
    assert model.H[:, 2:].nnz == 0
    assert model.O[:, 3].nnz == 0
    _assert_replay(stim.DetectorErrorModel(EXACT_DEM), model)


def test_last_wins_is_explicit_and_changes_the_joint_distribution():
    dem = "error(0.125) D0 L0\nerror(0.25) D0 L1\nerror(0.375) D0 L2"
    exact = build_dem_matrices(dem)
    with pytest.raises(ValueError, match="(?i)observ"):
        build_dem_matrices(dem, spec=DemMatrixSpec(merge_policy="detector_only"))
    spec = DemMatrixSpec(merge_policy="detector_only", observable_conflicts="last_wins")
    with pytest.warns(UserWarning, match="(?i)observ") as emitted:
        compatible = build_dem_matrices(dem, spec=spec)
    assert len(emitted) == 1
    assert exact.manifest()["joint_distribution_preserved"] is True
    assert compatible.manifest()["joint_distribution_preserved"] is False
    assert compatible.manifest()["observable_conflict_count"] == 2
    np.testing.assert_array_equal(compatible.O.toarray(), [[0], [0], [1]])
    assert np.count_nonzero(compatible.source_to_column) == 0
    exact_mass, compatible_mass = _model_mass(exact), _model_mass(compatible)
    assert exact_mass != compatible_mass
    for syndrome in (0, 1):
        assert sum(q for mask, q in exact_mass.items() if mask & 1 == syndrome) == sum(
            q for mask, q in compatible_mass.items() if mask & 1 == syndrome
        )
    with warnings.catch_warnings(record=True) as alias_free_warnings:
        warnings.simplefilter("always")
        alias_free = build_dem_matrices("error(0.125) D0 L1\nerror(0.25) D0 L1", spec=spec)
    assert not alias_free_warnings
    assert alias_free.manifest()["joint_distribution_preserved"] is True


def test_nested_repeats_flatten_in_order_and_cancel_repeated_targets():
    dem = stim.DetectorErrorModel(NESTED_DECOMPOSED)
    with pytest.raises(ValueError, match="(?i)separator"):
        build_dem_matrices(dem)
    for policy, lineage in (
        ("none", list(range(10))),
        ("detector_and_observable", [0, 0, 1, 1, 2, 2, 3, 3, 4, 5]),
    ):
        model = build_dem_matrices(
            dem, spec=DemMatrixSpec(input_dem="decomposed", merge_policy=policy)
        )
        assert model.H.shape == (18, max(lineage) + 1)
        assert model.O.shape == (5, model.H.shape[1])
        np.testing.assert_array_equal(model.source_to_column, lineage)
        for index, detector in enumerate((1, 4, 8, 11)):
            for column in lineage[2 * index : 2 * index + 2]:
                np.testing.assert_array_equal(model.H[:, column].nonzero()[0], [detector])
                np.testing.assert_array_equal(model.O[:, column].nonzero()[0], [1])
        assert model.H[:, lineage[-2] :].nnz == 0
        np.testing.assert_array_equal(model.O[:, lineage[-2]].nonzero()[0], [1])
        assert model.O[:, -1].nnz == 0
        _assert_replay(dem, model)


def test_decomposition_components_are_correlated_parts_of_one_event():
    text = "error(0.25) D0 ^ D1 L0"
    model = build_dem_matrices(text, spec=DemMatrixSpec(input_dem="decomposed"))
    source = _mass([(Fraction(1, 4), 0b111)])
    independent = _mass([(Fraction(1, 4), 0b001), (Fraction(1, 4), 0b110)])
    assert model.H.shape == (2, 1)
    assert _model_mass(model) == source
    assert independent != source
    _assert_replay(stim.DetectorErrorModel(text), model)


@pytest.mark.parametrize(
    "priors",
    [
        (0.01, 0.02),
        (1e-45,) * 2048 + (1e-80,) * 127,
        (0.03, 0.29, 0.777, 1e-45) * 128,
        (0.0, 0.5, 1.0, 0.125),
        (1.0, 1.0, 0.0),
        (math.nextafter(1.0, 0.0), 1.0, 2**-56),
    ],
    ids=["ordinary", "tiny", "mixed", "half", "fixed-even", "near-one"],
)
def test_parity_recurrence_matches_independent_high_precision_product(priors):
    singleton = math.nextafter(1e-200, 0.0)
    text = "\n".join(
        [
            *(f"error({probability:.17g}) D0 L0" for probability in priors),
            f"error({singleton:.17g}) D1 L0",
        ]
    )
    model = build_dem_matrices(text)
    with localcontext() as context:
        context.prec = 240
        product_of_signs = math.prod(1 - 2 * Decimal.from_float(p) for p in priors)
        expected = float((1 - product_of_signs) / 2)
    assert math.isclose(float(model.priors[0]), expected, rel_tol=2e-13, abs_tol=0)
    assert model.priors[1].tobytes() == np.float64(singleton).tobytes()


@pytest.mark.parametrize("probability", ["nan", "inf", "-0.1", "1.01"])
def test_invalid_probabilities_are_rejected(probability):
    with pytest.raises(ValueError):
        build_dem_matrices(f"error({probability}) D0 L0")


@pytest.mark.parametrize(
    ("text", "d", "k", "m"),
    [
        ("", 0, 0, 0),
        ("detector D7\nlogical_observable L3", 8, 4, 0),
        ("error(0.25) L1\nlogical_observable L2", 0, 3, 1),
        ("error(0.5) D1\ndetector D4", 5, 0, 1),
        ("error(0.125)", 0, 0, 1),
    ],
)
def test_empty_and_isolated_dimensions_survive(text, d, k, m):
    model = build_dem_matrices(text)
    assert model.H.shape == (d, m)
    assert model.O.shape == (k, m)
    assert model.priors.shape == (m,)
    prediction, cost = model.evaluate_corrections(np.zeros((3, m), dtype=bool))
    assert prediction.dtype == np.bool_ and prediction.shape == (3, k)
    assert cost.dtype == np.float64 and cost.shape == (3,)
    assert not prediction.any() and not cost.any()
    prediction, cost = model.evaluate_corrections(np.zeros((0, m), dtype=bool))
    assert prediction.shape == (0, k) and cost.shape == (0,)


def test_evaluate_corrections_scores_selected_variables_and_handles_infinities():
    model = build_dem_matrices("error(0) L0\nerror(1) L1\nerror(0.5) D0 L0 L1\nerror(0.875) D0 L0")
    batch = np.array(
        [
            [0, 0, 0, 0],
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 1, 0],
            [0, 0, 0, 1],
            [0, 0, 1, 1],
        ],
        dtype=np.uint8,
    )
    prediction, cost = model.evaluate_corrections(batch)
    assert prediction.dtype == np.bool_
    assert cost.dtype == np.float64
    np.testing.assert_array_equal(prediction, [[0, 0], [1, 0], [0, 1], [1, 1], [1, 0], [0, 1]])
    np.testing.assert_array_equal(model.priors, [0.0, 1.0, 0.5, 0.875])
    np.testing.assert_allclose(
        cost, [0, np.inf, -np.inf, 0, -math.log(7), -math.log(7)], rtol=1e-15
    )
    with pytest.raises(ValueError):
        model.evaluate_corrections(np.array([[1, 1, 0, 0]], dtype=np.uint8))
    for invalid in ([[2, 0, 0, 0]], [[0, 0, 0, np.nan]], np.zeros((2, 3)), np.zeros(4)):
        with pytest.raises((TypeError, ValueError)):
            model.evaluate_corrections(np.asarray(invalid))


def test_raw_none_matches_legacy_csr_and_native_flattened_error_order():
    from qec_decoder_sim.benchmark.dem import dem_matrices, strict_dem

    circuit = stim.Circuit.generated(
        "surface_code:rotated_memory_z",
        distance=5,
        rounds=5,
        after_clifford_depolarization=0.003,
        before_round_data_depolarization=0.003,
        before_measure_flip_probability=0.003,
        after_reset_flip_probability=0.003,
    )
    for dem in (stim.DetectorErrorModel(EXACT_DEM), strict_dem(circuit, decompose_errors=False)):
        expected = dem_matrices(dem)
        actual = build_dem_matrices(dem, spec=DemMatrixSpec(merge_policy="none"))
        _assert_csr_equal(actual.H, expected.H)
        _assert_csr_equal(actual.O, expected.O)
        assert actual.priors.dtype == np.float64 and actual.priors.flags.c_contiguous
        assert actual.priors.tobytes() == expected.priors.tobytes()
        np.testing.assert_array_equal(actual.source_to_column, np.arange(len(expected.priors)))
        _assert_replay(dem, actual)


def test_identity_and_ownership_include_order_text_policy_and_detector_map():
    source = stim.DetectorErrorModel("error(0.125) D0 L0\nerror(0.25) D1 L1")
    text = str(source)
    model = build_dem_matrices(source)
    assert str(source) == text
    assert build_dem_matrices(text).model_hash == model.model_hash
    variants = (
        build_dem_matrices("\n" + text + "\n"),
        build_dem_matrices("\n".join(reversed(text.splitlines()))),
        build_dem_matrices(text, spec=DemMatrixSpec(merge_policy="none")),
        build_dem_matrices(text, detector_map=(5, 2)),
        build_dem_matrices(text, detector_map=(0, 1)),
    )
    assert len({model.model_hash, *(variant.model_hash for variant in variants)}) == 6
    caller_map = [5, 2]
    mapped = build_dem_matrices(text, detector_map=caller_map)
    caller_map[0] = 0
    assert mapped.detector_map == (5, 2)
    assert mapped.manifest()["detector_map"] == [5, 2]
    assert mapped.model_hash == variants[-2].model_hash
    manifest = model.manifest()
    assert manifest["input_dem_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert manifest["detector_map_kind"] == "local_identity"
    assert variants[-1].manifest()["detector_map_kind"] == "explicit"
    assert (
        model.model_hash
        == hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
    )
    manifest["spec"]["merge_policy"] = "corrupted"
    source.append("error", 0.25, [stim.target_logical_observable_id(0)])
    h_copy, o_copy, p_copy = model.H.tocsc(), model.O.tocsc(), model.priors.copy()
    h_copy.data[:] = 0
    o_copy.data[:] = 0
    p_copy[:] = 0
    assert model.H.nnz == model.O.nnz == 2
    assert model.manifest()["spec"]["merge_policy"] == "detector_and_observable"
    _assert_csr_equal(model.check_matrix, model.H)
    _assert_csr_equal(model.observables_matrix, model.O)
    _assert_readonly_model(model)
    restored = pickle.loads(pickle.dumps(model))
    assert restored.model_hash == model.model_hash
    assert restored.manifest() == model.manifest()
    _assert_csr_equal(restored.H, model.H)
    _assert_csr_equal(restored.O, model.O)
    np.testing.assert_array_equal(restored.priors, [0.125, 0.25])
    np.testing.assert_array_equal(restored.source_to_column, [0, 1])
    _assert_readonly_model(restored)


def _assert_readonly_model(model):
    h, o = model.H, model.O
    for array in (
        model.priors,
        model.source_to_column,
        h.data,
        h.indices,
        h.indptr,
        o.data,
        o.indices,
        o.indptr,
    ):
        assert not array.flags.writeable


def test_manifest_tracks_ordered_matrices_priors_and_lineage_independently():
    text = "error(0.125) D0 L0\nerror(0.25) D1 L1"
    original = build_dem_matrices(text).manifest()
    changes = (
        (text.replace("D0 L0", "D1 L0"), "check_matrix_sha256"),
        (text.replace("D0 L0", "D0 L1"), "observable_matrix_sha256"),
        (text.replace("0.125", "0.375"), "priors_sha256"),
        (text + "\nerror(0) D0 L0", "source_to_column_sha256"),
    )
    fields = {field for _, field in changes}
    for changed_text, changed_field in changes:
        changed = build_dem_matrices(changed_text).manifest()
        assert {field for field in fields if changed[field] != original[field]} == {changed_field}


def test_default_spec_is_frozen_and_serializes_with_version():
    spec = DemMatrixSpec()
    assert spec.to_dict() == {
        "version": 1,
        "input_dem": "raw",
        "merge_policy": "detector_and_observable",
        "observable_conflicts": "error",
    }
    assert json.loads(json.dumps(spec.to_dict())) == spec.to_dict()
    with pytest.raises(FrozenInstanceError):
        spec.merge_policy = "none"


@pytest.mark.parametrize("mapping", [(0,), (0, 0), (-1, 2), (0.5, 1), (True, 2)])
def test_detector_map_rejects_invalid_ids_and_length(mapping):
    with pytest.raises((TypeError, ValueError)):
        build_dem_matrices("error(0.125) D0 D1 L0", detector_map=mapping)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"input_dem": "other"},
        {"merge_policy": "other"},
        {"observable_conflicts": "other"},
        {"merge_policy": "none", "observable_conflicts": "last_wins"},
        {"observable_conflicts": "last_wins"},
        {"unknown": True},
        {"version": 2},
    ],
)
def test_policy_rejects_unknown_values_and_implicit_last_wins(kwargs):
    with pytest.raises((TypeError, ValueError)):
        DemMatrixSpec(**kwargs)


def test_standalone_manager_requires_no_native_decoder_or_benchmark_import(tmp_path):
    package_parent = Path(qec_decoder_sim.__file__).resolve().parents[1]
    script = """\
import importlib.abc
from pathlib import Path
import sys

package_parent = Path(sys.argv[1])
sys.path.insert(0, str(package_parent))
blocked = {
    'beliefmatching', 'chromobius', 'ldpc', 'matplotlib', 'mero_bp', 'pandas',
    'priortilt', 'pyarrow', 'pymatching', 'relay_bp', 'sinter', 'torch',
}
assert blocked.isdisjoint(sys.modules)

class BlockImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in blocked or fullname.startswith('qec_decoder_sim.benchmark'):
            raise AssertionError(f'Unexpected import {fullname}')
        return None

sys.meta_path.insert(0, BlockImports())
from qec_decoder_sim.dem_manager import build_dem_matrices
assert Path(sys.modules['qec_decoder_sim.dem_manager'].__file__).is_relative_to(package_parent)

model = build_dem_matrices('error(0.125) D0 L0\\nerror(0.25) D0 L0')
assert model.H.shape == model.O.shape == (1, 1)
assert model.priors.tolist() == [0.3125]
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
