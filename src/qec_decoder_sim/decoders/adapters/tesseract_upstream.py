"""Official Tesseract matrix decoding with a worker-local isolation boundary."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import numpy as np

from ...decoder_api import (
    DecodeContext,
    DecoderBatch,
    DecoderDescriptorV2,
    MetadataSchema,
    matrix_correction_weight,
    validate_detector_batch,
)
from ...dem_manager.transport import serialize_matrix_dem
from . import _tesseract_upstream_process, tesseract
from ._matrix_score import MatrixCorrectionScorer
from ._tesseract_upstream_process import PROCESS_BYTES, NativeProcess, distribution
from .tesseract import _RANDOMNESS, LOW_CONFIDENCE, SYNDROME_CONSISTENT

METADATA = tesseract.METADATA
implementation_origins = _tesseract_upstream_process.implementation_origins


def check_installation() -> None:
    """Check distribution metadata without loading Tesseract into the coordinator."""
    distribution()


def resolve_tesseract_upstream(parameters, point, randomness):
    """Freeze the public scalar search settings and deterministic RNG policy."""
    return tesseract.resolve_tesseract(parameters, point, randomness)


def _admission(model, settings, selected):
    if np.any(model.priors < np.finfo(np.float64).tiny):
        raise ValueError("Official Tesseract requires normal float64 priors below 0.5")
    native = tesseract._estimate(model, settings, selected)
    ipc = 64 * model.num_mechanisms + 16 * model.num_detectors
    # Reserve the isolated interpreter/library mappings and parent-side CSC
    # copies. Only one response containing original error ordinals is live.
    overhead = PROCESS_BYTES + 2 * model.nbytes + ipc
    budget = replace(
        native,
        retained_bytes=native.retained_bytes + overhead,
        construction_peak_bytes=native.construction_peak_bytes + overhead,
        temporary_bytes_per_shot=native.temporary_bytes_per_shot + ipc,
    )
    child_limit = (
        PROCESS_BYTES
        + ipc
        + max(
            native.construction_peak_bytes, native.retained_bytes + native.temporary_bytes_per_shot
        )
    )
    return budget, child_limit


def estimate_tesseract_upstream(view, resolved):
    """Charge a bounded native search, isolated interpreter and transport buffers."""
    model, settings, _, _ = tesseract._prepared(view, resolved)
    budget, _ = _admission(model, settings, tesseract._selected(resolved))
    return budget


class TesseractUpstreamMatrixAdapter:
    """Preserve the native correction while scoring it in the calling worker."""

    def __init__(self, view, resolved, resources):
        model, settings, order_policy, supplied_order = tesseract._prepared(view, resolved)
        selected = tesseract._selected(resolved)
        budget, child_limit = _admission(model, settings, selected)
        if (
            resources.max_workspace_bytes is not None
            and budget.retained_bytes > resources.max_workspace_bytes
        ):
            raise ValueError("Official Tesseract process exceeds the admitted workspace")
        check_installation()
        self._transport_dem, artifact = serialize_matrix_dem(model)
        order = list(range(model.num_detectors) if supplied_order is None else supplied_order)
        self._scorer = MatrixCorrectionScorer(model)
        self._width = model.num_detectors
        self._num_observables = model.num_observables
        self._sample_id = resolved.sample_set_id
        self._selected = selected
        fields = {item.name: item for item in METADATA.fields}
        self.descriptor = DecoderDescriptorV2(
            matrix_correction_weight(model.model_hash),
            MetadataSchema(tuple(fields[name] for name in selected)),
            dem_kind="raw",
            batch_invariant=True,
            metadata_roles=(("syndrome_consistent", SYNDROME_CONSISTENT),)
            if SYNDROME_CONSISTENT in selected
            else (),
        )
        self._native = NativeProcess(child_limit, (self._transport_dem, order, settings))
        self._transport_artifact = {
            **artifact,
            "native_version": self._native.version,
            "native_mapping": {
                "retained_error_to_model_column": "verified-ordinal-identity/v1",
                "returned_index_domain": "flattened-transport-dem",
                "omitted_model_columns": [],
            },
            "detector_order_policy": order_policy,
            "detector_order": order,
            "execution_policy": "isolated-scalar-process/v1",
        }

    @property
    def transport_dem(self) -> str:
        return self._transport_dem

    @property
    def transport_artifact(self) -> dict:
        return deepcopy(self._transport_artifact)

    def close(self) -> None:
        self._native.close()

    def decode_batch(self, detectors, context: DecodeContext) -> DecoderBatch:
        if (
            not isinstance(context, DecodeContext)
            or context.randomness != _RANDOMNESS
            or (self._sample_id is not None and context.sample_set_id != self._sample_id)
        ):
            raise ValueError(
                "Official Tesseract requires the resolved deterministic decode context"
            )
        bits = validate_detector_batch(detectors, self._width, context=context)
        observations = np.empty((len(bits), self._num_observables), dtype=np.bool_)
        weights = np.empty(len(bits), dtype=np.float64)
        columns = {name: np.empty(len(bits), dtype=np.bool_) for name in self._selected}
        try:
            for row, syndrome in enumerate(bits):
                indices, low_confidence = self._native.decode(syndrome)
                observations[row], weights[row], consistent = self._scorer.indices(
                    indices, syndrome
                )
                if LOW_CONFIDENCE in columns:
                    columns[LOW_CONFIDENCE][row] = low_confidence
                if SYNDROME_CONSISTENT in columns:
                    columns[SYNDROME_CONSISTENT][row] = consistent
        except BaseException:
            self.close()
            raise
        return DecoderBatch(observations, weights, columns)


def create_tesseract_upstream(view, resolved, resources):
    """Compile the published binding in a private synchronous process."""
    return TesseractUpstreamMatrixAdapter(view, resolved, resources)
