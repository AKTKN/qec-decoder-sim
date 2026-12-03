# (C) Copyright IBM 2025
#
# This code is licensed under the Apache License, Version 2.0. You may
# obtain a copy of this license in the LICENSE.txt file in the root directory
# of this source tree or at http://www.apache.org/licenses/LICENSE-2.0.
#
# Any modifications or derivative works of this code must retain this
# copyright notice, and modified files need to carry a notice indicating
# that they have been altered from the originals.

# Modified for qec-decoder-sim by extracting the prior helpers from CheckMatrices.

"""Relay 0.3.0 paper-arm prior arithmetic with the original operation order."""

from __future__ import annotations

import numpy as np
from scipy.sparse import csc_matrix

# Priors in [1/2 - MAX_PRIOR_MARGIN, 1/2] are clamped to 1/2 - MAX_PRIOR_MARGIN, so that every
# log prior ratio has a sign.
MAX_PRIOR_MARGIN = 1e-5


def combine_independent_priors(combine_matrix: csc_matrix, priors: np.ndarray) -> np.ndarray:
    """Combine the priors of independent mechanisms flipping the same error.

    The error occurs if an odd number of its mechanisms fire, with probability
    ``(1 - prod(1 - 2 p_j)) / 2``. The result is at most 1/2 for priors in ``[0, 1/2]``.

    Args:
        combine_matrix: Matrix whose row ``i`` selects the mechanisms that flip error ``i``.
        priors: Prior of each mechanism.

    Returns:
        The prior of each error.
    """
    combine_matrix = csc_matrix(combine_matrix)
    combine_matrix.data = np.ones_like(combine_matrix.data, dtype=np.float64)
    factors = 1.0 - 2.0 * np.asarray(priors, dtype=np.float64)
    is_zero = factors == 0.0
    is_negative = factors < 0.0
    with np.errstate(divide="ignore"):
        log_magnitudes = np.where(is_zero, 0.0, np.log(np.abs(factors)))
    num_zero = combine_matrix @ is_zero.astype(np.float64)
    num_negative = combine_matrix @ is_negative.astype(np.float64)
    product = np.exp(combine_matrix @ log_magnitudes)
    product = np.where(num_negative % 2 == 1, -product, product)
    product = np.where(num_zero > 0, 0.0, product)
    return (1.0 - product) / 2.0


def clamp_priors(priors: np.ndarray, margin: float = MAX_PRIOR_MARGIN) -> np.ndarray:
    """Clamp priors in ``[1/2 - margin, 1/2]`` to ``1/2 - margin``.

    Args:
        priors: Error priors.
        margin: Distance below 1/2 that clamped priors are set to.

    Returns:
        A copy of ``priors`` with the clamped values.
    """
    priors = np.array(priors, dtype=np.float64)
    priors[(priors > 0.5 - margin) & (priors <= 0.5)] = 0.5 - margin
    return priors
