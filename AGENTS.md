# qec-decoder-sim development instructions

## Stable baseline

`main` is the stable research baseline for the metadata-aware decoder
benchmark, the surface, superdense color and Gong bivariate bicycle circuit
providers, and the PBS paper-reproduction workflow. Read [STATUS.md](STATUS.md)
and the documentation relevant to the requested change. The
[architecture design](docs/architecture/benchmark_platform_v1_design.md),
[test matrix](docs/development/TEST_MATRIX.md), and
[scientific figure contract](docs/development/SMOKE_AND_FIGURE.md) describe the
accepted surface benchmark. Use the
[code-family records](docs/development/code_family_extension/STATUS.md) for
provider-specific conventions and the
[cluster handoff](docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)
for PBS deployment. The completed phase ledgers remain development records.

Use English for implementation, tests, verification records, and handoffs.
Record resolved design changes in the relevant decisions ledger. Scope
changes to the active request and keep legacy entry points usable.

The [dataset and adaptive sampling addendum](docs/development/dataset_adaptive/AGENTS_ADDENDUM.md)
applies to workstream D. See its [status and evidence](docs/development/dataset_adaptive/STATUS.md).

The [DEM manager addendum](docs/development/dem_manager/AGENTS_ADDENDUM.md) applies
to DM00–DM07. See its [status and evidence](docs/development/dem_manager/STATUS.md).

## Repository and environment

Inspect the checkout, remote, and dirty files before editing. Preserve user
changes and stage explicit reviewed paths. Use a feature branch for ordinary
development and update `main` when the user authorizes integration. Keep Git
history intact and follow repository checks and branch protection.

Use the Conda environment named `qec-decoder-sim`. Follow the installation
entry points in [README.md](README.md) and the cluster handoff. When activation
is uncertain, use `conda run --no-capture-output -n qec-decoder-sim`. Keep base
and shared environments intact. Verify import origins when testing worktrees.
Test installed wheels and spawned workers from outside the source tree with
`PYTHONPATH` unset.

For delegated work, the root owns integration, Git operations, shared
environment changes, and publication. Assign disjoint writable paths with
explicit acceptance criteria and evidence. Respect the runtime's concurrency
limits and stop writers before the final gate.

## Scientific and runtime contracts

- Preserve the accepted surface settings, including Stim
  `surface_code:rotated_memory_z`, distances 5, 7, and 9, rounds equal to distance,
  the four specified noise knobs, and the published physical-error grid.
  See the code-family records and upstream audits for the color and BB
  protocols.
- Sample the full raw detector error model (DEM) for the benchmark and share
  physical shots across the paired decoder cases and detector views. Preserve
  logical-only mechanisms and use explicit detector typing. Reproductions
  with their own sampling and decoding conventions record those separately.
- Pass syndromes to decoders without actual logical outcomes. Common output
  is `estimated_obs_value: bool[B,K]` and `correction_weight: float64[B]`.
  Decoder-specific metadata is typed and namespaced. Relay exposes iteration
  count and convergence.
- Compute observable estimates and original-prior correction cost from the
  same selected correction. Track the reference model, including PyMatching's
  pre-correlation merged graph edges, Relay's DEM mechanisms for the strict
  benchmark, and each provider-specific or paper-specific convention.
- Retain scientific decoder settings and sample identity across worker
  counts, execution batch sizes, retries, and resume. Preserve bounded
  buffering, one durable commit coordinator, typed columnar output, and
  coalesced storage segments.
- Keep accepted run inventories, compact summaries, figures, and pinned
  reference data. Store raw runs, checkpoints, caches, builds, environments,
  and cluster logs outside tracked files.

## Verification and publication

Run focused tests and the applicable native integration tests for the
affected paths. Record commands, source identity, results, failures, skips,
and independent review findings. Required native checks need the real native
modules. Verify executable changes again after fixes. Keep local PBS
compatibility, compute-node pilot evidence, and publication-budget run
evidence distinct.

Update [STATUS.md](STATUS.md) when an integration, gate, or blocker changes
the current state. Verify the remote SHA after an authorized push. A figure
or run marked `AWAITING_USER_REVIEW` becomes `ACCEPTED` only after explicit
user approval.
