# Execution phases and gates

Read the individual English phase prompts under `prompts/phases/` in the supplied kit. The root controls the sequential gates below. Parallelize independent work within a phase only; no unreviewed predecessor contracts. In each phase record actual source revision, resolved decisions, files changed, command/exit/pass/fail/skip evidence and reviewer findings. Commit and push only after the gate passes. A blocked required gate is not a pass.

| Phase | Owner / independent work | Gate and expected commit |
| --- | --- | --- |
| DM00 | Root + researcher + verifier | Baseline and upstream audit, legacy fixtures, contract freeze. `docs(dem): freeze baseline and conversion contracts` |
| DM01 | Implementer (manager core) + verifier (exact distribution tests) + reviewer | Standalone exact model API, no decoder imports, scientific tests. `feat(dem): add independent sparse matrix manager` |
| DM02 | Implementer (legacy compat) + researcher/reviewer (source and license) + verifier | Legacy extended API, no BeliefMatching import for conversion, source-oracle comparisons and unchanged paper path. `refactor(dem): isolate historical conversion compatibility` |
| DM03 | Root/implementer (config and factory handoff) + verifier + reviewer | Explicit schema-v3 preprocessing, public factory interface, correct preparation, model identity/persistence, old store identity and resume. `feat(benchmark): prepare shared matrix models for decoder cases` |
| DM04 | Implementer (matrix Relay) + separate implementer (external example) + verifier | Actual native Relay F64 matrix consumer, external package import/spawn, same H/O/p across consumers. `feat(adapters): add opt-in matrix-native Relay and external client` |
| DM05 | Verifier + independent reviewer + documenter | Bounded three-family native pilots, adaptive and storage/regression checks; resource and comparison evidence. `test(dem): verify merged models and dataset continuation` |
| DM06 | Root + verifier + reviewer | Complete applicable tests, isolated wheel, licenses, deployment compatibility, documentation audit. `docs(dem): complete usage and release verification` |
| DM07 | Root + independent final reviewer | Final feature branch publication/readback, status/remaining gates and handoff. `docs(dem): publish verified manager handoff` |

A phase can contain multiple commits if needed; no redundant empty commit. Preserve the accepted main, reference inputs, old configurations and reports. Record all departures from the suggested names or file layout in DECISIONS.md. Do not claim that a production cluster run or a scientific superiority study took place. The target final state is READY_FOR_REVIEW, not ACCEPTED.
