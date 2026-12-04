"""Exercise matrix-aware preparation through the public API and dataset runtime."""

import base64
import hashlib
import json
import os
import pickle
import sys
from dataclasses import replace

import numpy as np
import pytest
import yaml

from qec_decoder_sim.benchmark import (
    DatasetSpec,
    DecoderRequirements,
    DecoderSpec,
    ExperimentSpec,
    PreparedView,
    SamplingIdentity,
    adapters,
    compile_decoder,
    decoder_requirements,
    open_dataset,
    preflight_dataset,
    run_dataset,
)
from qec_decoder_sim.benchmark.config import BB_PROVIDER, COLOR_PROVIDER, GENERATOR, NOISE_KNOBS
from qec_decoder_sim.benchmark.dataset import identity, repository
from qec_decoder_sim.benchmark.dataset.planning import prepare_dataset_point
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.prepare import prepare_point
from qec_decoder_sim.benchmark.runtime.resources import discover_resources
from qec_decoder_sim.benchmark.sampling import DemSampler, unpack_detectors
from qec_decoder_sim.benchmark.serial import PointExecutor, PointPlan
from qec_decoder_sim.benchmark.storage.coordinator import run_lock
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

_METADATA = "fixture.syndrome_weight"
_PLUGIN = "qec_temporary_matrix_client"
_PLUGIN_TEXT = """\
from dataclasses import replace

import numpy as np

from qec_decoder_sim.benchmark import (
    CorrectionWeightSpec, DecoderBatch, DecoderDescriptor, DecoderRequirements,
    MetadataField, MetadataSchema,
)


class MatrixDecoder:
    def __init__(self, view, parameters):
        assert view.matrix_model is not None
        self.view = view
        self.model = view.matrix_model
        self.parameters = dict(parameters)
        weight = CorrectionWeightSpec(
            'prior_log_odds_sum', 'dem_matrix_variable', 'dem_matrix_original_priors',
            self.model.model_hash,
        )
        self.descriptor = DecoderDescriptor(
            weight, MetadataSchema((MetadataField('fixture.syndrome_weight', 'uint32'),)),
            dem_kind=self.model.spec.input_dem, batch_invariant=True,
        )

    def decode_batch(self, detectors):
        assert detectors.dtype == np.bool_ and detectors.shape[1] == self.model.num_detectors
        corrections = np.zeros((len(detectors), self.model.num_mechanisms), dtype=bool)
        if self.model.num_mechanisms:
            corrections[:, 0] = detectors.any(axis=1)
        predictions, weights = self.model.evaluate_corrections(corrections)
        return DecoderBatch(predictions, weights, {
            'fixture.syndrome_weight': detectors.sum(axis=1, dtype=np.uint32),
        })


class LegacyDecoder:
    def __init__(self, view):
        assert view.matrix_model is None and view.decomposed_dem is not None
        self.view = view
        self.descriptor = DecoderDescriptor(CorrectionWeightSpec(
            'prior_log_odds_sum', 'fixture_variable', 'fixture_prior', view.model_hash,
        ), batch_invariant=True)

    def decode_batch(self, detectors):
        return DecoderBatch(
            np.zeros((len(detectors), self.view.num_observables), dtype=bool),
            np.zeros(len(detectors), dtype=np.float64),
        )


def alpha(view, parameters):
    return MatrixDecoder(view, parameters)


def beta(view, parameters):
    decoder = MatrixDecoder(view, parameters)
    decoder.weight_artifact = decoder.model.manifest()
    return decoder


def assert_decomposed(view, parameters):
    assert view.decomposed_dem is not None
    return MatrixDecoder(view, parameters)


def legacy(view, parameters):
    return LegacyDecoder(view)


def invalid(view, parameters):
    decoder = beta(view, parameters)
    defect = parameters['defect']
    desc = decoder.descriptor
    weight = desc.correction_weight
    if defect == 'reference':
        weight = replace(weight, variable_domain='dem_mechanism', probability_source='raw_dem')
    elif defect == 'hash':
        weight = replace(weight, model_hash='f' * 64)
    decoder.descriptor = replace(desc, correction_weight=weight)
    if defect == 'kind':
        decoder.descriptor = replace(decoder.descriptor, dem_kind='decomposed')
    if defect == 'artifact':
        decoder.weight_artifact['num_mechanisms'] += 1
    return decoder


alpha.requirements = beta.requirements = invalid.requirements = DecoderRequirements(matrix_input=True)
assert_decomposed.requirements = DecoderRequirements(decomposed=True, matrix_input=True)
"""

