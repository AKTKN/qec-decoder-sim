# Root controller and delegated implementation prompts

The root agent runs this sequence autonomously. Each phase contains ready-to-delegate task instructions, not a new prompt the user must send. The root freezes interfaces before dependent parallel work, assigns exact file ownership and writes the ledger. Names below are suggested ownership boundaries; inspect actual modules first. Tests and documentation may be assigned to separate agents with disjoint paths. No more than three simultaneous delegated agents including descendants, at most two levels below root. Reuse existing Codex roles. Root alone changes shared Git and Conda. No unrelated refactor or new dependency unless justified. A phase passes only after real tests and independent review; fix and retest, commit/push reviewed paths, verify remote SHA, update status, proceed to the next phase. A genuine blocker is reported with evidence; do not fake a pass or repeatedly request confirmation.

## D00 — Baseline, architecture and implementation plan

Researcher prompt D00-A: Inspect the current Git graph, root instructions, relevant source and existing accepted records. Audit config/sample identity, point preparation, worker scheduling, coordinator, reader, analysis, PBS deployment and all tests that assert old output names. Identify exact reusable interfaces, constraints and dependency order. Do not edit source. Return source paths, line references, migration risks and a proposed bounded ownership map.

Verifier prompt D00-V: Independently inspect the baseline and derive test oracles for stopping, point/case identity, crash transactions and reference matching. Identify regressions to protect, including legacy fixed budgets and old output readers. Read all new contracts. Return tests/evidence recommendations without editing shared implementation.

Root: verify clean task-owned checkout; create branch from actual main; preserve dirty unrelated changes. Import docs, add workstream link to AGENTS.md, initialize STATUS.md, DECISIONS.md, VERIFICATION_LOG.md. Confirm actual agent capabilities and environment/import/native pins. Run baseline tests including required native paths, classify existing failures or conditional skips. Confirm previous accepted reports are untouched. Freeze canonical data/identity and policy API and the exact versioning/legacy strategy; record deviations from proposed interfaces before implementation.

Gate D00: baseline recorded with revision, actual test exit/result, environment, ownership plan, frozen interfaces and migration decisions. Publish documentation/initial workstream commit. Do not treat old 433-pass record as a new run.

## D01 — Config, identities and point-store initialization

Implementer prompt D01-A: Implement schema-v3 validation, typed DatasetSpec/policy/selection interfaces, resolved point sweep including safe rounds multiplier and reference-artifact resolution. Preserve old config behavior. Own config/parser modules and config tests assigned by root. No runtime execution changes. Verify equivalent p representations, selection intersection, strict invalid input rejection and exact provider mappings.

Implementer prompt D01-B: Implement dataset identity records, 12-hex display paths, canonical hashes, root/store initialization and immutable physical/sample metadata contract. Own dataset identity/repository modules and their tests. Work against D00 interface freeze; do not modify config or coordinator without root handoff. Verify collision rejection, safe paths, race-safe initialization, independent stores, path/selection/budget invariance and full identity differences.

Reviewer prompt D01-R: Review identity inputs, native compatibility, canonicalization, path collisions, user alias ambiguity, root/store lock boundaries, and legacy safety. Check real tests and distinguish a hash prefix from a scientific key. Look for entire-sweep/budget/source-revision coupling.

Gate D01: schema-v3 examples parse, all existing config tests still pass, 12-character names and full identity collision guards tested, compatible subset and policy changes resolve to identical scientific keys. No runtime behavior is claimed until D02/D03.

## D02 — Statistics, incremental transaction and compact logging

Implementer prompt D02-A: Implement independent Wilson/count/stopping primitives in statistics modules. Include union counts and per-observable counts, exact bounds/null handling, policy evaluation and stable stop reason. Own statistics and numerical tests. Do not alter native adapter outputs.

Implementer prompt D02-B: Extend the coordinator and persistence format for case registration, contiguous accepted coverage, incremental count/policy state and atomic commits. Preserve legacy store support and lock/checksum/compaction guarantees. Own storage modules, fault-injection tests and checkpoint validation. Use D01 identity and D02-A count interface. Make normal new-format resume and summary independent of full row recount; provide explicit recount.

