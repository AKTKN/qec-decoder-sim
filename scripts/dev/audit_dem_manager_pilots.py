#!/usr/bin/env python3
"""Run bounded native matrix comparisons and audit their scientific artifacts."""

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import numpy as np
import psutil
import stim
import yaml
from relay_bp import RelayDecoderF64, _relay_bp

import qec_decoder_sim
from qec_decoder_sim.benchmark import DatasetSpec, SamplingIdentity, open_dataset, run_dataset
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.deployment import pypi_native_source
from qec_decoder_sim.benchmark.sampling import DemSampler, unpack_detectors
from qec_decoder_sim.benchmark.storage.coordinator import load_progress
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

ROOT = Path(__file__).resolve().parents[2]
PILOTS = {
    "surface_d5": ("examples/surface_memory_z/baseline_10k.yaml", {"distances": [5]}, 16),
    "superdense_d3": ("examples/relay_color/bounded.yaml", {"distances": [3]}, 16),
    "gong_bb72": ("examples/bb_memory_z/baseline_10k.yaml", {"codes": ["bb72"]}, 16),
    "gong_bb144": ("examples/bb_memory_z/baseline_10k.yaml", {"codes": ["bb144"]}, 4),
}
VIEWS = ("xyz", "z_only")
ROLES = ("legacy", "none", "merged")
ITERATIONS, CONVERGED = "relay_bp.iterations", "relay_bp.converged"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _pilot_mapping(name, directory, cpus):
    config_path, selection, cap = PILOTS[name]
    config_bytes = (ROOT / config_path).read_bytes()
    published = yaml.safe_load(config_bytes)
    experiment = published["experiment"]
    if published["schema_version"] == 1:
        circuit = {
            "provider": experiment["generator"],
            "provider_version": 1,
            "parameters": {key: experiment[key] for key in ("rounds", "noise")},
        }
    else:
        circuit = experiment["circuit"]
    circuit["parameters"].update(selection, p_values=[0.003])
    legacy = next(case for case in published["decoders"] if case["adapter"] == "relay_bp")
    decoder_parameters = legacy["parameters"]
    decoders = [
        {
            "id": "legacy",
            "adapter": "relay_bp",
            "views": list(VIEWS),
            "parameters": decoder_parameters,
        },
        *(
            {
                "id": label,
                "adapter": "relay_bp_matrix",
                "views": list(VIEWS),
                "parameters": decoder_parameters,
                "preprocessing": {"merge_policy": policy},
            }
            for label, policy in (("none", "none"), ("merged", "detector_and_observable"))
        ),
    ]
    width = 2 if name == "gong_bb144" else 4
    return {
        "schema_version": 3,
        "experiment": {"name": f"dem_manager_{name}", "circuit": circuit},
        "sampling": {"root_seed": published["sampling"]["root_seed"], "max_shots": cap},
        "decoders": decoders,
        "execution": {
            "cpus": cpus,
            "tuning": {"task_shots": width, "decoder_microbatch_shots": width},
        },
        "storage": {"path": str(directory / "dataset")},
    }, {"path": config_path, "sha256": _digest(config_bytes)}


def _case_columns(reader, snapshot):
    batches = sorted(
        reader.iter_batches(decoder_case_id=snapshot.row["decoder_case_id"]),
        key=lambda b: b.shot_start,
    )
    fields = {
        "shot_id": np.concatenate([batch.shot_id for batch in batches]),
        "actual_observables": np.concatenate([batch.actual_obs_value for batch in batches]),
        "estimate": np.concatenate([batch.decoder.estimated_obs_value for batch in batches]),
        "weight": np.concatenate([batch.decoder.correction_weight for batch in batches]),
        **{
            field: np.concatenate([batch.decoder.metadata[field] for batch in batches])
            for field in (ITERATIONS, CONVERGED)
        },
    }
    np.testing.assert_array_equal(fields["shot_id"], np.arange(snapshot.row["shots"]))
    return fields