# Protocol-4 output from untouched main cf17aaa, with only the four
# repository dataclasses and their tuples, integers, strings and booleans.
_LEGACY_SLOTS = (
    "gASVWwEAAAAAAAAojCBxZWNfZGVjb2Rlcl9zaW0uYmVuY2htYXJrLm1vZGVsc5SMDFByZXBhcmVkVmlld5ST"
    "lCmBlF2UKIwDeHl6lEsCSwFLAEsBhpSME2Vycm9yKDAuMSkgRDAgRDEgTDCUTowIb2xkLXZpZXeUiWVijCJx"
    "ZWNfZGVjb2Rlcl9zaW0uYmVuY2htYXJrLmFkYXB0ZXJzlIwTRGVjb2RlclJlcXVpcmVtZW50c5STlCmBlF2U"
    "KImJZWJoCYwLRGVjb2RlclNwZWOUk5QpgZRdlCiMCHJlbGF5X2JwlIwgcWVjX2RlY29kZXJfc2ltLmJlbmNo"
    "bWFyay5jb25maWeUjA5fRnJvemVuTWFwcGluZ5STlCmBlF2UKWFiTmViaBOMC0RlY29kZXJDYXNllJOUKYGU"
    "XZQojAlyZWxheTp4eXqUjAVyZWxheZRoEmgFaBUpgZRdlClhYillYnSULg=="
)


@pytest.fixture
def staged_factory(tmp_path, monkeypatch):
    module_root = tmp_path / "external-client"
    module_root.mkdir()
    (module_root / f"{_PLUGIN}.py").write_text(_PLUGIN_TEXT, encoding="utf-8")
    monkeypatch.syspath_prepend(str(module_root))
    monkeypatch.delitem(sys.modules, _PLUGIN, raising=False)
    try:
        yield
    finally:
        sys.modules.pop(_PLUGIN, None)


def _entry(label, *, factory="alpha", mode="xyz", preprocessing=None, parameters=None):
    record = {
        "id": label,
        "adapter": f"{_PLUGIN}:{factory}",
        "views": [mode],
        "metadata": [] if factory == "legacy" else [_METADATA],
        "parameters": {} if parameters is None else parameters,
    }
    if preprocessing is not None:
        record["preprocessing"] = preprocessing
    return record


def _surface_mapping(path, cases, *, cpus=1, shots=17, p=0.003):
    return {
        "schema_version": 3,
        "experiment": {
            "name": "matrix_preparation",
            "circuit": {
                "provider": GENERATOR,
                "provider_version": 1,
                "parameters": {
                    "distances": [3],
                    "rounds": 3,
                    "p_values": [p],
                    "noise": dict.fromkeys(NOISE_KNOBS, "p"),
                },
            },
        },
        "sampling": {"root_seed": 442, "max_shots": shots},
        "decoders": cases,
        "execution": {"cpus": cpus, "tuning": {"task_shots": 7, "decoder_microbatch_shots": 3}},
        "storage": {"path": str(path), "compaction": False},
    }


def _plan(spec):
    return PointPlan(
        prepare_point(spec.points[0], spec.cases), spec.sampling, spec.cases, dataset_semantics=True
    )


def _artifact_model(snapshot):
    manifest = json.loads(snapshot.read_case_artifact("weight.json"))
    spec = DemMatrixSpec(**manifest["spec"])
    text = snapshot.read_case_artifact(f"view.{spec.input_dem}.dem").decode()
    row_map = json.loads(snapshot.read_case_artifact("detector_map.json"))
    expected = build_dem_matrices(text, detector_map=row_map, spec=spec)
    assert manifest == expected.manifest()
    record = snapshot.state.record
    assert record["descriptor"]["correction_weight"]["model_hash"] == expected.model_hash
    assert record["view"]["matrix_model_hash"] == expected.model_hash
    assert record["view"]["preprocessing"] == spec.to_dict()
    return expected


def _rows(reader, case_id):
    rows = {}
    for shot in reader.iter_shots(decoder_case_id=case_id):
        assert shot.shot_id not in rows
        rows[shot.shot_id] = (
            shot.actual_obs_value.tobytes(),
            shot.estimated_obs_value.tobytes(),
            shot.correction_weight,
            dict(shot.metadata),
        )
    return rows


