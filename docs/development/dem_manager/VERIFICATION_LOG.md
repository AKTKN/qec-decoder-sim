# DEM manager verification

All phases use the named Conda environment. The shared prefix carries
historical native builds. A separate cloned prefix carries the official
wheels and is the deployment verification environment. Large outputs are in
`build/dem-manager-evidence/` at the workspace root.

## DM00 · 2026-12-04 JST

Baseline source `cf17aaa89325b271b71d936b2982d4ad294d4046` was identical
in the local main worktree, `origin/main` and the remote readback. The clean
tracked baseline and each pre-existing worktree were preserved. The feature
worktree starts at the same commit. See the [source audit](SOURCE_AUDIT.md)
for file digests, primary-source pins, and the upstream behavior probes.

| Verification | Result |
| --- | --- |
| `python -I src/qec_decoder_sim/benchmark/deployment.py check-native {runtime,relay,chromobius}` in the release clone | All three exited 0. Stim/Sinter 1.16.0, PyMatching 2.4.0, Relay 0.3.0, Chromobius 1.1.1. Official Relay binary SHA-256 `fa0c27b05cbe777764e0d87623f6dde8a44a1ea62313995e409c1b64b3e08453`. Stock Chromobius binary SHA-256 `b22d4ca6c19675f06cca08a84daf2c12f173d89bb430ca47a3cff237ef6c6500`. |
| `python -m pip check` in each environment | Both exited 0. |
| `python -m reproduction.common.references verify --role counts --role circuit` | Exit 0 using actual cached pinned circuit artifacts in the untouched checkout. |
| `python -m pytest tests -q -rs --tb=short`, untouched main with official native and ldpc/tqdm overlays | Exit 1. 565 passed, 7 failed, 24 skipped. The seven strict-plan checks assume published presets where the current operational YAMLs differ. Stock execution skips 23 tests that require the historical Chromobius API and one import-error test. |
| `python -m pytest tests/reproduction/test_dataset_plan.py -q -rs --tb=short`, disposable source archive and published sweep inputs | Exit 0. 8 passed. The isolated sweeps come from `720e39bf7b14db9baa572377cac06051c36460e5` with the active stock color adapter. |
| Historical original-prior native and analysis tests | Exit 0. 26 passed, including the 23 historical paths skipped with the stock installation and a real comparison to the stock binary. |
| `python scripts/dev/check_native.py` on the untouched checkout | Exit 1. With explicit source imports the script expects a VCS Relay requirement removed by the official wheel bootstrap. The active deployment checks and native tests above verify the installed builds. |
| Full-suite probe with historical natives on untouched main | Exit 1. 569 passed, 20 failed, 6 errors, 1 skipped. The shared historic native ABI is incompatible with the stock-only tests. The official wheel rerun classified the remaining seven failures above. |

[Baseline fixture digests](BASELINE_FIXTURES.json) include full model,
case, sample and point/store IDs, exact ordered H/O/prior digests for raw
and paper Relay, decoder descriptors and typed row digests. Official
fixtures include interrupted v1 surface (28 rows), interrupted v2 pinned
paper surface (9 rows), v3 surface (132 rows), v3 paper surface (21 rows),
and v3 stock color (34 rows). A separate historical capture contains the
same v1/v2 scenarios and v3 original-prior color (34 rows). The baseline
verifier reopened copies and resumed or extended all eight stores with two
CPUs, exercising a spawned worker and confirming complete saved prefixes
and unchanged IDs. Raw stores and initial manifests live under
`build/dem-manager-evidence/baseline/{official-fixtures,historical-fixtures}`.

The repo-root working directory selects the checkout when replaying
`scripts/dev/capture_dem_baseline.py`. Use `PYTHONPATH` with that checkout's
`src` first. The verifier used the retained official wheel overlay for the
official fixtures and the named Conda source builds for the historical
fixtures. The actual fixture capture code SHA-256 is
`7c14dbecb87fc50186be5c81d311f93bbf19b5c3ee068d83793941121df70eb2`.
The `resume` command takes a fresh output directory, the original baseline
directory via `--capture-directory`, and `--workers 2`.

The independent baseline review identified the serialized-view slot default,
fixed-run exact source transitions, release package-data checks, and
case-view reuse as implementation constraints. The research and verification
agents completed their read-only and ignored-output assignments.

The tracked fixture tool passed Ruff. Its reviewed copy rechecked all five
official fixtures on unchanged main and preserved the exact prefixes.