Implementer prompt D02-C: Implement compact logging sink/observations and bounded debug retention, aggregate runtime state, update legacy integration as coordinated by root. Own runtime logging/observations modules and logging tests; root owns overlapping api.py changes. Preserve internal scheduling measurements and resource limits.

Root integrates dependencies; if count or transaction interfaces are not frozen, run sequentially rather than allow conflicting assumptions. Reviewer/independent verifier checks exactly-once counts, stale summaries, crash recovery, no task files/logging overhead and unchanged historical readers. Gate D02: numerical oracle tests, synthetic transactional fault injection before/after commit, legacy read tests, and logging mode tests pass; default output contract verified.

## D03 — Adaptive execution and continuation

Implementer prompt D03-A: Adapt `runtime/workers.py` and related execution planning to independent per-case stopping, bounded ordered admission and dynamic active ranges. Preserve existing process pool, adaptive task/microbatch tuning, full DEM sampling, common prefixes and native invariance. Own scheduler/runtime modules assigned by root. Demonstrate no O(max_shots) materialization, no reorder deadlock, and correct speculative discard/retries.

Root/integrator: implement dataset orchestration and point-store lifecycle using the D01/D02 contracts. Connect existing preparation, worker executor, storage registration and incremental counts. Keep one pool per point, prepare selected points only, preserve prior case data when adding a decoder or changing policy. Own shared api.py and serial.py modifications. Keep legacy API dispatch unchanged; no duplicated Monte Carlo engine.

Verifier prompt D03-V: Use deterministic mock decoders and independently computed expected shot prefixes to test exact stop positions across serial/spawn, 1-shot/large tasks, out-of-order completion, different case rates, final nonaligned caps, interrupted resume, policy extension and extra case registration. Stress a delayed early task and small memory budgets. Check Parquet rows and counters, not only status labels. Test same-input pinned native decoding in the new path.

Gate D03: deterministic accepted prefixes under unchanged policy, hard caps, bounded reorder/speculation, verified no-op/resume/extension and new case registration; actual small native runs and all relevant worker/storage regressions pass. Counts are committed atomically with data. No full-run data scans in ordinary new-format summary/resume path.

## D04 — Public dataset reader, querying, CLI and PBS

Implementer prompt D04-A: Implement `open_dataset`, typed summary, filtered lazy batch/shot access, explicit integrity recount and optional summary export. Own dataset reader and tests. Discover manifests, respect locks, validate full IDs and generations, support distinct variants without implicit pooling; no name parsing. Exercise reader across disjoint concurrent stores, busy/corrupt cases and different schemas.

Implementer prompt D04-B: Implement CLI schema dispatch, selection/override flags and `summarize`/`verify` commands (or documented equivalent), PBS env translation and preflight. Own CLI, launcher and dedicated tests; root approves package/config changes. Preserve installed-wheel checks, exact directives, thread caps and safe argv. Use fake-PBS tests, not actual submissions.

Documenter prompt D04-D: Update public API examples and user workflow based on real implemented signatures. Draft commands for one config, d/p subset, cap extension, dataset reading, counts-only analysis and cluster install; verify commands against actual CLI help and code. No untested claims.

Gate D04: local CLI and API integration tests, selector validation, independent point writers and same-store lock refusal, no-op completion, actual `preflight` and fake-PBS installed execution pass. Docs and tests use real signatures. Package import from outside checkout works.

## D05 — Reproduction migration and analysis

Researcher/verifier prompt D05-R: Independently audit original reference rows and pinned recipe matching from R00–R06 records and actual CSV/asset manifests. Confirm 15 surface, 117 full color (12 original primary), 10 BB144 targets, count semantics, scientific preprocessing, d=3 qualifications and Sinter transform. No requirement to match reference shot counts. Return exact oracle and known limitations.

Implementer prompt D05-A: Add the three canonical sweep YAMLs, remove per-point budget generation from the primary workflow, retain legacy fixtures/history, use existing asset manifests. Own reproduction config/plan files and tests. Maintain output ignore rules. All canonical points compile or validate; no production run. Preserve distinct standard BB72 pilot.

