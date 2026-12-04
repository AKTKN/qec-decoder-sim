# Design decisions

This ledger records agreed requirements and future concrete decisions. The
initial entries are specifications, not evidence of implemented behavior.

| ID | Decision | Reason / verification owner |
| --- | --- | --- |
| D001 | Core prepares circuits/DEMs, samples, runs workers, stores/returns typed metadata; decoder-specific analysis stays external | Python API and external installed-wheel example, P07 |
| D002 | Rotated Stim Z memory; d=5/7/9, rounds=d, four p values; four noise knobs all p | Full resolved recipe and artifacts, P02 |
| D003 | Share full raw DEM samples across four decoder/mode arms | Paired IDs/truth and projected inputs, P02/P04/P08 |
| D004 | Two common scientific fields; extra decoder metadata is typed/namespaced | Contract/schema tests, P01/P03 |
| D005 | Prior LLR sum uses PM pre-correlation merged graph edges or Relay DEM mechanisms; static descriptor identifies the domain | Explicit user decision; same-correction validation, P03 |
| D006 | Native PyMatching correlation and direct Relay detailed API | Native integration; conditional external fork only for demonstrated internal gaps, P03 |
| D007 | Fixed 256-shot sampling blocks, versioned seeding; adaptive tasks and native microbatches are separate | Invariance under worker/task changes and resume, P02/P05/P06 |
| D008 | CPU budget is public; resource, batching, storage tuning defaults to auto | Bounded bytes and scientific-output invariance, P05/P06 |
| D009 | Single manifest commit coordinator; typed segments, bounded writer, transactional resume/compaction | Fault injection and duplicate tests, P06 |
| D010 | Legacy entry points retained; optional imports separated; catalog repo deferred | Legacy regression and packaging tests, P01/P07 |
| D011 | Conda name qec-decoder-sim; exact decoder/source targets in requirements | Local build/install/import evidence, P00 |
| D012 | P00–P08 have explicit gates and phase commit/push; parent alone publishes | Git evidence and remote readback |
| D013 | Final 10,000 valid shots per point; 120,000 physical inputs / 480,000 results / 48 rows | Fixed-budget smoke, P08 |
| D014 | Effective per-round parity transform; two-sided 95% Clopper–Pearson interval; zero failures shown as upper limits on log plot | Independent metric and figure tests, P07/P08 |
| D015 | Four panels: rows decoder, columns xyz/z_only; three distance curves per panel; actual rsmf PDF + PNG and caption | Render and visual review, P08 |
| D016 | End at AWAITING_USER_REVIEW; only user can accept | Final handoff |

For a later change append: date, affected decision/phase, observed evidence,
choice, alternatives relevant to that issue, compatibility effect, required
revalidation, and author. Implementation details can be chosen autonomously
within these contracts. Do not silently reduce the scientific experiment or
replace required metadata/plotting to make a gate pass.

## P07 integration decisions · 2026-12-03 JST

- **D017.** The release schema supports reproducible detector replay from the
  saved raw DEM and sampling identity. It rejects `save_detectors: true` with
  a configuration error. The v1 fixed budget and full truth and decoder rows
  are retained. Cross-environment detector trace storage remains a separate
  storage feature. The fixed run audits every stored truth bit against native
  Stim replay in the pinned environment.
- **D018.** Both PyMatching arms use the strict decomposed Stim DEM. The Z-view
  raw DEM is also graphlike, but the P02 probe showed that decomposing it can
  change merged edge probabilities. Each arm persists the exact DEM and edge
  graph used to score its correction.

## BeamSearch package ownership · 2026-12-04 JST

- **D019.** An independently supplied BeamSearch package owns the native
  implementation and build. The `beamsearch_matrix` adapter uses the reviewed
  native contract v1 and retains its case identity. The original upstream
  binding relied on allocator configuration to compensate for an uninitialized
  counter. Retire `beamsearch_upstream_matrix` with that workaround. Its cases
  resume in their original simulator and decoder environment. Migration to
  `beamsearch_matrix` requires preparing a new case. The audited registry
  digest and fixed-run source snapshot track the removal for protocol-1
  continuation. Verify registry discovery, native BeamSearch agreement, and
  historical continuation with the archived fixtures.

## Allocation-aware IPC budgeting · 2026-12-04 JST

- **D020.** Select the largest feasible worker pool before reserving the
  nominal one-eighth memory budget for results. Guarantee one full-roster
  task per useful worker slot in auto mode at the minimum configured task
  size. Cap normal auto tasks by the share of the total reservation for
  each target slot. Report queue-limited concurrency when an explicit
  cap admits fewer tasks than the pool can run. Keep result ownership
  charged through ordered delivery and give the writer owned copies of
  split decision atoms. Validate legacy and prepared-lock continuation
  with identical science and the existing checkpoint policy.

## Public Tesseract native configuration · 2026-12-05 JST

- **D021.** Keep shared-matrix original-prior scoring and add a raw DEM
  adapter with the compiled native retained-prior score. Bind each case to
  its installed implementation, exact input DEM and realized ordered
  detector permutations. Verify the compilation at worker startup. Reuse
  Tesseract's ensemble call and keep its FPU effects in a dedicated process.
- **D022.** Budget a single live native search per child and charge retained
  orders and search arenas per instance. Use allocation-aware worker
  admission and a separate address-space budget for unknown memory growth.
  The operational budget preserves the requested scientific settings.
  [Usage and compatibility](extended_decoders/tesseract.md)

## Public BeamSearch in-place build · 2026-12-05 JST

- **D023.** Add `beamsearch_stock_matrix` for an independently built public
  binding. Authenticate the actual wrapper, extension and helper files
  through the selected interpreter. Checkout and path witnesses belong to
  installation provenance. The case depends on the loaded bytes and effective
  configuration. Keep the historical instrumented and retired routes distinct.
- **D024.** Run the public binding in one supervised child per worker and case.
  Reuse its native instance for positive initial iterations and construct a
  fresh one for each shot at zero initial iterations. Score the returned
  correction and bind only the independent syndrome-consistency role. Reserve
  each child address-space ceiling in the existing allocation-aware planner.
  [Native audit and verification](extended_decoders/beamsearch-stock-verification.md)
