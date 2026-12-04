"""Native prior-cost and provider integration regressions for Chromobius."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import subprocess
import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import chromobius
import numpy as np
import pytest
import stim

from qec_decoder_sim.benchmark.adapters import DecoderSpec, compile_decoder, decoder_requirements
from qec_decoder_sim.benchmark.adapters.chromobius import (
    CHROMOBIUS_FORK_COMMIT,
    ORIGINAL_PRIOR_API_VERSION,
    create_chromobius,
)
from qec_decoder_sim.benchmark.config import COLOR_PROVIDER, CircuitSpec
from qec_decoder_sim.benchmark.models import PreparedView
from qec_decoder_sim.benchmark.prepare import ViewSpec, prepare_circuit
from qec_decoder_sim.benchmark.providers import build_circuit

pytestmark = pytest.mark.skipif(
    getattr(chromobius, "original_prior_api_version", None) != ORIGINAL_PRIOR_API_VERSION,
    reason="Requires the historical original-prior build",
)


def _view(text):
    dem = stim.DetectorErrorModel(text)
    return PreparedView(
        "xyz",
        dem.num_detectors,
        dem.num_observables,
        tuple(range(dem.num_detectors)),
        str(dem),
        None,
        hashlib.sha256(str(dem).encode()).hexdigest(),
        color_coordinates=True,
    )


def _pack(detectors):
    return np.ascontiguousarray(np.packbits(detectors, axis=1, bitorder="little"))


def _original_priors(mobius_dem):
    probabilities = defaultdict(float)
    for instruction in stim.DetectorErrorModel(mobius_dem).flattened():
        if instruction.type != "error":
            continue
        (p,) = instruction.args_copy()
        if not p:
            continue
        edge = []
        for target in instruction.targets_copy():
            if target.is_separator():
                assert len(edge) == 2
                key = tuple(sorted(edge))
                q = probabilities[key]
                probabilities[key] = q * (1 - p) + p * (1 - q)
                edge.clear()
            else:
                assert target.is_relative_detector_id()
                edge.append(target.val)
        assert len(edge) == 2
        key = tuple(sorted(edge))
        q = probabilities[key]
        probabilities[key] = q * (1 - p) + p * (1 - q)
    return {edge: math.log((1 - p) / p) for edge, p in probabilities.items()}


def _assert_weight_model(adapter, native):
    artifact = adapter.weight_artifact
    weight = adapter.descriptor.correction_weight
    assert weight.variable_domain == "chromobius_mobius_graph_edge"
    assert weight.probability_source == "original_merged_mobius_graph"
    assert (
        weight.model_hash
        == hashlib.sha256(
            json.dumps(artifact, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
    )
    assert artifact["mobius_dem_sha256"] == hashlib.sha256(native.mobius_dem.encode()).hexdigest()
    assert artifact["pinned_native_fork_commit"] == CHROMOBIUS_FORK_COMMIT
    endpoints, weights = native.original_mobius_graph()
    assert weights.dtype == np.float64 and weights.strides == (8,)
    assert endpoints.dtype == np.int64
    assert [row["endpoints"] for row in artifact["edges"]] == endpoints.tolist()
    np.testing.assert_array_equal([row["original_weight"] for row in artifact["edges"]], weights)
    expected = _original_priors(native.mobius_dem)
    assert endpoints.tolist() == sorted(map(list, expected))
    np.testing.assert_allclose(
        weights, [expected[tuple(pair)] for pair in endpoints], rtol=3e-14, atol=3e-14
    )
    return expected


def _assert_witness(costs, witness, expected):
    for cost, edges in zip(costs, witness, strict=True):
        assert edges.shape == (len(edges), 2)
        pairs = [tuple(sorted(edge)) for edge in edges]
        assert len(set(pairs)) == len(pairs)
        assert all(0 <= u < v for u, v in pairs)
        assert math.isclose(
            cost, math.fsum(expected[pair] for pair in pairs), rel_tol=3e-14, abs_tol=3e-14
        )


@pytest.mark.parametrize("corner", (True, False), ids=["corner", "two_detectors"])
@pytest.mark.parametrize("priors", ((0.001,), (0.03, 0.04)), ids=["single", "parallel"])
def test_chromobius_analytic_same_solution_cost(corner, priors):
    assert chromobius.original_prior_api_version == ORIGINAL_PRIOR_API_VERSION
    support = "D0" if corner else "D0 D1"
    definitions = "detector(0,0,0,0) D0"
    if not corner:
        definitions += "\ndetector(1,0,0,0) D1"
    dem = "\n".join([*(f"error({p}) {support} L0" for p in priors), definitions])
    view = _view(dem)
    native = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(view.raw_dem))
    adapter = create_chromobius(view, {})
    expected = _assert_weight_model(adapter, native)
    detectors = np.vstack(
        [np.ones(view.num_detectors, dtype=bool), np.zeros(view.num_detectors, dtype=bool)]
    )
    result = adapter.decode_batch(detectors)
    packed = _pack(detectors)
    prediction, cost, edges = native.predict_obs_and_prior_cost_from_dets_bit_packed(
        packed, return_edges=True
    )
    legacy_obs, quantized = native.predict_weighted_obs_flips_from_dets_bit_packed(packed)
    np.testing.assert_array_equal(prediction, legacy_obs)
    np.testing.assert_array_equal(result.estimated_obs_value, [[True], [False]])
    np.testing.assert_array_equal(result.correction_weight, cost)
    _assert_witness(cost, edges, expected)
    q = 0.0
    for p in priors:
        transformed = p**2 if corner else p
        q = q * (1 - transformed) + transformed * (1 - q)
    count = 1 if corner else 2
    assert math.isclose(cost[0], count * math.log((1 - q) / q), rel_tol=1e-15)
    assert cost[1] == 0
    assert result.correction_weight.dtype == np.float64
    assert quantized.dtype == np.float32
    assert quantized[0].item() != cost[0]
    assert result.metadata == {}


def test_chromobius_batch_layout_output_padding_and_identity():
    text = "error(0.001) D8 L11\n" + "\n".join(f"detector({i},0,0,0) D{i}" for i in range(9))
    view = _view(text)
    adapter = create_chromobius(view, {})
    detectors = np.zeros((3, 9), dtype=bool)
    detectors[[0, 2], 8] = True
    direct = adapter.decode_batch(detectors)
    assert direct.estimated_obs_value.shape == (3, 12)
    expected = np.zeros((3, 12), dtype=bool)
    expected[[0, 2], 11] = True
    np.testing.assert_array_equal(direct.estimated_obs_value, expected)
    native = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(view.raw_dem))
    packed_prediction, _ = native.predict_obs_and_prior_cost_from_dets_bit_packed(_pack(detectors))
    assert packed_prediction.tolist() == [[0, 8], [0, 0], [0, 8]]
    with pytest.raises(ValueError, match="padding"):
        native.predict_obs_and_prior_cost_from_dets_bit_packed(np.array([[0, 2]], dtype=np.uint8))
    backing = np.zeros((3, 18), dtype=bool)
    backing[:, ::2] = detectors
    for bits in (np.asfortranarray(detectors), backing[:, ::2]):
        result = adapter.decode_batch(bits)
        np.testing.assert_array_equal(result.estimated_obs_value, direct.estimated_obs_value)
        np.testing.assert_array_equal(result.correction_weight, direct.correction_weight)
    singleton = adapter.decode_batch(detectors[:1])
    np.testing.assert_array_equal(singleton.estimated_obs_value, expected[:1])
    np.testing.assert_array_equal(singleton.correction_weight, direct.correction_weight[:1])
    empty = adapter.decode_batch(detectors[:0])
    assert empty.estimated_obs_value.shape == (0, 12)
    assert empty.correction_weight.shape == (0,)

    other = create_chromobius(_view(text.replace("0.001", "0.002")), {})
    assert other.descriptor.correction_weight.model_hash != (
        adapter.descriptor.correction_weight.model_hash
    )
    with pytest.raises(ValueError, match="bool array"):
        adapter.decode_batch(detectors.astype(np.uint8))
    with pytest.raises(ValueError, match="color coordinates"):
        create_chromobius(replace(view, color_coordinates=False), {})
    with pytest.raises(ValueError, match="invalid basis/color"):
        create_chromobius(_view(text.replace("detector(8,0,0,0)", "detector(8,0,0,6)")), {})
    with pytest.raises(ValueError, match="takes no parameters"):
        create_chromobius(view, {"enable_correlations": True})
    with pytest.raises(ValueError, match="without decomposition separators"):
        create_chromobius(_view(text.replace("D8 L11", "D8 ^ D7 L11")), {})


_STOCK_RUNNER = r"""
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import chromobius
import numpy as np
import stim
from qec_decoder_sim.benchmark.adapters.chromobius import create_chromobius
from qec_decoder_sim.benchmark.models import PreparedView

