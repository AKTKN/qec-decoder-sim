# Handoff verification and future implementation evidence

## Handoff audit performed on 2026-12-03

The following evidence was produced while preparing this handoff. It is separate from future E00–E07 implementation evidence.

| Evidence | Actual result | Scope |
| --- | --- | --- |
| Current branch/source | `feat/benchmark-platform-v1` at `b0f320f88f2dba060e27310f99a74b4f08729544` | Retrieved branch/commit/status and 50 exact source/test/example files |
| Existing surface report | Report records 120,000 physical shots, 480,000 rows, 48 cases; P08 accepted | Read remote counts, validation, provenance and inventory; raw local Parquet was not available here |
| Published summary recalculation |48 unique cases; all endpoint rates,95% CP limits and parity-transformed values agree | Independent CSV-level check;19 zero-failure cases and14 Relay nonconverged results; no raw-shot replay claim |
| Selected current-source tests |121 passed, 0 failed, 0 skipped; one external pytest-plugin deprecation warning; exit0 |10 selected benchmark test modules, including native PyMatching; not the entire reported169-test native suite |
| Color generator/projection/native audit |16 physical points,32 view cases,32 shots per point;1,024 weighted/unweighted arm comparisons; eight analytic weight fixtures | Stim 1.16 + pinned generator + isolated Chromobius 1.1.1 wheel; no production fork or10,000-shot smoke |
| Color legacy comparison |16/16 selected circuit and full raw-DEM hashes matched | Old vendored generator vs pinned source; inspect actual local drift before refactoring |
| BB generator audit |16 raw-DEM cases and six same-measurement projection cases passed; exit0 | BB72/144, all p values, r=1,2,d; no native Relay execution in this audit |
| BB current legacy source | Current builder byte-identical to the executed old builder | Confirms existing time-coordinate bug; current lazy HGP imports separately verified as fixed |
| Independent design review |No blocking contradiction; four precision comments fixed | Observable-preserving normalization, exact fork base, FetchContent identity and physical-corner fixtures |

The source/test review snapshot is pinned by `evidence/current/SNAPSHOT.json`. The remotely fetched YAML fixture was retrieved from the same commit. The first test attempt used an incomplete snapshot without that YAML and failed on fixture loading; after retrieving it, the identical selected test set passed. This was a review-materialization issue, not a source-code fix or an omitted failing test.

## Actual selected-test command

Working directory: `/workspace/scratch/edeec637ed68/runtime-extension-review`.

```bash
PYTHONPATH=/workspace/scratch/edeec637ed68/runtime-extension-review/src \
  /workspace/scratch/edeec637ed68/qec-decoder-sim/.venv/bin/python -m pytest \
  tests/benchmark/test_models.py \
  tests/benchmark/test_config.py \
  tests/benchmark/test_dem.py \
  tests/benchmark/test_stim_surface.py \
  tests/benchmark/test_sampling.py \
  tests/benchmark/test_statistics.py \
  tests/benchmark/test_adapters.py \
  tests/benchmark/test_pymatching_native.py \
  tests/benchmark/test_resources.py \
  tests/benchmark/test_tuning.py -q --tb=short
```

Actual result: `121 passed, 1 warning in 4.26s`, process exit0. The output is retained in `evidence/current/current_core_tests.log`. The interpreter had Python3.12, Stim 1.16.0 and PyMatching 2.4.0. Its remaining dependency versions differ from the user's Conda runtime; the local controller must run the required integrated/native suite in that actual environment.

The remote report's169-test claim is retained as reported historical evidence. This handoff does not claim to have rerun native Relay, Arrow/Parquet, actual figure rendering, or the full accepted surface simulation in the review environment.

## Future phase record

Append a record for each integrated gate with phase, source tree/commit identity, environment and native pins, command, timestamps, exit code, test counts/skips, evidence paths/checksums, independent review outcome, any post-test edits/reverification, commit SHA, and verified remote SHA. Record long-run process/run/checkpoint identities separately.

Only actual local execution may populate completed implementation or smoke entries. Keep predicted counts in the specification, not in a completed-results record.

## E00 local baseline · 2026-12-03 JST

Local and remote accepted surface HEAD both resolved to
`b0f320f88f2dba060e27310f99a74b4f08729544`. The new
`feat/code-family-extension` branch starts there. Unrelated local changes
were outside staging. Flat delegation ran three independent source tasks.

- `python -m pytest tests/benchmark -q -rs --tb=short` in the named Conda
  environment with `PYTHONPATH="$PWD/src"` exited 0 with 169 passes and no
  skips. Source/command evidence is `build/verification/E00-baseline.json`.
- The local rsmf 0.2.1, Matplotlib 3.11.2 and pdftocairo preflight exited 0.
  The fresh PDF and PNG are under `build/extension/e00/`.
- The existing Conda environment has Stim 1.16.0, PyMatching 2.4.0 and the
  pinned Relay module. It did not contain Chromobius at E00. G++ and CMake
  3.22.1 are available. The current upstream release is 1.1.1. GitHub API
  confirmed push permission for the existing user fork `AKTKN/chromobius`.
