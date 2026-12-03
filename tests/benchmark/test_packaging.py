"""The benchmark package and legacy command dispatch have separate imports."""

import subprocess
import sys
from pathlib import Path

import pytest
from setuptools import find_namespace_packages

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "module",
    [
        "qec_decoder_sim.benchmark",
        "qec_decoder_sim.circuits.generate_circuits",
        "qec_decoder_sim.runner.run_memory_experiment",
    ],
)
def test_import_without_optional_code_or_decoder_dependencies(module):
    script = """
import importlib
import importlib.abc
from pathlib import Path
import sys

class BlockOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {
            'quits', 'ldpc', 'chromobius', 'beliefmatching', 'clorco', 'pygltflib',
        }:
            raise AssertionError(f'Unexpected optional import: {fullname}')

sys.meta_path.insert(0, BlockOptional())
package = importlib.import_module(sys.argv[1])
assert Path(package.__file__).is_relative_to(Path(sys.argv[2]) / 'src')
"""
    subprocess.run([sys.executable, "-c", script, module, str(ROOT)], check=True)


def test_package_discovery_preserves_benchmark_and_legacy_circuit_sources():
    packages = find_namespace_packages(where=str(ROOT / "src"))
    assert "qec_decoder_sim.benchmark" in packages
    assert "qec_decoder_sim.runner" in packages
    assert "qec_decoder_sim.circuits.from_chromobius.clorco" in packages
