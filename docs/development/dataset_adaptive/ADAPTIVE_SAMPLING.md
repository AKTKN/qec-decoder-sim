# Adaptive statistical stopping and deterministic scheduling

## 1. Resolved stopping policy

Replace fixed-budget-only execution for dataset-format experiments with a typed per-case policy. The YAML provides common defaults for all selected points/cases; CLI overrides apply only to the selected cases. The effective policy is recorded per case, not inferred from the current configuration file on resume.

```
sampling:
  backend: dem
  root_seed: 20261203
  max_shots: 100000000
  max_errors: 1600
  target_relative_ci_half_width: 0.05
  confidence_level: 0.95
  error_metric: logical_mismatch
```

`max_shots` is a positive signed-64-bit hard cap on accepted scientific shots per decoder case. `max_errors` is a positive integer stopping threshold or null. It is not an exact upper cap because stopping is checked in deterministic blocks. The relative half-width target is a finite positive value or null (validate a documented sensible range, e.g. `(0,1]`). The default confidence level is 0.95; any supported alternative must be explicitly validated and recorded. Stopping always uses Wilson regardless of which interval is selected for a derived analysis report. `error_metric` is `logical_mismatch` by default or `logical_or_nonconverged` when convergence metadata is available. Reject the latter if the selected case cannot supply a per-shot boolean convergence flag; do not silently substitute a different metric.

A fixed run is `max_shots=N`, `max_errors: null`, `target_relative_ci_half_width: null`. Accept old `shots_per_point` syntax with its original fixed-budget semantics for legacy schema-v1/v2; reject contradictory simultaneous shot fields. Do not reinterpret accepted smoke configurations as early-stop runs. No external source reference N determines the new policy.

## 2. Count definitions and Wilson formula

For a case and shot i with K observables, define `E_i = any(estimated_obs_value XOR actual_obs_value)`. This is one block mismatch per shot, not a sum over observables. Count each observable mismatch separately as well. For Relay use `U_i = not converged_i`, `F_i = E_i OR U_i`. The union is counted from actual joint shot outcomes, never by adding counts and double-counting overlap. Retain iterations and convergence metadata unchanged. For a case without convergence, nonconverged/union counts are null; logical mismatch remains available. Primary paper reproduction uses the author's mismatch policy already validated in R00–R06, not GARI's union policy. A native invalid correction/exception is a runtime failure, not an additional Monte Carlo observation.

Let N be the accepted sample count and k the chosen stopping-metric count. For N > 0, p_hat=k/N, z=Phi^{-1}((1+confidence_level)/2). Compute Wilson score interval

```
den = 1 + z*z/N
center = (p_hat + z*z/(2*N)) / den
half_width = z * sqrt(p_hat*(1-p_hat)/N + z*z/(4*N*N)) / den
lower = center - half_width
upper = center + half_width
relative_half_width = half_width / p_hat    # only if k > 0
```

Use numerically stable evaluation (e.g. an algebraically equivalent count form, scipy normal quantile) and validate against an independent oracle over large N and k=0,N. Clamp only roundoff outside [0,1]. For k=0, relative half-width is null and relative precision is not met; retain a valid upper bound. For N=0, rate and interval are null. For small probabilities the approximate required count for 5% relative half-width is z^2/0.05^2 ~ 1537 (the exact Wilson criterion near zero can require 1538); do not hard-code this approximation in the stopping algorithm.

Stop if **any enabled condition** holds: N >= max_shots, k >= max_errors, or relative_half_width <= target. Record all satisfied conditions and a deterministic primary `stop_reason` priority `target_precision`, `max_errors`, `max_shots`. `precision_met` is independent of the primary reason and is null if no precision target was requested. Reaching a cap/threshold is a complete execution of the requested policy even when precision is not met. Interruption/exception is not a scientific stopping reason. A run may be reopened by a changed policy without changing scientific identity. When no target is enabled other than max_shots, exactly N rows must be accepted. Wilson after sequential stopping is a nominal interval used for Monte Carlo precision control, not a time-uniform confidence sequence or guaranteed fixed-N coverage; label reports accordingly. Do not add automatic significance testing or resampling until agreement with the paper.

## 3. Deterministic decision sequence

Use the existing sampler's fixed 256-shot atom and seed scheme. Scientific decisions are checked at global atom endpoints (256,512,...), and at a final nonaligned max_shots tail. On policy change evaluate the already committed prefix once, then continue to the next global boundary or cap if required. Keep previously accepted rows even if a new policy would have stopped sooner in a counterfactual fresh run. Different cases may finish at different N and share the shorter prefix exactly. `max_errors` overshoot is at most 255 newly accepted errors when a threshold is first crossed inside a new decision atom (unless the new threshold is already satisfied by a retained prefix). The hard shot cap must never be exceeded in committed rows. The stopping metric and confidence level must be part of policy provenance. There is no equality guarantee between a run under changed policies and a fresh run under the final policy; do guarantee equal results for unchanged scientific model/policy/compatible native build across execution splits, scheduling and interruption.

The current scheduler has a static `pending_ranges(..., shots_per_point)` and yields completed futures in completion order. This cannot be used as the adaptive stopping order. Adapt the existing scheduler/result admission rather than introducing an independent Monte Carlo engine. Keep the worker-local decoder instances, adaptive task sizing, native microbatch calibration, strict full DEM sample stream, and bounded result transport. Allow execution tasks to contain portions of atoms or multiple atoms; do not force one process-pool startup or one task per decision atom. Preserve native batch-invariance requirements. For an adapter that cannot guarantee deterministic per-shot predictions across supported execution widths, reject adaptive/pairing claims or use its declared invariant execution route and document it.

