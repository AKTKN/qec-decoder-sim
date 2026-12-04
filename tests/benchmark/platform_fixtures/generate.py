"""Capture the historical baseline in a bounded fixture outside the installation."""

from dataclasses import replace
from hashlib import sha256
from importlib import import_module, metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from qec_decoder_sim.benchmark import DatasetSpec, ExperimentSpec, run, run_dataset

BASELINE = "fe73e92156543e6e566b48dbe2eb5cf004f11b3e"
FIXTURES = Path(__file__).resolve().parent


def digest_rows(result):
    rows = [
        (
            shot.sample_set_id,
            shot.decoder_case_id,
            shot.shot_id,
            shot.actual_obs_value.tolist(),
            shot.estimated_obs_value.tolist(),
            shot.correction_weight.hex(),
            {name: column.tolist() for name, column in shot.metadata.items()},
        )
        for shot in result.iter_shots()
    ]
    rows.sort(key=lambda row: row[:3])
    assert len({row[:3] for row in rows}) == len(rows)
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {"rows": len(rows), "sha256": sha256(payload).hexdigest()}


def capture(root, label, result, config):
    destination = root / label
    row_receipt = digest_rows(result)
    manifests = sorted(destination.rglob("run_manifest.json"))
    ids = [
        {
            key: manifest[key]
            for key in ("run_id", "science_id", "point_store_id", "sample_set_id")
            if key in manifest
        }
        for manifest in (json.loads(path.read_bytes()) for path in manifests)
    ]
    paths = [path for path in sorted(destination.rglob("*")) if path.is_file()]
    with ZipFile(FIXTURES / f"{label}.zip", "w", compression=ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path, path.relative_to(destination))
    return {
        "row_digest": row_receipt,
        "identities": ids,
        "configuration": {
            key: value
            for key, value in config.items()
            if key not in ("execution", "storage")
        },
        "parquet_sha256": {
            path.relative_to(destination).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in paths
            if path.suffix == ".parquet"
        },
    }


def main():
    import qec_decoder_sim

    source = Path(qec_decoder_sim.__file__).resolve().parents[2]
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True)
    if revision.strip() != BASELINE:
        raise SystemExit(f"Fixtures require clean baseline {BASELINE}")
    if subprocess.check_output(["git", "-C", str(source), "diff", "HEAD", "--", "src"]):
        raise SystemExit("Source is modified")
    with TemporaryDirectory(prefix="qec-legacy-fixtures-") as location:
        root = Path(location)
        receipt = {}
        for version in (1, 2, 3):
            label = f"schema{version}"
            config_path = shutil.copyfile(FIXTURES / f"{label}.yaml", root / f"{label}.yaml")
            spec = (ExperimentSpec if version < 3 else DatasetSpec).from_yaml(config_path)
            if version < 3:
                result = run(spec, revision=BASELINE)
            else:
                result = run_dataset(spec, revision=BASELINE)
            receipt[label] = capture(root, label, result, spec.to_dict())
            if version == 2:
                partial = replace(spec, storage=replace(spec.storage, path=root / "schema2_partial"))
                interrupted = False

                def mark_interruption(event):
                    nonlocal interrupted
                    if event["event"] == "completed":
                        interrupted = True

                prefix = run(
                    partial, revision=BASELINE, on_progress=mark_interruption,
                    stop_requested=lambda: interrupted,
                )
                assert not prefix.summary["complete"] and prefix.summary["decoder_rows"] > 0
                receipt["schema2_partial"] = capture(root, "schema2_partial", prefix, spec.to_dict())
            if version == 3:
                resumed = replace(spec, policy=replace(spec.policy, max_shots=271))
                receipt["schema3_extended"] = digest_rows(run_dataset(resumed, revision=BASELINE))
    (FIXTURES / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(f"Python {sys.version} at {sys.executable}")
    for package, module in (
        ("qec-decoder-sim", "qec_decoder_sim"),
        ("stim", "stim"),
        ("pymatching", "pymatching._cpp_pymatching"),
        ("relay-bp", "relay_bp._relay_bp"),
        ("pyarrow", "pyarrow"),
        ("numpy", "numpy"),
        ("scipy", "scipy"),
    ):
        loaded = Path(import_module(module).__file__)
        print(package, metadata.version(package), loaded, sha256(loaded.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