def _csr_equal(left, right):
    assert left.dtype == right.dtype and left.shape == right.shape
    for field in ("indptr", "indices", "data"):
        a, b = getattr(left, field), getattr(right, field)
        assert a.dtype == b.dtype and a.tobytes() == b.tobytes()


def _legacy_csr_digest(matrix):
    content = b"".join(
        np.asarray(value, dtype="<i8").tobytes()
        for value in (matrix.shape, matrix.indptr, matrix.indices)
    )
    return _digest(content + matrix.data.tobytes())


def _support_oracle(none, merged):
    """Independently derive group order and probabilities from the raw CSC columns."""
    checks, observables = none.H.tocsc(), none.O.tocsc()
    found = {}
    grouped = []
    lineage = np.empty(none.num_mechanisms, dtype=np.int64)
    for source, prior in enumerate(none.priors):
        key = tuple(
            tuple(m.indices[m.indptr[source] : m.indptr[source + 1]].tolist())
            for m in (checks, observables)
        )
        index = found.setdefault(key, len(found))
        if index == len(grouped):
            grouped.append([])
        grouped[index].append(float(prior))
        lineage[source] = index
    np.testing.assert_array_equal(merged.source_to_column, lineage)
    assert len(grouped) == merged.num_mechanisms
    reduced_h, reduced_o = merged.H.tocsc(), merged.O.tocsc()
    for column, (detectors, logicals) in enumerate(found):
        for matrix, support in ((reduced_h, detectors), (reduced_o, logicals)):
            indices = matrix.indices[matrix.indptr[column] : matrix.indptr[column + 1]]
            np.testing.assert_array_equal(indices, support)
    largest_abs, largest_rel = 0.0, 0.0
    with localcontext() as context:
        context.prec = 100
        for actual, original in zip(merged.priors, grouped, strict=True):
            if len(original) == 1:
                assert actual.tobytes() == np.float64(original[0]).tobytes()
                continue
            product = math.prod(1 - 2 * Decimal.from_float(p) for p in original)
            expected = float((1 - product) / 2)
            assert math.isclose(float(actual), expected, rel_tol=2e-13, abs_tol=0)
            error = abs(float(actual) - expected)
            largest_abs = max(largest_abs, error)
            if expected:
                largest_rel = max(largest_rel, error / expected)
    detector_groups = Counter(detectors for detectors, _ in found)
    return {
        "duplicate_joint_groups": sum(len(values) > 1 for values in grouped),
        "columns_removed": none.num_mechanisms - merged.num_mechanisms,
        "largest_group": max(map(len, grouped)),
        "detector_alias_groups_with_distinct_observables": sum(
            count > 1 for count in detector_groups.values()
        ),
        "logical_only_columns": sum(not det and bool(obs) for det, obs in found),
        "empty_support_columns": sum(not det and not obs for det, obs in found),
        "max_absolute_prior_error_vs_decimal": largest_abs,
        "max_relative_prior_error_vs_decimal": largest_rel,
    }


def _replay_source_errors(dem, none, merged):
    detectors, observables, errors = (
        stim.DetectorErrorModel(dem)
        .compile_sampler(seed=71)
        .sample(
            shots=8,
            return_errors=True,
        )
    )
    assert errors.any()
    merged_errors = np.zeros((len(errors), merged.num_mechanisms), dtype=bool)
    np.logical_xor.at(merged_errors.T, merged.source_to_column, errors.T)
    for model, bits in ((none, errors), (merged, merged_errors)):
        np.testing.assert_array_equal((model.H @ bits.T).T % 2, detectors)
        np.testing.assert_array_equal((model.O @ bits.T).T % 2, observables)
    return len(errors)