- Independent local color probe matched all 16 legacy circuits and strict
  full DEMs to the pinned generator. Evidence
  `build/extension/color/local_legacy_comparison.json` SHA-256
  `47d3d35b15118a0a9e90cf50839c2256f88e88c1f5ab96bfff5ca2442659e684`.
- Independent local Gong probe reproduced all 16 strict raw cases, six
  shared-record projections, K=12, the required physical schedule and
  the legacy time-coordinate defect. Evidence
  `build/extension/bb/probe_results.json` SHA-256
  `d5156cee07dce9ebb41e9530fd6faf28c3169925553d322b1929cf3dec41e91a`.

E00 publication readback matched `91814ec13d44c04beaa9da25c6b62043a5fd6740`
on `origin/feat/code-family-extension`.

## E01 independent circuit and decoder contracts · 2026-12-03 JST

`python -m pytest tests/benchmark -q -rs --tb=short` under
`qec-decoder-sim` with checkout `PYTHONPATH` exited 0 with 180 passes and
zero skips. The unchanged `build/verification/E01-verified.json` source
manifest digest is
`d9354bd4194e4b30d6ff1cf9adcb45d46e4712a6ba5b97a74dd1b0e2bc3f2abb`.
Ruff and the staged diff check passed.

Version 1 retains its accepted physical identity and artifact bytes. The
reader opened the accepted local run. Version 2 resolves family sweeps to
immutable points, with decoder requirements per requested view and a
separate analysis identity. The independent native Relay test prepared a
strict hypergraph with a retained logical-only term and 12 observables,
without constructing its unavailable decomposition. Both view choices
produced the same canonical sample identity. Independent review added
preflight checks for mismatched logical counts and claimed color coordinates,
and made strict DEM extraction and the recorded repeat policy explicit.

E01 publication readback matched `5c9298b66252124dd53c9386cca190f0b81868db`.

## E02 pinned superdense provider · 2026-12-03 JST

`python -m pytest tests/benchmark/test_superdense_color.py -q -rs --tb=short`
with checkout `PYTHONPATH` in `qec-decoder-sim` exited 0. All 23 tests
passed with no skips. Unchanged tested-source manifest SHA-256
`75311753ba5ece4251d689118249a99349fc37902e3b6bb91496143e44fb2574`
is recorded in `build/verification/E02-gate.json`. Targeted Ruff passed.

The private generator includes the 24-file dependency closure of the pinned
superdense recipe. Its Apache license and source manifest are package data.
Independent review checked all upstream Git blob hashes, local vendored
hashes, and the exact Apache license. The gate checked all 16 circuits,
strict full/Z-only DEMs, common measurement replay, declared basis/color
labels, repeated body counts, and noiseless circuits. The wrong X-only view
retains an undetectable logical term whose source is traced with Stim.
A native decomposition error at distance 5 is retained when requested.

E02 publication readback matched `0145bc0e95ecfce050c849aeae2e1bf7ac6fccbb`.

## E03 pinned Gong BB provider · 2026-12-03 JST

`python -m pytest tests/benchmark/test_gong_bb.py -q -rs --tb=short`
with checkout `PYTHONPATH` in `qec-decoder-sim` exited 0 with 29 passes
and zero skips. The unchanged `build/verification/E03-gate.json` source
manifest SHA-256 is
`b1be41e233280d4a78652902410c07475629b5a9728471f02258a19ab68d215a`.
Targeted Ruff passed. Root reviewed the diff and the pinned circuit and
algebra digest oracles after the implementer closed writes.

The 36 independent normalized circuit hashes match the pinned source's
physical operations, detector measurement targets and 12 ordered logical
observables. Strict raw DEMs succeeded for all 16 construction/view/p
points, including the full hypergraphs with unavailable decomposition.
Shared Stim replay validates the Z projection at r=1,2,d for both codes.
Repeated-loop structure, renamed absolute times, raw marginal probabilities,
ranks, nominal distances and dormant logical-only variables are covered.
The Gong MIT notice is shipped as provider package data. The legacy IBM
builder changed annotation time only.

The E00 bounded native Relay probe on BB144, with unchanged default F64
accuracy settings, averaged 0.6941 s/shot at p=.003 and 0.2190 s/shot at
p=.002 for the full view on the measured core. These are pilot timings,
not the acceptance experiment.

E03 publication readback matched `3285788ff5aa9b8c7001764dcff829242d2a1324`.

## E04 native Chromobius and Relay verification · 2026-12-03 JST

The native fork is based on the exact 1.1.1 release. Push readback matched
`1332b24387d3fca0fe9788201594ed6b0ae65345` on
`AKTKN/chromobius:feat/original-mobius-prior`. The committed native change
retains the original merged double weights from the embedded intermediate
graph and scores the same selected edges used by the existing lift.
Root independently reviewed the construction, endpoint normalization, and
single decode path. The fork adds a diagnostic same-invocation witness.

