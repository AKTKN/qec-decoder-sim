"""Canonical, versioned content digests for ordered DEM matrix data."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.sparse import csr_matrix


def _canonical_json(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def _array_digest(domain: str, arrays: Iterable[tuple[str, ArrayLike, str]]) -> str:
    digest = hashlib.sha256(f"qec_decoder_sim/dem_manager/{domain}/v1\0".encode("ascii"))
    for name, values, dtype in arrays:
        array = np.ascontiguousarray(values, dtype=dtype)
        digest.update(f"{name}\0{array.dtype.str}\0".encode("ascii"))
        digest.update(np.asarray((array.ndim, *array.shape), dtype="<u8").tobytes())
        digest.update(memoryview(array).cast("B"))
    return digest.hexdigest()


def _csr_digest(domain: str, matrix: csr_matrix) -> str:
    return _array_digest(
        domain,
        (
            ("shape", matrix.shape, "<u8"),
            ("indptr", matrix.indptr, "<u8"),
            ("indices", matrix.indices, "<u8"),
            ("data", matrix.data, "u1"),
        ),
    )


def _vector_digest(domain: str, values: NDArray, dtype: str) -> str:
    return _array_digest(domain, (("values", values, dtype),))