def _matrix_record(snapshot, process):
    artifact = snapshot.read_case_artifact("weight.json")
    manifest = json.loads(artifact)
    detector_map = json.loads(snapshot.read_case_artifact("detector_map.json"))
    dem = snapshot.read_case_artifact("view.raw.dem").decode()
    policy = DemMatrixSpec(**manifest["spec"])
    rss = process.memory_info().rss
    start = perf_counter()
    model = build_dem_matrices(dem, spec=policy, detector_map=detector_map)
    elapsed = perf_counter() - start
    assert model.manifest() == manifest
    assert model.model_hash == _digest(artifact)
    assert model.model_hash == snapshot.state.record["view"]["matrix_model_hash"]
    summary = {
        key: manifest[key]
        for key in (
            "spec",
            "input_dem_sha256",
            "num_detectors",
            "num_observables",
            "num_source_mechanisms",
            "num_mechanisms",
            "check_matrix_sha256",
            "observable_matrix_sha256",
            "priors_sha256",
            "source_to_column_sha256",
            "joint_distribution_preserved",
        )
    }
    summary.update(
        model_hash=model.model_hash,
        nnz_H=model.H.nnz,
        nnz_O=model.O.nnz,
        retained_bytes=model.nbytes,
        conversion_seconds=elapsed,
        coordinator_rss_before_bytes=rss,
        coordinator_rss_after_bytes=process.memory_info().rss,
        prior_min=float(model.priors.min()),
        prior_max=float(model.priors.max()),
    )
    return model, summary


def _replay_native(snapshot, model, detector_rows, columns):
    shot = int(np.flatnonzero(detector_rows.any(axis=1))[0])
    syndrome = detector_rows[shot]
    params = snapshot.state.record["parameters"].copy()
    assert params.pop("implementation") == "RelayDecoderF64"
    params["gamma_dist_interval"] = tuple(params["gamma_dist_interval"])
    native = RelayDecoderF64(model.H, model.priors, **params)
    start = perf_counter()
    result = native.decode_detailed(syndrome.astype(np.uint8))
    elapsed = perf_counter() - start
    correction = result.decoding
    assert correction.dtype == np.uint8 and np.all(correction <= 1)
    prediction = (model.O @ correction) % 2
    expected_cost = math.fsum(math.log1p(-p) - math.log(p) for p in model.priors[correction != 0])
    np.testing.assert_array_equal(prediction, columns["estimate"][shot])
    assert math.isclose(columns["weight"][shot], expected_cost, rel_tol=1e-13, abs_tol=1e-12)
    assert result.iterations == columns[ITERATIONS][shot]
    assert result.success == columns[CONVERGED][shot]
    assert result.success == np.array_equal((model.H @ correction) % 2, syndrome)
    return {
        "shot_id": shot,
        "syndrome_weight": int(syndrome.sum()),
        "selected_variables": int(correction.sum()),
        "native_seconds": elapsed,
        "iterations": result.iterations,
        "converged": result.success,
        "selected_original_prior_cost": expected_cost,
    }


