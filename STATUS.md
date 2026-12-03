# Development status

The [PBS and paper reproduction status](docs/development/cluster_reproduction/STATUS.md)
tracks R00–R06.

The separate [code-family extension status](docs/development/code_family_extension/STATUS.md)
tracks E00–E07. The surface benchmark acceptance is recorded below.

## Current state

| Field | Value |
| --- | --- |
| State | ACCEPTED |
| Current phase | P08 |
| Repository / worktree | `AKTKN/qec-decoder-sim`, primary worktree |
| Base HEAD / branch | `cea5670142301cf832a17da05586929034068dd0`, `feat/benchmark-platform-v1` |
| Publication remote / branch | `origin`, `feat/benchmark-platform-v1` |
| Conda environment | `qec-decoder-sim`, Python 3.12.16 and pinned native wheels installed |
| Codex IDE / runtime / delegation | VS Code extension 26.1117.41037, bundled app server 0.171.0-alpha.13, flat and nested delegation verified |
| Last verified source identity | P08 content manifest in [verification ledger](docs/development/VERIFICATION_LOG.md) |
| Last published phase SHA | P08 `7c9f8c83f0d6de55332c55650cfd10b266f760e7` |
| Active run / immutable science revision | `results/surface_memory_z_smoke`, run ID `ebcd6708607f8a23c8480b819c652ab3c0f729faa62b4336775a16cec73b76eb`, revision `6ecf31ba42ccc15a081518e6b0f8f09a9f978b73`, coordinator PID 58624 exited 0 |
| User acceptance | User explicitly approved the published figure on 2026-12-03 JST |

## Accepted result

The accepted P08 result includes the published
[PDF](reports/surface_memory_z_smoke/logical_error_per_round.pdf),
[PNG](reports/surface_memory_z_smoke/logical_error_per_round.png), and
[fixed-run report](reports/surface_memory_z_smoke/README.md). The completed run
reads from durable generation 2.

## Phase ledger

| Phase | Implementation / gate | Review | Commit | Remote verification |
| --- | --- | --- | --- | --- |
| P00 | PUBLISHED | Independent review completed | `9ab9af927bdd94604ead5c9e263753bd6171557e` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P01 | PUBLISHED | Independent review completed | `385e2d138397ae6bfb681152898ac67aa55cc017` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P02 | PUBLISHED | Independent review completed | `e6c8d5a6a6128e85d11858989b13d10aa5cc1992` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P03 | PUBLISHED | Independent review completed | `b45118a8f59277df53ad878a548b4a51abf9a93d` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P04 | PUBLISHED | Independent review completed | `2b73f3924cc5c1e701deb975d27bf00437cbc8e4` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P05 | PUBLISHED | Independent review completed | `235d16f60836b5e26b56ed21c0de24a192e01570` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P06 | PUBLISHED | Independent review completed | `5600462f8421183989a4c1d807039c5a1bc8fe2c` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P07 | PUBLISHED | Independent review completed | `6ecf31ba42ccc15a081518e6b0f8f09a9f978b73` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P08 | PUBLISHED | Independent review completed | `7c9f8c83f0d6de55332c55650cfd10b266f760e7` | Same SHA observed on `origin/feat/benchmark-platform-v1` |

## Active delegation and ownership

| Task ID | Agent / parent | Writable paths | Dependency | State / evidence |
| --- | --- | --- | --- | --- |
| P04 | PUBLISHED | Independent review completed | `2b73f3924cc5c1e701deb975d27bf00437cbc8e4` | Same SHA observed on `origin/feat/benchmark-platform-v1` |
| P05-W | Worker implementer / root | runtime/workers.py and worker tests | P04 | Verified; writer closed |
| P05-RC | Resource implementer / root | runtime/resources.py, tuning.py and tests | P04 | Verified; writer closed |
| P06-C | Codec implementer / root | storage/codec.py and codec tests | P05 | Seven codec tests passed; writer closed |
| P02-P | Provider implementer / root | prepare.py, providers/, dem.py and provider tests | P01 | 42 tests passed; writer closed |
| P02-S | Root | sampling.py and sampling tests | P01 | 46-test combined gate passed |
| P03-PM | PyMatching implementer / root | adapters/pymatching.py and native tests | P01 | 7 native tests passed; writer closed |
| P03-REL | Relay implementer / root | adapters/relay.py and native tests | P01 and DEM interface | 8 native tests passed; writer closed |
| P01-C | Config implementer / root | benchmark/config.py and test_config.py | Design and YAML template | 35 tests passed; writer closed |
| P01-M | Contracts implementer / root | benchmark/models.py and test_models.py | Design | 16 tests passed; writer closed |
| P03-RS | Native researcher / root | Read-only | P00 pins | Pinned native API probes passed |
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


## Fixed-run handoff

The run at `results/surface_memory_z_smoke/` produced 120,000 unique valid
physical shots, 480,000 decoder rows and 48 complete cases. The independent
audit verified all shot IDs and shared truth, native spot corrections, exact
intervals, figure coordinates and the rendered PNG. Raw Parquet and artifacts
remain available locally. The [run inventory](reports/surface_memory_z_smoke/run_inventory.json)
identifies the durable generation and segment checksums.

The source execution revision is `6ecf31ba42ccc15a081518e6b0f8f09a9f978b73`.
The P08 report commit is `7c9f8c83f0d6de55332c55650cfd10b266f760e7`,
observed on `origin/feat/benchmark-platform-v1` before this status closure.
The benchmark suite passed 169 tests with no skips. The first-party legacy
suite has five remaining BPLSD failures because optional `ldpc` is absent.
