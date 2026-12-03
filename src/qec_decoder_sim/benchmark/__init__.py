"""Metadata-aware decoder benchmarking."""

from typing import TYPE_CHECKING

from .adapters import DecoderRequirements, DecoderSpec, compile_decoder, decoder_requirements
from .config import AnalysisSpec, CircuitSpec, ExperimentSpec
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
from .prepare import PreparedPoint, ViewSpec, prepare_circuit
from .providers import CircuitArtifact, CircuitProvider, DetectorInfo, ObservableInfo, build_circuit

if TYPE_CHECKING:
    from .api import RunResult, ShotResult, open_run, run
    from .dataset.config import DatasetSpec
    from .dataset.policy import StoppingPolicy
    from .dataset.reader import (
        DatasetBatch,
        DatasetCaseSnapshot,
        DatasetResult,
        DatasetShot,
        open_dataset,
    )
    from .dataset.runner import DatasetRunResult, preflight_dataset, run_dataset

__all__ = [
    "AnalysisSpec",
    "CircuitArtifact",
    "CircuitProvider",
    "CircuitSpec",
    "CorrectionWeightSpec",
    "DatasetBatch",
    "DatasetCaseSnapshot",
    "DatasetResult",
    "DatasetRunResult",
    "DatasetShot",
    "DatasetSpec",
    "Decoder",
    "DecoderBatch",
    "DecoderDescriptor",
    "DecoderFactory",
    "DecoderRequirements",
    "DecoderSpec",
    "DetectorInfo",
    "EvaluatedBatch",
    "ExperimentSpec",
    "MetadataField",
    "MetadataSchema",
    "ObservableInfo",
    "PreparedPoint",
    "PreparedView",
    "RunResult",
    "SampleBlock",
    "SamplingIdentity",
    "ShotResult",
    "StoppingPolicy",
    "ViewSpec",
    "build_circuit",
    "compile_decoder",
    "decoder_requirements",
    "open_dataset",
    "open_run",
    "preflight_dataset",
    "prepare_circuit",
    "run",
    "run_dataset",
]


def __getattr__(name):
    if name in {"RunResult", "ShotResult", "open_run", "run"}:
        from . import api

        return getattr(api, name)
    if name == "DatasetSpec":
        from .dataset.config import DatasetSpec

        return DatasetSpec
    if name == "StoppingPolicy":
        from .dataset.policy import StoppingPolicy

        return StoppingPolicy
    if name in {"DatasetRunResult", "preflight_dataset", "run_dataset"}:
        from .dataset import runner

        return getattr(runner, name)
    if name in {
        "DatasetBatch",
        "DatasetCaseSnapshot",
        "DatasetResult",
        "DatasetShot",
        "open_dataset",
    }:
        from .dataset import reader

        return getattr(reader, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
