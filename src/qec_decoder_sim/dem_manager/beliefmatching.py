# Source: Oscar Higgott's BeliefMatching 0.2.0.
# SPDX-License-Identifier: Apache-2.0
# Modified for qec-decoder-sim to extract the conversion code and document
# its historical semantics. See LICENSE.beliefmatching and SOURCES.json.

"""BeliefMatching's historical DEM and decomposition matrices."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import stim
from numpy.typing import NDArray
from scipy.sparse import csc_matrix


@dataclass
class DemMatrices:
    """Writable CSC matrices and priors from the historical conversion."""

    check_matrix: csc_matrix
    observables_matrix: csc_matrix
    edge_check_matrix: csc_matrix
    edge_observables_matrix: csc_matrix
    hyperedge_to_edge_matrix: csc_matrix
    priors: NDArray[np.float64]


def _components(targets: list[stim.DemTarget]) -> tuple[list[set[int]], list[set[int]]]:
    detectors: list[set[int]] = [set()]
    observables: list[set[int]] = [set()]
    for target in targets:
        if target.is_relative_detector_id():
            detectors[-1].add(target.val)
        elif target.is_logical_observable_id():
            observables[-1].add(target.val)
        elif target.is_separator():
            detectors.append(set())
            observables.append(set())
    return detectors, observables


def _set_parity(components: list[set[int]]) -> frozenset[int]:
    support: set[int] = set()
    for component in components:
        support.symmetric_difference_update(component)
    return frozenset(support)


def _to_csc(columns: dict[int, frozenset[int]], shape: tuple[int, int]) -> csc_matrix:
    nnz = sum(map(len, columns.values()))
    data = np.ones(nnz, dtype=np.uint8)
    rows = np.empty(nnz, dtype=np.int64)
    indices = np.empty(nnz, dtype=np.int64)
    offset = 0
    for index, support in columns.items():
        for row in support:
            rows[offset] = row
            indices[offset] = index
            offset += 1
    return csc_matrix((data, (rows, indices)), shape=shape)


def beliefmatching_check_matrices(
    dem: stim.DetectorErrorModel, allow_undecomposed_hyperedges: bool = False
) -> DemMatrices:
    """Apply BeliefMatching 0.2.0's historical matrix conversion.

    Targets within each component are treated as sets. Hyperedges and edges
    are keyed by their detector supports, in first-occurrence order. For
    repeated supports the last observable support is retained. The first
    occurrence of a hyperedge sets its relation to a set of edge IDs.

    With `allow_undecomposed_hyperedges=True`, components with more than two
    detectors are skipped in the edge relation, so a relation can be partial.
    The prior vector belongs to the hyperedge columns representing whole
    events. For exact joint-support merging use `build_dem_matrices`.
    """
    hyperedge_ids: dict[frozenset[int], int] = {}
    edge_ids: dict[frozenset[int], int] = {}
    hyperedge_observables: dict[int, frozenset[int]] = {}
    edge_observables: dict[int, frozenset[int]] = {}
    hyperedge_to_edge: dict[int, frozenset[int]] = {}
    priors: list[float] = []

    for instruction in dem.flattened():
        if instruction.type in ("detector", "logical_observable"):
            continue
        if instruction.type != "error":
            raise NotImplementedError()
        probability = instruction.args_copy()[0]
        detectors, observables = _components(instruction.targets_copy())
        support = _set_parity(detectors)
        hyperedge_id = hyperedge_ids.setdefault(support, len(hyperedge_ids))
        if hyperedge_id == len(priors):
            priors.append(0.0)
        hyperedge_observables[hyperedge_id] = _set_parity(observables)
        prior = priors[hyperedge_id]
        priors[hyperedge_id] = prior * (1 - probability) + probability * (1 - prior)

        component_edges: set[int] = set()
        for edge_detectors, edge_frames in zip(detectors, observables, strict=True):
            if len(edge_detectors) > 2:
                if not allow_undecomposed_hyperedges:
                    raise ValueError(
                        "A hyperedge error mechanism was found that was not decomposed into edges. "
                        "This can happen if you do not set `decompose_errors=True` as required when "
                        "calling `circuit.detector_error_model`."
                    )
                continue
            edge_id = edge_ids.setdefault(frozenset(edge_detectors), len(edge_ids))
            component_edges.add(edge_id)
            edge_observables[edge_id] = frozenset(edge_frames)
        hyperedge_to_edge.setdefault(hyperedge_id, frozenset(component_edges))

    num_hyperedges, num_edges = len(hyperedge_ids), len(edge_ids)
    num_detectors, num_observables = dem.num_detectors, dem.num_observables
    return DemMatrices(
        check_matrix=_to_csc(
            {index: rows for rows, index in hyperedge_ids.items()}, (num_detectors, num_hyperedges)
        ),
        observables_matrix=_to_csc(hyperedge_observables, (num_observables, num_hyperedges)),
        edge_check_matrix=_to_csc(
            {index: rows for rows, index in edge_ids.items()}, (num_detectors, num_edges)
        ),
        edge_observables_matrix=_to_csc(edge_observables, (num_observables, num_edges)),
        hyperedge_to_edge_matrix=_to_csc(hyperedge_to_edge, (num_edges, num_hyperedges)),
        priors=np.asarray(priors, dtype=np.float64),
    )
