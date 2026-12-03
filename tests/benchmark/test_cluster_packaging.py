import hashlib
import json
import tarfile
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from qec_decoder_sim.benchmark import deployment


def test_release_hashes_track_sources_and_exclude_docs(tmp_path, monkeypatch):
    files = {
        "src/qec_decoder_sim/__init__.py": b"pass\n",
        "reproduction/example/README.md": b"notes\n",
        "reproduction/example/config.yaml": b"schema_version: 2\n",
    }
    items = []
    sha = "1" * 40
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        items.append(f"100644 blob {oid}\t{name}\0")
    git = Mock(side_effect=[str(tmp_path).encode(), sha.encode(), b"sha1", "".join(items).encode()])
    monkeypatch.setattr(deployment, "_git", git)
    assert deployment.checkout_identity(tmp_path) == (
        sha,
        {
            path: hashlib.sha256(data).hexdigest()
            for path, data in files.items()
            if path != "reproduction/example/README.md"
        },
    )
    filespec = "reproduction/example/config.yaml"
    (tmp_path / filespec).write_bytes(b"changed\n")
    git.side_effect = [str(tmp_path).encode(), sha.encode(), b"sha1", "".join(items).encode()]
    with pytest.raises(ValueError, match="checkout file differs"):
        deployment.checkout_identity(tmp_path)


def test_package_inventory_rejects_editable_stale_and_missing_resources(tmp_path, monkeypatch):
    package_root = tmp_path / "site/qec_decoder_sim"
    expected = {"__init__.py", *deployment._REQUIRED_RESOURCES}
    src = {}
    for name in expected:
        path = package_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = f"{name}\n".encode()
        path.write_bytes(payload)
        src[f"src/qec_decoder_sim/{name}"] = hashlib.sha256(payload).hexdigest()
    dist = SimpleNamespace(
        locate_file=lambda name: package_root.parent / name,
        files=[PurePosixPath("qec_decoder_sim") / name for name in expected],
        read_text=lambda _: "{}",
        version="0.1.0",
    )
    monkeypatch.setattr(deployment.metadata, "distribution", lambda _: dist)
    monkeypatch.setattr(
        deployment,
        "import_module",
        lambda _: SimpleNamespace(__file__=package_root / "__init__.py"),
    )
    assert deployment._package_files(tmp_path, src)[1]["file_count"] == len(expected)
    extra = package_root / "undeclared.py"
    extra.write_text("pass\n")
    with pytest.raises(ValueError, match="inventory differs"):
        deployment._package_files(tmp_path, src)
    extra.unlink()
    (package_root / "__init__.py").write_text("import math\n")
    with pytest.raises(ValueError, match="wheel differs from checkout"):
        deployment._package_files(tmp_path, src)
    dist.files.pop()
    with pytest.raises(ValueError, match="missing tracked package"):
        deployment._package_files(tmp_path, src)
    dist.read_text = lambda _: '{"dir_info": {"editable": true}}'
    with pytest.raises(ValueError, match="editable"):
        deployment._package_files(tmp_path, src)


def test_receipt_native_and_release_identity_and_docs_only_head(tmp_path, monkeypatch):
    checkout = tmp_path / "repo"
    prefix = tmp_path / "prefix"
    wheel = tmp_path / "project.whl"
    wheel.write_text("the tested project wheel")
    installed = {
        "project": {"wheel_sha256": deployment._file_hash(wheel)},
        "native": {"chromobius": "original"},
    }
    source = {"src/qec_decoder_sim/example.py": "original"}
    git = Mock(return_value=("a" * 40, source.copy()))
    monkeypatch.setattr(deployment, "checkout_identity", git)
    monkeypatch.setattr(deployment, "_identity", lambda *_: installed)
    with pytest.raises(ValueError, match="receipt is missing"):
        deployment.verify(checkout, prefix)
    deployment.record(checkout, prefix, wheel)
    assert deployment.verify(checkout, prefix) == "a" * 40
    git.return_value = ("b" * 40, source.copy())
    assert deployment.verify(checkout, prefix) == "b" * 40
    installed["native"]["chromobius"] = "unexpected replacement"
    with pytest.raises(ValueError, match="native packages changed"):
        deployment.verify(checkout, prefix)
    git.return_value = ("c" * 40, {"src/qec_decoder_sim/example.py": "edited"})
    with pytest.raises(ValueError, match="checkout differs"):
        deployment.verify(checkout, prefix)
    wheel.write_text("a different wheel")
    with pytest.raises(ValueError, match="project SHA-256 does not match"):
        deployment.record(checkout, prefix, wheel)
    receipt = json.loads((prefix / deployment._RECEIPT).read_text())
    assert receipt["built_revision"] == "a" * 40


def test_embedded_archive_hash_is_checked_before_extraction(tmp_path, monkeypatch):
    source = tmp_path / "source.txt"
    source.write_text("pinned source")
    destination = tmp_path / "archives"
    destination.mkdir()
    archive = destination / "stim.tar.gz"
    with tarfile.open(archive, "w:gz") as handle:
        handle.add(source, arcname="pinned-tree/source.txt")
    entry = ("quantumlib/Stim", "a" * 40, "b" * 64)
    monkeypatch.setattr(deployment, "_EMBEDDED_SOURCES", {"STIM": entry})
    with pytest.raises(ValueError, match="checksum mismatch"):
        deployment.prepare_chromobius_sources(destination)
    assert not (destination / "pinned-tree").exists()
    valid = (*entry[:2], deployment._file_hash(archive))
    monkeypatch.setattr(deployment, "_EMBEDDED_SOURCES", {"STIM": valid})
    assert deployment.prepare_chromobius_sources(destination) == [
        f"-DFETCHCONTENT_SOURCE_DIR_STIM={destination / 'pinned-tree'}"
    ]
    assert (destination / "pinned-tree/source.txt").read_text() == "pinned source"
