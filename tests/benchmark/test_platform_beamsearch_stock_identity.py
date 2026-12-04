"""Exercise import-only BeamSearch fingerprints with the actual public binding."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from qec_decoder_sim.decoders.adapters import _beamsearch_stock_identity as identity

_PROBE = """
import json
import runpy
import sys

if len(sys.argv) > 2:
    sys.path.insert(0, sys.argv[2])
report = runpy.run_path(sys.argv[1])
print(json.dumps(report["stock_dependencies"]()))
"""


def _probe(where, *search, site=True):
    switches = ["-I", "-B"] if site else ["-I", "-B", "-S"]
    return subprocess.run(
        [sys.executable, *switches, "-c", _PROBE, identity.__file__, *map(str, search)],
        cwd=where,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )


@pytest.fixture(scope="module")
def stock():
    try:
        return identity.stock_dependencies()
    except ImportError as error:
        message = str(error)
        if "No module named 'beam_search_decoder'" in message or "historical wheel" in message:
            pytest.skip(message)
        raise


def test_missing_stock_import_has_an_install_diagnostic(tmp_path):
    result = _probe(tmp_path, site=False)
    assert result.returncode != 0
    assert "Cannot load public BeamSearch" in result.stderr
    assert "site-packages" in result.stderr


def test_stock_records_have_real_origins_and_optional_distribution(tmp_path, stock):
    records, origins, _ = stock
    by_module = {entry["module"]: entry for entry in records}
    assert origins.keys() == by_module.keys()
    for key, origin in origins.items():
        assert by_module[key]["sha256"] == hashlib.sha256(Path(origin).read_bytes()).hexdigest()
        assert "path" not in by_module[key]
    native = by_module[identity.NATIVE]
    wrapper = by_module[identity.PACKAGE]
    assert wrapper["distribution"] == native["distribution"]
    assert wrapper["version"] == native["version"]
    if native["distribution"] is None:
        assert native["version"] is None
    assert by_module["ldpc.helpers.scipy_helpers"]["distribution"] == "ldpc"

    result = _probe(tmp_path)
    assert result.returncode == 0, result.stderr
    from_child, child_origins, _ = json.loads(result.stdout)
    assert from_child == records and child_origins == origins


def test_stock_in_place_relocation_and_wrapper_byte_change(tmp_path, stock):
    records, origins, _ = stock
    native = next(record for record in records if record["module"] == identity.NATIVE)
    if native["distribution"] is not None:
        pytest.skip("The relocation probe requires an in-place build without distribution metadata")
    destination = tmp_path / "relocated" / identity.PACKAGE
    destination.mkdir(parents=True)
    for name in (identity.PACKAGE, identity.NATIVE):
        shutil.copy2(origins[name], destination)

    relocated = _probe(tmp_path, destination.parent)
    assert relocated.returncode == 0, relocated.stderr
    new_records, origin_witness, provenance = json.loads(relocated.stdout)
    assert new_records == records
    assert origin_witness[identity.PACKAGE] == str(destination / "__init__.py")
    assert provenance["checkout"] is None

    wrapper = destination / "__init__.py"
    # Change only whitespace in the temporary copy so the actual wrapper
    # still exposes the same public Cython class.
    wrapper.write_bytes(wrapper.read_bytes() + b"\n")
    changed = _probe(tmp_path, destination.parent)
    assert changed.returncode == 0, changed.stderr
    new_records, _, _ = json.loads(changed.stdout)
    keys = {a["module"] for a, b in zip(records, new_records, strict=True) if a != b}
    assert keys == {identity.PACKAGE}


def test_stock_rejects_wrapper_and_extension_from_different_real_paths(tmp_path, stock):
    _, origins, _ = stock
    destination = tmp_path / "split" / identity.PACKAGE
    destination.mkdir(parents=True)
    shutil.copy2(origins[identity.PACKAGE], destination)
    extension = Path(origins[identity.NATIVE])
    (destination / extension.name).symlink_to(extension)

    result = _probe(tmp_path, destination.parent)
    assert result.returncode != 0
    assert "wrapper and native module do not share one public origin" in result.stderr
