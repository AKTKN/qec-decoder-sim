"""Native artifact preparation against the pinned Relay basis filter."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark import CircuitSpec, ViewSpec, build_circuit, prepare_circuit
from qec_decoder_sim.benchmark.adapters import DecoderRequirements
from qec_decoder_sim.benchmark.config import BB_PROVIDER, PAPER_PROVIDER
from qec_decoder_sim.benchmark.providers import CircuitArtifact, DetectorInfo, ObservableInfo

ROOT = Path(__file__).resolve().parents[2]
FAMILIES = {"surface": "surface_code", "bb144": "bb_code"}
# These hashes come from the pinned author's fault-injection detector filter.
# Its selection is unchanged across the verified identical noiseless circuits.
SOURCE_PROJECTION_SHA256 = {
    "surface": "691e8625f4fb49fbf4bb46600f4a88666317309402ad797611142d3a9576f488",
    "bb144": "e96f8ddbd6d4b56a287b285cf885a6025e7a6c6815b4543103de6d0fc04be7b3",
}
SOURCE_LOGICAL_SUPPORT_SHA256 = {
    "surface": "4bb2258f697877dba34b93478c720591ef4c9720a51edaaf3ee01126f1cbe451",
    "bb144": "25838039442c24e3324e20d753687f8d509a9997848707920380c8abcaea8399",
}
SOURCE_VIEW_SHA256 = {
    "surface": {
        0.001: "1e24d8c91bca6d6372b9db0c36089d05db16cbc83f3c0b009ee9135048e3bdff",
        0.002: "437fd311e5a564ee2e1e14f7ec4f137885e5248f05687d1cdd7172d840cba2e4",
        0.003: "55de9fa22b94dbd6ff46331d7caa0559b1bd1375b687bc56621f98254e55c645",
        0.004: "5fc7200ca46f8ea062920bc088daebab8a70db7a7a8775e813979b729d13fd4e",
        0.005: "b39fa4440ef9b12699b41e1f98b0d3774fcf2c84bc0a7cd030c7f12048c47df6",
    },
    "bb144": {
        0.001: "153b0b64e230621eece7c28e042ae2ce6e265ba3ac3e88ca45db591937a4f111",
        0.002: "956697f5b2727eadb9b560ef55f6bebbfd6482dd932c0804e9cd204c291f23c6",
        0.003: "335fd6c9f31ada28fe6fe4768ff11a92033db10d952d2364f322da7c620119e1",
        0.004: "b8aef5bd820650f3c0589eb117e3b0826e937d3bbfdc871e95fbacd4df76a4e1",
        0.005: "d3cf6cb4d19eb008d6f7a8d3542925afaa72ca74401ccfa81e8904d2db3b820b",
    },
}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def source_case(family: str, p: float) -> tuple[CircuitSpec, dict]:
    reference = ROOT / "reproduction" / FAMILIES[family] / "reference"
    entries = json.loads((reference / "sources.json").read_text(encoding="utf-8"))["files"]
    source = next(
        entry
        for entry in entries
        if entry["role"] == "circuit" and f"error_rate={p:g}," in entry["upstream_path"]
    )
    artifact_path = reference / source["path"]
    if not artifact_path.is_file():
        pytest.fail(
            f"Missing pinned circuit {artifact_path}. "
            "Run python -m reproduction.common.references fetch --role circuit."
        )
    spec = CircuitSpec(
        PAPER_PROVIDER,
        {
            "family": family,
            "p": p,
            "sha256": source["sha256"],
        },
        artifact_path=artifact_path,
    )
    return spec, source


@pytest.mark.parametrize(
    ("family", "p"), [(family, p) for family in FAMILIES for p in SOURCE_VIEW_SHA256[family]]
)
def test_verified_paper_artifact_projection_and_truth(family, p):
    spec, source = source_case(family, p)
    artifact = build_circuit(spec)
    full = stim.Circuit.from_file(spec.artifact_path)
    assert artifact.circuit.encode("ascii") == spec.artifact_path.read_bytes()
    assert artifact.provenance["source_commit"] == source["commit"]
    assert artifact.provenance["source_path"] == source["upstream_path"]
    assert artifact.provenance["artifact_sha256"] == source["sha256"]
    assert artifact.provenance["artifact_bytes"] == source["bytes"]
    assert artifact.to_stim() == full
    assert [item.logical_id for item in artifact.observables] == [f"L{i}" for i in range(spec.k)]
    logical_supports = [[index, item.support] for index, item in enumerate(artifact.observables)]
    assert sha256(json.dumps(logical_supports)) == SOURCE_LOGICAL_SUPPORT_SHA256[family]
    assert {record.round for record in artifact.detectors} == set(range(spec.rounds + 1))
    assert all(record.basis == "Z" for record in artifact.detectors if record.boundary != "bulk")
    assert full.get_detector_coordinates() == {
        index: list(record.coordinates) for index, record in enumerate(artifact.detectors)
    }

    prepared = prepare_circuit(
        artifact,
        (ViewSpec("xyz"), ViewSpec("z_only")),
        {"z_only": DecoderRequirements(decomposed=family == "surface")},
    )
    xyz, z_only = (prepared.views[mode] for mode in ("xyz", "z_only"))
    assert xyz.raw_dem == prepared.sampling_model.raw_dem == str(full.detector_error_model())
    assert xyz.detector_map == tuple(range(full.num_detectors))
    assert xyz.decomposed_dem is None
    assert sha256(json.dumps(z_only.detector_map)) == SOURCE_PROJECTION_SHA256[family]
    assert sha256(prepared.z_circuit) == SOURCE_VIEW_SHA256[family][p]
    projected = stim.Circuit(prepared.z_circuit)
    assert z_only.raw_dem == str(projected.detector_error_model())
    if family == "surface":
        assert z_only.decomposed_dem == str(projected.detector_error_model(decompose_errors=True))
    else:
        assert z_only.decomposed_dem is None
    assert projected.num_observables == spec.k

    samples = full.compile_sampler(seed=730136).sample(shots=8)
    full_detectors, full_obs = full.compile_m2d_converter().convert(
        measurements=samples, separate_observables=True
    )
    z_detectors, z_obs = projected.compile_m2d_converter().convert(
        measurements=samples, separate_observables=True
    )
    np.testing.assert_array_equal(z_detectors, full_detectors[:, z_only.detector_map])
    np.testing.assert_array_equal(z_obs, full_obs)


def test_artifact_location_is_not_semantics_and_input_tampering_is_rejected(tmp_path):
    source, _ = source_case("surface", 0.001)
    replacement = tmp_path / "relocated.stim"
    data = source.artifact_path.read_bytes()
    replacement.write_bytes(data)
    relocated = CircuitSpec(PAPER_PROVIDER, source.parameters, artifact_path=replacement)
    assert relocated.id == source.id
    assert build_circuit(relocated).metadata() == build_circuit(source).metadata()
    replacement.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(ValueError, match="checksum mismatch"):
        build_circuit(relocated)
    unregistered = CircuitSpec(
        PAPER_PROVIDER, {**source.parameters, "p": 0.002}, artifact_path=replacement
    )
    with pytest.raises(ValueError, match="Unregistered.*SHA-256"):
        build_circuit(unregistered)


def test_paper_projection_preserves_detectorless_logical_fault():
    spec, _ = source_case("surface", 0.001)
    synthetic = CircuitArtifact(
        spec,
        """
        R 0 1
        X_ERROR(0.1) 0 1
        M 0 1
        DETECTOR rec[-2]
        OBSERVABLE_INCLUDE(0) rec[-1]
        """,
        (DetectorInfo("Z", "d0", 0, "initial"),),
        (ObservableInfo("Z", "L0"),),
        {},
    )
    prepared = prepare_circuit(synthetic, (ViewSpec("xyz"), ViewSpec("z_only")))
    for view in prepared.views.values():
        fresh = stim.DetectorErrorModel(view.raw_dem)
        assert any(
            inst.type == "error" and inst.targets_copy() == [stim.target_logical_observable_id(0)]
            for inst in fresh
        )


def test_relay_bb144_is_a_distinct_physical_and_logical_recipe_from_gong():
    p = 0.005
    relay, _ = source_case("bb144", p)
    gong = CircuitSpec(BB_PROVIDER, {"code": "bb144", "rounds": 12, "p": p})
    relay_artifact = build_circuit(relay)
    gong_artifact = build_circuit(gong)
    assert relay_artifact.circuit != gong_artifact.circuit
    assert relay_artifact.observables != gong_artifact.observables
    for artifact in (relay_artifact, gong_artifact):
        assert artifact.to_stim().num_observables == 12
