# Git publication and dependency forks

## 1. Local starting point

The user authorizes a commit and push after every verified phase and an external
fork when an internal dependency change is necessary. Do not ask for repeated
phase approval. Authentication and client-enforced permissions still apply.

Inspect the actual checkout with read-only Git commands before selecting the
branch. Use an existing appropriate user feature branch or create
`feat/benchmark-platform-v1`. Do not reset to the historically inspected commit,
replace origin, push the default branch, or include unrelated dirty files.
Record the chosen remote and branch in STATUS. The existing repository may have
different branches or drafts from the research snapshot.

Only root runs branch/worktree/remote changes, integration, commit, and push.
Children return reviewed file changes and test evidence. If worktrees are used,
root alone integrates them; tests must prove they imported that worktree's code.

## 2. A phase publication transaction

1. Stop concurrent edits on the phase-owned paths. Review the diff and changes
   to dependencies, schemas, tests, and instructions.
2. Run that phase's gate. Record actual commands/exits, test counts, review
   result, and a content manifest of tested sources/configs. A HEAD SHA alone
   does not identify uncommitted code.
3. Stage explicit reviewed paths, including relevant docs and compact evidence.
   Review `git diff --cached`, `git diff --cached --check`, and the staged file
   list. Do not use blanket staging.
4. Commit with a message identifying the phase and behavior, for example
   `feat(benchmark): P02 prepare deterministic Stim experiment views`.
5. Push to the verified feature branch. Query the remote branch and verify its
   SHA equals the intended phase commit. Do not infer success from a local
   tracking ref or from an attempted command.
6. Update STATUS with the actual commit, remote branch, and observed remote SHA.
   Include this closure record in the next phase commit, or make a small
   status-only commit when stopping. Verify that closure push as well.

A commit cannot contain its own final hash without changing that hash. Do not
try to manufacture such a self-reference. The final handoff records the P08
experiment/publication commit and can be followed by a status-only commit;
report both revision roles if they differ. The experiment must name the code
revision actually executed, not just the latest documentation commit.

If the branch advanced remotely, fetch and inspect it. Integrate legitimate
changes with an appropriate merge/rebase on the feature branch and rerun
affected gates. Do not force-push or overwrite another contributor. If a push
is blocked, record the exact reason and local commit; do not mark PUBLISHED.
Safe work can continue, but dependent publication/final acceptance remains
pending until the required remote verification succeeds.

## 3. Fork only for required internal dependency changes

First verify that public native APIs and a local adapter cannot satisfy the
requirement. The inspected PyMatching and Relay APIs are intended to satisfy
v1; a fork is conditional, not an obligatory first step.

When necessary, root creates a fork in the authenticated user's namespace,
maintains an upstream reference in a separate dependency checkout, and records
upstream repository/base SHA, minimal patch rationale, license, native tests,
fork commit, and build/wheel hashes. Do not replace the main project's remote.
Never patch `site-packages` as the final dependency specification.

Publish and verify the fork commit before pinning the main environment to that
immutable SHA. If the source is public, treat published patch contents as
public. Preserve upstream attribution and avoid bundling unrelated changes.
Record the decision in DECISIONS and DEPENDENCIES. Re-run adapter and relevant
reproducibility gates after changing the pin. Do not downgrade the source pin
merely to avoid a required build or metadata API.

## 4. Publication contents

Use [ARTIFACT_POLICY.md](ARTIFACT_POLICY.md). Source, tests, configuration,
documentation, compact summaries, and modest final PDF/PNG belong in the phase
publication. Large raw Parquet runs, credentials, local paths containing
credentials, environment directories, and unbounded logs do not. Inspect the
staged content; do not change global Git identity or configure a new external
data service as an implicit step.