assert Path(chromobius.__file__).is_relative_to(Path(sys.argv[1]))
assert chromobius.__version__ == "1.1.1"
assert not hasattr(chromobius, "original_prior_api_version")
model = PreparedView(
    "xyz", 1, 1, (0,), "error(0.001) D0 L0\ndetector(0,0,0,0) D0",
    None, "stock-incompatible", color_coordinates=True,
)
try:
    create_chromobius(model, {})
except RuntimeError as error:
    assert "original-prior API version 1" in str(error)
else:
    raise AssertionError("The production adapter accepted the stock weighted API")
print(chromobius.__file__, flush=True)
for line in sys.stdin:
    dem_text, data = json.loads(line)
    decoder = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(dem_text))
    prediction = decoder.predict_obs_flips_from_dets_bit_packed(np.array(data, dtype=np.uint8))
    print(json.dumps(prediction.tolist()), flush=True)
"""


@pytest.fixture(scope="module")
def stock_predict():
    """Decode with the untouched release when the independent comparison is requested."""
    location = os.environ.get("CHROMOBIUS_STOCK_PATH")
    if location is None:
        yield None
        return
    path = str(Path(location).resolve(strict=True))
    with subprocess.Popen(
        [sys.executable, "-u", "-c", _STOCK_RUNNER, path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as stock:
        assert stock.stdin is not None and stock.stdout is not None
        assert Path(stock.stdout.readline().strip()).is_relative_to(path)

        def decode(dem, packed):
            stock.stdin.write(json.dumps([dem, packed.tolist()]) + "\n")
            stock.stdin.flush()
            return np.array(json.loads(stock.stdout.readline()), dtype=np.uint8)

        try:
            yield decode
        finally:
            stock.stdin.close()
            assert stock.wait(timeout=60) == 0


@pytest.mark.parametrize(
    ("distance", "p"), tuple(itertools.product((3, 5, 7, 9), (0.0008, 0.001, 0.002, 0.003)))
)
def test_native_chromobius_on_production_color_provider(distance, p, stock_predict):
    artifact = build_circuit(
        CircuitSpec(COLOR_PROVIDER, {"distance": distance, "rounds": distance, "p": p})
    )
    spec = DecoderSpec("chromobius")
    prepared = prepare_circuit(
        artifact, (ViewSpec("xyz"), ViewSpec("z_only")), decoder_requirements(spec)
    )
    full_dem = stim.DetectorErrorModel(prepared.sampling_model.raw_dem)
    detectors, _, _ = full_dem.compile_sampler(seed=1234).sample(
        shots=32, bit_packed=False, return_errors=False
    )
    for view in prepared.views.values():
        assert view.decomposed_dem is None
        native = chromobius.compile_decoder_for_dem(stim.DetectorErrorModel(view.raw_dem))
        adapter = compile_decoder(spec, view)
        expected = _assert_weight_model(adapter, native)
        projected = detectors[:, view.detector_map]
        packed = _pack(projected)
        result = adapter.decode_batch(projected)
        prediction, cost, witness = native.predict_obs_and_prior_cost_from_dets_bit_packed(
            packed, return_edges=True
        )
        np.testing.assert_array_equal(
            prediction, native.predict_obs_flips_from_dets_bit_packed(packed)
        )
        if stock_predict is not None:
            np.testing.assert_array_equal(prediction, stock_predict(view.raw_dem, packed))
        _assert_witness(cost, witness, expected)
        np.testing.assert_array_equal(result.estimated_obs_value, prediction.astype(bool))
        np.testing.assert_array_equal(result.correction_weight, cost)
        assert result.metadata == {}
        reverse = adapter.decode_batch(projected[::-1])
        np.testing.assert_array_equal(reverse.estimated_obs_value, result.estimated_obs_value[::-1])
        np.testing.assert_array_equal(reverse.correction_weight, cost[::-1])
