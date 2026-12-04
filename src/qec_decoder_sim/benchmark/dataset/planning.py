"""Prepare one dataset point and plan its resource allocation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import psutil

from ..api import _MIB, _filesystem
from ..models import DecoderDescriptor
from ..prepare import prepare_point
from ..runtime.resources import ResourceSnapshot, RuntimePlan, case_resources, plan_resources
from ..serial import PointExecutor, PointPlan
from ..statistics import CaseCounts, stopping_decision
from ..storage.codec import BatchLayout
from ..storage.dataset import DECISION_SHOTS
from .identity import CaseIdentity, PointIdentity, build_case_identity, build_point_identity

if TYPE_CHECKING:
    from ..config import CircuitSpec, PhysicalPoint
    from .config import DatasetSpec


@dataclass(slots=True)
class PreparedDatasetPoint:
    plan: PointPlan
    identity: PointIdentity
    descriptors: dict[str, DecoderDescriptor]
    cases: dict[str, CaseIdentity]
    layouts: dict[str, BatchLayout]
    matrix_resources: dict[str, tuple[int, int]]
    config_snapshot: dict | None = None

    def runtime(
        self, spec: DatasetSpec, allocation: ResourceSnapshot, active: tuple[str, ...]
    ) -> tuple[PointPlan, RuntimePlan, int]:
        active_set = set(active)
        cases = tuple(c for c in self.plan.cases if c.id in active_set)
        prepared_cases = self.plan.prepared_cases
        selected = None if prepared_cases is None else {c.id: prepared_cases[c.id] for c in cases}
        native_ids = (
            tuple(name for name, case in selected.items() if case.native_artifacts is not None)
            if selected else ()
        )
        native_workspace = spec.execution.tuning.native_workspace_bytes
        if native_ids:
            from ...decoders.adapters._tesseract_upstream_resources import with_workspace_limit

            for name in native_ids:
                case = selected[name]
                try:
                    estimate = with_workspace_limit(case.resources, native_workspace)
                except ValueError as error:
                    raise ValueError(f"{error}. {self._native_configuration((name,))}") from error
                selected[name] = replace(case, resources=estimate)
        plan = replace(self.plan, cases=cases, prepared_cases=selected)
        profiles = tuple(
            replace(
                profile,
                writer_row_bytes=self.layouts[profile.case_id].estimated_bytes_per_row(
                    self.identity.sample_set_id, self.cases[profile.case_id].decoder_case_id
                ),
            )
            for profile in case_resources(
                plan, self.descriptors, matrix_resources=self.matrix_resources
            )
        )
        # The result queue remains charged until synchronous delivery. Separately
        # reserve partial atoms, ownership copies and statistics scratch.
        decision_rows = min(DECISION_SHOTS, spec.policy.max_shots)
        atom_bytes = sum(
            DECISION_SHOTS * (profile.reserved_result_bytes_per_shot + 8) + profile.result_fixed_bytes
            for profile in profiles
        )
        staging = spec.storage.scratch_directory
        tuning = spec.storage.tuning
        if staging is not None and _filesystem(staging) in {"tmpfs", "ramfs"}:
            atom_bytes += (tuning.segment_bytes or 128 * _MIB) + (
                tuning.row_group_bytes or 4 * _MIB
            )
        try:
            runtime = plan_resources(
                spec.execution,
                task_profiles=profiles,
                snapshot=allocation,
                writer_bytes=tuning.writer_buffer_bytes,
                parent_bytes=max(128 * _MIB, psutil.Process().memory_info().rss) + atom_bytes,
            )
        except ValueError as error:
            if not native_ids:
                raise
            raise ValueError(f"{error}. {self._native_configuration(native_ids)}") from error
        one_atom = max(
            decision_rows * (profile.result_bytes_per_shot + 2 * profile.writer_row_bytes) + 1024
            for profile in profiles
        )
        if one_atom > runtime.writer_bytes:
            raise ValueError("Writer buffer cannot fit one statistical decision atom for a case")
        return plan, runtime, atom_bytes

    def _native_configuration(self, case_ids: tuple[str, ...]) -> str:
        import json

        from ...decoders.adapters._tesseract_upstream_resources import (
            with_workspace_limit,
            workspace_bytes,
        )

        descriptions = []
        for name in case_ids:
            case = self.cases[name]
            receipt = json.loads(case.files["native.json"])
            digest = case.record["artifacts"]["native.json"]
            estimate = self.plan.prepared_cases[name].resources
            descriptions.append(
                f"{name} needs {workspace_bytes(with_workspace_limit(estimate, None))} bytes by default with "
                f"{receipt['num_detector_orders']} detector orders and effective settings "
                f"{receipt['effective_settings']} (exact configuration models/{digest}.json)"
            )
        return " | ".join(descriptions)


def prepare_dataset_point(
    spec: DatasetSpec, point: PhysicalPoint | CircuitSpec
) -> PreparedDatasetPoint:
    plan = PointPlan(
        prepare_point(point, spec.cases), spec.sampling, spec.cases, dataset_semantics=True
    )
    identity = build_point_identity(plan)
    executor = PointExecutor(plan, cache_bytes=0)
    descriptors = executor.descriptors
    cases = {
        case.id: build_case_identity(
            plan, case, executor.decoders[case.id], view=executor.views[case.id]
        )
        for case in spec.cases
    }
    layouts = {
        case.id: BatchLayout(
            plan.prepared.sampling_model.num_observables, descriptors[case.id].metadata_schema
        )
        for case in spec.cases
    }
    for layout in layouts.values():
        convergence = any(
            field.name == "relay_bp.converged"
            and field.dtype == "bool"
            and not field.trailing_shape
            for field in layout.metadata_schema.fields
        )
        stopping_decision(
            CaseCounts.empty(layout.num_observables, convergence=convergence), spec.policy
        )
    matrix_resources = {
        case_id: (model.nbytes, model.num_mechanisms)
        for case_id, view in executor.views.items()
        if (model := view.matrix_model) is not None
    }
    return PreparedDatasetPoint(plan, identity, descriptors, cases, layouts, matrix_resources)
