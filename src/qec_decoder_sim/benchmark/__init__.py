"""Metadata-aware decoder benchmarking."""

from typing import TYPE_CHECKING

from .config import ExperimentSpec
from .models import (
    CorrectionWeightSpec,
    Decoder,
    DecoderBatch,
    DecoderDescriptor,
    DecoderFactory,
    EvaluatedBatch,
    MetadataField,
    MetadataSchema,
    PreparedView,
    SampleBlock,
    SamplingIdentity,
)

if TYPE_CHECKING:
    from .api import RunResult, ShotResult, open_run, run

__all__ = [
    "CorrectionWeightSpec",
    "Decoder",
    "DecoderBatch",
    "DecoderDescriptor",
    "DecoderFactory",
    "EvaluatedBatch",
    "ExperimentSpec",
    "MetadataField",
    "MetadataSchema",
    "PreparedView",
    "RunResult",
    "SampleBlock",
    "SamplingIdentity",
    "ShotResult",
    "open_run",
    "run",
]


def __getattr__(name):
    if name in {"RunResult", "ShotResult", "open_run", "run"}:
        from . import api

        return getattr(api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