## DM01 · Standalone model

Starting revision `1388ecf3623d11a9654b64024673663f94046f26`. The
review snapshot in `dm01/core.json` contains matching before/after hashes
for the manager, core tests, and frozen legacy converter.

- `python -m pytest -q -rs --tb=short -p no:cacheprovider tests/dem_manager tests/benchmark/test_dem.py`
  exited 0 with 45 passes and zero failures or skips. This includes the
  verifier's 37 independent tests. They compare finite joint probability
  masses using rational arithmetic, independently compute parity products
  at high precision, replay correlated Stim error vectors, and check
  source ordering, sparse ownership, and endpoint scoring.
- The standalone blocked-import subprocess constructed a model with the
  benchmark and all decoder modules blocked. The official native Relay F64
  probe consumed the model's read-only H and priors and reproduced the
  nonzero test syndrome. Ruff and format checks passed. No pre-existing
  benchmark file changed in this phase.

For Gong BB144 at p=0.003 and 12 rounds, raw `none` matched the legacy
ordered CSR arrays and priors exactly. Conversion times and peak process RSS
are from independent, separate Python processes. Retained bytes include
sparse arrays, priors, lineage, map and manifest.

| View | D / K | Columns raw → merged | H/O nnz raw → merged | Retained bytes raw → merged | Build time raw / merged | Peak RSS raw / merged |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| XYZ | 1,728 / 12 | 69,912 → 67,752 | 399,960 / 130,535 → 391,320 / 128,095 | 3,848,708 → 3,776,047 | 0.841 / 0.936 s | 161.00 / 168.32 MiB |
| Z-only | 936 / 12 | 10,368 → 8,784 | 35,424 / 20,868 → 30,672 / 18,184 | 489,780 → 439,946 | 0.099 / 0.091 s | 92.02 / 92.25 MiB |

The merged hashes are
`38f9d4300ed64b33649d10900e7cb02fcb313ec5c5d2b3e7d29db8e70c449f5b`
(XYZ) and
`91eb790b62b671e944d86b6f7e054c921157c8da4774ee3230e77f8453770332`
(Z-only). Raw and merged manifests are in
`dm01-verify/frozen-bb144-*.json`. These measurements cover local conversion.

The read-only reviewer matched the frozen source digests, reran all 41 new
tests, and checked 64 independently generated decomposed models against
native Stim replay, including zero dimensions and pickled model ownership.
A second probe verified the smallest positive binary64 subnormal and the
nearest binary64 value below one. The review reported no blocking findings.

## DM02 · Historical conversion

Starting revision `6a2d43e4092cf0d92a67330300bbe69b0e8d66fa`.
`python -m pytest -q -rs --tb=short tests/benchmark/test_paper_relay.py tests/benchmark/test_relay_paper_artifacts.py tests/benchmark/test_relay_native.py`
exited 0 with 29 passes and zero skips, using the official Relay F64 wheel
and verified local copies of the pinned circuit caches. The benchmark
source tree is byte-identical to the preceding phase. The review's pinned
BeliefMatching AST probe tested strict and permissive conversion on 96
deterministically generated DEMs. All 146 successful conversions had
byte-equal CSC layout and ordered float64 priors, and all 46 strict
rejections matched the upstream error text.

A wheel built from the reviewed DM02 snapshot with
`python -I -m build --wheel --no-isolation` contained the license and source
inventory. Its SHA-256 is
`b31f434e024f3c64819dd1f6f349fc109457bdd7317f5193a1a6ed6a7339b75d`.
The packaged Apache license matches pinned SHA-256
`c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4`.
The extracted converter SHA-256 is
`6ecafad42ed70db4f24789c9e5d1f1947aa58ca04fb28dc184787b97cc139923`.
The separate paper Relay vendor inputs remain frozen.

The independently captured full manager, legacy DEM, native Relay and
paper artifact gate exited 0 with 84 passes and zero skips. Source digests
matched before and after, including the compatibility test at
`ce48e58cf4659e0bbcbb665f7d82624faee12b2f5864538efe6995d7137d43bf`.
The independent source oracle passed 30 exact six-field comparisons and six
strict error comparisons against pinned BeliefMatching. Against pinned
PriorTilt it matched four alias-free models and confirmed differences for
observable aliases and repeated targets within a component. Upstream source
files used by the oracle remain in ignored local evidence storage.

## DM03 · Benchmark preparation and identities

