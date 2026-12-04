"""Conformance of the public Tesseract wheel and its process boundary."""

import ctypes
import json
import os
import platform
import subprocess
import sys
from importlib import metadata
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import stim

from qec_decoder_sim.decoder_api import DecodeContext, PreparedView, ResourceContext
from qec_decoder_sim.decoders import ResolvedDecoderSpec
from qec_decoder_sim.decoders.adapters.tesseract_upstream import (
    LOW_CONFIDENCE,
    SYNDROME_CONSISTENT,
    check_installation,
    create_tesseract_upstream,
    estimate_tesseract_upstream,
    implementation_origins,
    resolve_tesseract_upstream,
)
from qec_decoder_sim.dem_manager import build_dem_matrices

_SAMPLE = "38" * 32
_ALIASES = Path(__file__).parent / "extended_fixtures" / "aliases.dem"

_DIRECT = """
import json
import os
import sys

output = os.fdopen(os.dup(sys.stdout.fileno()), "w")
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

import numpy as np
import stim
from tesseract_decoder import tesseract, utils

request = json.load(sys.stdin)
dem = stim.DetectorErrorModel(request["dem"])
settings = request["settings"]
method = settings.get("det_order_method")
if method is not None:
    settings["det_order_method"] = getattr(utils.DetectorOrderMethod, method)
engine = tesseract.TesseractConfig(dem=dem, **settings).compile_decoder()
detector_supports = []
for instruction in dem.flattened():
    if instruction.type != "error":
        continue
    support = set()
    for target in instruction.targets_copy():
        if target.is_relative_detector_id():
            support.symmetric_difference_update([target.val])
    detector_supports.append(support)
scalar_fields = (
    "det_beam", "pqlimit", "beam_climbing", "no_revisit_dets", "det_penalty",
    "merge_errors", "sparsify_errors", "sparsify_base_degree", "sparsify_max_degree",
    "sparsify_reactivate_limit", "verbose", "create_visualization",
)
rows = []
for syndrome in request["syndromes"]:
    picks = engine.decode_to_errors(np.asarray(syndrome, dtype=np.bool_))
    low_confidence = engine.low_confidence_flag
    assert engine.predicted_errors_buffer == picks
    parity = set()
    for ordinal in picks:
        parity.symmetric_difference_update(detector_supports[ordinal])
    rows.append({
        "indices": picks,
        "low_confidence": low_confidence,
        "observables": engine.get_observables_from_errors(picks),
        "weight": engine.cost_from_errors(picks),
        "consistent": parity == {index for index, value in enumerate(syndrome) if value},
    })
config = engine.config
print(json.dumps({
    "rows": rows,
    "file": tesseract.__file__,
    "dimensions": [engine.num_detectors, engine.num_observables],
    "supports": [
        [error.symptom.detectors, error.symptom.observables] for error in engine.errors
    ],
    "retained_costs": [error.likelihood_cost for error in engine.errors],
    "settings": {key: getattr(config, key) for key in scalar_fields},
    "det_orders": config.det_orders,
}), file=output, flush=True)
"""


@pytest.fixture
def upstream_version():
    try:
        version = metadata.version("tesseract-decoder")
    except metadata.PackageNotFoundError:
        pytest.skip("Public Tesseract wheel is not installed")
    if "+" in version or sys.platform != "linux":
        pytest.skip("This test requires the public Linux Tesseract wheel")
    return version


def _case(raw, **options):
    model = build_dem_matrices(raw)
    view = PreparedView(
        "xyz",
        model.num_detectors,
        model.num_observables,
        model.detector_map,
        raw,
        None,
        "official-tesseract-test-view",
        matrix_model=model,
    )
    parameters, randomness = resolve_tesseract_upstream(options, None, None)
    resolved = ResolvedDecoderSpec(
        "tesseract_upstream_matrix",
        parameters,
        None,
        model.spec,
        "official-test",
        randomness,
        {},
        2,
        _SAMPLE,
    )
    return view, resolved


def _context(spec, ids):
    return DecodeContext(_SAMPLE, np.asarray(ids, dtype=np.int64), spec.randomness)


def _direct(dem, settings, bits):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _DIRECT],
        input=json.dumps(
            {
                "dem": dem,
                "settings": settings,
                "syndromes": bits.tolist(),
            }
        ),
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
        env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
    )
    return json.loads(result.stdout)


def _mxcsr_control():
    if platform.machine() != "x86_64" or platform.libc_ver()[0] != "glibc":
        return None
    storage = ctypes.create_string_buffer(32)
    assert ctypes.CDLL("libm.so.6").fegetenv(storage) == 0
    return int.from_bytes(storage.raw[28:32], sys.byteorder) & ~0x3F


