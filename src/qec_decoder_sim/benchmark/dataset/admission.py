"""Ordered admission from execution tasks to statistical decision boundaries."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

import numpy as np

from ..models import DecoderBatch, EvaluatedBatch
from ..serial import TaskResult, _OutputBuffer
from ..storage.dataset import DECISION_SHOTS

if TYPE_CHECKING:
    from ..models import DecoderDescriptor
    from ..storage.dataset import DatasetStore


class _PartialAtom:
    """Preallocate at most one decision atom for a case."""

    def __init__(self, batch: EvaluatedBatch, start: int, end: int, descriptor: DecoderDescriptor):
        self.start = start
        self.end = end
        self.cursor = start
        width = batch.actual_obs_value.shape[1]
        self.truth = np.empty((end - start, width), dtype=bool)
        self.decoded = _OutputBuffer(descriptor, end - start, width)

    def append(self, batch: EvaluatedBatch, start: int, end: int) -> None:
        if start != self.cursor or end > self.end:
            raise ValueError("Noncontiguous delivery within a decision atom")
        selection = slice(start - batch.shot_start, end - batch.shot_start)
        dest = slice(start - self.start, end - self.start)
        self.truth[dest] = batch.actual_obs_value[selection]
        self.decoded.estimates[dest] = batch.decoder.estimated_obs_value[selection]
        self.decoded.weights[dest] = batch.decoder.correction_weight[selection]
        for key, array in batch.decoder.metadata.items():
            self.decoded.metadata[key][dest] = array[selection]
        self.cursor = end

    def finish(self, sample_id: str, case_id: str) -> EvaluatedBatch:
        if self.cursor != self.end:
            raise ValueError("Cannot admit an incomplete decision atom")
        return EvaluatedBatch(sample_id, case_id, self.start, self.decoded.finish(), self.truth)


class OrderedAdmission:
    """Persist only completed decision atoms from the reserved task payload."""

    def __init__(
        self,
        store: DatasetStore,
        case_ids: Mapping[str, str],
        descriptors: Mapping[str, DecoderDescriptor],
    ) -> None:
        self.store = store
        self.case_ids = case_ids
        self.descriptors = descriptors
        self.partial: dict[str, _PartialAtom] = {}
        self.delivered_rows = 0
        self.admitted_rows = 0

    def active(self, local_id: str) -> bool:
        return not self.store.state(self.case_ids[local_id]).decision.complete

    def __call__(self, result: TaskResult) -> None:
        for batch in result.batches:
            self.delivered_rows += batch.count
            local_id = batch.decoder_case_id
            case_id = self.case_ids[local_id]
            state = self.store.state(case_id)
            if state.decision.complete:
                continue
            batch.decoder.validate(
                self.descriptors[local_id].metadata_schema,
                num_observables=state.layout.num_observables,
                count=batch.count,
            )
            partial = self.partial.get(case_id)
            cursor = partial.cursor if partial is not None else state.counts.n
            if batch.shot_start != cursor or batch.shot_stop > state.policy.max_shots:
                raise ValueError("Worker delivery is outside the expected contiguous case prefix")
            while cursor < batch.shot_stop:
                end = min((cursor // DECISION_SHOTS + 1) * DECISION_SHOTS, state.policy.max_shots)
                stop = min(end, batch.shot_stop)
                if partial is None and stop == end:
                    accepted = _rekey_slice(batch, case_id, cursor, end)
                else:
                    if partial is None:
                        partial = _PartialAtom(batch, cursor, end, self.descriptors[local_id])
                        self.partial[case_id] = partial
                    partial.append(batch, cursor, stop)
                    if stop < end:
                        break
                    accepted = partial.finish(batch.sample_set_id, case_id)
                    del self.partial[case_id]
                    partial = None
                self.store.put((accepted,))
                self.admitted_rows += accepted.count
                if not self.active(local_id):
                    break
                cursor = end

    def discard_partial(self) -> int:
        self.partial.clear()
        return self.delivered_rows - self.admitted_rows


def _rekey_slice(batch: EvaluatedBatch, case_id: str, start: int, end: int) -> EvaluatedBatch:
    decoded = batch.decoder
    selection = slice(start - batch.shot_start, end - batch.shot_start)
    if (start, end) != (batch.shot_start, batch.shot_stop):
        # The writer accounts for these rows separately after the full task
        # reservation is released. Avoid retaining the task arrays via views.
        decoded = DecoderBatch(
            decoded.estimated_obs_value[selection].copy(),
            decoded.correction_weight[selection].copy(),
            {field: values[selection].copy() for field, values in decoded.metadata.items()},
        )
        truth = batch.actual_obs_value[selection].copy()
    else:
        truth = batch.actual_obs_value
    return EvaluatedBatch(batch.sample_set_id, case_id, start, decoded, truth)
