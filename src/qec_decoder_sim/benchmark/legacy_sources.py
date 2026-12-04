"""Audited source transitions for resuming stable-baseline fixed runs."""

import hashlib
import json
from collections.abc import Mapping
from importlib.resources import files

# Stable main ab548e71034f02f7458d0dd035e20768a6c8b319 to the tested
# dataset implementation. Values hash the preceding and upgraded bytes.
_TRANSITIONS = {
    "__init__.py": (
        "f69d3d5fd51c60b827134c64b7a8703c74cb92f4e33f19623b7636e820c15e15",
        "af746d1ba0e1130b6e506c14bd71453a43159d12b613d4ec70054a2cf14c17fa",
    ),
    "__main__.py": (
        "6cd426f77b3edb832a678c1e3d6efe89c9a67ee454bc5eb28b04080fbe1a6c31",
        "52d8d91f7dacb00cac6a5da4c159838bd484a3fd6c834ecea17fe6d47d9eb875",
    ),
    "api.py": (
        "09209cb3061b7b5f52acdffad3207353a17b95e15567c934bd9e0cc9b2fc494e",
        "d98b3602a65ca166a93eb2d6ee6e935893a07db9000663ba8f42960437ee5a07",
    ),
    "config.py": (
        "ffe48a05ab666c109aaca4c9fc0c64ac22fc0b913098933327c3da95f3fc1cbd",
        "50a400043ef88129cfe0883b5303d5b0305ce9c02e02a4dda4f8a110757192f7",
    ),
    "serial.py": (
        "31c9c3a9d4af64dd71a2ed063fe3ee775760784e27dd33f5b0e723f3cf52b633",
        "2720fab5c8288eab10a992977fe238b056df13025220e0d96d523d25773de1c4",
    ),
    "runtime/observations.py": (
        "dff3c8310fc55164dc51cbd68755f8a3a04656b7fce3c1e96cbe872ca52b0f8f",
        "0717e611a860e44d8ada05c9d0cf14734e104e63215f184f7275dc35e7a1ec97",
    ),
    "runtime/workers.py": (
        "9c4e783618d0c8f8ce848b6d3eeb2c4846fced9e1cbb439862a34f6aa6490e97",
        "b6e688f8fd224b3619a9e98adf59419dc0cb7dfbfee45e4687e72095e71d2183",
    ),
    "statistics.py": (
        "2801f457c46e54291bb38c3e06f8058a556175b212a6d1217142eed39eac8b7c",
        "1edb7110c3fb0a0c3daabe9bea994063ad16999b5617981ee469b855a9fc8dbe",
    ),
    "storage/coordinator.py": (
        "4d13d03cc2c56d7c0260566d8faff9da2c600f7fd279c151cb8bb62f28043844",
        "bde89a78b4c016545166250176f8cf0bba7b1f3895d79b4b7e6b3f5c3e63fe18",
    ),
}


def _compatible_dataset_transition(previous: Mapping[str, str], current: Mapping[str, str]) -> bool:
    """Recognize only the tested control-plane changes and new dataset modules."""
    additions = current.keys() - previous.keys()
    if any(
        not name.startswith("dataset/") and name not in {"legacy_sources.py", "storage/dataset.py"}
        for name in additions
    ):
        return False
    return all(
        current.get(name) == digest or _TRANSITIONS.get(name) == (digest, current.get(name))
        for name, digest in previous.items()
    )


def _snapshot_digest(sources: Mapping[str, str]) -> str:
    canonical = json.dumps(dict(sources), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compatible_source_hashes(previous: Mapping[str, str], current: Mapping[str, str]) -> bool:
    """Check published fixed-run source transitions after matching the full science record."""
    if _compatible_dataset_transition(previous, current):
        return True

    external = {name: digest for name, digest in current.items() if ":" in name}
    if external != {name: digest for name, digest in previous.items() if ":" in name}:
        return False

    # The compatibility inventory is package data, outside the benchmark .py
    # snapshot that it authenticates. Each entry is a reviewed full source tree.
    receipt = json.loads(
        files(__package__).joinpath("legacy_dem_manager_sources.json").read_text(encoding="utf-8")
    )
    reviewed = receipt["reviewed_benchmark_snapshots"]
    snapshot = _snapshot_digest(
        {name: digest for name, digest in current.items() if ":" not in name}
    )
    if snapshot not in reviewed:
        return False
    predecessor = _snapshot_digest(
        {name: digest for name, digest in previous.items() if ":" not in name}
    )
    if predecessor in reviewed[: reviewed.index(snapshot)]:
        return True
    baseline = {**receipt["baseline_benchmark_sources"], **external}
    return _compatible_dataset_transition(previous, baseline)
