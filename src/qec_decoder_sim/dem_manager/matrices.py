"""Build sparse matrix models using versioned event grouping and lineage."""

from __future__ import annotations

import hashlib
import warnings
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from itertools import chain
from numbers import Integral

import numpy as np
import stim
from scipy.sparse import csc_matrix, csr_matrix

from .mechanisms import _flattened_events
from .models import DemMatrixModel, DemMatrixSpec, _CsrBuffers

_DEFAULT_SPEC = DemMatrixSpec()


def _detector_map(mapping: Iterable[int] | None, count: int) -> tuple[int, ...]:
    if mapping is None:
        return tuple(range(count))
    if not isinstance(mapping, Iterable) or isinstance(mapping, (Mapping, AbstractSet, str, bytes)):
        raise TypeError("detector_map must be an ordered iterable of detector IDs")
    ids = tuple(mapping)
    if len(ids) != count:
        raise ValueError(f"detector_map must contain one ID for each of {count} detector rows")
    if any(
        not isinstance(value, Integral) or isinstance(value, bool) or value < 0 for value in ids
    ):
        raise ValueError("detector_map IDs must be nonnegative integers")
    if len(set(ids)) != count:
        raise ValueError("detector_map IDs must be unique")
    return tuple(map(int, ids))


def _incidence_matrix(columns: list[frozenset[int]], rows: int) -> csr_matrix:
    lengths = np.fromiter(map(len, columns), dtype=np.int64, count=len(columns))
    indptr = np.empty(len(columns) + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(lengths, out=indptr[1:])
    nnz = int(indptr[-1])
    indices = np.fromiter(chain.from_iterable(columns), dtype=np.int64, count=nnz)
    values = np.ones(nnz, dtype=np.uint8)
    matrix = csc_matrix((values, indices, indptr), shape=(rows, len(columns))).tocsr()
    # Each column support is a set and conversion emits columns in index order.
    matrix.has_canonical_format = True
    return matrix


def build_dem_matrices(
    dem: stim.DetectorErrorModel | str,
    *,
    spec: DemMatrixSpec = _DEFAULT_SPEC,
    detector_map: Iterable[int] | None = None,
) -> DemMatrixModel:
    """Prepare one CSR column per event or per group of normalized supports.

    Stim expands the serialized DEM in original error order. Group lookup and
    parity accumulation take expected linear time in the source error count
    and total target occurrences. Sparse assembly is linear in dimensions and
    nonzeros. Beyond Stim's flattened DEM, working memory is linear in the
    source lineage, retained supports, priors, and sparse arrays.
    """
    if not isinstance(spec, DemMatrixSpec):
        raise TypeError("spec must be a DemMatrixSpec")
    if not isinstance(dem, (str, stim.DetectorErrorModel)):
        raise TypeError("dem must be DEM text or a stim.DetectorErrorModel")
    dem_text = str(dem)
    source = stim.DetectorErrorModel(dem_text)
    input_digest = hashlib.sha256(dem_text.encode("utf-8")).hexdigest()
    row_map = _detector_map(detector_map, source.num_detectors)

    group_columns: dict[frozenset[int] | tuple[frozenset[int], frozenset[int]], int] = {}
    check_columns: list[frozenset[int]] = []
    observable_columns: list[frozenset[int]] = []
    priors: list[float] = []
    lineage = np.empty(source.num_errors, dtype="<i8")
    conflicts = 0
    events = _flattened_events(source, allow_separators=spec.input_dem == "decomposed")
    for ordinal, (prior, detectors, observables) in enumerate(events):
        column = len(priors)
        if spec.merge_policy == "detector_and_observable":
            column = group_columns.setdefault((detectors, observables), column)
        elif spec.merge_policy == "detector_only":
            column = group_columns.setdefault(detectors, column)
        lineage[ordinal] = column

        if column == len(priors):
            check_columns.append(detectors)
            observable_columns.append(observables)
            priors.append(prior)
            continue

        previous_support = observable_columns[column]
        if previous_support != observables:
            if spec.observable_conflicts == "error":
                previous_ordinal = next(
                    index for index in range(ordinal) if lineage[index] == column
                )
                raise ValueError(
                    f"DEM observable conflict at detector support {sorted(detectors)}. "
                    f"Source error {previous_ordinal} has observables {sorted(previous_support)}. "
                    f"Source error {ordinal} has observables {sorted(observables)}."
                )
            conflicts += 1
            observable_columns[column] = observables

        previous_prior = priors[column]
        priors[column] = previous_prior * (1.0 - prior) + prior * (1.0 - previous_prior)

    if conflicts:
        warnings.warn(
            f"Detector-only DEM merge replaced observable supports at {conflicts} source "
            "errors under the last_wins policy. The joint distribution may differ.",
            UserWarning,
            stacklevel=2,
        )

    return DemMatrixModel._from_components(
        spec=spec,
        input_dem_sha256=input_digest,
        detector_map=row_map,
        detector_map_kind="local_identity" if detector_map is None else "explicit",
        observable_conflict_count=conflicts,
        checks=_CsrBuffers.from_canonical(_incidence_matrix(check_columns, source.num_detectors)),
        observables=_CsrBuffers.from_canonical(
            _incidence_matrix(observable_columns, source.num_observables)
        ),
        priors=np.asarray(priors, dtype="<f8").tobytes(),
        lineage=lineage.tobytes(),
    )
