"""Small source/native compatibility probes, not a production benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import sys

import chromobius
import gen
import numpy as np
import stim
from clorco._make_circuit import make_circuit


def selected_view(circuit, values):
    coords = circuit.get_detector_coordinates()
    ids = [i for i, v in coords.items() if int(v[3]) in values]
    selected = set(ids)
    result = stim.Circuit()
    detector_id = 0
    for instruction in circuit.flattened():
        if instruction.name == "DETECTOR":
            if detector_id in selected:
                result.append(instruction)
            detector_id += 1
        else:
            result.append(instruction)
    return result, ids


def strict_dem(circuit):
    return circuit.detector_error_model(
        decompose_errors=False,
        approximate_disjoint_errors=False,
        allow_gauge_detectors=False,
    )


def logical_only(dem):
    return [
        {"probability": i.args_copy()[0], "instruction": str(i)}
        for i in dem.flattened()
        if i.type == "error"
        and any(t.is_logical_observable_id() for t in i.targets_copy())
        and not any(t.is_relative_detector_id() for t in i.targets_copy())
    ]


def digest_text(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {
        "purpose": "32-shot compatibility probes; no logical-rate benchmark",
        "versions": {
            "python": sys.version,
            "platform": platform.platform(),
            "stim": stim.__version__,
            "chromobius": chromobius.__version__,
            "numpy": np.__version__,
        },
        "import_paths": {"gen": gen.__file__, "chromobius": chromobius.__file__},
        "generator_commit": "c407dd3c8cbac1ace62dcf39d42b7df364461673",
        "shots_per_probe": 32,
        "cases": [],
        "analytic_weights": [],
    }

    for distance in (3, 5, 7, 9):
        for p in (0.0008, 0.001, 0.002, 0.003):
            circuit = make_circuit(
                style="superdense_color_code_Z",
                noise_model=gen.NoiseModel.uniform_depolarizing(p),
                noise_strength=p,
                diameter=distance,
                rounds=distance,
                convert_to_cz=False,
                editable_extras={},
            )
            full_dem = strict_dem(circuit)
            z_view, z_ids = selected_view(circuit, {3, 4, 5})
            x_view, x_ids = selected_view(circuit, {0, 1, 2})
            z_dem = strict_dem(z_view)
            x_dem = strict_dem(x_view)
            assert not logical_only(full_dem)
            assert not logical_only(z_dem)
            assert logical_only(x_dem)

            measurements = circuit.compile_sampler(seed=1234).sample(32)
            full_detectors, full_truth = circuit.compile_m2d_converter().convert(
                measurements=measurements, separate_observables=True
            )
            z_detectors, z_truth = z_view.compile_m2d_converter().convert(
                measurements=measurements, separate_observables=True
            )
            assert np.array_equal(z_detectors, full_detectors[:, z_ids])
            assert np.array_equal(z_truth, full_truth)

            detectors, truth, _ = full_dem.compile_sampler(seed=1234).sample(
                shots=32, bit_packed=False, return_errors=False
            )
            case = {
                "distance": distance,
                "p": p,
                "qubits_including_ancillas": circuit.num_qubits,
                "detectors": circuit.num_detectors,
                "x_detectors": len(x_ids),
                "z_detectors": len(z_ids),
                "observables": circuit.num_observables,
                "full_dem_errors": full_dem.num_errors,
                "z_dem_errors": z_dem.num_errors,
                "circuit_sha256": digest_text(circuit),
                "full_dem_sha256": digest_text(full_dem),
                "z_dem_sha256": digest_text(z_dem),
                "wrong_x_only_logical_terms": logical_only(x_dem),
                "measurement_projection_verified": True,
                "arms": [],
            }
            for mode, dem, ids in (
                ("xyz", full_dem, list(range(circuit.num_detectors))),
                ("z_only", z_dem, z_ids),
            ):
                decoder = chromobius.compile_decoder_for_dem(dem)
                packed = np.packbits(detectors[:, ids], axis=1, bitorder="little")
                if distance == 3 and p == 0.0008 and mode == "xyz":
                    try:
                        decoder.predict_weighted_obs_flips_from_dets_bit_packed(packed)
                    except ValueError as error:
                        result["noncontiguous_input_rejection"] = {
                            "strides": list(packed.strides),
                            "exception_type": type(error).__name__,
                            "message": str(error),
                        }
                    else:
                        result["noncontiguous_input_rejection"] = {
                            "strides": list(packed.strides),
                            "message": "This NumPy build returned acceptable packed strides.",
                        }
                packed = np.ascontiguousarray(packed)
                prediction, weights = decoder.predict_weighted_obs_flips_from_dets_bit_packed(packed)
                unweighted_prediction = decoder.predict_obs_flips_from_dets_bit_packed(packed)
                assert np.array_equal(prediction, unweighted_prediction)
                assert prediction.shape == (32, 1)
                assert weights.shape == (32,)
                assert weights.dtype == np.float32
                case["arms"].append({
                    "mode": mode,
                    "prediction_shape": list(prediction.shape),
                    "weight_dtype": str(weights.dtype),
                    "weighted_unweighted_predictions_equal": True,
                    "weight_min": float(weights.min()),
                    "weight_max": float(weights.max()),
                })
            result["cases"].append(case)

    for p in (0.0008, 0.001, 0.002, 0.003):
        examples = (
            ("corner", f"error({p}) D0 L0\ndetector(0,0,0,0) D0",
             [[1]], math.log((1 - p * p) / (p * p))),
            ("two_same_color", f"error({p}) D0 D1 L0\ndetector(0,0,0,0) D0\ndetector(1,0,0,0) D1",
             [[3]], 2 * math.log((1 - p) / p)),
        )
        for name, body, syndrome, expected in examples:
            decoder = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(body))
            prediction, weight = decoder.predict_weighted_obs_flips_from_dets_bit_packed(
                np.array(syndrome, dtype=np.uint8)
            )
            assert prediction.tolist() == [[1]]
            assert math.isclose(float(weight[0]), expected, rel_tol=1e-6)
            result["analytic_weights"].append({
                "name": name, "p": p,
                "prediction": prediction.tolist(),
                "native_float32_weight": float(weight[0]),
                "original_double_prior_sum": expected,
                "difference": float(weight[0]) - expected,
            })

    result["coverage"] = {
        "physical_conditions": 16,
        "decoder_view_cases": 32,
        "distinct_dem_samples": 512,
        "separate_measurement_records_for_projection": 512,
        "weighted_predictions_compared_with_unweighted_predictions": 1024,
        "analytic_weight_examples": 8,
        "production_10000_shot_experiment_executed": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["coverage"], indent=2))
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
