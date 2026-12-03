# Development status

## Current state

| Field | Value |
| --- | --- |
| State | READY_FOR_IMPLEMENTATION |
| Current phase | P00 |
| Repository / worktree | `AKTKN/qec-decoder-sim`, primary worktree |
| Base HEAD / branch | `cea5670142301cf832a17da05586929034068dd0`, `feat/benchmark-platform-v1` |
| Publication remote / branch | `origin`, `feat/benchmark-platform-v1` |
| Conda environment | `qec-decoder-sim`, Python 3.12.16 and pinned native wheels installed |
| Codex IDE / runtime / delegation | VS Code extension 26.1117.41037, bundled app server 0.171.0-alpha.13, flat and nested delegation verified |
| Last verified source identity | P00 content manifests in [verification ledger](docs/development/VERIFICATION_LOG.md) |
| Last published phase SHA | P00 `9ab9af927bdd94604ead5c9e263753bd6171557e` |
| Active run / immutable science revision | None |
| User acceptance | Not requested; not granted |

## Next concrete action

Begin P01 in a new Codex chat with the [implementation prompt](docs/development/prompts/01_implement.md).
Use the verified feature branch and `qec-decoder-sim` environment.

## Phase ledger

| Phase | Implementation / gate | Review | Commit | Remote verification |
| --- | --- | --- | --- | --- |
| P00 | PUBLISHED | Independent review completed | `9ab9af927bdd94604ead5c9e263753bd6171557e` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P01 | NOT_STARTED | — | — | — |
| P02 | NOT_STARTED | — | — | — |
| P03 | NOT_STARTED | — | — | — |
| P04 | NOT_STARTED | — | — | — |
| P05 | NOT_STARTED | — | — | — |
| P06 | NOT_STARTED | — | — | — |
| P07 | NOT_STARTED | — | — | — |
| P08 | NOT_STARTED | — | — | — |

## Active delegation and ownership

| Task ID | Agent / parent | Writable paths | Dependency | State / evidence |
| --- | --- | --- | --- | --- |
| P00 | Root | Bootstrap paths, Git, Conda, shared evidence | None | Gate and publication complete |
| P00-A | Repository audit / root | Read-only | Installer report and Git checkout | Audited handoff, user changes and IDE runtime |
| P00-B | Native API research / root | Read-only | Dependency pins and upstream source | Checked Relay source identity, toolchain and native probe |
| P00-R | Reviewer / root | Read-only | Frozen bootstrap subset | Reviewed scripts, agent config, prompts and ownership boundaries |
| P00-R-W | Wording reviewer / P00-R | Read-only | Prompt changes | Confirmed the English context in both canonical follow-up prompts |

## Existing work and baseline

The starting checkout was local `main` at
`c9a79569a439a69e760fc20b99247cd08e2686a5`. The verified remote `main` was
one commit ahead and added an unrelated HGP input file. The feature branch
uses that remote base. The installer supplied the development handoff and
staged the agent settings in `.codex-handoff/incoming/`. The agent settings
were copied into the project after a bundled-runtime configuration check.
The bundled server reported the project settings as an active config layer.

Local user work includes edits to `scripts_shell/step1_generate_circuit.sh`,
deletion of `simulation_method.md`, an untracked generated BB circuit, and the
untracked `renewal_update_documents/` drafts. These paths are outside P00
publication.

Native and rendering checks passed. The development suite passed all eight
tests. The first-party baseline had 27 passes and 38 legacy failures. The
vendored suite added 488 setup or collection errors. Legacy optional imports
from `quits`, `ldpc`, and `chromobius` account for those results. The test
counts and separate native evidence are in the verification ledger.

## Blockers and decisions

The first Relay build selected the inherited Rustup 1.89.0 toolchain. The retry
built with Conda Rust 1.100.1 and the same source pin with Cargo locking enabled.
The design and workflow use their Japanese source documents, with English
implementation, builds, verification records, and handoffs. No active blocker.

## Evidence and experiment handoff

See [verification ledger](docs/development/VERIFICATION_LOG.md) for the P00
commands, counts and reproducibility details. Raw logs are in
`build/verification/`. The synthetic rsmf PDF and PNG are under
`build/rsmf_preflight/`. The fixed-budget experiment belongs to P08.