def test_official_origin_and_isolated_oracle(upstream_version):
    view, spec = _case(
        _ALIASES.read_text() + "\ndetector D3",
        pqlimit=200,
        no_revisit_dets=False,
        det_order_policy="explicit",
        det_order=[3, 1, 2, 0],
    )
    control = _mxcsr_control()
    native_imports = {name for name in sys.modules if name.startswith("tesseract_decoder")}
    origins = implementation_origins()
    assert _mxcsr_control() == control
    adapter = create_tesseract_upstream(view, spec, ResourceContext())
    child = adapter._native._process
    try:
        assert adapter.transport_artifact["native_version"] == upstream_version
        assert adapter.transport_artifact["model_hash"] == view.matrix_model.model_hash
        assert adapter.transport_artifact["native_mapping"]["omitted_model_columns"] == []
        assert adapter.transport_artifact["detector_order"] == [3, 1, 2, 0]
        assert dict(adapter.descriptor.metadata_roles) == {
            "syndrome_consistent": SYNDROME_CONSISTENT
        }
        bits = np.pad(np.asarray(list(product((False, True), repeat=3))), ((0, 0), (0, 1)))
        direct = _direct(
            adapter.transport_dem,
            {
                "det_orders": [[3, 1, 2, 0]],
                "merge_errors": False,
                "pqlimit": 200,
                "no_revisit_dets": False,
            },
            bits,
        )
        assert Path(direct["file"]) == origins["tesseract_decoder"]
        assert direct["dimensions"] == [4, 3]
        assert len(direct["supports"]) == 6
        assert [[], [0]] in direct["supports"]
        result = adapter.decode_batch(bits, _context(spec, range(len(bits))))
        assert result.estimated_obs_value.tolist() == [row["observables"] for row in direct["rows"]]
        assert result.metadata[LOW_CONFIDENCE].tolist() == [
            row["low_confidence"] for row in direct["rows"]
        ]
        assert result.metadata[SYNDROME_CONSISTENT].all()
        assert not result.estimated_obs_value[:, 2].any()
        np.testing.assert_allclose(
            result.correction_weight,
            [row["weight"] for row in direct["rows"]],
            rtol=1e-14,
            atol=1e-14,
        )
        permuted = [4, 7, 1, 0, 4, 6]
        repeat = adapter.decode_batch(bits[permuted], _context(spec, permuted))
        np.testing.assert_array_equal(
            repeat.estimated_obs_value, result.estimated_obs_value[permuted]
        )
        np.testing.assert_array_equal(repeat.correction_weight, result.correction_weight[permuted])
        for name, column in repeat.metadata.items():
            np.testing.assert_array_equal(column, result.metadata[name][permuted])
        assert child.poll() is None
    finally:
        adapter.close()
    assert child.poll() == 0
    assert _mxcsr_control() == control
    assert {name for name in sys.modules if name.startswith("tesseract_decoder")} == native_imports


def test_low_confidence_and_returned_ordinals(upstream_version):
    raw = "error(0.08) D0 L0\nerror(0.09) D1\nerror(0.07) D1 L1\ndetector D2"
    view, spec = _case(raw, pqlimit=2)
    bits = np.asarray(
        [
            [True, False, False],
            [False, True, False],
            [False, False, True],
            [False, False, False],
            [True, False, False],
        ]
    )
    decoder = create_tesseract_upstream(view, spec, ResourceContext())
    try:
        outputs = decoder.decode_batch(bits, _context(spec, range(len(bits))))
    finally:
        decoder.close()
    assert outputs.metadata[LOW_CONFIDENCE].tolist() == [False, True, True, False, False]
    assert outputs.metadata[SYNDROME_CONSISTENT].tolist() == [True, False, False, True, True]
    direct = _direct(
        "error(0) D0\nerror(0.1) D0 L0\nerror(0.05) D0 L1\nerror(0.15) L1\n"
        "detector D2\nlogical_observable L3",
        {"det_orders": [[0, 1, 2]], "merge_errors": False, "pqlimit": 10},
        bits[:1],
    )
    assert direct["supports"] == [[[0], [0]], [[0], [1]], [[], [1]]]
    assert direct["rows"][0]["indices"] == [1]
    assert direct["rows"][0]["observables"] == [True, False, False, False]


def test_body_does_not_change_sampler_and_cleans_up_failed_child(upstream_version):
    view, spec = _case("error(0.2) D0 L0\nlogical_observable L2", pqlimit=8)
    dem = stim.DetectorErrorModel(view.raw_dem)
    before = dem.compile_sampler(seed=203).sample(8)
    decoder = create_tesseract_upstream(view, spec, ResourceContext())
    child = decoder._native._process
    try:
        decoder.decode_batch(before[0], _context(spec, range(8)))
        after = dem.compile_sampler(seed=203).sample(8)
        for first, second in zip(before, after, strict=True):
            np.testing.assert_array_equal(first, second)
        child.kill()
        child.wait()
        with pytest.raises(RuntimeError, match="official Tesseract process stopped"):
            decoder.decode_batch(before[0][:1], _context(spec, [0]))
    finally:
        decoder.close()
    assert child.poll() is not None


def test_public_abi_search_and_process_admission(upstream_version):
    view, spec = _case("error(0.1) D0 L0\nlogical_observable L2", pqlimit=8)
    estimate = estimate_tesseract_upstream(view, spec)
    assert estimate.threads == 1
    assert estimate.retained_bytes >= 384 * 1024**2
    with pytest.raises(ValueError, match="requires at least|admitted workspace"):
        create_tesseract_upstream(view, spec, ResourceContext(max_workspace_bytes=1))
    subnormal = float.fromhex("0x0.0000000000001p-1022")
    tiny_view, tiny_spec = _case(f"error({subnormal}) D0 L0", pqlimit=8)
    with pytest.raises(ValueError, match="subnormal input priors|shared matrix variables"):
        estimate_tesseract_upstream(tiny_view, tiny_spec)


def test_public_adapter_excludes_historical_patched_distribution(monkeypatch):
    monkeypatch.setattr(
        metadata, "distribution", lambda _: SimpleNamespace(version="0.1.1.dev20261117025421+qec.1")
    )
    with pytest.raises(ImportError, match="requires a public release"):
        check_installation()
