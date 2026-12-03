"""Compare legacy generator output with the pinned-source probe artifacts."""

import argparse
import hashlib
import json
from pathlib import Path

import gen
from clorco._make_circuit import make_circuit


def sha(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text())
    results = []
    for case in reference["cases"]:
        d, p = case["distance"], case["p"]
        circuit = make_circuit(
            style="superdense_color_code_Z",
            noise_model=gen.NoiseModel.uniform_depolarizing(p),
            noise_strength=p,
            diameter=d,
            rounds=d,
            convert_to_cz=False,
            editable_extras={},
        )
        dem = circuit.detector_error_model(
            decompose_errors=False,
            approximate_disjoint_errors=False,
            allow_gauge_detectors=False,
        )
        results.append({
            "distance": d, "p": p,
            "circuit_equal": sha(circuit) == case["circuit_sha256"],
            "dem_equal": sha(dem) == case["full_dem_sha256"],
            "legacy_circuit_sha256": sha(circuit),
            "legacy_full_dem_sha256": sha(dem),
        })
    output = {"legacy_gen_import": gen.__file__, "cases": results}
    args.output.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps({"cases": len(results), "equal_circuits": sum(c["circuit_equal"] for c in results), "equal_dems": sum(c["dem_equal"] for c in results)}))


if __name__ == "__main__":
    main()