Starting revision `0432716f82f645185a83f3fc305b9e59ca16a121`.
The fixed-run baseline inventory contains 71 Python source hashes,
independently matched to the actual v1 run manifest and original Git tree.
The post-upgrade inventory is in the packaged
`legacy_dem_manager_sources.json` receipt. The continuation gate tests
refusal of unknown current source bytes and external-factory fingerprints.

From the feature worktree, `python scripts/dev/capture_dem_baseline.py resume
<fresh-output> --capture-directory <original-fixtures> --workers 2` exited
0 in both environments. The five official-wheel stores and three historical
stores reopened and continued using the originally recorded prefixes. Full
fixed run, dataset root, point/store, sample and case identities, descriptor
and ordered H/O/prior and row digests matched the captured originals. The
legacy source-built Relay, guarded paper Relay, PyMatching, stock
Chromobius and historical Chromobius paths were exercised.

The real pre-feature protocol-4 pickle
`3e8fb98098f2dece3cb43663f3927a4aae287c6ee8595ebcedc88b4ad12dd76c`
restored the old prepared view, requirements, decoder spec and case. All four
received the appropriate absent-field defaults and retained equality after
a new pickle round trip.

The independent review reproduced a package-fingerprint edge for
`qec_decoder_sim.benchmark.adapters.relay:create_relay` used as an external
adapter. The sample ID and raw model hash agreed, while the case ID changed
with the complete simulator package source inventory. The tracked
configurations use the registered built-in aliases. Separate external
packages retain their own fingerprint scope. Archived case artifacts remain
readable under their original IDs.

The independent matrix and regression gate exited 0 with 115 passes, zero
failures and zero skips. The first probe used an unsupported v2 surface
provider in the test fixture and failed that one case. The verified test now
uses the existing v2 superdense recipe. The root's final source-snapshot
replay of the matrix, dataset identity, transaction, reader and legacy
resume tests exited 0 with 65 passes. The separate legacy native/control
integration run exited 0 with 165 passes. The 12 resource and cluster
package checks passed.

The tests cover raw and decomposed inputs, two distinct factories sharing
one model, direct and YAML preparation, malformed descriptor rejection,
serialized plans, spawned sampling and model replay, a new case on the
existing physical prefix, manifest regeneration, forced artifact name
collisions, and registration retry. Frozen benchmark snapshot SHA-256
`78159c872082f7eda3ba130c3f9f096d1f5feb5b760a35527957eb9a06cbfda8`.

## DM04 · Native Relay and installed external client

Starting revision `32dd60b11bdc57ba2b8887c97293fbe7e018b61b`.
The reviewed benchmark source snapshot is
`b036d968a3a8c21cd0ab9d706086401ec7c2887e27f7dd114feee64d1c950314`.
The new adapter file SHA-256 is
`9f3fa638e6c25746289a47ff7b42a1f09bc131d4c474dc768f409f1237d7fed6`.
The original raw, paper, matching and Möbius adapters and DEM preparation
remain byte-identical to main.

- `python -m pytest -q -rs --tb=short tests/benchmark/test_relay_matrix_native.py tests/benchmark/test_relay_native.py tests/benchmark/test_paper_relay.py tests/benchmark/test_matrix_source_compat.py tests/benchmark/test_matrix_preparation.py`
  exited 0 with 50 passes and zero skips. The official Relay 0.3.0 wheel
  consumed both raw-none and exact merged models. Raw-none H/O/prior byte
  order, native settings, observable estimates, costs, iteration counts and
  convergence matched the ordinary adapter. Independent native detailed
  calls and selected-prior sums checked merged results, including an
  impossible nonzero syndrome and retained nonconverged corrections. The
  adapter rejected both endpoints before calling native construction.
- The independently installed simulator snapshot wheel SHA-256 was
  `c1d013adb758a3674a156cd5604937aa15ae897a7a2afe526f875629dcc689c4`.
  The separately installed example wheel SHA-256 was
  `42c8bf74893713783af255758f097926f8acda1506ded4eb04ead5eae5543a8b`.
  `python -I -m pip check` and `python -I -m qec_dem_matrix_example`
  exited 0 from an outside directory with `PYTHONPATH` unset.
