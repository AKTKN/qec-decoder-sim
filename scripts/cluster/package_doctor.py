"""Report the selected interpreter, compatible wheel tags and native imports."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

_MODULES = {
    "beam-search-decoder": "beam_search_decoder._beam_search_decoder",
    "beamsearch-stock": "beam_search_decoder._beam_search_decoder",
    "chromobius": "chromobius",
    "mero-bp": "mero_bp._core",
    "priortilt-rs": "priortilt_rs.priortilt_rs",
    "pymatching": "pymatching._cpp_pymatching",
    "qec-benchmark-catalog": "qec_benchmark_catalog",
    "qec-decoder-sim": "qec_decoder_sim",
    "relay-bp": "relay_bp._relay_bp",
    "tesseract-decoder": "tesseract_decoder",
}
_TOOLS = {
    "beamsearch-stock": ("git", "c++"),
    "mero-bp": ("c++", "cmake", "make", "ninja"),
    "priortilt-rs": ("git", "rustc", "cargo", "cc"),
}
_IMPORT = """
import hashlib
import importlib
import json
import sys
from pathlib import Path

module = importlib.import_module(sys.argv[1])
path = Path(module.__file__).resolve()
digest = hashlib.sha256()
with path.open('rb') as handle:
    for block in iter(lambda: handle.read(1024 * 1024), b''):
        digest.update(block)
print(json.dumps({'path': str(path), 'sha256': digest.hexdigest()}))
"""

_STOCK_PROBE = (
    Path(__file__).resolve().parents[2]
    / "src/qec_decoder_sim/decoders/adapters/_beamsearch_stock_identity.py"
)
_STOCK_IMPORT = """
import json
import runpy
import sys

probe = runpy.run_path(sys.argv[1])
records, origins, provenance = probe["stock_dependencies"]()
binding = next(record for record in records if record["module"] == probe["NATIVE"])
print(json.dumps({
    **binding,
    "importable": True,
    "path": origins[binding["module"]],
    "module_origins": origins,
    "dependencies": records,
    "source_provenance": provenance,
}))
"""


def package_report(name):
    module = _MODULES[name]
    if name == "beamsearch-stock":
        command = (_STOCK_IMPORT, str(_STOCK_PROBE))
        report = {"module": module, "version": None, "importable": False}
    else:
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            return {"module": module, "version": None, "error": "Distribution is not installed"}
        command = (_IMPORT, module)
        report = {"module": module, "version": version}
    try:
        # Every import has its own process, so native FP settings cannot affect other probes.
        check = subprocess.run(
            [sys.executable, "-I", "-B", "-c", *command],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return {**report, "error": "Import timed out after 30 seconds"}
    if check.returncode:
        error = check.stderr.strip() or check.stdout.strip() or "No error output"
        return {**report, "exit_code": check.returncode, "error": error}
    return {**report, **json.loads(check.stdout.splitlines()[-1])}


def wheel_tags():
    try:
        from pip._vendor.packaging.tags import sys_tags
    except ImportError:
        return {"error": "pip or its wheel tag support is unavailable"}
    tags = [str(tag) for tag in sys_tags()]
    return {
        "first_tags": tags[:10],
        "count": len(tags),
        "official_tesseract_cp312_linux_x86_64": {
            tag: f"cp312-cp312-{tag}" in tags
            for tag in ("manylinux_2_35_x86_64", "manylinux_2_39_x86_64")
        },
    }


def tool_report(name):
    path = shutil.which(name)
    if path is None:
        return {"path": None}
    try:
        check = subprocess.run(
            [path, "--version"], check=False, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"path": path, "error": str(error)}
    lines = (check.stdout or check.stderr).splitlines()
    return {"path": path, "version_output": lines[0] if lines else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="*", metavar="PACKAGE")
    parser.add_argument("--source", action="append", choices=_TOOLS, default=[])
    args = parser.parse_args()
    if unknown := set(args.packages).difference(_MODULES):
        parser.error(f"Unsupported package {', '.join(sorted(unknown))}")
    packages = {name: package_report(name) for name in dict.fromkeys(args.packages)}
    report = {
        "python": sys.executable,
        "python_version": platform.python_version(),
        "abi": sysconfig.get_config_var("SOABI"),
        "system": platform.system(),
        "architecture": platform.machine(),
        "libc": platform.libc_ver(),
        "wheel_tags": wheel_tags(),
        "packages": packages,
        "source_tools": {
            name: {tool: tool_report(tool) for tool in _TOOLS[name]}
            for name in dict.fromkeys(args.source)
        },
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(any("error" in package for package in packages.values()))


if __name__ == "__main__":
    raise SystemExit(main())
