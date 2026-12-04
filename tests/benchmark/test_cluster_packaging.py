import hashlib
import json
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from qec_decoder_sim.benchmark import deployment


def test_release_hashes_exclude_reproduction_yaml_and_docs(tmp_path, monkeypatch):
    files = {
        "src/qec_decoder_sim/__init__.py": b"pass\n",
        "reproduction/example/README.md": b"notes\n",
        "reproduction/example/config.yaml": b"schema_version: 2\n",
        "reproduction/example/config.yml": b"schema_version: 3\n",
        "reproduction/example/reference/sources.json": b"{}\n",
        "environment.yml": b"name: qec-decoder-sim\n",
    }
    items = []
    sha = "1" * 40
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        items.append(f"100644 blob {oid}\t{name}\0")
    git_args = [str(tmp_path).encode(), sha.encode(), b"sha1", "".join(items).encode()]
    git = Mock(side_effect=git_args)
    monkeypatch.setattr(deployment, "_git", git)
    expected = {
        name: hashlib.sha256(files[name]).hexdigest()
        for name in (
            "src/qec_decoder_sim/__init__.py",
            "reproduction/example/reference/sources.json",
            "environment.yml",
        )
    }
    assert deployment.checkout_identity(tmp_path) == (sha, expected)
    (tmp_path / "reproduction/example/config.yaml").write_bytes(b"changed\n")
    (tmp_path / "reproduction/example/config.yml").unlink()
    git.side_effect = git_args
    assert deployment.checkout_identity(tmp_path) == (sha, expected)
    (tmp_path / "reproduction/example/reference/sources.json").write_bytes(b"changed\n")
    git.side_effect = git_args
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
    receipt_path = prefix / deployment._RECEIPT
    receipt = json.loads(receipt_path.read_text())
    receipt["checkout_files"]["reproduction/example/config.yaml"] = "legacy receipt digest"
    receipt_path.write_text(json.dumps(receipt))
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
    receipt = json.loads(receipt_path.read_text())
    assert receipt["built_revision"] == "a" * 40


@pytest.mark.parametrize(
    ("component", "package", "version", "source"),
    [
        ("relay", "relay-bp", deployment.RELAY_RELEASE, deployment.RELAY_RELEASE_COMMIT),
        (
            "chromobius",
            "chromobius",
            deployment.CHROMOBIUS_RELEASE,
            deployment.CHROMOBIUS_RELEASE_COMMIT,
        ),
    ],
)
def test_native_wheel_identity_rejects_same_version_source_install(
    tmp_path, monkeypatch, component, package, version, source
):
    binary = tmp_path / "native.so"
    binary.write_bytes(b"official release")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    monkeypatch.setitem(deployment._PYPI_NATIVE_BINARIES, (package, version), (digest,))
    monkeypatch.setattr(deployment.metadata, "version", lambda _: version)
    monkeypatch.setattr(
        deployment,
        "import_module",
        lambda _: SimpleNamespace(__file__=binary, RelayDecoderF64=lambda: None),
    )
    assert deployment._native_identity(component, tmp_path) == {
        "versions": {package: version},
        "source_revision": source,
        "binaries": {package: {"origin": str(binary), "sha256": digest}},
    }
    binary.write_bytes(b"source build at the same package version")
    with pytest.raises(ValueError, match="requires the official PyPI wheel"):
        deployment._native_identity(component, tmp_path)