- The outside-checkout wheel probe preflighted and committed 96 rows
  across three cases on 32 shared surface shots. The external factory and
  matrix Relay received the same immutable H/O/prior model, with shapes
  `(120, 1677)` and `(1, 1677)` and model hash
  `a967f196a50dd411ea11be65ede5cc2eccdfa508782b10ac135d96eef8538041`.
  The external case observed 27 nonzero syndromes and returned its
  all-zero correction with typed metadata. PyMatching consumed its
  separate decomposed artifact. The coordinator and separately spawned
  import probe loaded both packages from the isolated installation. The
  native benchmark worker receipt shows the installed simulator path.
- Installed CLI preflight, run and verify of `examples/dem_matrix_client/merged_bp.yaml`
  exited 0. The 64-shot BB72 Z-only comparison committed 192 rows. The
  independent source replay matched all legacy and explicit unmerged
  Relay predictions and prior costs and measured 2,592 → 2,232 columns
  after exact merging.

Detailed CLI commands for both examples are in the [usage guide](USAGE.md).

The independent native gate passed 59 tests with zero skips. The code
review additionally reran 11 focused tests and the installed 96-row
outside-checkout probe with a different spawned worker. It reported no
release-blocking findings.

## DM05 · Bounded pilots and dataset continuation

Executable revision `33ba1ac07e67cdf2de64456ba39e283473dd44ce`
with package tree `c9fc7ca825b048e67eedbb4b18f1d0cbe6996d5d`.
The 70-test dataset gate exited 0 with zero skips. It exercised execution
and independent stopping, task reordering/backpressure, pool failure and
retry, transactional registration, reader recount, writer locks, legacy
resume and compact runtime logging. No executable inputs changed during
the gate. Exact argv and digests are in `dm05/runtime-existing.json`.

All five official-wheel and three historical stores passed a second
legacy capture replay from fresh copies with two CPUs, after adding the
matrix-native built-in. Existing prefixes, ordered matrix digests and all
original identifiers matched their starting-main receipts. The watched
reports, generated circuit sources, reproduction inputs and reference
assets have no tracked changes from main. Pinned circuit and reference
count verification exited 0.

The matrix runtime test used a separate small surface fixture to witness
different stopping decisions. Raw Relay reached its 115-error threshold at
256 shots with 125 failure events. The merged case remained active with
105 events, resumed with precision alone enabled, and stopped after 512
shots with 206 events and relative Wilson half-width 0.105192 against the
0.12 target. Both cases retained exact row bytes and model/sample IDs
through an interruption, serial and spawned execution, task and microbatch
changes, and policy extension to the partial caps 259 and 517. The final
adaptive store coalesced its 776 rows into one segment without task logs.
The root matrix/legacy focused gate passed 34 tests. The separately
executed adaptive, scheduler, storage and logging gate passed 30. Neither
had failures or skips.

`PYTHONPATH="$PWD/src" python scripts/dev/audit_dem_manager_pilots.py --cpus 2 --output <fresh-output>`
ran with official Relay F64. All four points passed with a spawned worker,
one coalesced segment per point, and 312 committed decoder rows. Each
view compared legacy, explicit unmerged and exact joint-merged models on
the same physical shots. The source replay verified detector and
observable parity after mapping each original error vector through the
lineage. The independent Decimal product agreed with the
manager's original effective priors to a worst relative error of
`1.551e-16` across the eight views. Legacy and explicit unmerged output
rows agreed byte for byte on every point. A nonzero syndrome in each view
also checked the native selected correction and its original-prior score.

| Family at p=0.003 | Physical shots | XYZ columns, raw → merged | Z-only columns, raw → merged | Decoder rows | Measured point walltime |
| --- | ---: | ---: | ---: | ---: | ---: |
| Surface d=5, 5 rounds | 16 | 1,677 → 1,677 | 301 → 301 | 96 | 2.62 s |
| Superdense d=3, 3 rounds | 16 | 358 → 358 | 70 → 70 | 96 | 1.73 s |
| Gong BB72, 6 rounds | 16 | 16,164 → 16,164 | 2,592 → 2,232 | 96 | 6.43 s |
| Gong BB144, 12 rounds | 4 | 69,912 → 67,752 | 10,368 → 8,784 | 24 | 36.45 s |

The [pilot inventory](PILOT_INVENTORY.json) holds dimensions, ordered
array and model hashes, source and merged group sizes, detector alias
counts, actual output counts, and measured worker/point resource use.
The heaviest point, BB144, observed peak worker and process-tree RSS of
264,474,624 and 510,701,568 bytes respectively. The raw run directories
are ignored. The first surface-only harness reached native decode and
then failed in the direct oracle because JSON had converted a native
interval tuple to a list. The frozen harness restores that parameter's
native type. All four points passed the final replay.