def _audit_view(reader, snapshots, mode, full_detectors, truth, decoder_seconds, process):
    selected = {role: snapshots[role, mode] for role in ROLES}
    original = selected["legacy"]
    raw_dem = original.read_case_artifact("view.raw.dem").decode()
    row_map = json.loads(original.read_case_artifact("detector_map.json"))
    detector_rows = full_detectors[:, row_map]
    nonzero = int(detector_rows.any(axis=1).sum())
    assert nonzero > 0
    none, none_summary = _matrix_record(selected["none"], process)
    merged, merged_summary = _matrix_record(selected["merged"], process)
    assert none.detector_map == merged.detector_map == tuple(row_map)
    assert none.input_dem_sha256 == merged.input_dem_sha256 == _digest(raw_dem.encode())
    legacy = dem_matrices(raw_dem)
    _csr_equal(none.H, legacy.H)
    _csr_equal(none.O, legacy.O)
    assert none.priors.tobytes() == legacy.priors.tobytes()
    legacy_artifact = original.read_case_artifact("weight.json")
    legacy_weight = json.loads(legacy_artifact)
    assert legacy_weight["check_matrix_csr_v1_sha256"] == _legacy_csr_digest(legacy.H)
    assert legacy_weight["observable_matrix_csr_v1_sha256"] == _legacy_csr_digest(legacy.O)
    assert legacy_weight["ordered_float64_le_priors_sha256"] == _digest(
        legacy.priors.astype("<f8").tobytes()
    )
    assert (
        _digest(legacy_artifact)
        == original.state.record["descriptor"]["correction_weight"]["model_hash"]
    )
    checked_groups = _support_oracle(none, merged)
    checked_replay = _replay_source_errors(raw_dem, none, merged)

    results = {}
    case_columns = {role: _case_columns(reader, snapshot) for role, snapshot in selected.items()}
    for field, values in case_columns["legacy"].items():
        assert values.tobytes() == case_columns["none"][field].tobytes()
    for role, snapshot in selected.items():
        columns = case_columns[role]
        np.testing.assert_array_equal(columns["actual_observables"], truth)
        assert snapshot.row["shots"] == len(truth)
        counts = (
            "shots",
            "errors",
            "per_observable_errors",
            "nonconverged_count",
            "failure_count",
            "stop_reason",
        )
        results[role] = {
            **{key: snapshot.row[key] for key in counts},
            "decoder_case_id": snapshot.row["decoder_case_id"],
            "ordered_rows_sha256": {
                field: _digest(np.asarray(values, dtype=values.dtype.newbyteorder("<")).tobytes())
                for field, values in columns.items()
            },
            "decoder_seconds": decoder_seconds[f"{role}:{mode}"],
        }
    return {
        "nonzero_shared_syndromes": nonzero,
        "max_shared_syndrome_weight": int(detector_rows.sum(axis=1).max()),
        "detector_map_sha256": _digest(original.read_case_artifact("detector_map.json")),
        "legacy": {**legacy_weight, "model_hash": _digest(legacy_artifact)},
        "none": none_summary,
        "merged": merged_summary,
        "joint_support_oracle": checked_groups,
        "source_error_vector_replay_shots": checked_replay,
        "legacy_none_ordered_output_equal": True,
        "merged_native_replay": _replay_native(
            selected["merged"], merged, detector_rows, case_columns["merged"]
        ),
        "committed_cases": results,
    }


