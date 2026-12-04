"""Pinned native PriorTilt conformance on exact shared DEM matrices."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from math import fsum, log, log1p
from pathlib import Path
from struct import pack, unpack

import numpy as np
import pytest

from qec_decoder_sim.decoder_api import (
    DecodeContext,
    DecoderPointContext,
    PreparedView,
    ResourceContext,
)
from qec_decoder_sim.decoders import (
    DecoderSpec,
    ResolvedDecoderSpec,
    compile_resolved_decoder,
    resolve_decoder,
)
from qec_decoder_sim.decoders.adapters import priortilt
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

native = pytest.importorskip("priortilt_rs")

_SAMPLE = "00" * 32
_SPEC = DemMatrixSpec()
_MIXED_DEM = (
    (Path(__file__).parent / "extended_fixtures/aliases.dem").read_text() + "\ndetector D3\n"
)
_UNIFORM = {"ends": (), "phases": ((0.5, 0.0, 1.7, 10.0),)}
_PHASES = {
    "ends": (1, 2),
    "phases": ((0.5, 0.4, 1.4, 10.0), (1.0, 0.1, 0.2, 10.0), (0.5, 0.7, 1.6, 10.0)),
}


def _view(text=_MIXED_DEM, preprocessing=_SPEC):
    model = build_dem_matrices(text, spec=preprocessing)
    detector_map = tuple(range(model.num_detectors))
    return PreparedView(
        "xyz", model.num_detectors, model.num_observables, detector_map,
        text, None, sha256(text.encode()).hexdigest(), matrix_model=model,
    )


def _resolve(
    view, parameters=None, *, sample=_SAMPLE, randomness=None, metadata=priortilt.METADATA.names
):
    settings, rng = priortilt.resolve_priortilt(
        {} if parameters is None else parameters, DecoderPointContext(sample), randomness,
    )
    return ResolvedDecoderSpec(
        "priortilt_matrix", settings, metadata, view.matrix_model.spec,
        "priortilt-matrix-defaults-v1", rng, {}, 2, sample,
    )


def _decode(compiled, resolved, detectors, ids):
    ctx = DecodeContext(resolved.sample_set_id, np.asarray(ids, dtype=np.int64), resolved.randomness)
    return compiled.decode_batch(detectors, ctx)


def _hash_seed(*chunks):
    first_eight_bytes = sha256(b"".join(chunks)).digest()[:8]
    return unpack("<Q", first_eight_bytes)[0] % (1 << 63)


def _oracle_seeds(resolved, shot_id):
    domain = b"qec-decoder-sim/priortilt-global-shot-v1"
    requested = resolved.randomness.requested_seed
    stream = resolved.randomness.rng_stream_id.encode()
    effective = _hash_seed(
        domain, bytes(1), pack("<Q", requested), bytes.fromhex(resolved.sample_set_id),
        pack("<Q", len(stream)), stream,
    )
    seed = _hash_seed(domain, b"/shot", bytes(1), pack("<QQ", effective, shot_id))
    return effective, seed


@pytest.mark.parametrize(
    ("seed", "sample", "stream", "shot", "effective", "native_seed"),
    [
        (0, "00" * 32, "priortilt", 0, 1499289512064950346, 3636685018968745222),
        (0, "00" * 32, "priortilt", 2**63 - 1, 1499289512064950346, 8250276004894254397),
        (2**64 - 1, "ab" * 32, "β", 7, 8642745178101738573, 8328916084127794686),
        (2**64 - 1, "ab" * 32, "β-alt", 7, 3292210673686892498, 1082156928333775556),
    ],
)
def test_frozen_prior_tilt_rng_vector(seed, sample, stream, shot, effective, native_seed):
    assert priortilt.derive_priortilt_seed(seed, sample, stream) == effective
    assert priortilt.derive_priortilt_shot_seed(effective, shot) == native_seed


def test_prior_tilt_defaults_and_resolved_lock_roundtrip(monkeypatch):
    view = _view()
    resolved = _resolve(view)
    assert resolved.to_dict()["parameters"] == {
        "initial_iters": 60, "round_len": 6, "max_rounds": 6000, "precision": "float64",
        "seed": 1499289512064950346, "schedule": {"ends": [], "phases": [[0.1, 0.5, 0.8, 2.0]]},
    }
    assert resolved.randomness.requested_seed == 0
    reloaded = ResolvedDecoderSpec.from_dict(resolved.to_dict())

    def no_second_derivation(*_args):
        pytest.fail("compilation must use the resolved effective seed")

    monkeypatch.setattr(priortilt, "derive_priortilt_seed", no_second_derivation)
    compiled = priortilt.create_priortilt(view, reloaded, None)
    assert compiled.weight_artifact == view.matrix_model.manifest()
    assert compiled.descriptor.correction_weight.model_hash == view.matrix_model.model_hash


def test_standard_registry_records_loaded_native_and_selects_metadata():
    view = _view()
    spec = DecoderSpec("priortilt_matrix", metadata=(priortilt.NATIVE_CONVERGED,))
    resolved = resolve_decoder(spec, view, point=DecoderPointContext(_SAMPLE))
    receipt = resolved.implementation
    assert "qec_decoder_sim.decoders.adapters._matrix_score" in receipt["sources"]
    libraries = {item["module"]: item["sha256"] for item in receipt["dependencies"]}
    assert libraries["priortilt_rs.priortilt_rs"] == sha256(
        Path(native.priortilt_rs.__file__).read_bytes()
    ).hexdigest()
    reopened = ResolvedDecoderSpec.from_dict(resolved.to_dict())
    adapter = compile_resolved_decoder(reopened, view)
    assert adapter.descriptor.metadata_roles == (("native_converged", priortilt.NATIVE_CONVERGED),)
    result = _decode(adapter, reopened, np.zeros((1, 4), dtype=bool), [0])
    assert result.metadata[priortilt.NATIVE_CONVERGED][0]


def _native_oracle(model, resolved, native_f64):
    settings = resolved.parameters
    phases = settings["schedule"]["phases"]
    first_pp, first_pos, first_neg, first_threshold = phases[0]
    decoder = native_f64(
        model.H.tocsc(),
        np.array(model.priors),
        initial_iters=settings["initial_iters"],
        round_len=settings["round_len"],
        max_rounds=settings["max_rounds"],
        prob_positive=first_pp,
        pos_coef=first_pos,
        neg_coef=first_neg,
        threshold_factor=first_threshold,
        seed=resolved.randomness.effective_seed,
    )
    decoder.set_round_schedule(
        np.array(settings["schedule"]["ends"], dtype=np.int64),
        np.array([phase[0] for phase in phases]),
        np.array([phase[1] for phase in phases]),
        np.array([phase[2] for phase in phases]),
        np.array([phase[3] for phase in phases]),
    )
    return decoder


@pytest.mark.parametrize("schedule", [_UNIFORM, _PHASES], ids=["uniform", "three_phases"])
def test_native_correction_oracle_on_shared_model(schedule, monkeypatch):
    view = _view()
    model = view.matrix_model
    resolved = _resolve(view, {
        "initial_iters": 1, "round_len": 1, "max_rounds": 3, "seed": 7, "schedule": schedule,
    }, randomness={"rng_stream_id": "独立"})
    native_f64 = native.PriorTiltDecoder
    calls = []

    class ObserveScalar:
        """Capture the returned correction while exercising the installed F64 engine."""

        def __init__(self, checks, priors, **options):
            assert checks.format == "csc" and checks.has_canonical_format
            np.testing.assert_array_equal(checks.toarray(), model.H.toarray())
            np.testing.assert_array_equal(priors, model.priors)
            assert options["neg_coef"] == schedule["phases"][0][2]
            self.decoder = native_f64(checks, priors, **options)

        def __getattr__(self, name):
            return getattr(self.decoder, name)

        @property
        def seed(self):
            return self.decoder.seed

        @seed.setter
        def seed(self, value):
            self.decoder.seed = value

        def decode(self, syndrome):
            correction = self.decoder.decode(syndrome)
            calls.append((self.decoder.seed, correction.copy()))
            return correction

        def decode_batch(self, *_args):
            pytest.fail("PriorTilt adapter must return only compact owning batch outputs")

    monkeypatch.setattr(native, "PriorTiltDecoder", ObserveScalar)
    adapter = priortilt.create_priortilt(view, resolved, None)
    comparator = _native_oracle(model, resolved, native_f64)
    syndromes = np.asarray(
        [[1, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 1], [0, 1, 1, 0], [1, 0, 0, 1]],
        dtype=np.uint8,
    )[:, ::-1].copy()[:, ::-1]
    shot_ids = [42, 0, 7, 11, 2**63 - 1]
    result = _decode(adapter, resolved, syndromes, shot_ids)
    assert len(calls) == len(syndromes)
    assert result.estimated_obs_value.shape == (len(syndromes), 3)
    assert result.estimated_obs_value.dtype == np.bool_
    assert result.correction_weight.dtype == np.float64
    assert model.detector_map == (0, 1, 2, 3)
    assert model.num_source_mechanisms == 7 and model.num_mechanisms == 6
    assert model.H[:, 0].toarray().tolist() == model.H[:, 1].toarray().tolist()
    assert model.O[:, 0].toarray().tolist() != model.O[:, 1].toarray().tolist()
    assert model.priors[2] == pytest.approx(0.01 + 0.005 - 2 * 0.01 * 0.005)
    assert model.H[:, -1].nnz == 0 and model.O[:, -1].nnz == 1

    for row, ((seed, correction), syndrome, shot) in enumerate(
        zip(calls, syndromes, shot_ids, strict=True)
    ):
        effective, expected_seed = _oracle_seeds(resolved, shot)
        assert effective == resolved.randomness.effective_seed
        assert seed == expected_seed
        comparator.seed = expected_seed
        dev = comparator.decode(syndrome.copy())
        np.testing.assert_array_equal(correction, dev)
        observable = (model.O.toarray() @ dev) % 2
        computed_syndrome = (model.H.toarray() @ dev) % 2
        cost = fsum(log1p(-p) - log(p) for p, selected in zip(model.priors, dev, strict=True)
                    if selected)
        np.testing.assert_array_equal(result.estimated_obs_value[row], observable)
        assert result.correction_weight[row] == pytest.approx(cost, abs=1e-12, rel=1e-12)
        assert result.metadata[priortilt.CONSISTENT][row] == np.array_equal(
            computed_syndrome, syndrome
        )
        assert result.metadata[priortilt.NATIVE_CONVERGED][row] == comparator.converge
        assert result.metadata[priortilt.ITERATIONS][row] == comparator.iterations <= 4
        assert result.metadata[priortilt.ROUNDS][row] == comparator.rounds <= 3
    assert result.metadata[priortilt.NATIVE_CONVERGED].tolist()[1:3] == [True, False]
    assert result.metadata[priortilt.CONSISTENT].tolist()[1:3] == [True, False]
    assert result.metadata[priortilt.ITERATIONS].dtype == np.uint64
    assert result.metadata[priortilt.ROUNDS].dtype == np.uint64
    assert result.metadata[priortilt.NATIVE_CONVERGED].dtype == np.bool_


def test_phase_boundaries_drive_known_logical_only_correction():
    view = _view("error(0.1) L0\ndetector D0\n")
    phase_a = (0.0, 0.0, 2.0, 3.0)
    phase_b = (1.0, 0.0, 0.0, 3.0)
    for budget, expected in ((1, True), (2, False), (3, True)):
        resolved = _resolve(view, {
            "initial_iters": 1, "round_len": 1, "max_rounds": budget,
            "schedule": {"ends": [1, 2], "phases": [phase_a, phase_b, phase_a]},
        })
        adapter = priortilt.create_priortilt(view, resolved, None)
        result = _decode(adapter, resolved, np.ones((1, 1), dtype=bool), [0])
        assert result.estimated_obs_value[0, 0] == expected
        assert result.correction_weight[0] == pytest.approx(log(9) if expected else 0.0)
        assert result.metadata[priortilt.ITERATIONS][0] == budget + 1
        assert result.metadata[priortilt.ROUNDS][0] == budget
        assert not result.metadata[priortilt.NATIVE_CONVERGED][0]
        assert not result.metadata[priortilt.CONSISTENT][0]


def test_active_per_shot_seed_survives_reuse_permutation_and_metadata_selection():
    view = _view("error(0.1) L0\ndetector D0\n")
    settings = {"initial_iters": 1, "round_len": 1, "max_rounds": 1, "schedule": _UNIFORM}
    resolved = _resolve(view, settings, metadata=(priortilt.CONSISTENT,))
    adapter = priortilt.create_priortilt(view, resolved, None)
    another = priortilt.create_priortilt(view, ResolvedDecoderSpec.from_dict(resolved.to_dict()), None)
    shots = np.arange(8, dtype=np.int64)
    detectors = np.ones((8, 1), dtype=bool)
    result = _decode(adapter, resolved, detectors, shots)
    saved = result.estimated_obs_value.copy()
    assert set(saved[:, 0]) == {False, True}
    order = np.array([7, 0, 2, 5, 1, 4, 6, 3])
    reused = _decode(adapter, resolved, detectors[order], shots[order])
    split = _decode(another, resolved, detectors[order[:3]], shots[order[:3]])
    np.testing.assert_array_equal(reused.estimated_obs_value, saved[order])
    np.testing.assert_array_equal(split.estimated_obs_value, saved[order[:3]])
    np.testing.assert_array_equal(result.estimated_obs_value, saved)
    assert result.estimated_obs_value.flags.writeable is False
    assert not np.shares_memory(result.estimated_obs_value, reused.estimated_obs_value)
    assert adapter.descriptor.metadata_roles == (("syndrome_consistent", priortilt.CONSISTENT),)
    assert adapter.descriptor.iteration_units == ()
    other_stream = _resolve(view, settings, randomness={"rng_stream_id": "alternative"})
    assert other_stream.randomness.effective_seed != resolved.randomness.effective_seed


def test_zero_budget_distinguishes_native_predicate_and_correction_consistency():
    view = _view("detector D0\nlogical_observable L0\n")
    resolved = _resolve(view, {"initial_iters": 0, "max_rounds": 0})
    adapter = priortilt.create_priortilt(view, resolved, None)
    detectors = np.array([[True], [False], [True]], dtype=bool)
    outputs = _decode(adapter, resolved, detectors, [0, 1, 2])
    assert not outputs.estimated_obs_value.any() and not outputs.correction_weight.any()
    assert outputs.metadata[priortilt.CONSISTENT].tolist() == [False, True, False]
    assert not outputs.metadata[priortilt.NATIVE_CONVERGED].any()
    assert not outputs.metadata[priortilt.ITERATIONS].any()
    empty = _decode(adapter, resolved, detectors[:0], [])
    assert empty.estimated_obs_value.shape == (0, 1)


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ({"seed": -1}, "seed"),
        ({"seed": 2**64}, "seed"),
        ({"precision": "float32"}, "float64"),
        ({"round_len": 0}, "round_len"),
        ({"max_rounds": 2**63 - 1}, "total iteration budget"),
        ({"schedule": {"ends": [0], "phases": [_UNIFORM["phases"][0]] * 2}}, "schedule end"),
        ({"schedule": {"ends": [2, 1], "phases": [_UNIFORM["phases"][0]] * 3}}, "increasing"),
        ({"schedule": {"ends": [2], "phases": [_UNIFORM["phases"][0]]}}, "more phase"),
        ({"schedule": {"ends": [], "phases": [[0.1, 0.5, -0.8, 2.0]]}}, "neg_coef"),
        ({"schedule": {"ends": [], "phases": [[1.1, 0.5, 0.8, 2.0]]}}, "prob_positive"),
        ({"schedule": {"ends": [], "phases": [[0.1, float("inf"), 0.8, 2.0]]}}, "finite"),
        ({"schedule": {"ends": [], "phases": [[0.1, 0.8, 2.0]]}}, "four coefficients"),
        ({"neg_coef": 0.8}, "unknown keys"),
    ],
)
def test_invalid_parameters(parameters, message):
    with pytest.raises(ValueError, match=message):
        _resolve(_view(), parameters)


@pytest.mark.parametrize("probability", ["0", "0.5", "0.9", "1e-310"])
def test_invalid_priors_fail_before_native(probability):
    view = _view(f"error({probability}) D0 L0\n")
    resolved = _resolve(view)
    with pytest.raises(ValueError, match="prior range"):
        priortilt.estimate_priortilt(view, resolved)


def test_resource_admission_and_pre_native_input_validation(monkeypatch):
    view = _view()
    resolved = _resolve(view)
    adapter = priortilt.create_priortilt(view, resolved, None)
    estimate = priortilt.estimate_priortilt(view, resolved)
    assert estimate.construction_peak_bytes > estimate.retained_bytes
    assert estimate.output_bytes_per_shot == 3 + 8 + 8 + 8 + 1 + 1
    assert estimate.kind == "conservative" and estimate.threads == 1
    with pytest.raises(ValueError, match="admitted workspace"):
        priortilt.create_priortilt(view, resolved, ResourceContext(max_workspace_bytes=1))
    with pytest.warns(UserWarning, match="Detector-only DEM merge"):
        wrong = _view(
            preprocessing=DemMatrixSpec(
                merge_policy="detector_only", observable_conflicts="last_wins",
            )
        )
    with pytest.raises(ValueError, match="joint-support"):
        priortilt.estimate_priortilt(wrong, _resolve(wrong))

    def unexpected(*_args, **_kwargs):
        pytest.fail("invalid input entered native decode")

    monkeypatch.setattr(adapter, "_native", unexpected)
    with pytest.raises(ValueError, match="shape"):
        _decode(adapter, resolved, np.zeros((1, 2), dtype=bool), [0])
    with pytest.raises(ValueError, match="shape"):
        _decode(adapter, resolved, np.zeros((1, 4), dtype=np.float64), [0])
    with pytest.raises(ValueError, match="binary"):
        _decode(adapter, resolved, np.array([[0, 0, 0, 2]], dtype=np.uint8), [0])
    with pytest.raises(ValueError, match="one entry per row"):
        _decode(adapter, resolved, np.zeros((1, 4), dtype=bool), [0, 1])
    wrong_sample = replace(resolved, sample_set_id="01" * 32)
    with pytest.raises(ValueError, match="sample/RNG"):
        _decode(adapter, wrong_sample, np.zeros((1, 4), dtype=bool), [0])