def test_old_slotted_dataclasses_restore_absent_preprocessing_fields():
    data = base64.b64decode(_LEGACY_SLOTS, validate=True)
    assert hashlib.sha256(data).hexdigest() == (
        "3e8fb98098f2dece3cb43663f3927a4aae287c6ee8595ebcedc88b4ad12dd76c"
    )
    view, requirements, spec, case = pickle.loads(data)
    assert view == PreparedView("xyz", 2, 1, (0, 1), "error(0.1) D0 D1 L0", None, "old-view")
    assert view.matrix_model is None
    assert requirements == DecoderRequirements() and requirements.matrix_input is False
    assert spec == DecoderSpec("relay_bp") and spec.preprocessing is None
    assert case.preprocessing is None
    assert set(case.to_dict()) == {"id", "decoder", "adapter", "mode", "parameters", "metadata"}


def test_v3_yaml_resolves_preprocessing_separately_from_parameters(tmp_path, staged_factory):
    cases = [
        _entry("alpha", preprocessing={}, parameters={"opaque": [1, 2]}),
        _entry("legacy", factory="legacy"),
    ]
    mapping = _surface_mapping(tmp_path / "dataset", cases)
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(mapping), encoding="utf-8")
    spec = DatasetSpec.from_yaml(path)
    alpha, legacy = spec.cases
    assert alpha.preprocessing == DemMatrixSpec()
    assert alpha.parameter_dict() == {"opaque": [1, 2]}
    assert alpha.to_dict()["preprocessing"] == DemMatrixSpec().to_dict()
    assert legacy.preprocessing is None
    assert "preprocessing" not in legacy.to_dict()
    assert decoder_requirements(alpha) == DecoderRequirements(matrix_input=True)
    assert decoder_requirements(legacy) == DecoderRequirements(decomposed=True)
    options = replace(alpha, preprocessing=DemMatrixSpec(input_dem="decomposed"))
    assert decoder_requirements(options) == DecoderRequirements(decomposed=True, matrix_input=True)
    executor = PointExecutor(_plan(spec))
    assert executor.decoders[alpha.id].parameters == {"opaque": (1, 2)}
    assert executor.views[legacy.id].matrix_model is None
    assert executor.views[legacy.id].decomposed_dem is not None


@pytest.mark.parametrize(
    "block",
    [
        None,
        [],
        {"bogus": 1},
        {"merge_policy": "nonsense"},
        {"observable_conflicts": "last_wins"},
        {"input_dem": "circuit"},
    ],
)
def test_v3_rejects_malformed_explicit_preprocessing(tmp_path, block):
    candidate = _entry("matrix")
    candidate["preprocessing"] = block
    with pytest.raises(
        (TypeError, ValueError), match="(?i)preprocessing|input_dem|merge_policy|conflicts"
    ):
        DatasetSpec.from_mapping(_surface_mapping(tmp_path, [candidate]))


@pytest.mark.parametrize("version", [1, 2])
def test_fixed_schema_case_serialization_stays_legacy_and_rejects_preprocessing(tmp_path, version):
    cases = [{"id": "relay", "adapter": "relay_bp"}]
    data = _surface_mapping(tmp_path, cases)
    data["schema_version"] = version
    data["sampling"] = {"backend": "dem", "root_seed": 442, "shots_per_point": 17}
    if version == 1:
        experiment = data["experiment"]
        circuit = experiment.pop("circuit")
        experiment.update(circuit["parameters"], generator=GENERATOR, modes=["xyz"])
    else:
        cases[0]["views"] = ["xyz"]
        data["experiment"]["circuit"] = {
            "provider": COLOR_PROVIDER,
            "provider_version": 1,
            "parameters": {
                "distances": [3],
                "rounds": "distance",
                "p_values": [0.003],
                "memory_basis": "Z",
                "noise_profile": "chromobius.uniform_depolarizing.v1",
                "convert_to_cz": False,
            },
        }
    [case] = ExperimentSpec.from_mapping(data).cases
    assert case.preprocessing is None
    assert set(case.to_dict()) == {"id", "decoder", "adapter", "mode", "parameters", "metadata"}
    cases[0]["preprocessing"] = {}
    with pytest.raises(ValueError, match="preprocessing"):
        ExperimentSpec.from_mapping(data)


