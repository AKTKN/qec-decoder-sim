"""Workspace reservations for a scalar public Tesseract process."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import stim

from ...decoder_api import ResourceEstimate
from ...dem_manager.mechanisms import _flattened_events
from ._tesseract_upstream_process import _AUDITED_SOURCE, PROCESS_BYTES

_MIB = 1024**2
_SIZE_T_MAX = 2**64 - 1
# Unknown growth (an unlimited queue or an accumulating visualizer) is confined
# to this default extra workspace. The runtime can declare a different budget.
_UNKNOWN_GROWTH = 512 * _MIB


def _graph_sizes(dem):
    """Count incidence and bound error neighbors without building a graph."""
    detectors = dem.num_detectors
    reach = np.zeros(detectors, dtype=np.int64)
    supports = []
    incidences = clique_edges = 0
    for _, checks, observables in _flattened_events(dem, allow_separators=True):
        support = list(checks)
        supports.append(support)
        degree = len(support)
        reach[support] += degree
        incidences += degree + len(observables)
        clique_edges += degree * max(0, degree - 1)
    neighbors = sum(
        min(detectors - len(support), int(reach[support].sum()) - len(support))
        for support in supports
    )
    return incidences, clique_edges, neighbors


def parent_workspace(view, text_bytes, order_count):
    """Local scorer, child startup receipt and one synchronous IPC response."""
    matrix = 2 * view.matrix_model.nbytes if view.matrix_model is not None else 0
    return (
        _MIB
        + matrix
        + 4 * text_bytes
        + 64 * order_count * (view.num_detectors + 1)
        + 16 * (view.num_detectors + view.num_observables)
    )


def estimate_workspace(view, raw_dem, receipt, metadata_count):
    """Budget retained arena, construction and one native search separately."""
    dem = stim.DetectorErrorModel(raw_dem)
    detectors, errors, observables = dem.num_detectors, dem.num_errors, dem.num_observables
    incidences, clique_edges, neighbors = _graph_sizes(dem)
    words = 8 * ((detectors + 63) // 64)
    settings = receipt["effective_settings"]
    orders = receipt["num_detector_orders"]
    method = (receipt["order_generation"] or {}).get("det_order_method")

    text_bytes = len(raw_dem.encode())
    parent = parent_workspace(view, text_bytes, orders)
    model = (
        PROCESS_BYTES
        + parent
        + 4 * _MIB
        + 4 * text_bytes
        + 512 * (detectors + errors + observables)
        + 128 * incidences
        + 16 * neighbors
        + 16 * orders * (detectors + 1)
    )
    if settings.get("sparsify_errors"):
        # Incidence vectors persist between shots and can grow to full degree.
        model += 32 * (incidences + errors + detectors)
    # initialize_structures builds one D-bit set per retained error. The BFS
    # generation graph also visits each error's detector clique. Count the
    # original input here so preprocessing can only reduce the charged graph.
    construction = model + (
        4 * _MIB
        + errors * (768 + words)
        + 64 * orders * (detectors + 1)
        + 256 * incidences
        + 128 * detectors
        + (16 * clique_edges if method not in (None, "Index", "Coordinate") else 0)
    )

    limit = settings.get("pqlimit")
    finite_queue = type(limit) is int and 0 <= limit < _SIZE_T_MAX
    arena = scratch = 0
    if finite_queue:
        # One 24-byte ErrorChainNode per inserted candidate, reserved at the
        # first nonzero shot and reused across sequential order/beam trials.
        # The extra insertion checked against pqlimit cannot require capacity
        # beyond max(1, pqlimit) for this arena (the initial PQ node has no chain).
        pushes = max(2, limit + 1)
        arena = 32 * max(1, limit)
        # A 32-byte Node, vector growth/copy, and one visited bitset per
        # popped node when no_revisit_dets is enabled.
        scratch = 96 * pushes
        if settings.get("no_revisit_dets", True):
            scratch += (192 + words) * pushes
            # Empty buckets can also be created on beam tightening.
            # Both ranges (actual syndrome weights and expired beam
            # widths) have at most D + 1 distinct keys.
            scratch += 384 * (detectors + 1)
    scratch += 2 * _MIB + 64 * (errors + detectors + observables) + 32 * incidences

    retained = model + arena
    audited = receipt["implementation"].get("source_commit") == _AUDITED_SOURCE
    kind = (
        "conservative"
        if audited and finite_queue and not settings.get("create_visualization")
        else "unavailable"
    )
    return ResourceEstimate(
        retained, max(construction, retained), observables + 8 + metadata_count, scratch, kind
    )


def workspace_bytes(estimate):
    return max(
        estimate.construction_peak_bytes,
        estimate.retained_bytes + estimate.temporary_bytes_per_shot,
    )


def with_workspace_limit(estimate, limit):
    """Apply an explicit process workspace reservation without changing search settings."""
    if limit is None:
        if estimate.kind != "unavailable":
            return estimate
        limit = workspace_bytes(estimate) + _UNKNOWN_GROWTH
    minimum = max(estimate.retained_bytes, estimate.construction_peak_bytes)
    if limit < minimum:
        raise ValueError(
            f"Official Tesseract workspace requires at least {minimum} bytes for "
            f"construction and retained memory, with {limit} bytes available"
        )
    if estimate.kind == "unavailable":
        # The arena or visualization may keep growing between shots. Charge
        # the entire workspace for each live instance throughout execution.
        return replace(
            estimate,
            retained_bytes=limit,
            construction_peak_bytes=limit,
            temporary_bytes_per_shot=0,
        )
    return replace(estimate, temporary_bytes_per_shot=limit - estimate.retained_bytes)
