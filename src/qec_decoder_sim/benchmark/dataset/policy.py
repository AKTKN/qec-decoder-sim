"""Resolved statistical policy and runtime logging settings."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from ..config import _bytes, _int, _mapping, _number

LOGICAL_MISMATCH = "logical_mismatch"
LOGICAL_OR_NONCONVERGED = "logical_or_nonconverged"
LOGICAL_OR_SYNDROME_INCONSISTENT = "logical_or_syndrome_inconsistent"
MAX_SHOTS = 2**63 - 1


@dataclass(frozen=True, slots=True)
class StoppingPolicy:
    """Per-case hard cap and optional thresholds for 95% Wilson stopping."""

    max_shots: int
    max_errors: int | None = None
    target_relative_ci_half_width: float | None = None
    confidence_level: float = 0.95
    error_metric: str = LOGICAL_MISMATCH
    version: int = 1

    def __post_init__(self) -> None:
        _int(self.max_shots, "sampling.max_shots", high=MAX_SHOTS)
        if self.max_errors is not None:
            _int(self.max_errors, "sampling.max_errors", high=MAX_SHOTS)
        if self.target_relative_ci_half_width is not None:
            target = _number(
                self.target_relative_ci_half_width, "sampling.target_relative_ci_half_width"
            )
            if not 0 < target <= 1:
                raise ValueError("sampling.target_relative_ci_half_width must be in (0, 1]")
            object.__setattr__(self, "target_relative_ci_half_width", target)
        level = _number(self.confidence_level, "sampling.confidence_level")
        if level != 0.95:
            raise ValueError("sampling.confidence_level must be 0.95")
        object.__setattr__(self, "confidence_level", level)
        if type(self.version) is not int or self.version not in (1, 2):
            raise ValueError("Unsupported stopping policy version")
        secondary = (
            LOGICAL_OR_NONCONVERGED if self.version == 1 else LOGICAL_OR_SYNDROME_INCONSISTENT
        )
        if self.error_metric not in (LOGICAL_MISMATCH, secondary):
            raise ValueError(f"Unsupported sampling.error_metric {self.error_metric!r}")

    def to_dict(self) -> dict[str, int | float | str | None]:
        return asdict(self)

    @property
    def id(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(b"qec-decoder-sim/stopping-policy\0" + payload.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class LoggingSpec:
    """Runtime verbosity and retention for explicit debug event logs."""

    level: str = "summary"
    max_file_bytes: int = 16 * 1024**2
    max_files: int = 3

    def __post_init__(self) -> None:
        if self.level not in ("off", "summary", "debug"):
            raise ValueError("execution.logging.level must be off, summary, or debug")
        _int(self.max_file_bytes, "execution.logging.max_file_bytes")
        _int(self.max_files, "execution.logging.max_files")


def parse_logging(value: object) -> LoggingSpec:
    """Resolve a YAML logging mapping with optional human-readable byte sizes."""
    settings = dict(
        _mapping(value, "execution.logging", optional=("level", "max_file_bytes", "max_files"))
    )
    if "max_file_bytes" in settings:
        settings["max_file_bytes"] = _bytes(
            settings["max_file_bytes"], "execution.logging.max_file_bytes"
        )
    return LoggingSpec(**settings)
