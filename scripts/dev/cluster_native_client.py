"""External installed-wheel smoke fixture for the three native decoders."""

from __future__ import annotations

import json
import os
import sys
from importlib import import_module, metadata
from pathlib import Path

import numpy as np
import yaml

from qec_decoder_sim.benchmark import ExperimentSpec, open_run, run

_COLOR = {
    "schema_version": 2,
    "experiment": {
        "name": "cluster_wheel_color",
        "circuit": {
            "provider": "builtin.superdense_color_memory",
            "provider_version": 1,
            "parameters": {
                "distances": [3],
                "rounds": 12,
                "p_values": [0.003],
                "memory_basis": "Z",
                "noise_profile": "chromobius.uniform_depolarizing.v1",
                "convert_to_cz": False,
            },
        },
    },
    "sampling": {"shots_per_point": 32, "root_seed": 20261203, "backend": "dem"},
    "decoders": [{"id": "chromobius", "adapter": "chromobius", "views": ["xyz"]}],
    "execution": {"cpus": 2},
    "storage": {},
}


def _run_cases(mapping, directory, expected):
    mapping["storage"]["path"] = str(directory)
    assert mapping["execution"]["cpus"] == 2
    shots = mapping["sampling"]["shots_per_point"]
    spec = ExperimentSpec.from_mapping(mapping)
    result = open_run(run(spec).path)
    assert result.summary["complete"] and result.summary["decoder_rows"] == shots * len(expected)
    events = [
        json.loads(line) for line in (directory / "runtime_events.jsonl").read_text().splitlines()
    ]
    worker_pids = {e["worker_pid"] for e in events if e["event"] == "completed"}
    assert worker_pids and os.getpid() not in worker_pids, worker_pids

    shared_truth = None
    for decoder, view in expected:
        cols = list(result.iter_batches(decoder=decoder, mode=view))
        ids = np.concatenate([b.shot_id for b in cols])
        order = np.argsort(ids)
        np.testing.assert_array_equal(ids[order], range(shots))
        obs = np.concatenate([b.decoder.estimated_obs_value for b in cols])
        truth = np.concatenate([b.actual_obs_value for b in cols])[order]
        weight = np.concatenate([b.decoder.correction_weight for b in cols])
        assert truth.dtype == obs.dtype == np.bool_ and truth.shape == obs.shape == (shots, 1)
        assert weight.dtype == np.float64 and np.isfinite(weight).all() and weight.any()
        if shared_truth is None:
            shared_truth = truth
        else:
            np.testing.assert_array_equal(truth, shared_truth)
        if decoder == "relay_bp":
            for b in cols:
                cols_meta = b.decoder.metadata
                assert cols_meta["relay_bp.iterations"].dtype == np.uint32
                assert cols_meta["relay_bp.converged"].dtype == np.bool_
        print(f"{decoder}/{view}: {shots} native rows; output at {directory}", flush=True)


def run_cluster(config: Path, output: Path) -> None:
    surface = yaml.safe_load(config.read_text(encoding="utf-8"))
    expected = [
        (decoder, view) for decoder in ("pymatching", "relay_bp") for view in ("xyz", "z_only")
    ]
    _run_cases(surface, output / "surface", expected)
    _run_cases(_COLOR, output / "color", [("chromobius", "xyz")])
    for mod, dist in (
        ("pymatching._cpp_pymatching", "pymatching"),
        ("relay_bp._relay_bp", "relay-bp"),
        ("chromobius", "chromobius"),
    ):
        path = Path(import_module(mod).__file__).resolve()
        assert path.is_relative_to(Path(sys.prefix).resolve()), path
        print(f"Native {dist} {metadata.version(dist)} from {path}")
    assert import_module("chromobius").original_prior_api_version == 1
    assert not {"gen", "clorco", "ldpc", "beliefmatching"}.intersection(sys.modules)