def _audit_point(name, output, cpus, revision, process):
    directory = output / name
    directory.mkdir()
    mapping, accepted_config = _pilot_mapping(name, directory, cpus)
    (directory / "pilot.yaml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    spec = DatasetSpec.from_mapping(mapping)
    decoder_seconds = defaultdict(float)
    worker_pids = set()

    def observe(event):
        if event["event"] == "completed":
            worker_pids.add(event["worker_pid"])
            assert Path(event["worker_package_origin"]).resolve().is_relative_to(ROOT / "src")
            for case_id, seconds in event["decoder_seconds"].items():
                decoder_seconds[case_id] += seconds

    started = perf_counter()
    result = run_dataset(spec, revision=revision, on_progress=observe)
    walltime = perf_counter() - started
    cap = spec.policy.max_shots
    assert result.complete and result.decoder_rows == cap * len(ROLES) * len(VIEWS)
    assert worker_pids
    reader = open_dataset(result.path)
    assert reader.verify().to_pylist() == reader.summary().to_pylist()
    snapshots = {(item.row["decoder"], item.row["mode"]): item for item in reader.iter_cases()}
    first = snapshots["legacy", "xyz"]
    for key in ("dataset_id", "physical_point_id", "point_store_id", "sample_set_id"):
        assert {item.row[key] for item in snapshots.values()} == {first.row[key]}
    [store] = (path for path in (result.path / "points").iterdir() if path.is_dir())
    progress = load_progress(store, dataset=True)
    assert not list(store.glob("runtime*"))
    assert sum(segment["rows"] for segment in progress["segments"]) == result.decoder_rows
    raw = first.read_point_artifact("sampling.raw.dem")
    sampler = DemSampler(raw.decode(), SamplingIdentity(**first.manifest["sampling_identity"]), cap)
    sample = sampler.block(0)
    detector_rows = unpack_detectors(sample.packed_detectors, sampler.dem.num_detectors)
    runtime = progress["runtime"]
    observations = runtime["observations"]
    assert observations["computed_decoder_rows"] == result.decoder_rows
    assert observations["logging_level"] == "summary"
    point = first.manifest["physical_identity"]["point"]
    metadata = {
        "original_configuration": accepted_config,
        "physical_point": {
            key: point[key]
            for key in (
                "provider",
                "provider_version",
                "distance",
                "rounds",
                "p",
                "memory_basis",
                "noise_profile",
            )
        },
        "pilot_sampling": {
            "physical_shots": cap,
            "root_seed": spec.root_seed,
            "full_raw_dem_sha256": _digest(raw),
        },
        **{
            key: first.row[key]
            for key in ("dataset_id", "physical_point_id", "point_store_id", "sample_set_id")
        },
        "physical_artifact_digests": first.manifest["physical_identity"]["artifacts"],
        "resolved_relay_parameters": first.state.record["parameters"],
        "execution": {
            "requested_cpus": cpus,
            "observed_worker_processes": len(worker_pids - {os.getpid()}),
            "wall_seconds": walltime,
            "decoder_rows": result.decoder_rows,
            "segments": len(progress["segments"]),
            "worker_model_bytes_estimate": runtime["plan"]["worker_model_bytes"],
            **{
                key: observations[key]
                for key in (
                    "worker_peak_rss_bytes",
                    "observed_peak_process_tree_rss_bytes",
                    "completed_tasks",
                    "peak_in_flight_tasks",
                    "peak_reserved_result_bytes",
                    "writer_peak_buffered_bytes",
                    "decoder_seconds",
                    "sampling_seconds",
                    "writer_seconds",
                    "worker_restarts",
                    "logging_level",
                )
            },
        },
        "views": {
            mode: _audit_view(
                reader,
                snapshots,
                mode,
                detector_rows,
                sample.actual_obs_value,
                decoder_seconds,
                process,
            )
            for mode in VIEWS
        },
    }
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", required=True, type=Path, help="fresh directory for local bounded pilots"
    )
    parser.add_argument("--cpus", type=int, choices=(1, 2), default=2)
    parser.add_argument(
        "--point", action="append", choices=PILOTS, help="repeat to select a subset"
    )
    args = parser.parse_args()
    output = args.output.resolve()
    source = Path(qec_decoder_sim.__file__).resolve()
    assert source.is_relative_to(ROOT / "src"), source
    native_sha = _digest(Path(_relay_bp.__file__).read_bytes())
    native_version = version("relay-bp")
    native_commit = pypi_native_source("relay-bp", native_version, native_sha)
    assert native_commit == "5eb5b8fc61b2169066962ef90e4a6826024b5565", (
        "Official Relay 0.3.0 wheel required"
    )
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    output.mkdir(parents=True)
    process = psutil.Process()
    report = {
        "version": 1,
        "source_revision": revision,
        "package_origin": source.relative_to(ROOT).as_posix(),
        "pilot_script_sha256": _digest(Path(__file__).read_bytes()),
        "python_version": platform.python_version(),
        "packages": {
            name: version(name) for name in ("stim", "numpy", "scipy", "pyarrow", "relay-bp")
        },
        "native_relay_sha256": native_sha,
        "native_relay_commit": native_commit,
        "points": {},
    }
    for name in dict.fromkeys(args.point or PILOTS):
        print(f"Running {name}", flush=True)
        point = _audit_point(name, output, args.cpus, revision, process)
        report["points"][name] = point
        (output / name / "inventory.json").write_text(
            json.dumps(point, indent=2, sort_keys=True) + "\n"
        )
        print(f"{name} verified {point['execution']['decoder_rows']} decoder rows", flush=True)
    (output / "inventory.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