@pytest.mark.parametrize(
    "adapter", ["pymatching", "relay_bp", "chromobius_stock", f"{_PLUGIN}:legacy"]
)
def test_matrix_preprocessing_requires_declared_adapter_capability(
    tmp_path, staged_factory, adapter
):
    case = {"id": "unsupported", "adapter": adapter, "views": ["xyz"], "preprocessing": {}}
    path = tmp_path / "dataset"
    with pytest.raises(ValueError, match="(?i)preprocess|matrix"):
        spec = DatasetSpec.from_mapping(_surface_mapping(path, [case]))
        preflight_dataset(spec)
    assert not path.exists()


def test_executor_shares_selected_model_and_isolates_derivatives_and_pickle(
    tmp_path, monkeypatch, staged_factory
):
    cases = [
        _entry("alpha", preprocessing={}),
        _entry("beta", preprocessing={}, factory="beta"),
        _entry("decomp", preprocessing={"input_dem": "decomposed"}),
        _entry("both", preprocessing={}, factory="assert_decomposed"),
    ]
    spec = DatasetSpec.from_mapping(_surface_mapping(tmp_path, cases))
    plan = _plan(spec)
    base = plan.prepared.views["xyz"]
    assert base.decomposed_dem is not None and base.matrix_model is None
    built = []

    def observe_build(*args, **kwargs):
        model = build_dem_matrices(*args, **kwargs)
        built.append(model)
        return model

    monkeypatch.setattr(adapters, "build_dem_matrices", observe_build)
    executor = PointExecutor(plan)
    first, second, decomp, both = [executor.views[c.id] for c in spec.cases]
    assert first.decomposed_dem is second.decomposed_dem is None
    assert decomp.decomposed_dem == both.decomposed_dem == base.decomposed_dem
    assert first.matrix_model is second.matrix_model is both.matrix_model
    assert decomp.matrix_model is not first.matrix_model
    assert built == [first.matrix_model, decomp.matrix_model]
    for case in spec.cases:
        view = executor.views[case.id]
        bundle = identity.build_case_identity(plan, case, executor.decoders[case.id], view=view)
        assert bundle.files["weight.json"] == identity.canonical_json(view.matrix_model.manifest())
    assert len(built) == 2
    assert [executor.decoders[c.id].model for c in spec.cases] == [
        first.matrix_model,
        second.matrix_model,
        decomp.matrix_model,
        both.matrix_model,
    ]
    for view, dem in ((first, base.raw_dem), (decomp, base.decomposed_dem)):
        model = view.matrix_model
        assert model.detector_map == base.detector_map
        expected = build_dem_matrices(dem, detector_map=base.detector_map, spec=model.spec)
        assert model.model_hash == expected.model_hash
        assert (model.H != expected.H).nnz == (model.O != expected.O).nnz == 0
        np.testing.assert_array_equal(model.priors, expected.priors)
    packed = pickle.dumps(plan)
    assert b"DemMatrixModel" not in packed
    assert pickle.loads(packed).prepared.views["xyz"].matrix_model is None
    assert base.matrix_model is None
    isolated = _plan(replace(spec, cases=spec.cases[:2])).prepared.views["xyz"]
    assert isolated.decomposed_dem is None and isolated.model_hash == first.model_hash
    direct = compile_decoder(
        DecoderSpec(f"{_PLUGIN}:alpha", preprocessing=DemMatrixSpec()), isolated
    )
    assert direct.descriptor == executor.descriptors["alpha:xyz"]
    assert direct.model.model_hash == first.matrix_model.model_hash
    with pytest.raises(ValueError, match="matrix_model input DEM"):
        replace(first, raw_dem=first.raw_dem + "\n")
    from_decomposition = DecoderSpec(
        f"{_PLUGIN}:alpha", preprocessing=DemMatrixSpec(input_dem="decomposed")
    )
    with pytest.raises(ValueError, match="(?i)decomposed"):
        compile_decoder(from_decomposition, isolated)


@pytest.mark.parametrize("defect", ["reference", "hash", "kind", "artifact"])
def test_rejects_mismatched_matrix_descriptor_or_artifact_before_writing(
    tmp_path, staged_factory, defect
):
    case = _entry("invalid", factory="invalid", parameters={"defect": defect}, preprocessing={})
    path = tmp_path / "dataset"
    spec = DatasetSpec.from_mapping(_surface_mapping(path, [case]))
    with pytest.raises(ValueError, match="(?i)matrix|artifact|descriptor|decomposed"):
        preflight_dataset(spec)
    assert not path.exists()


