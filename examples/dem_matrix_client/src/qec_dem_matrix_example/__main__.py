"""Build a standalone DEM matrix model and evaluate a sample correction."""

import numpy as np

from qec_decoder_sim.dem_manager import build_dem_matrices


def main() -> None:
    model = build_dem_matrices("error(0.01) D0 D1 L0\nerror(0.02) D0 D1 L0\nerror(0.03) L0")
    np.testing.assert_array_equal(model.H.toarray(), [[1, 0], [1, 0]])
    np.testing.assert_array_equal(model.O.toarray(), [[1, 1]])
    np.testing.assert_allclose(model.priors, [0.0296, 0.03])
    prediction, cost = model.evaluate_corrections(np.array([[1, 0]], dtype=np.uint8))
    np.testing.assert_array_equal(prediction, [[True]])
    np.testing.assert_allclose(cost, [np.log1p(-0.0296) - np.log(0.0296)])
    print(f"{model.num_source_mechanisms} source mechanisms, {model.num_mechanisms} columns")
    print(f"Priors {model.priors.tolist()}")
    print(f"Model SHA-256 {model.model_hash}")


if __name__ == "__main__":
    main()
