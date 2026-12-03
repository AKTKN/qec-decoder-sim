# Compact runtime output and incremental summaries

## Current behavior and requested change

The reviewed `benchmark/api.py` writes `runtime_plan.json`, `runtime_observations.json`, and a line-buffered `runtime_events.jsonl` containing submitted/completed task events and resource samples. The last file scales with task count, not merely physical point count. Existing performance tracking was useful for implementation validation but must not be the default for 10^8-shot research experiments. Keep the internal timings needed by adaptive sizing and resource checks; suppress unnecessary persistence and expensive event construction/serialization when disabled. The user did not request removing per-shot scientific results.

## Default outputs

Per point/sample store retain only the essential small metadata records described in DATASET_CONTRACT.md, `artifacts/`, `segments/`, and its lock. At dataset root retain `dataset.json` and optional on-demand summary exports. Preserve legacy run directories as-is; no mass deletion of historical logs. All new runs, including legacy-format fixed runs, default to compact logging. Resuming a legacy store must not append task-level logs unless debug is explicitly requested; retain its already existing historical files. Keep old API output keys and required historical evidence compatible; update tests that assume new debug files are always produced rather than rewriting historical test results.

| Record | Contract |
|---|---|
| `resolved_config.yaml` | Initial resolved point/config snapshot; current policy is in committed progress. No repeatedly rewritten full sweep. |
| `run_manifest.json` | Immutable point/sample science, hashes, dependency/source provenance. Legacy format remains readable. |
| `progress.json` | Authoritative transaction generation, committed segments and coverage, compact case registration, counts, policy/stop state, necessary runtime recovery/accumulator fields. No event per task or shot. |
| `summary.json` | Derived from committed counts, policy and compact runtime information. Include generation and full identity. Refresh on normal completion/graceful stop; optional at checkpoint if inexpensive. A stale or missing summary can be reconstructed from the authoritative progress without a full scan. |
| `runtime_plan.json` | Not separately emitted for a new default run. Retain necessary allocation/resource plan and current/last resolved limits under compact runtime fields in progress/summary. |
| `runtime_observations.json` | Not separately emitted for a new default run. Retain aggregate useful statistics under runtime fields. |
| `runtime_events.jsonl` | Not created in `off` or `summary`. Explicit debug only; bounded rotation. |

The existing `summary.json` for legacy stores uses `n`, `k`, `memory_error_rate`, `nonconverged_count`; do not remove them from old readers. New dataset summary uses a documented typed schema and unambiguous count names. No per-task logs, no per-shot text/CSV log, no extra file per process/chunk. Parquet remains the canonical per-shot result format, Zstandard compression, typed arrays, schema-aware segments, single writer. Retain correction weights, actual/predicted observable bits, namespaced metadata and IDs. `save_detectors: true`, trajectory recording, and summary-only result retention are outside this upgrade.

## Logging controls

```
execution:
  cpus: 96
  memory_limit: auto
  logging:
    level: summary
```

- `off`: error/warning messages and essential durable state only; no periodic task/resource log. Keep the minimum allocation and outcome evidence needed to operate safely.
- `summary` (default): concise point start/stop, durable checkpoint progress (rate-limited, e.g. no more than once per 60 s plus important state changes), aggregate resource/time/I/O and terminal status. Stdout/PBS logs remain O(points + elapsed time / interval), not O(tasks). No JSONL task history.
- `debug`: opt-in detailed task/calibration/resource events. Provide bounded retention (recommended default cap 16 MiB per file, three files including current, documented configurable positive limits), so enabling debug does not accidentally create unlimited multi-GB files. Debug never alters scientific state or stopping decisions. Do not use debug as a required resume input.

Keep scheduling internal instrumentation independent from logging sinks. Preserve backpressure, adaptive timing and resource limit checks in all modes. Sampling OS resources at bounded time intervals, not on every task, is sufficient for summary evidence. Preserve observed peak RSS as a sampled process-tree measure (not exact physical RAM; shared pages may double count), worker counts, native thread policy, elapsed/CPU time, written bytes and final committed segment counts. Aggregate runtime counters per attempt/point; sums for additive times/bytes and maxima for peaks. Clearly label best-effort cumulative metrics across interrupted attempts; crashes can lose uncommitted observations. Do not claim exact job accounting if only sampled metrics are present. Do not accumulate one record per PBS job in the ordinary summary unless required for compact scientific policy provenance. Keep explicit PBS scheduler/accounting evidence in pilot verification, not in per-task logs.

## Transaction and data volume

Retain existing single-writer bounded buffers, row-group/segment targets, scratch directory handling (`TMPDIR` staging only, never the durable output), exclusive writer and shared-reader locks, checksum verification and atomic manifest publication. In production `checkpoint_interval: 5m` or buffer threshold may trigger writes sooner; use existing memory-aware bounds. New counts in progress must be incremented from accepted unique scientific slices, never from speculative work or duplicate deliveries. Store stop states and counts in the same generation as data; no separate mutable count log. Create a summary from these counts, not from scanning every Parquet row. A full recount is an explicit validation mode. Continue supporting an interrupted legacy fixed run using its original manifest/version.

Preserve the existing end-of-run compaction and safe crash handling. If long-run fragmentation warrants periodic compaction, implement only a bounded, tested policy that is not invoked for every task/checkpoint and avoids repeatedly rewriting the same data; otherwise document it as a later optimization. Do not couple new statistical decision boundaries to row-group boundaries or produce 1 Parquet per 256 shots. A 10^8-shot dataset still contains up to 10^8 accepted rows per case; storage reduction here comes from removing task logs and stopping unnecessary decoding, not deleting scientific data. Use actual pilot bytes/row and task throughput to estimate production disk usage; do not extrapolate one high-p pilot as an actual low-p run time.

All simulation data, scratch/cache, generated summaries/plots, PBS logs, wheelhouses and detailed verification logs remain ignored by Git. Preserve intentionally tracked public reference data, small fixtures, accepted summary/figure reports and source documentation. Do not ignore new canonical configs. Use `git check-ignore` and inspect staged file sizes before each publication.