def test_bb_observable_order_and_projected_detector_indices_are_unchanged(tmp_path, staged_factory):
    case = _entry("matrix", preprocessing={"merge_policy": "none"})
    case["views"] = ["xyz", "z_only"]
    mapping = _surface_mapping(tmp_path, [case])
    mapping["experiment"]["circuit"] = {
        "provider": BB_PROVIDER,
        "provider_version": 1,
        "parameters": {"codes": ["bb72"], "p_values": [0.003], "rounds": "nominal_distance"},
    }
    spec = DatasetSpec.from_mapping(mapping)
    executor = PointExecutor(_plan(spec))
    result = executor.evaluate(0, 17)
    full = executor.sampler.block(0)
    for batch in result.batches:
        view = executor.views[batch.decoder_case_id]
        model = view.matrix_model
        legacy = dem_matrices(view.raw_dem)
        assert model.num_observables == 12
        assert (model.O != legacy.O).nnz == 0
        assert (model.H != legacy.H).nnz == 0
        np.testing.assert_array_equal(model.priors, legacy.priors)
        detectors = unpack_detectors(full.packed_detectors, executor.sampling_model.num_detectors)
        np.testing.assert_array_equal(batch.actual_obs_value, full.actual_obs_value)
        np.testing.assert_array_equal(
            batch.decoder.metadata[_METADATA], detectors[:, view.detector_map].sum(axis=1)
        )
    assert len(executor.views["matrix:z_only"].detector_map) < len(
        executor.views["matrix:xyz"].detector_map
    )


def test_spawned_cases_reproduce_artifacts_and_share_existing_sample_prefix(
    tmp_path, staged_factory
):
    path = tmp_path / "dataset"
    cap = 17
    old = {
        "id": "relay",
        "adapter": "relay_bp",
        "views": ["z_only"],
        "parameters": {"stop_nconv": 1},
    }
    base_spec = DatasetSpec.from_mapping(_surface_mapping(path, [old], shots=cap))
    assert run_dataset(base_spec).complete
    reader = open_dataset(path)
    [original] = reader.iter_cases()
    old_id = original.row["decoder_case_id"]
    before = _rows(reader, old_id)
    assert set(before) == set(range(cap))
    cases = [
        old,
        _entry("none", mode="z_only", preprocessing={"merge_policy": "none"}),
        _entry("merged", mode="z_only", preprocessing={}),
        _entry("decomposed", mode="z_only", preprocessing={"input_dem": "decomposed"}),
    ]
    cpus = min(2, discover_resources().cpu_limit)
    spec = DatasetSpec.from_mapping(_surface_mapping(path, cases, cpus=cpus, shots=cap + 4))
    assert preflight_dataset(spec)["max_additional_decoder_rows"] == 3 * (cap + 4) + 4
    events = []
    assert run_dataset(spec, on_progress=events.append).complete
    if cpus > 1:
        assert any(
            event["worker_pid"] != os.getpid() for event in events if event["event"] == "completed"
        )
    assert reader.verify().to_pylist() == reader.summary().to_pylist()
    snapshots = {case.row["decoder"]: case for case in reader.iter_cases()}
    assert set(snapshots) == {"relay", "none", "merged", "decomposed"}
    assert snapshots["relay"].state.record == original.state.record
    assert "matrix_model_hash" not in original.state.record["view"]
    after = _rows(reader, old_id)
    assert set(after) == set(range(cap + 4))
    assert {shot: after[shot] for shot in before} == before
    assert len({case.row["decoder_case_id"] for case in snapshots.values()}) == 4
    for key in ("dataset_id", "physical_point_id", "point_store_id", "sample_set_id"):
        assert {case.row[key] for case in snapshots.values()} == {original.row[key]}
    for label in ("none", "merged", "decomposed"):
        snapshot = snapshots[label]
        model = _artifact_model(snapshot)
        rows = _rows(reader, snapshot.row["decoder_case_id"])
        assert set(rows) == set(range(cap + 4))
        assert {i: row[0] for i, row in rows.items()} == {i: row[0] for i, row in after.items()}
        sampler = DemSampler(
            snapshot.read_point_artifact("sampling.raw.dem").decode(),
            SamplingIdentity(**snapshot.manifest["sampling_identity"]),
            cap + 4,
        )
        sample = sampler.block(0)
        assert model.detector_map == tuple(
            json.loads(original.read_case_artifact("detector_map.json"))
        )
        projected = unpack_detectors(sample.packed_detectors, sampler.dem.num_detectors)[
            :, model.detector_map
        ]
        expected = projected.sum(axis=1, dtype=np.uint32)
        assert expected.any()
        np.testing.assert_array_equal([rows[i][3][_METADATA] for i in range(cap + 4)], expected)