The independent reviewer re-executed the adaptive test and cross-audited
all four pilot stores against a separately reconstructed occurrence parser
and Decimal parity products. The tracked inventory SHA-256 is
`6570fbb725ad3b280fe69e9fc6a60f58785c2bf172270f4c23eaa7784fb89304`.
The separate one-CPU surface replay also exited 0 with 96 verified rows.
The README and usage guide examples passed their installed-wheel checks.

## DM06 · Release and deployment verification

Frozen release input `10f90d62e3e3b74f0376a5bb81d21d0d7fe26199`,
package source tree `c9fc7ca825b048e67eedbb4b18f1d0cbe6996d5d`.
The [test evidence index](TEST_EVIDENCE.md) connects all 45 mandatory
scenarios with their tests and receipts.

| Installed verification | Result |
| --- | --- |
| `bash scripts/cluster/bootstrap.sh --offline` and `--verify-only` in the isolated named Conda clone | Both exited 0. The wheel built from the Git archive, installed 224 package files, passed `pip check`, and matched the deployment receipt and all official native binary hashes. The shared environment retained its historical builds and receipt. |
| Wheel ZIP, installed file manifest and notices | Release SHA-256 `6a6e06f1dde6a4801dd06f87300475cb8bb34e089458a6d726418a0bbb56b244`. All 224 installed package files matched Git and wheel RECORD. The manager Apache license and source inventory, the exact fixed-run source receipt and the original paper notices were present. The mandatory package dependencies include no decoder package. |
| Installed decoder-free probe, outside checkout with `PYTHONPATH` unset | Exit 0. The manager and legacy utility constructed matrices with decoder and benchmark imports blocked. |
| Separate external-client wheel and spawned run from outside the checkout | Exit 0. Example wheel SHA-256 `abec55fff270ce468f257d7b5128ea9d7c4680e84d49d4e7e3d829705e44ae44`. The installed example and native Relay cases consumed the same prepared model. A spawned worker committed and verified 96 rows across native Relay, external matrix, and PyMatching cases. Both package imports resolved to the installed paths. |
| `python -I scripts/dev/check_benchmark_wheel.py --wheel <release-wheel> --fixture <fixture>` | All three exited 0, with `surface` 64 rows, `relay-color` 64 rows, and `cluster-native` 160 rows. Coordinator and spawned workers imported from isolated wheel installations outside the checkout. |
| `bash scripts/cluster/cluster_run_simulation.sh` with a local PBS nodefile and fake `qstat` | Both exited 0 and passed installed `qec-benchmark verify`. The matrix surface configuration committed 48 rows and the stock color configuration 16 rows, each with a spawned worker. This was local native execution under simulated scheduler inputs. |
| Ruff and source readback | Ruff passed on new packages, scripts, tests and affected benchmark modules. In the legacy utility file Ruff reported the same 21 unrelated pre-existing import and typing diagnostics as main. `git diff --check cf17aaa` and the cluster Bash syntax checks passed. |

The deployment reviewer independently checked the installed archive and
receipt, verified them again from outside the checkout, and recounted the
two simulated PBS stores using the installed reader. The scientific review
reopened all eight legacy fixtures and their feature replays, compared 25
case records and row prefixes, and verified the unchanged scientific
sources and inputs against stable main.

### Complete source suites

All commands used `python -m pytest tests -q -rs --tb=short -p no:cacheprovider`
in `qec-decoder-sim`, with the selected checkout's `src` and verified
official native and legacy ldpc/tqdm overlays. The historical subset used the
original-prior Chromobius native module and compared against verified stock
Chromobius where required.

| Input and gate | Results |
| --- | --- |
| Unmodified feature checkout at the frozen revision, operational YAMLs | Exit 1. **651 passed, 7 failed, 24 skipped**. All seven failing test IDs and error messages match untouched main. They are strict published-reference coverage/recipe checks on operational tuned inputs. There are 86 additional passing tests and zero new errors or failures. All 390 sampled input hashes matched before and after. |
| Disposable source archive, with three published sweep YAMLs from `720e39bf7b14db9baa572377cac06051c36460e5` and the active stock color alias | Exit 0. **658 passed, 24 skipped, zero failures**. All 363 sampled inputs matched before and after. The initial archive command used the base interpreter in the shell test subprocess, yielding one shell error and 657 passes. Putting the named Conda environment first on PATH fixed the subprocess and the full rerun passed. |
| Historical original-prior native and analysis subset | Exit 0. **26 passed, zero failures or skips**. It covers the 23 stock-run skips that require the historical native API and supporting native and analysis checks. |