Implementer prompt D05-B: Update family/common analyzers to use dataset summary and strict reference science matching, actual N and k, Wilson default, portable count exports, rsmf figures, missing/ambiguous/incomplete reporting. Own analysis modules and tests. Remove exact source-N constraint from every active analysis path. Verify valid unequal-N cases, no accidental pooling, correct transforms, explicit partial status and source data unchanged.

Gate D05: complete canonical reference mapping, unequal-budget comparisons accepted with strict science matching, old reference data and accepted reports preserved, actual counts-only and redraw tests, no fixed-publication-shot constraint. All generated outputs ignored. Full production sweeps remain unexecuted.

## D06 — Integrated validation and installed-wheel pilots

Root freezes executable inputs on the feature branch and builds/installs the wheel using the existing cluster bootstrap/verification workflow. Verify pip check, package resources, native pins, external client import and spawn from outside checkout. Run full applicable first-party tests and required native tests; record actual skips and reasons. Run bounded real pilots from the installed package for all three paper families and standard BB72. Use separate ignored pilot datasets/configs, not production outputs. Select high-p/small points and small caps (e.g. 256–2048 shots; justified smaller if native cost is high); use a deterministic synthetic fixture for exact adaptive cases, and at least one real adaptive early stop with a sufficiently attainable error/precision threshold. Do not require rare errors. Exercise a fixed-cap path, an actual prefix extension and an interrupted/resumed installed run. Test a single sweep vs disjoint subset invocation equivalence, same-point additional case, actual two-process independent-store concurrency, and busy rejection. Verify no per-task JSONL under default logging. Capture accepted counts and compact metrics.

Verifier prompt D06-V: Independently inspect committed artifacts, exact row coverage, policy states, counts and native/source identity, including recount from Parquet for small pilots. Check full IDs and 12-character hash-derived paths, no duplicate data and source-count independence. Verify resource/storage/logging behavior with synthetic stress and actual pilots. Test installed-wheel access, not merely source imports.

Reviewer prompt D06-R: Independently review scientific behavior (sampling, stopping, mismatch, cost, source preprocessing, CI interpretation, transforms), concurrency/transaction safety, API compatibility and release input identity. Examine actual evidence, not only summary statements. Flag any blocking flaw and exact fix/test.

Documenter prompt D06-D: Generate the three family reference-comparison count exports and actual rsmf PDF+PNG figures using pilot data. Inspect visual rendering, compare plotted coordinates/counts with source CSV and simulation tables, label pilot/partial scope and CI/stop method. No synthetic or reference-only figure presented as new simulation evidence. Record commands, artifacts and actual results.

Gate D06: required full tests/native tests and all bounded installed-wheel pilot gates pass, actual figures and portable counts verified. If a native dependency or renderer is missing, diagnose and repair or report an explicit blocker; no invented test result. No cluster execution implied by a fake-PBS test.

## D07 — Publication and handover

Root integrates final review fixes, reruns affected verification and checks source hashes, wheel receipt and revision consistency. Update root README, AGENTS workstream link, workstream STATUS/VERIFICATION_LOG and current cluster handoff (do not overwrite historical P08/E07/R06 records). Verify gitignore, absence of secrets/large generated outputs, documented branch/SHA, config names, flags, commands and links. Publish final reviewed feature branch with normal push and remote readback. Do not merge/push main or submit PBS jobs without separate user authorization.

Final report must include branch and exact SHA, implementation changes, new layout/API, tested CLI/PBS selectors and extension, full tests/native/installed-wheel results, actual local pilot N/k/CI/stop reasons and artifacts, compact logging and storage observations, source/reference coverage and limitations. Provide exact safe clone/worktree update/bootstrap commands, `qsub` examples for d=5 and d=19 sharing one dataset, continuation with larger cap, summary/recount and counts-only/redraw commands. Record policy/default decisions and any remaining blockers. End `READY_FOR_CLUSTER_PILOT` if no actual cluster evidence; full production reproduction and user acceptance remain separate. No claim of scientific reproduction based solely on local pilots.
