"""Compare the explicit matrix Relay adapter against independently replayed native corrections."""

import hashlib
import json
import math

import numpy as np
import pytest
import relay_bp
import stim
from scipy.sparse import csr_matrix

from qec_decoder_sim.benchmark import (
    DatasetSpec,
    DecoderRequirements,
    DecoderSpec,
    PreparedView,
    compile_decoder,
    decoder_requirements,
)
from qec_decoder_sim.benchmark.config import BB_PROVIDER, RELAY_DEFAULTS
from qec_decoder_sim.benchmark.dataset.planning import prepare_dataset_point
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.runtime.resources import ResourceSnapshot
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

_ADAPTER = "relay_bp_matrix"
_ITERATIONS = "relay_bp.iterations"
_CONVERGED = "relay_bp.converged"
_MODEL_TEXT = """\
error(0.03) D0 L0
error(0.12) D0 L0
error(0.08) D1 D2
error(0.03) D1 D2 L1
error(0.75) L0 L1
logical_observable L2
"""
_SYNDROMES = np.array(
    [
        [0, 0, 0],
        [1, 0, 0],
        [0, 1, 1],
        [1, 0, 1],
        [1, 1, 1],
        [0, 0, 1],
    ],
    dtype=bool,
)
_BUDGETS = [
    {"pre_iter": 1, "num_sets": 0, "set_max_iter": 0, "seed": 42},
    {"pre_iter": 2, "num_sets": 2, "set_max_iter": 3, "seed": 42},
]


def _view(text=_MODEL_TEXT, *, decomposed=None):
    raw = stim.DetectorErrorModel(text)
    return PreparedView(
        "z_only",
        raw.num_detectors,
        raw.num_observables,
        tuple(1 + 2 * j for j in range(raw.num_detectors)),
        text,
        decomposed,
        hashlib.sha256(text.encode()).hexdigest(),
    )


def _assert_csr_bytes(actual, expected):
    assert isinstance(actual, csr_matrix) and actual.shape == expected.shape
    assert actual.dtype == expected.dtype
    for field in ("indptr", "indices", "data"):
        left, right = getattr(actual, field), getattr(expected, field)
        assert left.dtype == right.dtype and left.tobytes() == right.tobytes()


def _assert_batch_bytes(actual, expected):
    assert actual.metadata.keys() == expected.metadata.keys() == {_ITERATIONS, _CONVERGED}
    pairs = (
        (actual.estimated_obs_value, expected.estimated_obs_value),
        (actual.correction_weight, expected.correction_weight),
        *((actual.metadata[name], expected.metadata[name]) for name in expected.metadata),
    )
    for left, right in pairs:
        assert left.dtype == right.dtype and left.shape == right.shape
        assert left.tobytes() == right.tobytes()


@pytest.mark.parametrize("parameters", _BUDGETS, ids=["forced_initial_only", "relay_legs"])
def test_native_matrix_none_passes_legacy_arrays_and_returns_identical_rows(
    monkeypatch, parameters
):
    native_type = relay_bp.RelayDecoderF64
    captured = []

    def capture_real_native(checks, priors, **kwargs):
        captured.append((checks.copy(), priors.copy(), kwargs))
        return native_type(checks, priors, **kwargs)

    monkeypatch.setattr(relay_bp, "RelayDecoderF64", capture_real_native)
    view = _view()
    spec = DemMatrixSpec(merge_policy="none")
    raw_adapter = compile_decoder(DecoderSpec("relay_bp", parameters), view)
    matrix_adapter = compile_decoder(DecoderSpec(_ADAPTER, parameters, preprocessing=spec), view)
    assert isinstance(raw_adapter._decoder, native_type)
    assert isinstance(matrix_adapter._decoder, native_type)
    assert len(captured) == 2
    old, prepared = captured
    raw = dem_matrices(view.raw_dem)
    for checks, priors, kwargs in (old, prepared):
        _assert_csr_bytes(checks, raw.H)
        assert priors.dtype == raw.priors.dtype == np.float64
        assert priors.tobytes() == raw.priors.tobytes()
        assert kwargs == {
            key: value
            for key, value in (RELAY_DEFAULTS | parameters).items()
            if key != "implementation"
        }
    _assert_csr_bytes(raw_adapter._observables, raw.O)
    _assert_csr_bytes(matrix_adapter._observables, raw.O)
    original = raw_adapter.decode_batch(_SYNDROMES)
    actual = matrix_adapter.decode_batch(_SYNDROMES)
    _assert_batch_bytes(actual, original)
    _assert_batch_bytes(
        matrix_adapter.decode_batch(_SYNDROMES[:0]), raw_adapter.decode_batch(_SYNDROMES[:0])
    )
    assert actual.metadata[_CONVERGED][0]
    assert not actual.metadata[_CONVERGED][[3, 5]].any()
    assert actual.estimated_obs_value[5].any()
    assert actual.correction_weight[5] != 0


