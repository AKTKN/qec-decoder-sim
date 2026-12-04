"""Public preparation API for circuit and detector-error-model sources."""

from pathlib import Path

from ._models import (
    DetectorAnnotation,
    ObservableAnnotation,
    PreparedCircuitInput,
    PreparedDemInput,
    PreparedInput,
    SourceSpec,
)
from ._portable import export_input, load_input
from ._prepare import SamplingModel, prepare_input, prepare_view


def prepare_source(
    spec: SourceSpec, *, offline: bool = False, cache_dir: str | Path | None = None
) -> PreparedInput:
    """Resolve a single source and freeze its payload and scientific metadata."""
    if not isinstance(spec, SourceSpec):
        raise TypeError("prepare_source expects a SourceSpec")
    if spec.kind == "builtin":
        from ._builtin import prepare_builtin

        return prepare_builtin(spec)
    from ..integrations.catalog import prepare_catalog_source

    return prepare_catalog_source(spec, offline=offline, cache_dir=cache_dir)


__all__ = [
    "DetectorAnnotation",
    "ObservableAnnotation",
    "PreparedCircuitInput",
    "PreparedDemInput",
    "PreparedInput",
    "SamplingModel",
    "SourceSpec",
    "export_input",
    "load_input",
    "prepare_input",
    "prepare_source",
    "prepare_view",
]
