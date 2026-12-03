# qec-decoder-sim development instructions

## Objective and authoritative documents

The current workstream is PBS deployment and paper reproduction (R00–R06).
Follow the [workstream addendum](docs/development/cluster_reproduction/AGENTS_ADDENDUM.md)
and [phase gates](docs/development/cluster_reproduction/PHASES.md). Track its
state in [cluster reproduction status](docs/development/cluster_reproduction/STATUS.md)
and preserve the accepted P08 and E07 results.

The accepted surface benchmark remains the P00–P08 baseline. The current
E00–E07 objective extends it with superdense color and Gong BB Z memory.
Follow the [extension controller](docs/development/code_family_extension/CONTROLLER.md),
[phase gates](docs/development/code_family_extension/PHASES.md), and
[extension addendum](docs/development/code_family_extension/AGENTS_ADDENDUM.md).
Keep extension status in
`docs/development/code_family_extension/STATUS.md` and preserve P08 acceptance.
Use the extension decisions ledger for changes to this scope.

Build the metadata-aware decoder benchmark platform described in
`docs/architecture/benchmark_platform_v1_design.md`. The current task includes
implementation, meaningful tests for each new module, phase-by-phase Git
publication, the fixed 10,000-shot experiment, and an actual `rsmf` figure.
Existing local drafts are unverified inputs, not completed functionality.

The design and development documents may be written in Japanese. Use English
for implementation, build work, tests, verification logs and new handoffs.

Read `STATUS.md`, `docs/development/CONTROLLER.md`,
`docs/development/PHASES.md`, and the relevant parts of
`docs/development/TEST_MATRIX.md` before editing. Read
`docs/development/SMOKE_AND_FIGURE.md` before implementing statistics or plots.
The latest explicit user instruction takes precedence. Record a resolved design
change in `docs/development/DECISIONS.md`; do not silently weaken acceptance.

## Autonomous controller

The root agent owns planning, integration, environment changes, shared status,
phase gates, and publication. Continue to the next phase when its prerequisites
and verification gates pass. Do not stop merely to request a per-phase prompt
or repeat approval already given for commit, push, or a necessary dependency
fork. Use the controller loop, not a static plan without execution.

Use subagents for independent research, bounded implementation, verification,
and review. Give every task an ownership ID, writable paths, dependencies,
acceptance criteria, evidence requirements, and a delegation budget. Do not
permit concurrent writers on the same path. A child may delegate a disjoint
subset of its ownership to a grandchild only within the root's shared budget;
it stops editing that subset until handback. Workflow depth is at most two
below root. Do not simulate delegation that the runtime cannot perform.

Start with at most three simultaneous spawned agents, including grandchildren.
Actual runtime limits take precedence. Use flat delegation or serial execution
when nested/custom-agent support is unavailable; record the limitation. Only
the root may mutate Git branches/worktrees/remotes, commit, push, create forks,
or install/build dependencies in the shared environment. Role instructions
are behavior rules, not separate OS sandboxes.

## Repository and environment

Inspect the actual checkout, instructions, dirty files, and remote before
modification. Preserve unrelated user changes. Do not use `git add -A`,
`git reset --hard`, `git clean`, force-push, or global configuration changes as
shortcuts. Stage only reviewed task-owned paths. Use a dedicated feature branch
and the verified repository remote. Do not push to the default branch.

Use the Conda environment named exactly `qec-decoder-sim`; follow
`docs/development/ENVIRONMENT.md`. Do not mutate base, install with `--user`,
delete an existing environment, or install concurrently from multiple agents.
Use `conda run --no-capture-output -n qec-decoder-sim ...` when activation is
uncertain. Check import origins when testing worktrees. An installed-wheel
external-client test must run outside the source tree without `PYTHONPATH`.

Keep legacy entry points usable while the new benchmark namespace develops.
Audit eager optional imports and packaging; do not solve import failures by
installing every legacy dependency. The separate decoder/circuit catalog,
multi-node execution, GPU execution, and code families beyond surface,
superdense color, and Gong BB are outside the current scope.

## Scientific invariants

The following invariants describe the accepted surface benchmark. For color
and BB, apply the source-specific rules in the extension addendum and audits.

- Stim `surface_code:rotated_memory_z`, distances 5/7/9, rounds = distance,
  p = 0.0008/0.001/0.002/0.003, and all four specified Stim noise knobs = p.
- Sample the strict full raw DEM; share each physical shot across PyMatching
  and Relay-BP in `xyz` and `z_only`. Preserve logical-only error mechanisms.
  Do not infer detector type from a nonexistent fourth coordinate.
- Decoder input never includes the actual logical observable. Common output
  fields are `estimated_obs_value: bool[B,K]` and
  `correction_weight: float64[B]`; other scientific output is typed,
  namespaced decoder metadata. Relay requires iteration count and convergence.
- Cost is the selected correction's original prior LLR sum. PyMatching uses
  pre-correlation merged graph edges; Relay uses DEM mechanisms. Record the
  reference model and compute observable and cost from the same correction.
- Native defaults/iterations/precision are scientific parameters. Resource
  tuning may change execution batching, never decoder accuracy settings.
- Fixed versioned sampling blocks and seeds preserve sample identity under
  task resizing, worker changes, completion reordering, retries, and resume.
- Bounded bytes, backpressure, one commit coordinator, typed columnar output,
  and segment coalescing are requirements. Do not create one file per task or
  shot. Node-local scratch is not a durable checkpoint.
- Final smoke: 10,000 valid shot IDs per physical point, 120,000 unique valid
  physical shots, 480,000 decoder rows, and 48 aggregate cases. Keep the fixed
  budget, including zero-failure points and unconverged Relay shots.

## Tests, evidence, and completion

Write meaningful module tests and native integration tests. Mandatory native
tests cannot be counted as passed when skipped or replaced by mocks. Stop
writers before final phase verification; record tested code identity, actual
commands, exit codes, pass/fail/skip counts, and review findings. Reverify
affected behavior after subsequent edits.

Commit and push each verified phase; check the remote branch SHA before marking
it published. Follow `docs/development/GIT_WORKFLOW.md`. Respect actual client
permissions and authentication; do not disable controls to achieve autonomy.
When blocked, complete safe independent work and record the concrete cause,
evidence, and smallest required user action.

Update `STATUS.md` after each meaningful integration, gate, or blocker and
before ending a session. A new session must resume from that state. Session
shutdown is not background execution. Do not claim unexecuted commands,
unobserved tests, a remote push, or an unrendered plot succeeded.

After P08, provide the PDF, rendered PNG, caption, counts, provenance, revision,
and rerun commands. Set `AWAITING_USER_REVIEW`. Only an explicit subsequent user
approval may set `ACCEPTED`; visual inspection by an agent is not user approval.
Apply the same acceptance rule separately to the E07 figures and reports.
