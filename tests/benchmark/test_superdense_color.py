"""Scientific and package-boundary tests for the pinned superdense provider."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from importlib.resources import files
from itertools import product
from pathlib import Path

import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark.adapters import DecoderRequirements
from qec_decoder_sim.benchmark.config import CircuitSpec
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.prepare import ViewSpec, prepare_circuit
from qec_decoder_sim.benchmark.providers import build_circuit, superdense_color

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "docs/development/code_family_extension/evidence/color/probe_results.json"
)
_COUNTS = {3: (13, 18, 6, 12), 5: (37, 90, 36, 54), 7: (73, 252, 108, 144), 9: (121, 540, 240, 300)}
_POINTS = tuple(product((3, 5, 7, 9), (0.0008, 0.001, 0.002, 0.003)))


def _point(distance: int, probability: float) -> CircuitSpec:
    return CircuitSpec(
        provider="builtin.superdense_color_memory",
        parameters={
            "distance": distance,
            "rounds": distance,
            "p": probability,
            "memory_basis": "Z",
            "noise_profile": "chromobius.uniform_depolarizing.v1",
            "convert_to_cz": False,
        },
    )


def _logical_only(dem: stim.DetectorErrorModel) -> list[float]:
    model = dem_matrices(dem)
    columns = (model.H.getnnz(axis=0) == 0) & (model.O.getnnz(axis=0) != 0)
    return model.priors[columns].tolist()


def _strip_annotations(circuit):
    stripped = stim.Circuit()
    for operation in circuit:
        if isinstance(operation, stim.CircuitRepeatBlock):
            stripped.append(
                stim.CircuitRepeatBlock(
                    operation.repeat_count,
                    _strip_annotations(operation.body_copy()),
                )
            )
        elif operation.name not in {"DETECTOR", "QUBIT_COORDS", "SHIFT_COORDS"}:
            stripped.append(operation)
    return stripped


def _wrong_x_only(circuit):
    result = stim.Circuit()
    for operation in circuit:
        if isinstance(operation, stim.CircuitRepeatBlock):
            result.append(
                stim.CircuitRepeatBlock(
                    operation.repeat_count,
                    _wrong_x_only(operation.body_copy()),
                )
            )
        elif operation.name != "DETECTOR" or operation.gate_args_copy()[3] in (0, 1, 2):
            result.append(operation)
    return result


def _strict(circuit):
    return circuit.detector_error_model(
        decompose_errors=False,
        flatten_loops=False,
        allow_gauge_detectors=False,
        approximate_disjoint_errors=False,
    )


@pytest.fixture(scope="module")
def pinned():
    values = json.loads(_REFERENCE.read_text())["cases"]
    return {(row["distance"], row["p"]): row for row in values}


@pytest.mark.parametrize(("distance", "p"), _POINTS)
def test_pinned_noisy_color_models_and_same_measurement_projection(distance, p, pinned):
    spec = _point(distance, p)
    artifact = build_circuit(spec)
    expected = pinned[distance, p]
    full = stim.Circuit(artifact.circuit)
    qubits, detectors, x_count, z_count = _COUNTS[distance]
    assert full.num_qubits == qubits == 2 * spec.n - 1
    assert spec.k == 1
    assert full.num_detectors == detectors
    assert full.num_observables == 1
    assert len(artifact.observables) == 1
    assert artifact.observables[0].basis == "Z"
    assert len(artifact.detectors) == detectors
    assert Counter(label.basis for label in artifact.detectors) == {"X": x_count, "Z": z_count}
    assert hashlib.sha256(artifact.circuit.encode()).hexdigest() == expected["circuit_sha256"]

    coordinates = full.get_detector_coordinates()
    for index, label in enumerate(artifact.detectors):
        assert label.coordinates == tuple(coordinates[index])
        x, y, time, tag = label.coordinates
        assert label.basis == ("X" if tag < 3 else "Z")
        assert label.color == ("red", "green", "blue")[int(tag) % 3]
        assert label.round == int(time)
        assert label.check_id == f"{label.basis}:{x:g},{y:g}"
        assert label.boundary == {0: "initial", distance: "final"}.get(int(time), "bulk")
    assert len({(label.check_id, label.round) for label in artifact.detectors}) == detectors

    prepared = prepare_circuit(
        artifact,
        views=(ViewSpec("xyz"), ViewSpec("z_only")),
        requirements=DecoderRequirements(color_coordinates=True),
    )
    xyz = prepared.views["xyz"]
    view = prepared.views["z_only"]
    assert hashlib.sha256(xyz.raw_dem.encode()).hexdigest() == expected["full_dem_sha256"]
    assert xyz.color_coordinates and view.color_coordinates
    assert xyz.decomposed_dem is None
    assert view.decomposed_dem is None
    assert not _logical_only(stim.DetectorErrorModel(xyz.raw_dem))
    assert not _logical_only(stim.DetectorErrorModel(view.raw_dem))
    z_ids = tuple(index for index, row in enumerate(artifact.detectors) if row.basis == "Z")
    assert view.detector_map == z_ids

    projected = stim.Circuit(prepared.artifact_text()["z_circuit.stim"])
    assert _strip_annotations(full) == _strip_annotations(projected)
    assert projected.get_detector_coordinates() == {
        local: coordinates[detector] for local, detector in enumerate(z_ids)
    }
    assert stim.DetectorErrorModel(view.raw_dem) == _strict(projected)
    assert [op.repeat_count for op in full if isinstance(op, stim.CircuitRepeatBlock)] == [
        op.repeat_count for op in projected if isinstance(op, stim.CircuitRepeatBlock)
    ]
    records = full.compile_sampler(seed=1234).sample(32)
    full_dets, full_obs = full.compile_m2d_converter().convert(
        measurements=records,
        separate_observables=True,
    )
    z_dets, z_obs = projected.compile_m2d_converter().convert(
        measurements=records,
        separate_observables=True,
    )
    np.testing.assert_array_equal(z_dets, full_dets[:, z_ids])
    np.testing.assert_array_equal(z_obs, full_obs)


def test_incorrect_x_sector_creates_explainable_logical_only_mechanisms():
    full = stim.Circuit(superdense_color.build(_point(5, 0.001)).circuit)
    wrong = _wrong_x_only(full)
    assert _strip_annotations(wrong) == _strip_annotations(full)
    raw = _strict(wrong)
    probabilities = _logical_only(raw)
    assert len(probabilities) == 5
    combined = (1 - math.prod(1 - 2 * value for value in probabilities)) / 2
    assert combined == pytest.approx(0.10790748471387897)
    explanation = wrong.explain_detector_error_model_errors(
        dem_filter=stim.DetectorErrorModel("error(1) L0"),
        reduce_to_one_representative_error=True,
    )
    assert len(explanation) == 1
    assert explanation[0].circuit_error_locations
    assert "flipped_measurement" in str(explanation[0])


@pytest.mark.parametrize("distance", (3, 5, 7, 9))
def test_noiseless_color_preserves_observable_and_has_no_detection_events(distance):
    full = stim.Circuit(superdense_color.build(_point(distance, 0)).circuit)
    assert _strict(full).num_errors == 0
    det, obs = full.compile_detector_sampler(seed=42).sample(32, separate_observables=True)
    assert det.shape == (32, _COUNTS[distance][1])
    assert obs.shape == (32, 1)
    assert not det.any()
    assert not obs.any()


def test_color_private_vendor_hashes_and_no_decoder_or_path_injection():
    from qec_decoder_sim.benchmark.providers import _color_vendor

    before = tuple(sys.path)
    watched = {"clorco", "gen", "chromobius", "pymatching", "relay_bp", "pygltflib"}
    before_modules = watched.intersection(sys.modules)
    artifact = superdense_color.build(_point(3, 0.001))
    assert tuple(sys.path) == before
    assert watched.intersection(sys.modules) == before_modules
    root = files(_color_vendor)
    manifest = root.joinpath("SOURCES.json").read_bytes()
    record = json.loads(manifest)
    assert artifact.provenance["source_commit"] == record["commit"]
    assert artifact.provenance["source_manifest_sha256"] == hashlib.sha256(manifest).hexdigest()
    assert (
        hashlib.sha256(root.joinpath("LICENSE").read_bytes()).hexdigest()
        == record["license_sha256"]
    )
    for entry in record["files"]:
        code = root.joinpath(entry["vendored_path"]).read_bytes()
        assert hashlib.sha256(code).hexdigest() == entry["vendored_sha256"]


def test_color_raw_preparation_does_not_retry_failed_requested_graphlike_derivation():
    artifact = superdense_color.build(_point(5, 0.001))
    with pytest.raises(ValueError, match="Required strict decomposition failed") as error:
        prepare_circuit(artifact, requirements=DecoderRequirements(decomposed=True))
    assert isinstance(error.value.__cause__, ValueError)
