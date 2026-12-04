"""Normalize each flattened DEM error as one Bernoulli event."""

from __future__ import annotations

import math
from collections.abc import Iterator

import stim


def _flattened_events(
    dem: stim.DetectorErrorModel, *, allow_separators: bool
) -> Iterator[tuple[float, frozenset[int], frozenset[int]]]:
    for instruction in dem.flattened():
        if instruction.type != "error":
            continue
        prior = instruction.args_copy()[0]
        if not math.isfinite(prior) or not 0.0 <= prior <= 1.0:
            raise ValueError(f"Invalid DEM probability {prior!r}")

        detectors: set[int] = set()
        observables: set[int] = set()
        for target in instruction.targets_copy():
            if target.is_relative_detector_id():
                detectors.symmetric_difference_update((target.val,))
            elif target.is_logical_observable_id():
                observables.symmetric_difference_update((target.val,))
            elif target.is_separator():
                if not allow_separators:
                    raise ValueError(
                        "raw DEM mechanisms must not contain decomposition separators (^)"
                    )
            else:
                raise ValueError(f"Unexpected DEM target {target}")
        yield prior, frozenset(detectors), frozenset(observables)
