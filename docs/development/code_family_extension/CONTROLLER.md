# Autonomous implementation controller

## Controller loop

The root agent owns the complete outcome. For each phase: inspect prerequisites and current state, assign disjoint tasks, integrate completed work, run the required tests on the integrated tree, obtain independent review, fix material findings, record evidence, commit and push, verify the remote SHA, then advance. A plan or a child agent's success claim is not a phase gate.

Use existing Codex roles/configuration and actual tool support. Keep at most the available shared concurrency budget; the existing repository recommends no more than three spawned agents, including grandchildren. A child may delegate a disjoint part of its work when supported, but the parent remains accountable for integration and final verification.

## Task handoff format

Each assignment contains: task ID; parent phase; exact writable paths; read-only dependencies; scientific/API contract; tests; expected output/evidence; delegation budget; and forbidden concurrent ownership. Tell the root when a dependency is missing instead of inventing a compatible API locally.

Keep central contracts under one owner until their phase is merged. Once E01 is fixed, color and BB provider implementation can run concurrently. The native fork task can also proceed independently after its input/cost contract is fixed. Do not assign simultaneous edits to `config.py`, `models.py`, `prepare.py`, a lockfile, `STATUS.md`, or the same test module.

Recommended division is: provider/source researcher, bounded implementer, native adapter implementer, verifier/reviewer, and documentation/evidence role. These are task responsibilities, not a requirement to create more agents than the client supports.

## Repository and environment

Only the root changes branches/worktrees/remotes, stages files, commits/pushes, forks repositories, or installs shared dependencies. Reuse the Conda environment `qec-decoder-sim`. Dependency installations and builds are sequential; stop workers before changing native packages. Check import origins for each test worktree.

Inspect the local completed branch rather than assuming `main` is current. Base the extension branch on the actual accepted implementation, normally `feat/benchmark-code-families`. If it already exists, inspect it rather than replacing it. Preserve unrelated modifications and untracked research outputs; do not use `git add -A`, `git reset --hard`, `git clean`, or force-push as workflow shortcuts.

Keep existing P08 acceptance and figures intact. Add the extension status and a top-level pointer. The current user request authorizes this new scope; it does not remove the old surface regression invariants.

## Evidence and publication

Before each final gate, stop relevant writers and record the integrated source identity. Use the existing logged-command helper where suitable. Record actual command, environment/import origins, exit code, pass/fail/skip totals, and output/evidence paths. A test rerun caused by incomplete review materialization is a preparation issue; do not label it a repository defect.

A gate requiring native decoding must run against actual installed pinned libraries, including the Chromobius fork. A skipped or mocked native test is not a pass. Test fixes that materially change the implementation invalidate the corresponding earlier result. Reverify affected behavior without rerunning unrelated expensive experiments unnecessarily.

Stage only reviewed phase-owned files. Commit with a message describing the behavior change, then push the dedicated branch and compare local HEAD with the remote branch SHA. Record publication in the next status update without creating an endless commit/status cycle. A dependency fork is published and pinned before the parent repository claims its phase is reproducible. Follow the existing repository Git workflow when it provides an equivalent evidence method.

Commit/push and necessary forks have already been authorized. Do not ask for repeated permission. If authentication or an actual approval control prevents publication, preserve completed local work and record the exact blocked action/reason. Continue independent work when possible; do not claim a push or bypass the control.

## Long-running smoke

Run only from a verified immutable scientific revision. Record command, PID/process identity, run directory, run/science/sample identities, expected case/shot counts, and checkpoint generation before monitoring. Retain bounded output/logging; do not poll full large result directories repeatedly.

Use the implementation's retry/resume protocol to continue missing case/shot coverage. An interrupted session does not imply the process stopped, and ending an agent turn does not guarantee background work continues. Inspect the actual process and durable manifest before resubmitting. Never draw replacement shots merely because a worker failed.

Automatic tuning can change task size, native microbatch, queue/buffer budgets, and compaction scheduling. It cannot change p, rounds, code size, decoder precision/iterations/stopping settings, representation, or the 10,000-shot target. Slow BB cases remain the specified experiment; communicate progress and checkpoint them.

## Completion

After E07, provide actual files and evidence, including both PDF/PNG figures and rerun commands. Set `AWAITING_USER_REVIEW`. The parent checks rendering and numerical consistency, while the user's subsequent explicit approval is the acceptance event. Do not reuse the old surface approval as approval of the new figures.