The one remaining skip exercises the missing-Chromobius import path
when Chromobius is absent. Both full runs reported the existing legacy
bit-flip warning about single-round circuit generation. The untouched
checkout and published-archive results are both recorded because they
use different experiment inputs. No tracked reproduction YAMLs were
changed. The failure comparison receipt is
`dm06-verify/regression-comparison.json`, SHA-256
`b3aae24980ca2edfc8787bfe6c579539b907d2e9dfd605898b54020f2ffdd649`.
The corrected full-suite receipt is `dm06/full-published-final.json`.

## DM07 · Feature publication

Independent ancestry review verified all seven prior published phases
at `b3140bebf51c597bd14d656836aa20c61a7f38d1`. The feature has no merge
commits and descends from `cf17aaa89325b271b71d936b2982d4ad294d4046`.
The remote main ref advanced independently during release verification
to `cef9e90f4814ac140cf65ab1e05831d4aaced449`. The workstream publishes
only the feature ref and retains the audited ancestry. The starting
configuration and verification comparisons in this ledger refer to the
recorded starting main.

The executable, packaging, README, example, runtime pins, and reproduction
inputs match the verified wheel revision. The final publication readback
compares the remote feature tip with the local HEAD and records its full
SHA separately from this commit's content.

## Merge into main

The verified merge is `c8a57dc1ea92c037e73bc77ae07ce691e09a4868`.
Its parents are the editable-reproduction main tip
`d13771c857ef9f894a7c4e37e87c409b86ffb055` and the DEM manager feature tip
`7c07d4ece88798472121dac7e597e8b689581e52`. The merge retained the
editable YAML and planner behavior, the DEM manager's required package
resources and the existing native decoder implementations.

| Gate | Result |
| --- | --- |
| `conda run --no-capture-output -n qec-decoder-sim python -m pytest tests -q -rs --tb=short -p no:cacheprovider` with merged source imports and the official native and legacy ldpc/tqdm overlays | Exit 0. **660 passed, 24 skipped, zero failures** on the tracked merged reproduction configurations. The 283 source, test and packaging hashes matched before and after. The existing bit-flip warning was reported. |
| Historical native and analysis tests in the original-prior environment | Exit 0. **26 passed**, including the 23 historical checks skipped with the stock binary. The remaining full-suite skip requires Chromobius to be absent. |
| `python -m reproduction.common.references verify --role counts --role circuit` and `python -m reproduction.common.plan` | Both exited 0. Reproduction inputs and PBS scripts matched the first parent. |
| Fixed-run continuation from both parents | Interrupted Surface runs from pre-merge main and the feature each retained seven committed rows per case, full original run and case IDs, decoder descriptors, and ordered model artifacts. Each resumed through spawn to 32 rows per case. |
| `bash scripts/cluster/bootstrap.sh --offline` and `--verify-only` in a separate named Conda clone | Both exited 0, including `pip check`. The merged wheel SHA-256 is `0662ef170328a67d55ac7300551fffa433b88fcd240a3a22825395fad898c90c`. Verification matched 224 installed package files and the official native binary receipt. |
| Installed matrix client and v3 continuation outside the checkout, with `PYTHONPATH` unset | A spawned fresh run verified 96 rows. The merged installation extended the feature's stored dataset from 96 to 123 rows while preserving the original prefix bytes, full case and sample IDs and model artifacts. |
| Local simulated PBS launcher with a stub `qstat` and nodefile | Native runs and reader verification passed for 48 matrix surface rows and 16 stock-color rows. |

The exact fixed-run source snapshot digests are
`e64d73d499c855bb83cb279b452657af83caca1f5a70097281509bb69c076c01`
for pre-merge main,
`b036d968a3a8c21cd0ab9d706086401ec7c2887e27f7dd114feee64d1c950314`
for the feature and
`fda8792d43421bc3a4a3ec310e5661bc386b800e93f508d28e6cbc1536ea6a6f`
for the merge. The local evidence directory is `build/dem-manager-main-evidence/`.
The early fixed-run probe needed a spawn-safe entry point. The first
installed continuation probe also assumed that the runtime receipt kept
only one worker import origin. The successful reruns account for both
spawn entry points and historical worker origins.
