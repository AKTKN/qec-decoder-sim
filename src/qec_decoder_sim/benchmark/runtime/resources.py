"""Discover allocation limits and budget one physical point before spawning workers."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import psutil

from ..config import CHROMOBIUS_STOCK, RELAY_ADAPTERS, ExecutionSpec
from .pbs import pbs_limits

if TYPE_CHECKING:
    from ..models import DecoderDescriptor
    from ..serial import PointPlan

_MIB = 1024**2
_MEMORY_FALLBACK = 2 * 1024 * _MIB
_RESIDENT_PROCESS = 128 * _MIB
_CACHE_PER_WORKER = 256 * 1024
_MAX_AUTO_MICROBATCH = 64
# Decoded arrays, pickle buffers and reconstructed ownership can coexist
# on both sides of an in-flight message.
_RESULT_COPIES = 6
_RESULT_FIXED_BYTES = 4096
_CANDIDATES = (1, 4, 16, 32, 64)


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    cpu_limit: int
    memory_limit: int
    cpu_sources: tuple[tuple[str, int], ...] = ()
    memory_sources: tuple[tuple[str, int], ...] = ()
    memory_is_fallback: bool = False


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _number(text: str) -> int | None:
    try:
        return int(text)
    except ValueError:
        return None


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field)


def _ancestors(proc: Path) -> Iterator[tuple[str, Path]]:
    """Yield the visible cgroup directories from each membership up to its mount."""
    memberships = {}
    for line in _read(proc / "self/cgroup").splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3:
            _, controllers, path = parts
            for controller in controllers.split(","):
                memberships[controller] = PurePosixPath(path)

    for line in _read(proc / "self/mountinfo").splitlines():
        before, _, after = line.partition(" - ")
        mount = before.split()
        fs = after.split()
        if len(mount) < 5 or len(fs) < 3 or fs[0] not in ("cgroup", "cgroup2"):
            continue
        root = PurePosixPath(_unescape(mount[3]))
        mountpoint = Path(_unescape(mount[4]))
        controllers = (
            ("",)
            if fs[0] == "cgroup2"
            else tuple(
                controller for controller in fs[2].split(",") if controller in ("cpu", "memory")
            )
        )
        for controller in controllers:
            membership = memberships.get(controller)
            if membership is None or not membership.is_absolute() or ".." in membership.parts:
                continue
            if membership.is_relative_to(root):
                parent = mountpoint / membership.relative_to(root)
            elif membership == PurePosixPath("/"):
                # In a cgroup namespace, '/' may name the root of a mounted subtree.
                parent = mountpoint
            else:
                continue
            while True:
                yield controller, parent
                if parent == mountpoint:
                    break
                parent = parent.parent


def _cgroup_limits(proc: Path) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    cpus = []
    memory = []
    for controller, path in _ancestors(proc):
        if controller == "":
            fields = _read(path / "cpu.max").split()
            quota, period = map(_number, fields) if len(fields) == 2 else (None, None)
            limit = _number(_read(path / "memory.max"))
            usage = _number(_read(path / "memory.current"))
        else:
            quota = _number(_read(path / "cpu.cfs_quota_us")) if controller == "cpu" else None
            period = _number(_read(path / "cpu.cfs_period_us")) if controller == "cpu" else None
            limit = (
                _number(_read(path / "memory.limit_in_bytes")) if controller == "memory" else None
            )
            usage = (
                _number(_read(path / "memory.usage_in_bytes")) if controller == "memory" else None
            )
        if quota is not None and period is not None and quota > 0 and period > 0:
            cpus.append((f"cgroup:{path}", max(1, quota // period)))
        if limit is not None and 0 <= limit < 2**60:
            remaining = limit if usage is None else max(0, limit - usage)
            memory.append((f"cgroup:{path}", remaining))
    return cpus, memory


def discover_resources(
    *, proc: Path = Path("/proc"), environ: Mapping[str, str] | None = None
) -> ResourceSnapshot:
    """Inspect process affinity, cgroup ancestry, scheduler limits and available RAM."""
    if environ is None:
        environ = os.environ
    cpus, memory = _cgroup_limits(proc)
    pbs_cpus, pbs_memory = pbs_limits(environ)
    cpus.extend(pbs_cpus)
    memory.extend(pbs_memory)
    try:
        affinity = len(os.sched_getaffinity(0))
    except (AttributeError, OSError, NotImplementedError):
        affinity = 0
    if affinity:
        cpus.append(("process_affinity", affinity))
    else:
        cpus.append(("os.cpu_count", os.cpu_count() or 1))
    for name in ("SLURM_CPUS_PER_TASK", "NSLOTS", "PBS_NP", "LSB_DJOB_NUMPROC"):
        if name == "PBS_NP" and environ.get("PBS_JOBID"):
            continue  # PBS-specific discovery already resolved CPU versus MPI slots.
        value = _number(environ.get(name, ""))
        if value is not None and value > 0:
            cpus.append((name, value))
    cpu_limit = min(value for _, value in cpus)
    for name, units in (("SLURM_MEM_PER_NODE", _MIB), ("SLURM_MEM_PER_CPU", cpu_limit * _MIB)):
        value = _number(environ.get(name, ""))
        if value is not None and value > 0:
            memory.append((name, value * units))
    memory_is_fallback = not memory
    try:
        memory.append(("host_available", int(psutil.virtual_memory().available)))
    except (OSError, NotImplementedError):
        pass
    if memory_is_fallback:
        memory.append(("unknown_allocation_fallback", _MEMORY_FALLBACK))
    return ResourceSnapshot(
        cpu_limit,
        min(value for _, value in memory),
        tuple(cpus),
        tuple(memory),
        memory_is_fallback,
    )


@dataclass(frozen=True, slots=True)
class CaseResources:
    """Resolved per-case input, native scratch and result widths for capacity planning."""

    case_id: str
    adapter: str
    num_detectors: int
    num_observables: int
    metadata_bytes_per_shot: int
    model_bytes: int
    scratch_bytes_per_shot: int
    batch_invariant: bool
    num_metadata_fields: int = 0
    writer_row_bytes: int = 0
    construction_extra_bytes: int = 0
    microbatch_capable: bool | None = None
    fixed_scratch_bytes: int = 0

    @property
    def result_bytes_per_shot(self) -> int:
        return 8 + 2 * self.num_observables + self.metadata_bytes_per_shot

    @property
    def reserved_result_bytes_per_shot(self) -> int:
        return _RESULT_COPIES * self.result_bytes_per_shot

    @property
    def result_fixed_bytes(self) -> int:
        return _RESULT_FIXED_BYTES + 512 * self.num_metadata_fields

    def scratch_bytes(self, shots: int) -> int:
        return self.fixed_scratch_bytes + self.scratch_bytes_per_shot * shots

    @property
    def supports_microbatch(self) -> bool:
        if self.microbatch_capable is not None:
            return self.microbatch_capable
        return self.batch_invariant and self.adapter != "pymatching"


def case_resources(
    point: PointPlan,
    descriptors: Mapping[str, DecoderDescriptor],
    *,
    matrix_resources: Mapping[str, tuple[int, int]] | None = None,
) -> tuple[CaseResources, ...]:
    """Estimate startup costs using DEMs, typed columns and prepared matrix sizes.

    A matrix resource entry gives the retained model bytes and variable count.
    Shared immutable model buffers are conservatively charged per case.
    """
    import stim

    profiles = []
    full_detectors = point.sampling_model.num_detectors
    for case in point.cases:
        prepared = point.prepared_cases[case.id] if point.prepared_cases is not None else None
        view = prepared.view if prepared is not None else point.prepared.views[case.mode]
        descriptor = descriptors[case.id]
        metadata_bytes = descriptor.metadata_schema.bytes_per_shot
        scratch = 8 * (full_detectors + view.num_detectors) + 2 * metadata_bytes
        model = 6 * (len(view.raw_dem.encode()) + len((view.decomposed_dem or "").encode()))
        matrix_resource = matrix_resources.get(case.id) if matrix_resources is not None else None
        if matrix_resource is not None:
            model += matrix_resource[0]
        construction_extra = fixed_scratch = 0
        microbatch_capable = None
        if prepared is not None:
            estimate = prepared.resources
            retained = estimate.retained_bytes if estimate.retained_bytes is not None else 64 * _MIB
            construction_extra = max(0, (estimate.construction_peak_bytes or retained) - retained)
            model += retained
            adapter_scratch = (
                estimate.temporary_bytes_per_shot
                if estimate.temporary_bytes_per_shot is not None else _MIB
            )
            if prepared.native_artifacts is not None:
                # The isolated child processes one syndrome at a time even
                # when the supervisor receives a larger decoder microbatch.
                fixed_scratch = adapter_scratch
            else:
                scratch += adapter_scratch
            microbatch_capable = descriptor.batch_invariant
        elif case.adapter in RELAY_ADAPTERS:
            mechanisms = (
                matrix_resource[1]
                if matrix_resource is not None
                else stim.DetectorErrorModel(view.raw_dem).num_errors
            )
            # Detailed native results retain float64 posterior arrays until the
            # entire microbatch is extracted. Allow for working arrays and copies.
            scratch += 32 * mechanisms
            model += 256 * mechanisms
        elif case.adapter in ("chromobius", CHROMOBIUS_STOCK):
            mechanisms = stim.DetectorErrorModel(view.raw_dem).num_errors
            # Allow for the native Möbius/search graphs and historical prior edge table.
            model += 384 * mechanisms + 1024 * view.num_detectors
            scratch += 64 * view.num_detectors
        elif case.adapter != "pymatching":
            # A third-party factory may have native allocations the schema
            # cannot describe. RSS observations complement this placeholder.
            model += 16 * _MIB
            scratch += _MIB
        profiles.append(
            CaseResources(
                case.id,
                case.adapter,
                view.num_detectors,
                view.num_observables,
                metadata_bytes,
                model,
                max(1, scratch),
                descriptor.batch_invariant,
                len(descriptor.metadata_schema.fields),
                construction_extra_bytes=construction_extra,
                microbatch_capable=microbatch_capable,
                fixed_scratch_bytes=fixed_scratch,
            )
        )
    return tuple(profiles)


def _result_layout(cases: tuple[CaseResources, ...]) -> tuple[int, int]:
    return (
        sum(case.result_fixed_bytes for case in cases),
        sum(case.reserved_result_bytes_per_shot for case in cases),
    )


def _writer_capacity_shots(cases: tuple[CaseResources, ...], writer_bytes: int) -> int:
    per_shot = sum(case.result_bytes_per_shot + 2 * case.writer_row_bytes for case in cases)
    return max(0, (writer_bytes - len(cases) * 1024) // per_shot)


@dataclass(frozen=True, slots=True)
class RuntimePlan:
    resources: ResourceSnapshot
    cpus: int
    workers: int
    memory_limit: int
    task_shots: int | None
    microbatch_shots: dict[str, tuple[int, ...]]
    max_in_flight_tasks: int
    result_bytes: int
    cache_bytes: int
    writer_bytes: int
    parent_bytes: int
    worker_model_bytes: int
    scratch_bytes_per_worker: int
    task_profiles: tuple[CaseResources, ...]
    reasons: tuple[str, ...]
    requested_ipc_buffer_bytes: int | None = None
    memory_stop_bytes: int | None = None

    @property
    def ipc_target_slots(self) -> int:
        """Outstanding slots sustainable at the minimum planned task size and full roster."""
        fixed, per_shot = _result_layout(self.task_profiles)
        task_bytes = fixed + per_shot * (self.task_shots or 1)
        limit = self.max_in_flight_tasks if self.workers else 1
        return min(limit, self.result_bytes // task_bytes)

    def reserved_result_bytes(self, count: int, case_ids: tuple[str, ...]) -> int:
        if type(count) is not int or count < 1:
            raise ValueError("result reservation requires a positive shot count")
        fixed, per_shot = _result_layout(self._case_profiles(case_ids))
        return fixed + per_shot * count

    def result_capacity_shots(
        self, case_ids: tuple[str, ...], free_bytes: int | None = None
    ) -> int:
        cases = self._case_profiles(case_ids)
        fixed, per_shot = _result_layout(cases)
        result_limit = (
            self.result_bytes if free_bytes is None else min(self.result_bytes, free_bytes)
        )
        return min(
            max(0, (result_limit - fixed) // per_shot),
            _writer_capacity_shots(cases, self.writer_bytes),
        )

    def to_dict(self) -> dict:
        """Serialize the resource plan and its full-roster task capacities."""
        cases = tuple(case.case_id for case in self.task_profiles)
        slots = self.ipc_target_slots
        record = asdict(self)
        if self.memory_stop_bytes is None:
            record.pop("memory_stop_bytes")
        return {
            **record,
            "ipc_target_slots": slots,
            "task_capacity_shots": self.result_capacity_shots(cases),
            "writer_task_capacity_shots": _writer_capacity_shots(
                self.task_profiles, self.writer_bytes
            ),
            "fair_share_task_shots": (
                self.result_capacity_shots(cases, self.result_bytes // slots)
                if self.task_shots is None and slots else None
            ),
        }

    def _case_profiles(self, case_ids: tuple[str, ...]) -> tuple[CaseResources, ...]:
        requested = set(case_ids)
        selected = tuple(case for case in self.task_profiles if case.case_id in requested)
        if not case_ids or len(selected) != len(case_ids):
            raise ValueError("result reservation requires unique, known decoder cases")
        return selected


def _memory_limit(execution: ExecutionSpec, snapshot: ResourceSnapshot) -> int:
    if execution.memory_limit is None:
        return snapshot.memory_limit
    known = [
        value
        for source, value in snapshot.memory_sources
        if source != "unknown_allocation_fallback"
    ]
    ceiling = snapshot.memory_limit if not snapshot.memory_is_fallback else min(known, default=None)
    if ceiling is not None and execution.memory_limit > ceiling:
        raise ValueError(
            f"execution.memory_limit requests {execution.memory_limit} bytes, "
            f"but discovery found only {ceiling} bytes available"
        )
    return execution.memory_limit


def plan_resources(
    execution: ExecutionSpec,
    *,
    task_profiles: tuple[CaseResources, ...],
    snapshot: ResourceSnapshot | None = None,
    parent_bytes: int | None = None,
    writer_bytes: int | None = None,
) -> RuntimePlan:
    """Resolve worker, scratch, queue and writer budgets without changing decoder settings."""
    if not task_profiles or len({case.case_id for case in task_profiles}) != len(task_profiles):
        raise ValueError("runtime plan requires unique decoder case profiles")
    if snapshot is None:
        snapshot = discover_resources()
    cpus = snapshot.cpu_limit if execution.cpus is None else execution.cpus
    if type(cpus) is not int or not 1 <= cpus <= snapshot.cpu_limit:
        raise ValueError(
            f"execution.cpus requests {cpus}, available allocation is {snapshot.cpu_limit}"
        )
    memory = _memory_limit(execution, snapshot)
    if parent_bytes is None:
        parent_bytes = max(_RESIDENT_PROCESS, int(psutil.Process().memory_info().rss))
    if writer_bytes is None:
        writer_bytes = max(1, min(64 * _MIB, memory // 16))
    if parent_bytes < 0 or writer_bytes <= 0:
        raise ValueError("parent and writer buffer sizes must fit the memory policy")

    # The coordinator charge includes any decision and tmpfs reserves. The
    # second writer charge covers encoding scratch alongside buffered results.
    available = memory * 9 // 10 - parent_bytes - 2 * writer_bytes
    if available <= 0:
        raise ValueError("memory limit cannot fit the coordinator and writer buffers")
    model_bytes = sum(case.model_bytes for case in task_profiles)
    worker_model_bytes = _RESIDENT_PROCESS + _CACHE_PER_WORKER + model_bytes

    fixed_microbatch = execution.tuning.decoder_microbatch_shots
    if fixed_microbatch is not None:
        if type(fixed_microbatch) is not int or not 1 <= fixed_microbatch <= 256:
            raise ValueError("decoder_microbatch_shots must be within one 256-shot sampling block")
        if fixed_microbatch > 1 and (
            any(not case.batch_invariant for case in task_profiles)
            or not any(case.supports_microbatch for case in task_profiles)
        ):
            raise ValueError("requested decoder_microbatch_shots requires batch-capable decoders")
    minimum_scratch = max(
        case.scratch_bytes((fixed_microbatch or 1) if case.supports_microbatch else 1)
        for case in task_profiles
    )
    construction_peak = max(case.construction_extra_bytes for case in task_profiles)
    increment = max(construction_peak, minimum_scratch)
    requested_slots = execution.tuning.max_in_flight_tasks
    if requested_slots is not None and (type(requested_slots) is not int or requested_slots < 1):
        raise ValueError("max_in_flight_tasks must be a positive integer")
    fixed_task = execution.tuning.task_shots
    if fixed_task is not None and (type(fixed_task) is not int or fixed_task < 1):
        raise ValueError("task_shots must be a positive integer")
    if fixed_task is not None and fixed_microbatch is not None and fixed_task < fixed_microbatch:
        raise ValueError("decoder_microbatch_shots exceeds fixed task_shots")

    writer_capacity = _writer_capacity_shots(task_profiles, writer_bytes)
    if writer_capacity == 0:
        raise ValueError("writer buffer cannot fit one shot from every decoder case")
    if fixed_task is not None and fixed_task > writer_capacity:
        raise ValueError(
            f"task_shots={fixed_task} exceeds writer capacity of {writer_capacity} shots. "
            "Reduce task_shots or increase storage.tuning.writer_buffer_bytes"
        )
    result_fixed, per_shot = _result_layout(task_profiles)
    minimum_task_bytes = result_fixed + per_shot * (fixed_task or 1)
    requested_ipc = execution.tuning.ipc_buffer_bytes
    if requested_ipc is not None:
        if type(requested_ipc) is not int or requested_ipc < 1:
            raise ValueError("ipc_buffer_bytes must be a positive integer")
        if requested_ipc < minimum_task_bytes:
            task = f"task_shots={fixed_task}" if fixed_task is not None else "one shot"
            raise ValueError(
                f"ipc_buffer_bytes={requested_ipc} cannot fit {task} for every decoder case "
                f"({minimum_task_bytes} bytes). Increase the IPC cap or use smaller tasks"
            )

    nominal_ipc = memory // 8
    serial_model_bytes = model_bytes + _CACHE_PER_WORKER
    minimum_worker_bytes = worker_model_bytes + increment
    admission = execution.tuning.worker_admission
    if admission not in ("estimated", "measured"):
        raise ValueError("execution.tuning.worker_admission must be estimated or measured")
    measured = admission == "measured"
    if measured and (cpus < 2 or (snapshot.memory_is_fallback and execution.memory_limit is None)):
        raise ValueError("Measured worker admission requires at least two CPUs and a known memory budget")
    worker_counts = (
        (cpus - 1,) if measured else range(min(cpus - 1, available // minimum_worker_bytes), -1, -1)
    )
    for workers in worker_counts:
        max_in_flight = requested_slots or max(1, 2 * workers)
        if measured:
            # Keep one model's startup budget and the normal bounded result queue.
            # Oversubscription of model estimates is covered by the live RSS guard.
            mandatory = minimum_worker_bytes
        else:
            mandatory = workers * minimum_worker_bytes if workers else serial_model_bytes + increment
        remaining_for_ipc = available - mandatory
        if requested_ipc is None:
            minimum_slots = min(max_in_flight, max(1, workers))
            minimum_ipc = minimum_slots * minimum_task_bytes
            result_bytes = min(remaining_for_ipc, max(nominal_ipc, minimum_ipc))
        else:
            minimum_ipc = result_bytes = requested_ipc
        if remaining_for_ipc >= minimum_ipc:
            break
    else:
        if requested_ipc is not None:
            raise ValueError(
                f"ipc_buffer_bytes={requested_ipc} exceeds available memory after mandatory "
                f"allocations (at most {max(0, remaining_for_ipc)} bytes with a memory limit of "
                f"{memory} bytes). Reduce the IPC cap or increase the memory allocation"
            )
        if fixed_task is not None:
            raise ValueError(
                f"memory limit cannot fit task_shots={fixed_task} ({minimum_task_bytes} IPC "
                "bytes) alongside the decoder models and native scratch "
                f"({serial_model_bytes + increment + minimum_task_bytes} bytes required, "
                f"{available} bytes available after coordinator and writer reserves). "
                "Reduce task_shots or increase the memory allocation"
            )
        raise ValueError(
            "memory limit cannot fit the decoder models, requested native microbatch and "
            f"one result from every decoder case ({serial_model_bytes + increment + minimum_ipc} "
            f"bytes required, {available} bytes available after coordinator and writer reserves)"
        )

    worker_memory = available - result_bytes
    if measured:
        scratch_limit = worker_memory - worker_model_bytes
    elif workers:
        scratch_limit = worker_memory // workers - worker_model_bytes
    else:
        scratch_limit = worker_memory - serial_model_bytes
    candidates = {}
    max_candidate = min(fixed_task or _MAX_AUTO_MICROBATCH, _MAX_AUTO_MICROBATCH)
    for case in task_profiles:
        if not case.supports_microbatch:
            candidates[case.case_id] = (1,)
        elif fixed_microbatch is not None:
            candidates[case.case_id] = (fixed_microbatch,)
        else:
            candidates[case.case_id] = tuple(
                size
                for size in _CANDIDATES
                if size <= max_candidate and case.scratch_bytes(size) <= scratch_limit
            )

    reasons = [
        "CPU budget includes one coordinator" if workers else "Decoder runs in the coordinator",
        (
            "CPU-sized worker pool with a live process-tree RSS stop at 95% of memory budget"
            if measured else "Worker count limited by available memory"
            if workers < cpus - 1 else "Worker count fits the CPU allocation"
        ),
        "Memory reserves include a ten percent headroom and writer encoding",
    ]
    if snapshot.memory_is_fallback and execution.memory_limit is None:
        reasons.append("No job or cgroup memory allocation found, using conservative fallback")
    if requested_ipc is not None:
        reasons.append("IPC budget set by execution.tuning.ipc_buffer_bytes")
    elif result_bytes < nominal_ipc:
        reasons.append("Auto IPC budget clipped to memory remaining after mandatory allocations")
    elif result_bytes > nominal_ipc:
        reasons.append("Auto IPC budget increased to fit the minimum concurrent tasks")
    if workers > max_in_flight:
        reasons.append("The max_in_flight_tasks limit is below the worker count")
    if workers and result_bytes // minimum_task_bytes < max_in_flight:
        reasons.append("IPC budget limits full-roster tasks below max_in_flight_tasks")
    return RuntimePlan(
        snapshot,
        cpus,
        workers,
        memory,
        fixed_task,
        candidates,
        max_in_flight,
        result_bytes,
        _CACHE_PER_WORKER,
        writer_bytes,
        parent_bytes,
        worker_model_bytes,
        scratch_limit,
        task_profiles,
        tuple(reasons),
        requested_ipc,
        memory * 95 // 100 if measured else None,
    )
