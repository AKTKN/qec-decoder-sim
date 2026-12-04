"""Capture deterministic, bounded pre-manager runs from the recorded main revision."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import replace
from importlib import metadata
from pathlib import Path

import chromobius
import numpy as np
import stim
import yaml

import qec_decoder_sim
from qec_decoder_sim.benchmark import (
    DatasetSpec,
    ExperimentSpec,
    open_dataset,
    open_run,
    run,
    run_dataset,
)
from qec_decoder_sim.benchmark.adapters.paper_relay import paper_check_matrices
from qec_decoder_sim.benchmark.dem import dem_matrices
from qec_decoder_sim.benchmark.models import SamplingIdentity
from qec_decoder_sim.benchmark.sampling import DemSampler

START = "cf17aaa89325b271b71d936b2982d4ad294d4046"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(content):
    return hashlib.sha256(content).hexdigest()


def array_digest(value):
    array = np.ascontiguousarray(np.asarray(value, dtype=value.dtype.newbyteorder("<")))
    return digest(canonical([array.dtype.str, array.shape]) + b"\0" + array.tobytes())


def csr_digest(matrix):
    matrix = matrix.tocsr()
    return {
        "shape": list(matrix.shape),
        "nnz": matrix.nnz,
        "sha256": digest(
            np.asarray(matrix.shape, dtype="<i8").tobytes()
            + np.asarray(matrix.indptr, dtype="<i8").tobytes()
            + np.asarray(matrix.indices, dtype="<i8").tobytes()
            + np.asarray(matrix.data, dtype="u1").tobytes()
        ),
    }


def matrix_record(adapter, kind, raw, decomposed, weight):
    if adapter == "relay_bp":
        matrices = dem_matrices(stim.DetectorErrorModel(raw))
        check, observable, priors = matrices.H, matrices.O, matrices.priors
    elif adapter == "paper_relay_check_matrices":
        matrices = paper_check_matrices(stim.DetectorErrorModel(raw if kind == "raw" else decomposed))
        check, observable, priors = matrices.checks, matrices.observables, matrices.original_priors
    else:
        return None
    h, o = csr_digest(check), csr_digest(observable)
    p = digest(np.asarray(priors, dtype="<f8").tobytes())
    assert h["sha256"] == weight["check_matrix_csr_v1_sha256"]
    assert o["sha256"] == weight["observable_matrix_csr_v1_sha256"]
    assert p == weight["ordered_float64_le_priors_sha256"]
    return {"H": h, "O": o, "original_priors_sha256": p}


def rows_record(batches, cap=None):
    """Digest complete decoder rows ordered by shot ID across any segment layout."""
    fields = defaultdict(list)
    for batch in batches:
        ids = batch.shot_id
        valid = slice(None) if cap is None else ids < cap
        for name, values in {
            "shot_id": ids,
            "actual_obs_value": batch.actual_obs_value,
            "estimated_obs_value": batch.decoder.estimated_obs_value,
            "correction_weight": batch.decoder.correction_weight,
            **batch.decoder.metadata,
        }.items():
            fields[name].append(values[valid])
    joined = {name: np.concatenate(values) for name, values in fields.items()}
    ordered = np.argsort(joined["shot_id"])
    joined = {name: values[ordered] for name, values in joined.items()}
    ids = joined["shot_id"]
    np.testing.assert_array_equal(ids, np.arange(len(ids)))
    return {
        "n": len(ids),
        "logical_mismatches": int(np.count_nonzero(np.any(
            joined["actual_obs_value"] != joined["estimated_obs_value"], axis=1
        ))),
        "array_sha256": {name: array_digest(values) for name, values in joined.items()},
    }


def sampling_record(raw, identity, count):
    sampler = DemSampler(raw.decode() if isinstance(raw, bytes) else raw, SamplingIdentity(**identity), count)
    block = sampler.block(0)
    assert block.shot_stop == count
    return {
        "sample_set_id": sampler.sample_set_id,
        "identity": identity,
        "n": count,
        "full_packed_detectors_sha256": array_digest(block.packed_detectors),
        "actual_observables_sha256": array_digest(block.actual_obs_value),
        "shots_with_nonzero_detector": int(np.count_nonzero(np.any(block.packed_detectors, axis=1))),
    }


def optional_file(path):
    return path.read_text() if path.exists() else None


def legacy_record(result, prefix_limit=None):
    manifest = result.manifest
    point, = manifest["points"]
    directory = result.path / "artifacts" / point["point_id"]
    sampling_path = directory / "sampling.raw.dem"
    if not sampling_path.exists():
        sampling_path = directory / "xyz.raw.dem"
    records = {}
    for case in manifest["cases"]:
        case_id = case["decoder_case_id"]
        mode = case["mode"]
        weight = json.loads((directory / case["weight_artifact"]).read_bytes())
        records[case_id] = {
            "case": case,
            "weight": weight,
            "rows": rows_record(result.iter_batches(decoder=case["decoder"], mode=mode), prefix_limit),
        }
        raw_path = directory / f"{mode}.raw.dem"
        raw = (raw_path if raw_path.exists() else sampling_path).read_text()
        decomposed = optional_file(directory / f"{mode}.decomposed.dem")
        if matrices := matrix_record(case["adapter"], case["descriptor"]["dem_kind"], raw, decomposed, weight):
            records[case_id]["matrices"] = matrices
    (n,) = {case["rows"]["n"] for case in records.values()}
    sample = sampling_record(sampling_path.read_bytes(), point["sampling_identity"], n)
    for case in records.values():
        assert case["rows"]["array_sha256"]["actual_obs_value"] == sample["actual_observables_sha256"]
    return {
        "run_id": manifest["run_id"],
        "science_id": manifest["science_id"],
        "config_schema": manifest["configuration"]["schema_version"],
        "point_id": point["point_id"],
        "point_artifacts": point["artifacts"],
        "sample": sample,
        "cases": records,
    }


def dataset_record(result, prefix_limit=None):
    assert result.verify().to_pylist() == result.summary().to_pylist()
    cases = {}
    samples = {}
    for case in result.iter_cases():
        record = case.state.record
        ident = record["decoder_case_id"]
        weight = json.loads(case.read_case_artifact("weight.json"))
        rows = rows_record(result.iter_batches(decoder_case_id=ident), prefix_limit)
        cases[ident] = {"case": record, "weight": weight, "rows": rows}
        raw = case.read_case_artifact("view.raw.dem").decode()
        decomposed = (case.read_case_artifact("view.decomposed.dem").decode()
                      if "view.decomposed.dem" in record["artifacts"] else None)
        if matrices := matrix_record(record["adapter"], record["descriptor"]["dem_kind"], raw, decomposed, weight):
            cases[ident]["matrices"] = matrices
        store_id = case.manifest["point_store_id"]
        if store_id not in samples:
            sample = sampling_record(
                case.read_point_artifact("sampling.raw.dem"), case.manifest["sampling_identity"], rows["n"]
            )
            assert sample["sample_set_id"] == case.manifest["sample_set_id"]
            samples[store_id] = {
                "physical_point_id": case.manifest["physical_point_id"],
                "physical_artifacts": case.manifest["physical_identity"]["artifacts"],
                "sampler_fingerprint": case.manifest["sampler_fingerprint"],
                "sample": sample,
            }
        assert rows["array_sha256"]["actual_obs_value"] == samples[store_id]["sample"]["actual_observables_sha256"]
    return {"dataset_id": result.dataset_id, "stores": samples, "cases": cases}


def published_config(source):
    return yaml.safe_load(source.read_bytes())


def normalized_mapping(config, destination, cpus, task, microbatch):
    config["storage"].update(path=str(destination), compaction=False, scratch_directory="auto")
    config["execution"].update(cpus=cpus, tuning={"task_shots": task, "decoder_microbatch_shots": microbatch})
    return config


def fixture_specs(repo, target, original_prior):
    source = repo / "examples/surface_memory_z/small.yaml"
    surface = published_config(source)
    surface["sampling"]["shots_per_point"] = 33
    yield "legacy_v1_surface", surface, source, 7, 3
    source = repo / "reproduction/surface_code/configs/pilot.yaml"
    paper_v2 = published_config(source)
    paper_v2["sampling"]["shots_per_point"] = 7
    yield "legacy_v2_paper", paper_v2, source, 3, 1
    if original_prior:
        source = repo / "reproduction/color_code/configs/chromobius.yaml"
        config = published_config(source)
        config["experiment"]["name"] = "dem_baseline_original_prior_color"
        config["experiment"]["circuit"]["parameters"].update(distances=[3], p_values=[0.003])
        config["decoders"][0].update(adapter="chromobius", views=["xyz", "z_only"])
        config["sampling"].update(max_shots=17, max_errors=None, target_relative_ci_half_width=None)
        yield "dataset_original_prior_color", config, source, 5, 3
        return
    source = repo / "examples/surface_memory_z/small.yaml"
    surface = published_config(source)
    point = surface["experiment"]
    yield "dataset_surface", {
        "schema_version": 3,
        "experiment": {
            "name": "dem_baseline_surface",
            "circuit": {
                "provider": point["generator"],
                "provider_version": 1,
                "parameters": {key: point[key] for key in ("distances", "p_values", "rounds", "noise")},
            },
        },
        "sampling": {"root_seed": surface["sampling"]["root_seed"], "max_shots": 33},
        "decoders": [dict(item, views=point["modes"]) for item in surface["decoders"]],
        "execution": {},
        "storage": {},
    }, source, 7, 3
    source = repo / "reproduction/surface_code/configs/relay_surface.yaml"
    paper = published_config(source)
    paper["experiment"]["name"] = "dem_baseline_paper"
    paper["experiment"]["circuit"]["parameters"]["p_values"] = [0.001]
    paper["sampling"].update(max_shots=7, max_errors=None, target_relative_ci_half_width=None)
    yield "dataset_paper", paper, source, 3, 1
    source = repo / "reproduction/color_code/configs/chromobius.yaml"
    color = published_config(source)
    color["experiment"]["name"] = "dem_baseline_stock_color"
    color["experiment"]["circuit"]["parameters"].update(distances=[3], p_values=[0.003])
    color["decoders"][0]["views"] = ["xyz", "z_only"]
    color["sampling"].update(max_shots=17, max_errors=None, target_relative_ci_half_width=None)
    yield "dataset_stock_color", color, source, 5, 3


def run_interrupted(spec, revision):
    stop = False

    def on_event(event):
        nonlocal stop
        if event["event"] == "completed":
            stop = True

    def stop_requested():
        return stop

    result = run(spec, revision=revision, on_progress=on_event, stop_requested=stop_requested)
    assert stop
    return result


def capture(repo, target, original_prior):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    assert revision == START
    assert Path(qec_decoder_sim.__file__).resolve().is_relative_to(repo / "src")
    for command in (("git", "diff", "--exit-code"), ("git", "diff", "--cached", "--exit-code")):
        subprocess.run(command, cwd=repo, check=True)
    target.mkdir(exist_ok=False)
    receipt = {
        "revision": revision,
        "environment": {name: metadata.version(name) for name in (
            "stim", "sinter", "pymatching", "relay-bp", "chromobius", "numpy", "scipy", "pyarrow"
        )},
        "fixtures": {},
    }
    # Distinct configs are stored beside each run. Relative published references
    # continue resolving from their original config directory.
    for name, config, source, task, microbatch in fixture_specs(repo, target, original_prior):
        path = target / name
        normalized_mapping(config, path, 1, task, microbatch)
        (target / f"{name}.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
        record = {"config_source": source.relative_to(repo).as_posix(), "config": config}
        if config["schema_version"] < 3:
            spec = ExperimentSpec.from_mapping(config, base_dir=source.parent)
            result = run_interrupted(spec, revision)
            record["captured"] = legacy_record(result)
            assert all(case["rows"]["n"] == task for case in record["captured"]["cases"].values())
        else:
            spec = DatasetSpec.from_mapping(config, base_dir=source.parent)
            execution = run_dataset(spec, revision=revision)
            assert execution.complete
            record["captured"] = dataset_record(open_dataset(path))
            assert all(case["rows"]["n"] == spec.policy.max_shots for case in record["captured"]["cases"].values())
        receipt["fixtures"][name] = record
        print(name, sum(case["rows"]["n"] for case in record["captured"]["cases"].values()), flush=True)
    (target / "manifest.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


def resume(repo, target, original, *, workers):
    target.mkdir(exist_ok=False)
    receipt = json.loads((original / "manifest.json").read_bytes())
    for name, baseline in receipt["fixtures"].items():
        path = target / name
        shutil.copytree(original / name, path)
        config, captured = baseline["config"], baseline["captured"]
        base_dir = (repo / baseline["config_source"]).parent
        normalized_mapping(config, path, workers, 11, 2)
        (prefix,) = {case["rows"]["n"] for case in captured["cases"].values()}
        if config["schema_version"] < 3:
            assert legacy_record(open_run(path)) == captured
            spec = ExperimentSpec.from_mapping(config, base_dir=base_dir)
            result = run(spec)
            assert legacy_record(result, prefix) == captured
            assert all(case["rows"]["n"] == spec.sampling.shots_per_point for case in legacy_record(result)["cases"].values())
        else:
            assert dataset_record(open_dataset(path)) == captured
            spec = DatasetSpec.from_mapping(config, base_dir=base_dir)
            cap = spec.policy.max_shots + 11
            result = run_dataset(spec, policy=replace(spec.policy, max_shots=cap))
            assert result.complete
            assert dataset_record(open_dataset(path), prefix) == captured
            assert all(case["rows"]["n"] == cap for case in dataset_record(open_dataset(path))["cases"].values())
        print(f"{name}: original identities and {prefix} rows/case preserved", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "resume"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--capture-directory", type=Path)
    parser.add_argument("--original-prior", action="store_true")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    repo = Path.cwd().resolve()
    assert Path(qec_decoder_sim.__file__).resolve().is_relative_to(repo / "src")
    assert Path(sys.prefix).name == "qec-decoder-sim"
    if args.mode == "capture":
        assert hasattr(chromobius, "original_prior_api_version") == args.original_prior
        capture(repo, args.directory.resolve(), args.original_prior)
    else:
        resume(repo, args.directory.resolve(), args.capture_directory.resolve(), workers=args.workers)


if __name__ == "__main__":
    main()
