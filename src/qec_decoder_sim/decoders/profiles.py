"""Versioned default parameter profiles for the installed native engines."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from ..decoder_api._parameters import _bool, _int, _mapping, _number, _sequence
from ..dem_manager import DemMatrixSpec

PAPER_RELAY = "paper_relay_check_matrices"
MATRIX_RELAY = "relay_bp_matrix"
CHROMOBIUS_STOCK = "chromobius_stock"
RELAY_METADATA = ("relay_bp.iterations", "relay_bp.converged")
RELAY_ADAPTERS = ("relay_bp", PAPER_RELAY, MATRIX_RELAY)
RELAY_DEFAULTS = {
    "implementation": "RelayDecoderF64",
    "alpha": None,
    "alpha_iteration_scaling_factor": 1.0,
    "gamma0": 0.1,
    "data_scale_value": None,
    "max_data_value": None,
    "pre_iter": 80,
    "num_sets": 300,
    "set_max_iter": 60,
    "gamma_dist_interval": (-0.24, 0.66),
    "explicit_gammas": None,
    "stop_nconv": 1,
    "stopping_criterion": "nconv",
    "logging": False,
    "seed": 0,
    "min_log_prior_ratio": None,
}


def relay_parameters(parameters: Mapping[str, Any], field: str) -> dict[str, Any]:
    resolved = {**RELAY_DEFAULTS, **parameters}
    for key in ("implementation", "stopping_criterion"):
        if resolved[key] != RELAY_DEFAULTS[key]:
            raise ValueError(f"{field}.{key} must be {RELAY_DEFAULTS[key]!r}")
    if _bool(resolved["logging"], f"{field}.logging"):
        raise ValueError(f"{field}.logging must be false")
    for key in ("data_scale_value", "max_data_value", "min_log_prior_ratio", "explicit_gammas"):
        if resolved[key] is not None:
            raise ValueError(f"{field}.{key} must be null in schema version 1")
    if resolved["alpha"] is not None:
        resolved["alpha"] = _number(resolved["alpha"], f"{field}.alpha")
    for key in ("alpha_iteration_scaling_factor", "gamma0"):
        resolved[key] = _number(resolved[key], f"{field}.{key}")
    minimums = {
        "pre_iter": 1,
        "num_sets": 0,
        "stop_nconv": 1,
    }
    for key, minimum in minimums.items():
        resolved[key] = _int(resolved[key], f"{field}.{key}", low=minimum, high=2**32 - 1)
    resolved["set_max_iter"] = _int(
        resolved["set_max_iter"],
        f"{field}.set_max_iter",
        low=int(resolved["num_sets"] > 0),
        high=2**32 - 1,
    )
    iterations = resolved["pre_iter"] + resolved["num_sets"] * resolved["set_max_iter"]
    if iterations >= 2**32:
        raise ValueError(f"{field} total iteration budget must fit uint32")
    resolved["seed"] = _int(resolved["seed"], f"{field}.seed", low=0, high=2**64 - 1)
    interval = _sequence(resolved["gamma_dist_interval"], f"{field}.gamma_dist_interval")
    if len(interval) != 2:
        raise ValueError(f"{field}.gamma_dist_interval must be an increasing pair of numbers")
    low, high = (_number(value, f"{field}.gamma_dist_interval") for value in interval)
    if low >= high or not math.isfinite(high - low):
        raise ValueError(f"{field}.gamma_dist_interval must be increasing with finite width")
    resolved["gamma_dist_interval"] = (low, high)
    return resolved


def paper_relay_parameters(parameters: Mapping[str, Any], field: str) -> dict[str, Any]:
    checked = _mapping(parameters, field, required=("input_dem",), optional=tuple(RELAY_DEFAULTS))
    input_dem = checked["input_dem"]
    if input_dem not in ("raw", "decomposed"):
        raise ValueError(f"{field}.input_dem must be 'raw' or 'decomposed'")
    native = relay_parameters(
        {key: value for key, value in checked.items() if key != "input_dem"}, field
    )
    return {"input_dem": input_dem, **native}


def validate_matrix_relay_preprocessing(spec: DemMatrixSpec | None) -> None:
    if spec is None:
        raise ValueError(f"{MATRIX_RELAY} requires explicit matrix preprocessing")
    if spec.input_dem != "raw":
        raise ValueError(f"{MATRIX_RELAY} requires input_dem='raw'")
