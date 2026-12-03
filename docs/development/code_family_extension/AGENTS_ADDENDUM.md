# Instructions to merge into the existing AGENTS.md

The root controller must merge this scope into the actual repository instructions; do not replace the existing file wholesale. The old statement that new code families are out of v1 scope now describes the historical v1 milestone, while this extension explicitly authorizes color and BB support.

## Current objective

Implement the E00–E07 extension specified in `docs/development/code_family_extension/`. Preserve the accepted P08 surface result and maintain an independent extension status. Continue autonomously after verified phase gates. The user has authorized phase commit+push and forks required for internal dependency changes.

## Responsibility boundaries

- A provider owns circuit construction, detector semantics, observable identity, source lineage, noise, and boundaries. It never owns a decoder or worker pool.
- Preparation owns canonical sampling artifacts, validated views, and requested DEM derivations. Graphlike decomposition is optional and capability-driven.
- An adapter owns native compilation, decoding, input packing, decoder metadata, and the cost reference model. It never receives observable truth.
- The existing runtime owns samples, task scheduling, retry/resume, resource tuning, persistence, and basic aggregation.
- Analysis owns the declared metric, intervals, captions, and plots. A surface-only analysis script is not a generic K=12 analyzer.

## Scientific invariants for this extension

- Color uses the pinned superdense CX schedule and upstream uniform-depolarizing profile; detector basis+color labels follow the documented fourth coordinate.
- BB uses pinned Gong construction/schedule/noise, with n=72/144 and registered nominal distances 6/12. Do not obtain these distances from upstream `code.D`.
- Generate a full X/Z physical sampling circuit independently of requested decoder views. Preserve physical operations and all observables when projecting annotations.
- Retain raw hyperedges, logical-only mechanisms, and exact probabilities. Do not copy Gong's approximate duplicate-prior addition. Keep the existing raw error-instruction variable policy unless an explicit versioned recipe states otherwise.
- Return `(B,K)` observable estimates and original prior LLR cost. For Chromobius, implement the documented Möbius-graph reference model using the same matched edge set that is lifted to the observable. Do not substitute the public float32 quantized score.
- Keep all 12 BB observables through decoding, storage, resume, and analysis. Nonconvergence is metadata and remains in the logical-error denominator.
- Sampling identity is independent of task size, CPU count, decoder selection, and metadata flush scheduling. Resource tuning cannot change scientific decoder parameters.

## Process and verification

The parent assigns bounded, disjoint ownership to children; children may delegate within the shared budget. Only the parent changes shared environments, shared integration/status files, branches/remotes, commits, pushes, or forks. Reuse actual installed agent configuration and record limitations instead of simulating agent execution.

Use the Conda environment `qec-decoder-sim`. Native preflight must include the installed fork/build identities. Mandatory native tests cannot pass by skipping or mocking. An installed-wheel client outside the source tree must demonstrate independent circuit/decoder use and Relay on color.

Publish each verified phase to a dedicated feature branch, without force-pushing or modifying the default branch. Preserve unrelated local changes and accepted reports. Stage reviewed task-owned paths only. Record test command, exit code, selected test set, code identity, and review decisions.

After E07, provide both actual rsmf figures, rendered PNGs, captions, exact counts, audit/provenance, source identity, and rerun commands. Set the extension to `AWAITING_USER_REVIEW`. Only the user can approve it.
