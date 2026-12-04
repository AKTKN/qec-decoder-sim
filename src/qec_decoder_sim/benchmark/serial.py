"""Reference execution shared with process workers."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING

import numpy as np
import stim

from .adapters import _MatrixCache, create_decoder
from .config import DecoderCase, ExperimentSpec, SamplingSpec
from .models import DecoderBatch, DecoderDescriptor, EvaluatedBatch, PreparedView, SamplingIdentity
from .prepare import PreparedPoint, SamplingModel, prepare_point
from .sampling import DemSampler, sample_set_id, unpack_detectors

if TYPE_CHECKING:
    from ..decoder_api import ResourceEstimate
    from ..decoders import ResolvedDecoderSpec


@dataclass(frozen=True, slots=True)
class PreparedCase:
    """A resolved decoder and its authenticated immutable input."""

    view: PreparedView
    resolved: ResolvedDecoderSpec
    resources: ResourceEstimate
    native_artifacts: tuple[str, str | None] | None = None


@dataclass(frozen=True, slots=True)
class PointPlan:
    prepared: PreparedPoint | SamplingModel
    sampling: SamplingSpec
    cases: tuple[DecoderCase, ...]
    dataset_semantics: bool = False
    prepared_cases: Mapping[str, PreparedCase] | None = None

    @property
    def sampling_model(self) -> SamplingModel:
        if isinstance(self.prepared, SamplingModel):
            return self.prepared
        return self.prepared.sampling_model

    @property
    def sampling_identity(self) -> SamplingIdentity:
        return SamplingIdentity(
            self.sampling_model.model_hash,
            self.sampling.root_seed,
            stim.__version__,
            self.sampling.backend,
            self.sampling.block_size,
            self.sampling.seed_scheme_version,
        )

    @property
    def sample_set_id(self) -> str:
        return sample_set_id(self.sampling_identity)


@dataclass(frozen=True, slots=True)
class TaskResult:
    batches: tuple[EvaluatedBatch, ...]
    sampling_seconds: float
    decoder_seconds: dict[str, float]


class PointExecutor:
    """Cache active decoders and packed blocks for one physical point."""

    def __init__(
        self,
        plan: PointPlan,
        *,
        cache_bytes: int = 256 * 1024,
        expected_descriptors: Mapping[str, DecoderDescriptor] | None = None,
    ) -> None:
        self.plan = plan
        self.sampling_model = plan.sampling_model
        self.sampler = DemSampler(
            self.sampling_model.raw_dem,
            plan.sampling_identity,
            plan.sampling.shots_per_point,
            cache_bytes=cache_bytes,
        )
        self.resolved = (
            {case.id: plan.prepared_cases[case.id] for case in plan.cases}
            if plan.prepared_cases is not None else None
        )
        if self.resolved is not None:
            from ..decoder_api import ResourceContext
            from ..decoders import compile_resolved_decoder

            self.views = {ident: prepared.view for ident, prepared in self.resolved.items()}
            self.decoders = {}
            try:
                for ident, prepared in self.resolved.items():
                    workspace = prepared.resources.retained_bytes
                    if prepared.native_artifacts is not None:
                        from ..decoders.adapters._tesseract_upstream_resources import (
                            workspace_bytes,
                        )

                        workspace = workspace_bytes(prepared.resources)
                    self.decoders[ident] = compile_resolved_decoder(
                        prepared.resolved,
                        prepared.view,
                        resources=ResourceContext(max_workspace_bytes=workspace),
                        prepared_native=prepared.native_artifacts,
                    )
            except BaseException:
                for decoder in self.decoders.values():
                    close = getattr(decoder, "close", None)
                    if close is not None:
                        close()
                raise
        elif plan.dataset_semantics:
            from .dataset.identity import view_for_case

            matrix_cache: _MatrixCache = {}
            self.views = {
                case.id: view_for_case(plan, case, matrix_cache=matrix_cache) for case in plan.cases
            }
        else:
            self.views = {case.id: plan.prepared.views[case.mode] for case in plan.cases}
        if self.resolved is None:
            self.decoders = {
                case.id: create_decoder(case, self.views[case.id]) for case in plan.cases
            }
        self._descriptors = {ident: decoder.descriptor for ident, decoder in self.decoders.items()}
        if expected_descriptors is not None and self._descriptors != dict(expected_descriptors):
            raise ValueError("worker decoder descriptors differ from preflight")
        self.detector_indices = {
            case.id: np.asarray(self.views[case.id].detector_map, dtype=np.intp) for case in plan.cases
        }

    @property
    def descriptors(self) -> dict[str, DecoderDescriptor]:
        return self._descriptors.copy()

    def evaluate(
        self,
        start: int,
        stop: int,
        *,
        case_ids: tuple[str, ...] | None = None,
        microbatch_shots: int | Mapping[str, int] = 32,
    ) -> TaskResult:
        if (
            type(start) is not int
            or type(stop) is not int
            or not 0 <= start < stop <= self.sampler.shots
        ):
            raise ValueError("evaluation requires a nonempty range within the shot budget")
        count = stop - start
        cases = tuple(self.decoders) if case_ids is None else case_ids
        if not cases or len(set(cases)) != len(cases) or not set(cases) <= self.decoders.keys():
            raise ValueError("evaluation case IDs must be unique, known and nonempty")
        num_observables = self.sampling_model.num_observables
        truth = np.empty((count, num_observables), dtype=bool)
        decoder_seconds = dict.fromkeys(cases, 0.0)
        buffers = {
            ident: _OutputBuffer(self._descriptors[ident], count, num_observables)
            for ident in cases
        }
        batches = {
            ident: _microbatch(microbatch_shots, ident, self._descriptors[ident]) for ident in cases
        }
        sampling_seconds = 0.0
        last = perf_counter()
        for block, selection in self.sampler.spans(start, stop):
            source = selection.start
            target = block.shot_start + source - start
            truth[target : target + selection.stop - source] = block.actual_obs_value[selection]
            sampling_seconds += perf_counter() - last

            for ident in cases:
                before = perf_counter()
                decoder = self.decoders[ident]
                for offset in range(source, selection.stop, batches[ident]):
                    end = min(selection.stop, offset + batches[ident])
                    packed = block.packed_detectors[offset:end]
                    detectors = unpack_detectors(packed, self.sampling_model.num_detectors)
                    projected = np.take(detectors, self.detector_indices[ident], axis=1)
                    resolved = self.resolved[ident].resolved if self.resolved is not None else None
                    if resolved is not None and resolved.protocol_version == 2:
                        from ..decoder_api import DecodeContext

                        ids = np.arange(block.shot_start + offset, block.shot_start + end, dtype=np.int64)
                        context = DecodeContext(self.sampler.sample_set_id, ids, resolved.randomness)
                        output = decoder.decode_batch(projected, context)
                    else:
                        output = decoder.decode_batch(projected)
                    output.validate(
                        self._descriptors[ident].metadata_schema,
                        num_observables=num_observables,
                        count=end - offset,
                    )
                    dest = target + offset - source
                    buffers[ident].write(slice(dest, dest + end - offset), output)
                decoder_seconds[ident] += perf_counter() - before
            last = perf_counter()
        return TaskResult(
            tuple(
                EvaluatedBatch(
                    self.sampler.sample_set_id, ident, start, buffers[ident].finish(), truth
                )
                for ident in cases
            ),
            sampling_seconds,
            decoder_seconds,
        )


def _microbatch(size: int | Mapping[str, int], ident: str, descriptor: DecoderDescriptor) -> int:
    count = size if isinstance(size, int) else size[ident]
    if type(count) is not int or count <= 0:
        raise ValueError("microbatch_shots must be positive integers")
    return count if descriptor.batch_invariant else 1


class _OutputBuffer:
    def __init__(self, descriptor: DecoderDescriptor, count: int, num_observables: int) -> None:
        self.estimates = np.empty((count, num_observables), dtype=bool)
        self.weights = np.empty(count, dtype=np.float64)
        self.metadata = {
            field.name: np.empty((count, *field.trailing_shape), dtype=field.dtype)
            for field in descriptor.metadata_schema.fields
        }

    def write(self, selection: slice, output: DecoderBatch) -> None:
        self.estimates[selection] = output.estimated_obs_value
        self.weights[selection] = output.correction_weight
        for key, array in self.metadata.items():
            array[selection] = output.metadata[key]

    def finish(self) -> DecoderBatch:
        return DecoderBatch(self.estimates, self.weights, self.metadata)


def iter_serial(
    spec: ExperimentSpec, *, task_shots: int = 256, microbatch_shots: int = 32
) -> Iterator[EvaluatedBatch]:
    """Yield serial reference results for one task at a time."""
    if type(task_shots) is not int or task_shots <= 0:
        raise ValueError("task_shots must be a positive integer")
    total = spec.sampling.shots_per_point
    for point in spec.points:
        executor = PointExecutor(
            PointPlan(prepare_point(point, spec.cases), spec.sampling, spec.cases)
        )
        for start in range(0, total, task_shots):
            yield from executor.evaluate(
                start, min(total, start + task_shots), microbatch_shots=microbatch_shots
            ).batches