def test_policy_identity_and_forced_artifact_prefix_collision(
    tmp_path, monkeypatch, staged_factory
):
    first = _entry("matrix", preprocessing={})
    second = _entry("matrix", preprocessing={"merge_policy": "none"})
    left = DatasetSpec.from_mapping(_surface_mapping(tmp_path, [first], p=0))
    right = DatasetSpec.from_mapping(_surface_mapping(tmp_path, [second], p=0))
    lpoint = prepare_dataset_point(left, left.points[0])
    rpoint = prepare_dataset_point(right, right.points[0])
    one, two = lpoint.cases["matrix:xyz"], rpoint.cases["matrix:xyz"]
    assert lpoint.identity == rpoint.identity
    assert one.decoder_case_id != two.decoder_case_id
    one_weight, two_weight = (json.loads(case.files["weight.json"]) for case in (one, two))
    for field in ("check_matrix_sha256", "observable_matrix_sha256", "priors_sha256"):
        assert one_weight[field] == two_weight[field]
    dataset = repository.initialize_dataset(tmp_path, left.name)
    path = repository.store_path(tmp_path, lpoint.identity)
    path.mkdir()
    with run_lock(path, exclusive=True):
        repository.initialize_store(path, dataset, lpoint.identity, {})
        assert repository.save_case_artifacts(path, one) == one.record
        original = repository.id_prefix
        monkeypatch.setattr(
            repository,
            "id_prefix",
            lambda value: (
                original(one.decoder_case_id) if value == two.decoder_case_id else original(value)
            ),
        )
        with pytest.raises(ValueError, match="(?i)collision"):
            repository.save_case_artifacts(path, two)
        assert repository.read_case(path, one.record) == one.record
        case_path = path / "artifacts" / "cases" / original(one.decoder_case_id)
        assert (case_path / "weight.json").read_bytes() == one.files["weight.json"]
    renamed = replace(left, cases=(replace(left.cases[0], id="renamed:xyz", decoder="renamed"),))
    assert (
        prepare_dataset_point(renamed, renamed.points[0]).cases["renamed:xyz"].decoder_case_id
        == one.decoder_case_id
    )


def test_case_registration_recovers_after_unpublished_matrix_manifest(
    tmp_path, monkeypatch, staged_factory
):
    old = _entry("legacy", factory="legacy")
    new = _entry("matrix", preprocessing={})
    path = tmp_path / "dataset"
    base = DatasetSpec.from_mapping(_surface_mapping(path, [old]))
    assert run_dataset(base).complete
    reader = open_dataset(path)
    [original] = reader.iter_cases()
    old_id = original.row["decoder_case_id"]
    prior = _rows(reader, old_id)
    case_spec = DatasetSpec.from_mapping(_surface_mapping(path, [old, new]))
    emit = repository.atomic_write

    def fail_publish(target, content):
        if target.name == "identity.json" and "matrix_model_hash" in json.loads(content)["view"]:
            assert target.with_name("weight.json").is_file()
            raise OSError("interrupted matrix case publication")
        return emit(target, content)

    with monkeypatch.context() as patch:
        patch.setattr(repository, "atomic_write", fail_publish)
        with pytest.raises(OSError, match="interrupted matrix case publication"):
            run_dataset(case_spec)
    assert [case.row["decoder_case_id"] for case in reader.iter_cases()] == [old_id]
    assert _rows(reader, old_id) == prior
    assert run_dataset(case_spec).complete
    [matrix] = reader.iter_cases(decoder="matrix")
    assert _artifact_model(matrix).num_observables == 1
    assert _rows(reader, old_id) == prior
    assert reader.verify().to_pylist() == reader.summary().to_pylist()