@pytest.mark.parametrize("parameters", _BUDGETS, ids=["forced_initial_only", "relay_legs"])
def test_native_merged_output_scores_the_selected_original_prior_correction(parameters):
    view = _view()
    spec = DemMatrixSpec()
    exposed = DecoderSpec(_ADAPTER, parameters, preprocessing=spec)
    assert decoder_requirements(exposed) == DecoderRequirements(matrix_input=True)
    matrix_decoder = compile_decoder(exposed, view)
    model = build_dem_matrices(view.raw_dem, detector_map=view.detector_map, spec=spec)
    descriptor = matrix_decoder.descriptor
    weight = descriptor.correction_weight
    assert (weight.formula, weight.variable_domain, weight.probability_source, weight.log_base) == (
        "prior_log_odds_sum",
        "dem_matrix_variable",
        "dem_matrix_original_priors",
        "e",
    )
    assert weight.model_hash == model.model_hash
    assert descriptor.dem_kind == "raw" and descriptor.batch_invariant
    assert descriptor.metadata_schema.names == (_ITERATIONS, _CONVERGED)
    artifact = matrix_decoder.weight_artifact
    canonical = json.dumps(
        artifact, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    assert hashlib.sha256(canonical).hexdigest() == model.model_hash
    assert artifact == model.manifest()
    artifact["spec"]["merge_policy"] = "none"
    assert matrix_decoder.weight_artifact == model.manifest()

    checks = csr_matrix([[1, 0, 0, 0], [0, 1, 1, 0], [0, 1, 1, 0]], dtype=np.uint8)
    observables = np.array([[1, 0, 0, 1], [0, 0, 1, 1], [0, 0, 0, 0]], dtype=np.uint8)
    np.testing.assert_array_equal(model.source_to_column, [0, 0, 1, 2, 3])
    _assert_csr_bytes(model.H, checks)
    np.testing.assert_array_equal(model.O.toarray(), observables)
    np.testing.assert_allclose(model.priors, [0.1428, 0.08, 0.03, 0.75], rtol=0, atol=1e-16)
    native_parameters = RELAY_DEFAULTS | parameters
    native_parameters.pop("implementation")
    oracle = relay_bp.RelayDecoderF64(checks, model.priors, **native_parameters)
    actual = matrix_decoder.decode_batch(_SYNDROMES)
    actual.validate(descriptor.metadata_schema, num_observables=3, count=len(_SYNDROMES))
    for index, syndrome in enumerate(_SYNDROMES):
        result = oracle.decode_detailed(syndrome.astype(np.uint8))
        selected = result.decoding
        assert selected.dtype == np.uint8 and set(selected.tolist()) <= {0, 1}
        assert result.success == np.array_equal((checks @ selected) % 2, syndrome)
        expected_weight = math.fsum(
            math.log((1 - p) / p) for p, take in zip(model.priors, selected, strict=True) if take
        )
        assert actual.correction_weight[index] == pytest.approx(expected_weight, abs=1e-14)
        np.testing.assert_array_equal(
            actual.estimated_obs_value[index], (observables @ selected) % 2
        )
        assert actual.metadata[_ITERATIONS][index] == result.iterations
        assert actual.metadata[_CONVERGED][index] == result.success
    budget = parameters["pre_iter"] + parameters["num_sets"] * parameters["set_max_iter"]
    assert not actual.metadata[_CONVERGED][[3, 5]].any()
    np.testing.assert_array_equal(actual.metadata[_ITERATIONS][[3, 5]], [budget, budget])
    assert actual.estimated_obs_value[5].any() and actual.correction_weight[5] != 0
    assert actual.correction_weight[0] < 0


def _assert_no_native_constructor(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid matrix inputs reached native Relay construction")

    monkeypatch.setattr(relay_bp, "RelayDecoderF64", unexpected)


@pytest.mark.parametrize(
    "text", ["error(0) D0 L0", "error(1) D0 L0", "error(1) D0 L0\nerror(1) D0 L0"]
)
def test_native_adapter_rejects_effective_prior_endpoints_before_construction(monkeypatch, text):
    _assert_no_native_constructor(monkeypatch)
    with pytest.raises(ValueError, match="strictly between 0 and 1"):
        compile_decoder(DecoderSpec(_ADAPTER, preprocessing=DemMatrixSpec()), _view(text))


@pytest.mark.parametrize(
    ("preprocessing", "match"),
    [
        (None, "explicit matrix preprocessing"),
        (DemMatrixSpec(input_dem="decomposed"), "raw"),
    ],
)
def test_matrix_relay_requires_explicit_raw_preprocessing_before_native_construction(
    monkeypatch,
    preprocessing,
    match,
):
    _assert_no_native_constructor(monkeypatch)
    view = _view(decomposed="error(0.03) D0 L0 ^ D1 D2 L1\nlogical_observable L2")
    with pytest.raises(ValueError, match=match):
        compile_decoder(DecoderSpec(_ADAPTER, preprocessing=preprocessing), view)


def test_matrix_relay_admission_charges_retained_model_and_native_variables(tmp_path):
    decoders = [
        {"id": "legacy", "adapter": "relay_bp", "views": ["z_only"]},
        {
            "id": "none",
            "adapter": _ADAPTER,
            "views": ["z_only"],
            "preprocessing": {"merge_policy": "none"},
        },
        {"id": "merged", "adapter": _ADAPTER, "views": ["z_only"], "preprocessing": {}},
    ]
    spec = DatasetSpec.from_mapping(
        {
            "schema_version": 3,
            "experiment": {
                "name": "relay_matrix_admission",
                "circuit": {
                    "provider": BB_PROVIDER,
                    "provider_version": 1,
                    "parameters": {
                        "codes": ["bb72"],
                        "rounds": "nominal_distance",
                        "p_values": [0.003],
                    },
                },
            },
            "sampling": {"max_shots": 16, "root_seed": 912},
            "decoders": decoders,
            "execution": {"cpus": 1},
            "storage": {"path": str(tmp_path / "physical")},
        }
    )
    prepared = prepare_dataset_point(spec, spec.points[0])
    assert all(case.metadata == (_ITERATIONS, _CONVERGED) for case in prepared.plan.cases)
    _, runtime, _ = prepared.runtime(
        spec,
        ResourceSnapshot(cpu_limit=1, memory_limit=2 * 1024**3),
        tuple(case.id for case in spec.cases),
    )
    profiles = {profile.case_id: profile for profile in runtime.task_profiles}
    legacy, raw, merged = (profiles[label + ":z_only"] for label in ("legacy", "none", "merged"))
    raw_bytes, raw_count = prepared.matrix_resources["none:z_only"]
    merged_bytes, merged_count = prepared.matrix_resources["merged:z_only"]
    view = prepared.plan.prepared.views["z_only"]
    expected_merged = build_dem_matrices(view.raw_dem, detector_map=view.detector_map)
    assert (merged_bytes, merged_count) == (expected_merged.nbytes, expected_merged.num_mechanisms)
    assert 0 < merged_count < raw_count == stim.DetectorErrorModel(view.raw_dem).num_errors
    assert raw.model_bytes == legacy.model_bytes + raw_bytes
    assert raw.scratch_bytes_per_shot == legacy.scratch_bytes_per_shot
    assert merged.scratch_bytes_per_shot == raw.scratch_bytes_per_shot - 32 * (
        raw_count - merged_count
    )
    assert merged.model_bytes - merged_bytes == raw.model_bytes - raw_bytes - 256 * (
        raw_count - merged_count
    )
    assert merged.supports_microbatch and merged.metadata_bytes_per_shot == 5
    records = [case.record for case in prepared.cases.values()]
    native = records[0]["implementation"]["native_builds"]["relay-bp"]
    for record in records[1:]:
        assert record["implementation"]["native_builds"]["relay-bp"] == native
        assert (
            record["view"]["matrix_model_hash"]
            == record["descriptor"]["correction_weight"]["model_hash"]
        )
    assert len({case.decoder_case_id for case in prepared.cases.values()}) == 3
