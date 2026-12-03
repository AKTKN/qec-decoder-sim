#!/usr/bin/env python3
"""Exercise the installed native APIs before developing benchmark adapters."""

import json
import sys
from importlib import import_module, metadata
from pathlib import Path

import numpy as np
import pymatching
import stim
from relay_bp import RelayDecoderF64
from scipy.sparse import csr_matrix


def check_stim_and_matching() -> None:
    dem = stim.DetectorErrorModel("error(0.1) D0 L0")
    detectors, observables, _ = dem.compile_sampler(seed=27).sample(64)
    assert detectors.shape == observables.shape == (64, 1)
    assert detectors.any() and not detectors.all()
    np.testing.assert_array_equal(detectors, observables)

    matching = pymatching.Matching.from_detector_error_model(dem, enable_correlations=True)
    np.testing.assert_array_equal(
        matching.decode_to_edges_array(detectors[detectors[:, 0]][0], enable_correlations=True),
        [[0, -1]],
    )
    np.testing.assert_array_equal(
        matching.decode_batch(detectors, enable_correlations=True), observables
    )


def check_relay() -> None:
    matrix = csr_matrix([[1, 1, 0], [0, 1, 1]], dtype=np.uint8)
    decoder = RelayDecoderF64(matrix, np.full(3, 0.003, dtype=np.float64))
    expected = np.eye(3, dtype=np.uint8)
    syndromes = (matrix @ expected.T).T
    results = decoder.decode_detailed_batch(syndromes)
    assert len(results) == len(syndromes)
    for syndrome, correction, result in zip(syndromes, expected, results, strict=True):
        np.testing.assert_array_equal(result.decoding, correction)
        np.testing.assert_array_equal((matrix @ result.decoding) % 2, syndrome)
        assert result.success and result.iterations > 0
        single = decoder.decode_detailed(syndrome)
        np.testing.assert_array_equal(single.decoding, result.decoding)
        assert (single.success, single.iterations) == (result.success, result.iterations)


def main() -> None:
    prefix = Path(sys.prefix).resolve()
    assert prefix.name == "qec-decoder-sim", prefix
    assert sys.version_info[:2] == (3, 12), sys.version
    print(sys.executable, sys.version)

    repo = Path(__file__).resolve().parents[2]
    package = Path(import_module("qec_decoder_sim").__file__).resolve()
    assert package.is_relative_to(repo / "src"), package
    print(f"qec_decoder_sim {package}")

    requirements = (repo / "requirements/benchmark-baseline.txt").read_text().splitlines()
    for line in requirements:
        if "==" in line and not line.startswith("#"):
            name, expected = line.split("==")
            assert metadata.version(name) == expected, name
    relay_pin = next(line for line in requirements if line.startswith("relay-bp @ "))
    relay_url, relay_commit = relay_pin.removeprefix("relay-bp @ git+").rsplit("@", 1)
    provenance = json.loads(metadata.distribution("relay-bp").read_text("direct_url.json"))
    assert provenance["url"] == relay_url and provenance["vcs_info"]["commit_id"] == relay_commit
    print(f"Relay source {relay_url}@{relay_commit}")

    for distribution, module in (
        ("stim", "stim"), ("sinter", "sinter"), ("pymatching", "pymatching"),
        ("relay-bp", "relay_bp._relay_bp"), ("numpy", "numpy"), ("scipy", "scipy"),
        ("pyarrow", "pyarrow"), ("matplotlib", "matplotlib"), ("rsmf", "rsmf"),
        ("PyYAML", "yaml"), ("psutil", "psutil"), ("threadpoolctl", "threadpoolctl"),
    ):
        origin = Path(import_module(module).__file__).resolve()
        assert origin.is_relative_to(prefix), origin
        print(f"{distribution} {metadata.version(distribution)} {origin}")
    check_stim_and_matching()
    check_relay()
    print("Stim sampling, PyMatching correlated matching, and Relay F64 detailed decoding passed")


if __name__ == "__main__":
    main()
