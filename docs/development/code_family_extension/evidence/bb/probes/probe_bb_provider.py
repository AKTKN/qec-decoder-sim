"""Finite, decoder-free audit of pinned Gong BB circuit construction.

Run with a Python environment containing Stim, NumPy, SciPy, and NetworkX.
Pinned upstream source files are read from ../upstream; no installation occurs.
The legacy checkout is read only. This script is an audit, not a product module.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
from pathlib import Path
import subprocess
import sys
import types

import numpy as np
import stim


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def load_upstream(root: Path) -> types.ModuleType:
    package = types.ModuleType("_gong_bb_audit")
    package.__path__ = []
    sys.modules[package.__name__] = package
    for name in ("utils", "codes_q", "build_circuit"):
        module = types.ModuleType(f"{package.__name__}.{name}")
        module.__package__ = package.__name__
        sys.modules[module.__name__] = module
        path = root / "src" / f"{name}.py"
        exec(compile(path.read_text(), str(path), "exec"), module.__dict__)
        setattr(package, name, module)
    return package


def z_detector_indices(n: int, rounds: int) -> list[int]:
    half = n // 2
    result = list(range(half))
    for round_index in range(1, rounds):
        first = half + (round_index - 1) * n
        result.extend(range(first, first + half))
    result.extend(range(half + (rounds - 1) * n, rounds * n))
    return result


def detector_projection(circuit: stim.Circuit, selected: list[int]) -> stim.Circuit:
    result = stim.Circuit()
    keep = set(selected)
    detector_id = 0
    for instruction in circuit.flattened():
        if instruction.name == "DETECTOR":
            if detector_id in keep:
                result.append(instruction)
            detector_id += 1
        else:
            result.append(instruction)
    return result


def strip_coordinates(circuit: stim.Circuit) -> stim.Circuit:
    result = stim.Circuit()
    for instruction in circuit.flattened():
        if instruction.name in {"QUBIT_COORDS", "SHIFT_COORDS"}:
            continue
        if instruction.name == "DETECTOR":
            result.append("DETECTOR", instruction.targets_copy())
        else:
            result.append(instruction)
    return result


def merged_signatures(dem: stim.DetectorErrorModel, projection=None) -> dict:
    result = {}
    for instruction in dem.flattened():
        if instruction.type != "error":
            continue
        parity = set()
        for target in instruction.targets_copy():
            if target.is_relative_detector_id():
                if projection is not None:
                    if target.val not in projection:
                        continue
                    value = projection[target.val]
                else:
                    value = target.val
                token = ("D", value)
            elif target.is_logical_observable_id():
                token = ("L", target.val)
            else:
                raise AssertionError("Raw DEM unexpectedly contains a separator")
            if token in parity:
                parity.remove(token)
            else:
                parity.add(token)
        if not parity:
            continue  # Mechanisms invisible to both detectors and observables.
        signature = tuple(sorted(parity))
        p = instruction.args_copy()[0]
        q = result.get(signature, 0.0)
        result[signature] = p + q - 2 * p * q
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audit_root = Path(__file__).resolve().parents[1]
    legacy_root = args.legacy_root.resolve()
    manifest = json.loads((audit_root / "SOURCE_MANIFEST.json").read_text())
    for entry in manifest["files"]:
        data = (audit_root / entry["path"]).read_bytes()
        assert sha256(data) == entry["sha256"], entry["path"]
        assert git_blob_sha(data) == entry["git_blob_sha"], entry["path"]
    upstream = load_upstream(audit_root / "upstream")

    sys.path.insert(0, str(legacy_root / "src"))
    from qec_decoder_sim.codes.code_factory import BBCodeSpec, build_bb_block_code

    builder_path = legacy_root / "src/qec_decoder_sim/circuits/_bbcode_circuit_builder.py"
    spec = importlib.util.spec_from_file_location("_legacy_bb_audit", builder_path)
    legacy = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = legacy
    spec.loader.exec_module(legacy)
    legacy_files = [
        "src/qec_decoder_sim/circuits/_bbcode_circuit_builder.py",
        "src/qec_decoder_sim/codes/code_factory.py",
        "src/qec_decoder_sim/codes/gf2.py",
        "src/qec_decoder_sim/codes/_bbcode_spec.py",
    ]
    report = {
        "scope": "Finite source/provider probe; no decoder or 10000-shot experiment",
        "script_sha256": sha256(Path(__file__).read_bytes()),
        "python": sys.version,
        "platform": platform.platform(),
        "versions": {name: importlib.metadata.version(name) for name in (
            "stim", "numpy", "scipy", "networkx"
        )},
        "upstream_commit": "05d6b1f478f2b044effdc7477278647dfb99db07",
        "legacy_root": str(legacy_root),
        "legacy_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=legacy_root, text=True
        ).strip(),
        "legacy_files": {
            name: {"sha256": sha256((legacy_root / name).read_bytes()),
                   "git_blob_sha": git_blob_sha((legacy_root / name).read_bytes())}
            for name in legacy_files
        },
        "baseline_p_values": [0.0008, 0.001, 0.002, 0.003],
        "codes": [],
    }
    expected_errors = {
        (72, "full"): (16164, 16164), (72, "z_only"): (2592, 2232),
        (144, "full"): (69912, 67752), (144, "z_only"): (10368, 8784),
    }
    for n, l, rounds in ((72, 6, 6), (144, 12, 12)):
        code, a, b = upstream.codes_q.create_bivariate_bicycle_codes(
            l, 6, [3], [1, 2], [1, 2], [3]
        )
        construction = BBCodeSpec(l, 6, (3,), (1, 2), (1, 2), (3,))
        old_code = build_bb_block_code(construction).code
        assert code.N == n and code.K == 12
        assert not (code.hx @ code.hz.T % 2).any()
        assert np.array_equal(code.hx, old_code.hx)
        assert np.array_equal(code.hz, old_code.hz)
        assert np.array_equal(code.lz, old_code.logicals.lz)
        assert np.array_equal(code.lx, old_code.logicals.lx)

        def circuit(p, both=True, count=rounds):
            return upstream.build_circuit.build_circuit(
                code, a, b, p, count, z_basis=True, use_both=both, HZH=False
            )

        full = circuit(0.001)
        z_only = circuit(0.001, False)
        selected = z_detector_indices(n, rounds)
        assert full.num_detectors == n * rounds
        assert z_only.num_detectors == (rounds + 1) * n // 2
        assert full.num_observables == z_only.num_observables == 12
        assert detector_projection(full, selected) == z_only.flattened()
        assert all(not coords for coords in full.get_detector_coordinates().values())

        replay_rounds = []
        for count in (1, 2, rounds):
            full_r = circuit(0.001, count=count)
            z_r = circuit(0.001, False, count=count)
            selected_r = z_detector_indices(n, count)
            assert detector_projection(full_r, selected_r) == z_r.flattened()
            records = full_r.compile_sampler(seed=31).sample(shots=16)
            fd, fo = full_r.compile_m2d_converter().convert(
                measurements=records, separate_observables=True
            )
            zd, zo = z_r.compile_m2d_converter().convert(
                measurements=records, separate_observables=True
            )
            assert np.array_equal(fd[:, selected_r], zd)
            assert np.array_equal(fo, zo)
            replay_rounds.append({"rounds": count, "shots": 16, "equal": True})

        strict_grid = []
        for p in report["baseline_p_values"]:
            for both in (True, False):
                tested = circuit(p, both)
                tested.detector_error_model(
                    decompose_errors=False, approximate_disjoint_errors=False
                )
                strict_grid.append({"p": p, "mode": "full" if both else "z_only"})

        dem_info = {}
        dems = {}
        for mode, tested in (("full", full), ("z_only", z_only)):
            dem = tested.detector_error_model(
                decompose_errors=False, approximate_disjoint_errors=False,
                flatten_loops=False,
            )
            flat_dem = tested.detector_error_model(
                decompose_errors=False, approximate_disjoint_errors=False,
                flatten_loops=True,
            )
            assert (dem.num_errors, flat_dem.num_errors) == expected_errors[(n, mode)]
            terms = [inst for inst in dem.flattened() if inst.type == "error"]
            signatures = collections.Counter(
                tuple(str(t) for t in inst.targets_copy()) for inst in terms
            )
            detectors, observables, _ = dem.compile_sampler(seed=7).sample(
                shots=8, return_errors=False
            )
            assert observables.shape == (8, 12)
            dem_info[mode] = {
                "errors_preserving_loops": dem.num_errors,
                "errors_flattening_loops_during_extraction": flat_dem.num_errors,
                "duplicate_signature_groups_after_repeat_expansion": sum(
                    count > 1 for count in signatures.values()
                ),
                "observable_only_terms": sum(
                    not any(t.is_relative_detector_id() for t in inst.targets_copy())
                    for inst in terms
                ),
                "sample_shapes": [list(detectors.shape), list(observables.shape)],
                "dem_sha256": sha256(str(dem).encode()),
                "flat_extraction_dem_sha256": sha256(str(flat_dem).encode()),
            }
            dems[mode] = dem

        projected = merged_signatures(dems["full"], dict(zip(selected, range(len(selected)))))
        regenerated = merged_signatures(dems["z_only"])
        assert projected.keys() == regenerated.keys()
        probability_delta = max(abs(projected[key] - regenerated[key]) for key in projected)
        assert probability_delta < 2e-14

        try:
            full.detector_error_model(
                decompose_errors=True, approximate_disjoint_errors=False
            )
        except ValueError as error:
            graphlike_error = str(error).splitlines()[0]
        else:
            raise AssertionError("Expected BB graphlike decomposition to fail")

        old_circuit = legacy.build_bb_ibm_noisy_stim_circuit(
            construction, num_rounds=rounds, basis="z", use_both=True, hzh=False, p=0.001
        ).circuit
        assert strip_coordinates(old_circuit) == strip_coordinates(full)
        coords = old_circuit.get_detector_coordinates()
        observed_times = collections.Counter(coords[index][1] for index in selected)
        expected_times = collections.Counter({float(i): n // 2 for i in range(rounds + 1)})
        assert observed_times != expected_times
        clean_d, clean_o = circuit(0).compile_detector_sampler(seed=1).sample(
            shots=8, separate_observables=True
        )
        assert not clean_d.any() and not clean_o.any()
        noise_counts = {
            name: sum(
                len(inst.targets_copy()) // (2 if name == "DEPOLARIZE2" else 1)
                for inst in full.flattened() if inst.name == name
            )
            for name in ("DEPOLARIZE2", "DEPOLARIZE1", "X_ERROR", "Z_ERROR")
        }
        code_result = {
            "n": n, "l": l, "m": 6, "k": 12, "published_distance": rounds,
            "rounds": rounds, "upstream_D_property": int(code.D),
            "rank_hx": int(upstream.utils.rank(code.hx)),
            "rank_hz": int(upstream.utils.rank(code.hz)),
            "logical_shape": list(code.lz.shape),
            "hx_hz_lx_lz_exactly_match_legacy": True,
            "full_detectors": full.num_detectors,
            "z_only_detectors": z_only.num_detectors,
            "observables": full.num_observables,
            "physical_qubits": full.num_qubits,
            "measurements": full.num_measurements,
            "upstream_has_detector_coordinates": False,
            "full_to_z_circuit_projection_exact": True,
            "measurement_replay": replay_rounds,
            "strict_raw_dem_grid_successes": strict_grid,
            "dem": dem_info,
            "projected_and_regenerated_z_signatures_equal_after_exact_xor_merge": True,
            "max_projection_probability_delta": probability_delta,
            "strict_graphlike_failure": graphlike_error,
            "legacy_equals_upstream_after_coordinate_removal": True,
            "legacy_z_detector_time_histogram": sorted(observed_times.items()),
            "correct_z_detector_time_histogram": sorted(expected_times.items()),
            "noiseless_shots": 8,
            "noiseless_detector_flips": int(clean_d.sum()),
            "noiseless_observable_flips": int(clean_o.sum()),
            "primitive_noise_channel_counts": noise_counts,
            "full_circuit_sha256": sha256(str(full).encode()),
            "z_circuit_sha256": sha256(str(z_only).encode()),
        }
        report["codes"].append(code_result)
        print(json.dumps({"n": n, "status": "PASS", "detectors": [full.num_detectors,
              z_only.num_detectors], "K": full.num_observables,
              "projection_probability_delta": probability_delta}))

    duplicate = stim.DetectorErrorModel("error(0.1) D0 L0\nerror(0.2) D0 L0")
    _, _, prior = upstream.build_circuit.dem_to_check_matrices(duplicate)
    exact = 0.1 + 0.2 - 2 * 0.1 * 0.2
    assert np.isclose(prior[0], 0.3) and not np.isclose(prior[0], exact)
    report["duplicate_probability_example"] = {
        "upstream_prior": float(prior[0]), "exact_xor_prior": exact,
    }
    current_builder = audit_root / "current_legacy/_bbcode_circuit_builder.py"
    report["current_legacy_builder_byte_identical_to_probed_old_builder"] = (
        current_builder.read_bytes() == builder_path.read_bytes()
    )
    assert report["current_legacy_builder_byte_identical_to_probed_old_builder"]
    report["current_source_commit"] = "b0f320f88f2dba060e27310f99a74b4f08729544"
    report["status"] = "PASS"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: source hashes; two constructions; 16 strict DEM cases; six replay cases;")
    print("      projection probabilities; K=12; observed legacy and upstream defects.")


if __name__ == "__main__":
    main()
