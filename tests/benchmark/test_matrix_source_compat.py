import json
from importlib.resources import files

from qec_decoder_sim.benchmark.api import _source_hashes
from qec_decoder_sim.benchmark.legacy_sources import compatible_source_hashes


def test_fixed_run_resume_requires_the_reviewed_source_snapshot():
    receipt = json.loads(
        files("qec_decoder_sim.benchmark").joinpath("legacy_dem_manager_sources.json").read_bytes()
    )
    previous = receipt["baseline_benchmark_sources"]
    current = _source_hashes(())
    assert previous != current
    assert compatible_source_hashes(previous, current)
    assert not compatible_source_hashes(current, previous)

    assert not compatible_source_hashes({**previous, "config.py": "0" * 64}, current)
    assert not compatible_source_hashes(previous, {**current, "dataset/unknown.py": "0" * 64})
    assert not compatible_source_hashes(previous, {**current, "runtime/resources.py": "0" * 64})

    external = "example.adapters:create_decoder"
    assert compatible_source_hashes(
        {**previous, external: "1" * 64}, {**current, external: "1" * 64}
    )
    assert not compatible_source_hashes(
        {**previous, external: "1" * 64}, {**current, external: "2" * 64}
    )