The first wheel selected system Python 3.10 in CMake. Its import preflight
failed. The corrected Release build explicitly selected the Conda Python
3.12 interpreter and produced only the expected CPython 3.12 module. The
actual installed binary matched the prior isolated verification build
byte for byte. Build, install, source and dependency hashes are documented
in [CHROMOBIUS_BUILD.md](CHROMOBIUS_BUILD.md), with local logs
`build/verification/E04-chromobius-build-python312.log` and
`build/verification/E04-chromobius-install-py312.json`.

`python -m pytest tests/benchmark/test_chromobius_native.py
tests/benchmark/test_relay_families.py
build/extension/chromobius-fork/src/chromobius/pybind/original_prior_pybind_test.py
-q -rs --tb=short` ran in `qec-decoder-sim` from the checkout, with
`CHROMOBIUS_STOCK_PATH` identifying the separately unpacked official
CPython 3.12 wheel. Exit 0, 35 passed, zero skips. The unchanged
`E04-gate.json` test-source digest is
`908b047c34d2d774af9d085dd9b760accbaf1bd668c927c38bcf17939d2c2bd0`.
Targeted Ruff passed.

The 16 color physical points and both views matched 1,024 official stock
native predictions. The original costs agreed with independent probability
aggregation and selected-edge witnesses, including corner and parallel
edges, plus byte-padding/layout fixtures. Direct native Relay comparisons
matched costs, logical predictions, iterations and convergence for color,
BB72 and BB144 samples. The prior-cost adapter rejected the stock
quantized-only interface.

E04 publication readback matched `ef3d5b04eba5013247354369f4f76746568422d8`.

## E05 public runtime and wheel verification · 2026-12-03 JST

`python -m pytest tests/benchmark -q -rs --tb=short` in the named Conda
environment exited 0 with 259 passes and zero skips. The checkout supplied
the source package and `CHROMOBIUS_STOCK_PATH` pointed to the official
separately unpacked build. The unchanged `build/verification/E05-gate.json`
source manifest SHA-256 was
`f3a010e151d61245b93ed86cd8463da644e708c41bf5148042b3e2054ea5820f`.
Targeted Ruff and the staged diff check passed.

The K=12 tests compare both views of native Relay through serial, spawned
and resumed execution, including coalesced Parquet, Arrow slicing, physical
shot identity and additive per-observable counts. Tests also check native
binary provenance mismatch on resume. Independent source review found no
blocking issue with the weight-model identity, per-observable accumulation,
native provenance invalidation or isolated wheel verification.

The built project wheel SHA-256 was
`b8c7f37884d5331bab088104ae10528b38f05f56ab0b9f63af51025d9164f1c4`.
`python scripts/dev/check_benchmark_wheel.py --wheel
build/extension/E05-wheel-dist/qec_decoder_sim-0.1.0-py3-none-any.whl
--fixture relay-color` and the same command with `--fixture surface`
both exited 0. Each separate wheel client and spawned worker imported
the installed distributions from outside the checkout with `PYTHONPATH`
unset. Both fixtures committed 64 rows. The color fixture also matched
corrected predictions, truth, original prior cost, iteration counts and
convergence from standalone native Relay on each replayed input. The
larger source example matched 1,024 rows at distances 3 and 5. Local logs
are `build/verification/E05-wheel-*.log` and
`build/extension/wheel/source-color-result.log`.

E05 publication readback matched `bafa827be4f189206c05bd2139293f3741c08db9`.

## E06 scientific freeze and real pilots · 2026-12-03 JST

`python -m pytest tests/benchmark -q -rs --tb=short` in `qec-decoder-sim`
with the checkout and separate stock Chromobius comparison build exited
0 with 270 passes and zero skips. The unchanged tested-source manifest
digest in `build/verification/E06-gate.json` is
`42f29a2f790c64b11de6f76dfcd75d6d2018272a4b0b88b0c48c685d10bc4dc3`.
The focused family and accepted surface figure tests passed 17/17, with
the real rsmf, LaTeX and Poppler executables. Targeted Ruff, both runner
syntax checks and the staged diff check passed.

Both `bash examples/<family>/run.sh build/extension/E06-pilots/<family>.yaml`
commands exited 0. Each CLI pilot used 17 shots at four points, yielding
68 unique physical shots and 136 decoder rows across eight cases. The
report validation replayed all shared full-DEM truth, observed five color
and eight BB zero-error cases, and exported all 96 BB per-observable
endpoints. `python build/extension/E06-pilots/render_pilots.py` exited 0.
Both pilot PDFs rendered at 200 dpi, and both counts-only PNG redraws
were byte-identical to the run-based PNG. Two readers inspected the
pilots and verified the labels, intervals and zero markers. The full
CLI examples use the fixed presets under `examples/`. The E05 standalone
Relay-on-color proof covers the bounded composition alongside these
family-specific pilots. Local command evidence is in
`build/verification/E06-*-pilot.json` and `E06-pilot-render.json`.

Independent review expanded the actual YAMLs to all 24 physical points
and 48 cases, checked both views, the valid shot budget, rounds, code
sizes and all Relay defaults, and compared the analysis calculations to
independent Beta quantiles and formulas across the two metrics. The
source and native versions used at this gate are frozen for E07.