## 4. Coordinator and bounded admission algorithm

A practical algorithm (equivalent designs must preserve every invariant):

1. Load the last committed per-case prefix, counts, current policy and completion flags. Resolve/validate requested policy updates and new case registrations before submitting any task. Determine active cases. A case with a completed unchanged policy contributes no tasks. For new cases start at shot 0 on the same stream.
2. Assign missing intervals of the active cases starting at their next needed indices. Combine cases whose requested ranges overlap so sampling can be shared within a task. Respect each case's cap. Permit bounded speculative work ahead of the earliest undecided atom. Retain adaptive task/microbatch sizing; the decision grid is separate from scheduling. Do not materialize O(max_shots) ranges or arrays.
3. On worker return, validate scientific IDs, shapes, assigned range and payload. Keep an ordered, bounded reorder buffer per case. Duplicate/retry results must be idempotent only if identical; conflicts fail. Only release contiguous complete decision atoms (or final cap tail) for scientific admission. Process in increasing shot ID; update counts from exactly those rows. A completion for a later range cannot cause stopping before earlier ranges are decided. It must not be committed as scientific data out of order.
4. At each decision boundary evaluate the policy. If stopped, freeze its accepted prefix and status, remove it from new work and retries, and discard/truncate later speculative results for that case. Shared tasks still deliver valid rows for other active cases. Drain or cancel already submitted work safely; account for computed-but-discarded shots separately in compact runtime metrics, not in scientific counts. Never persist speculative rows in the authoritative Parquet store. No per-task files, no unbounded in-memory pending future list.
5. Hand accepted data to the single writer in contiguous ranges. Avoid one disk write per atom: coalesce accepted ranges into bounded batches, buffer and commit as usual. Counts update in memory as admitted; commit counts and coverage with their exact accepted rows atomically. Stop decisions can be computed before persistence, but may not be reported as durable until the matching commit. On graceful stop, stop admitting work, drain submitted results within existing stop protocol, persist decided contiguous atoms and discard unresolved partial atoms (at most the bounded speculative window, with a clear replay policy). A hard kill resumes from committed state only. No accepted prefix loss after a durable commit.
6. Keep result reservations charged while data remain in futures, reorder buffers or synchronous consumption; charge accepted retained arrays to the separate bounded writer budget. Explicitly budget reorder memory including partial atoms, array copies and IPC. A stalled early interval must not deadlock because later intervals consumed all budget; prioritize its dispatch/retry and reserve enough headroom for progress. Apply backpressure and a deterministic bounded lookahead; verify one-shot minimum, 95-worker small-task case, and large metadata case or fail preflight if not feasible. On a worker pool restart, retry only live ranges, never revive completed cases. No unbounded speculative decoding proportional to the remaining shot cap.

One pool per point is sufficient; do not launch a new pool at each statistical check. Where inexpensive, prune work before submission when a case completes, but keep scientific correctness even if already-running work must finish. A changed CPU budget, microbatch width, task width, completion order, or checkpoint interval must not affect accepted rows or stop reason for compatible deterministic adapters and identical policy. Internal calibration uses the same accepted sample namespace and is never counted twice.

## 5. Atomic stopping state and recovery

Extend the transactional storage coordinator with a versioned committed registry, prefix counts and stopping/policy records. At every checkpoint, for each case prove:

```
coverage == [0, N) (empty if N == 0)
0 <= mismatch_count <= N <= active_max_shots
0 <= observable_count[j] <= N
max(observable_counts) <= mismatch_count <= sum(observable_counts)
union_count == count(E OR U) when available
```

The registered model, accepted coverage, count state and decision boundary must refer to the same generation. Commit new segments first using the existing fsync/rename/checksum protocol, then atomically replace the authoritative progress manifest including updated counts and policy/stop state. An empty-data policy/registration update is also an atomic transaction. On crash before manifest replace, orphan segments are not data; on crash after replace, both rows and counts are durable. Do not update summary or case status independently of the rows. Do not add counts twice on duplicate delivery/retry or compaction; counts are derived from the accepted unique slices only. Compaction must preserve coverage, schema, scientific bytes and committed counts. Validate invariants and manifest hashes on read. Old stores retain their existing validation rules.

For new stores, the regular completion/resume path must not perform an O(total committed rows) decode/reduction merely to reconstruct counters; use persisted counts and validated segment metadata. Existing checksum/integrity checks may require bounded streaming reads of file bytes; do not weaken corruption detection silently. Provide an explicit full integrity/recount verification command that iterates committed data, checks row IDs/coverage/schema and compares all counters. If legacy recovery needs recount, do it as an explicit compatibility path, not the normal new-format path. Document crash fault injection points and test failure before/after registration, row write, segment rename, progress replace, policy update and compaction.

## 6. Numerical and scientific acceptance

Use independent deterministic synthetic fixtures for exact stop decisions (all-zero errors, all errors, known threshold crossings, nonaligned cap, union overlap, out-of-order tasks, different case rates). For example a mock stream with errors at known shot IDs must stop at the same first decision atom for 1, 2 and several workers with different task sizes. Test prefix sharing and extension with an actual pinned native decoder on a small circuit as well. For real pilots choose a small documented cap and attainable loose target or small error threshold, so both precision/error-stop and cap paths can be exercised without expensive sweeps. Do not tune scientific decoder parameters for performance or force rare errors. Synthetic data validate algorithms, never serve as paper reproduction results.
