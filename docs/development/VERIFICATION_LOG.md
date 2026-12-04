# Verification ledger

## P00 bootstrap · 2026-12-03 JST

The root controller ran the commands from the repository root on Linux x86-64
(Ubuntu 22.04 under WSL2). The original local `main` was
`c9a79569a439a69e760fc20b99247cd08e2686a5`. Remote readback and fetch found
`origin/main` at its direct child `cea5670142301cf832a17da05586929034068dd0`.
`feat/benchmark-platform-v1` starts at that fetched revision. The user work
listed in [STATUS.md](../../STATUS.md) was preserved. Production source and
packaging configuration matched the feature branch base.

### Environment and build

| Actual command or operation | Exit | Result |
| --- | ---: | --- |
| `conda env list --json` | 0 | The requested environment was absent |
| `conda env create --file environment.yml` | 0 | Created `qec-decoder-sim` with 192 conda-forge packages |
| `MATURIN_PEP517_ARGS=--locked conda run --no-capture-output -n qec-decoder-sim python -m pip install -v --report build/verification/P00-benchmark-pip-report.json -r requirements/benchmark-baseline.txt` | 1 | Inherited Rustup 1.89.0 was below Relay's Rust 1.92 minimum |
| Same requirements install inside `conda run` with `PATH="$CONDA_PREFIX/bin:$PATH"` prepended in a child Bash | 0 | Conda Rust and Cargo 1.100.1, system GCC 11.4.0, Maturin 1.16.0 and Cargo `--locked` built Relay from the pinned source |
| `conda run --no-capture-output -n qec-decoder-sim python -m pip install -v --report build/verification/P00-editable-pip-report.json -c requirements/benchmark-baseline.txt -e .` | 0 | Installed the legacy package and six transitive pip additions. Generated changes to tracked egg-info were restored from the pre-install snapshot |
| `conda run --no-capture-output -n qec-decoder-sim python -m pip check` | 0 | No broken requirements |
| `conda list -n qec-decoder-sim --explicit --sha256`, `conda run --no-capture-output -n qec-decoder-sim python -m pip freeze` | 0, 0 | Captured both resolutions. Conda packages were identical before and after the pip installs |

Executed CPython 3.12.16 from the named environment. Native and analysis
packages resolved to that environment's `lib/python3.12/site-packages`.
The editable package resolved to this checkout's `src/qec_decoder_sim/__init__.py`
with `PYTHONPATH` unset. Verified Stim and Sinter 1.16.0, PyMatching 2.4.0,
Relay-BP 0.3.0, rsmf 0.2.1, Matplotlib 3.11.2, NumPy 2.5.5, SciPy 1.18.1,
and PyArrow 26.0.1. The installed Relay extension and VCS metadata resolve
to `trmue/relay@5eb5b8fc61b2169066962ef90e4a6826024b5565`. The wheel built in
this run was `relay_bp-0.3.0-cp312-cp312-linux_x86_64.whl`, SHA-256
`7e0218096358f1292ab66ccba1866d8f30eee81bd91b6103a7845fbb1fdaf274`.

The tracked [Conda lock](../../requirements/locks/conda-linux-64.explicit.txt)
has SHA-256 `b2f7741956f2a2ecaf3705ba4f55b84b07460e4e0dec75a0f7d626bc7b954304`.
The tracked [pip lock](../../requirements/locks/pip-linux-64.txt) has SHA-256
`7cdf36d5cc29c0b10d9d2254573fc4ace6c18309e43b57cf76ca912f93750566`.

### Verification

Python verification ran via `conda run --no-capture-output -n qec-decoder-sim`.
The pytest baseline used `PYTHONPATH="$PWD/src"`. The evidence runner recorded
actual argv, cwd, durations, exit codes, and before/after file SHA-256 manifests
under `build/verification/`.

| Check | Exit | Actual result |
| --- | ---: | --- |
| `env -u PYTHONPATH python scripts/dev/check_native.py` | 0 | Stim sampling, PyMatching correlated batch and boundary-edge decoding, Relay F64 scalar and batch detailed outputs passed |
| `python -m pytest tests/development -q -rs` | 0 | 8 passed, 0 failed, 0 skipped |
| `python -m pytest tests -q -rs --tb=short` | 1 | 27 passed, 38 failed, 0 skipped. The eager HGP `quits` import caused 37 failures and the optional `ldpc` BPLSD path caused one |
| `python -m pytest tests src/qec_decoder_sim/circuits/from_chromobius -q -rs --continue-on-collection-errors --tb=short` | 1 | 27 passed, 38 failed, 488 errors, 0 skipped. The vendored suite added 487 setup errors caused by eager `quits` imports and one collection error for optional `chromobius` |
| `python build/verification/P00-render.py` using the [documented rsmf recipe](ENVIRONMENT.md#3-tex-と-rsmf-の実描画確認), then `pdftocairo -png -singlefile -r 200` | 0 | Actual PGF PDF and a 1232 × 708 PNG. Root and independent reviewer checked readable axes, legend, and LaTeX math |
| `python build/verification/P00-validate-docs.py` | 0 | Parsed project TOML, five roles and two YAML files. Validated relative document links, ignore rules and both prompts |
| `conda run --no-capture-output -n qec-decoder-sim ruff check scripts/dev tests/development` | 0 | Passed after sorting the new probe's imports. The Conda Ruff package installs the executable, so invoke `ruff` directly |
| Bundled `codex app-server --strict-config --print-startup-config` and JSON-RPC `config/read` | 0 | VS Code extension 26.1117.41037, app server 0.171.0-alpha.13. Confirmed project layer active with `enabled=true` and a spawned-agent limit of three |

The baseline failures are recorded for P01 and P07. P00 requires the measured
baseline and native environment preflight. It has no mandatory native skips.
TeX Live 2022 and Poppler 22.02.0 produced these local synthetic preflights.

| Local file under `build/rsmf_preflight/` | SHA-256 |
| --- | --- |
| `rsmf_preflight.pdf` | `c5e448a9ca3928eb1765125283ec1e419ddfaef66bc4560f948624a6529c44d4` |
| `rsmf_preflight.png` | `6f698947cbd4c6b63f429a0c97300690a1f7caac86cf7d267855f787d4670d37` |

Independent review checked the bootstrap sources, evidence runner, ownership
boundaries, dependency provenance, settings and figure. Flat roles and a
read-only grandchild were exercised. After fixing the probe's import order,
the root reran the native check and the broad pytest baseline. The latter
reproduced the results above. Neither run had missing or changed source hashes.

The following SHA-256 digests identify the `source_manifest_before` arrays in
the logged JSON evidence, encoded as compact JSON in file order.

| Evidence record | Manifest SHA-256 |
| --- | --- |
| `P00-native-final.json` | `0bb70398ec12d362c92894f390616c9ee45502c7814e81b6d32fc7d7743b2069` |
| `P00-test-baseline-final.json` | `a717b6d0a5eef9f56891d8666ff783601f66b0ff21b9be9aed69a69ecdc08cc9` |
| `P00-helper-tests.json` | `fe8ade0cf2c23ad9620225e0e3dd9b4cedad73bde5182da8675ae7f998647121` |
| `P00-rsmf.json` | `d1b7720c90be0c7bd5287387db741268cff471a49bfab6381fec645f578bc39a` |

### Publication

Root reviewed all 34 staged paths against the installer and P00 ownership.
`git diff --cached --check` exited 0. `git push --set-upstream origin
feat/benchmark-platform-v1:refs/heads/feat/benchmark-platform-v1` exited 0.
`git ls-remote --exit-code origin refs/heads/feat/benchmark-platform-v1` exited
0 and returned `9ab9af927bdd94604ead5c9e263753bd6171557e`, equal to the P00
commit. The status closure moves the checkout to `READY_FOR_IMPLEMENTATION`.

### Evidence format for subsequent phases

Append one concise record per completed gate or material failure. Keep full
logs in `build/verification/` and distinguish historical probes from local
results.

## Record template

```text
Phase / task:
Timestamp / runtime:
Repository / branch / baseline HEAD:
Tested content manifest or source digest:
Conda environment / Python / import origin:
Actual command(s) and cwd:
Exit code(s):
Tests: passed / failed / skipped; mandatory skip details:
Native versions / fork commits where relevant:
Measured memory / I/O / runtime where required:
Review owner and findings:
Resolved findings / remaining limitations:
Artifacts and hashes:
Phase commit:
Remote / branch / verified SHA:
Next action:
```

For P08 also record coverage of all 48 cases, each `shot_id=0..9999`, the
120,000 unique physical input identities, 480,000 result rows, paired truth
checks, raw errors/nonconvergence counts, interval/transform validation,
figure-to-data comparison, rendered visual review, and `AWAITING_USER_REVIEW`.

## P01 contracts, configuration and packaging · 2026-12-03 JST

P01 started at `02ca496cf1ecec2068239702fefd762b52a887bc` on the
feature branch. All checks ran from the repository root in
`qec-decoder-sim`, under CPython 3.12.16. Source tests used
`PYTHONPATH="$PWD/src"` and the packaging subprocesses asserted the import
origin. The independent reviewer and two implementers used local tools and
the pinned environment.

| Command in the named environment | Exit | Result |
| --- | ---: | --- |
| `python -m pytest tests/benchmark/test_models.py tests/benchmark/test_config.py tests/benchmark/test_packaging.py -q -rs --tb=short` | 0 | 55 passed, 0 failed, 0 skipped |
| `ruff check src/qec_decoder_sim/benchmark tests/benchmark` | 0 | All checks passed |
| `python -m build --no-isolation --wheel --outdir "$PWD/build/P01-wheel" build/P01-wheel-src` | 0 | Built from a copy of the checked source to isolate setuptools-generated legacy metadata. ZIP inspection confirmed all benchmark modules among the wheel's 145 files. |
| `python -m pytest tests/test_extended_memory_experiment.py tests/test_noise_gate_decomposition.py -q -rs` | 1 | 52 passed, 5 failed, 0 skipped. The remaining failures exercise the optional `ldpc` BPLSD decoder. |
| `python -m pip check` and `python scripts/dev/check_native.py` | 0, 0 | No broken requirements. Pinned Stim, PyMatching and Relay probes passed. |

The test gate started at 19:33:46 JST and took 1.37 seconds. The SHA-256
of the compact tested-file manifest in `P01-verified.json` is
`1cff2ba6565e5752eebb4ce77f784126d8fb0247c5ae480eec14462adaefae77`.
The legacy run started at 19:30:18 JST and took 6.90 seconds. Its manifest
digest is `461fa82108558c1cd80fc60da95355ba86b90fffc70e5658d627e2cc05197cf3`.
Both manifests remained unchanged with no missing files. The wheel SHA-256 is
`8e815a1a392d22f943085c25d2a1371a0494869731ac7f683f33b4a7e2036eb8`.

Independent review reproduced Relay's overflowing gamma distribution range and
zero-initial-iteration convergence corner case. The parser rejects those
settings. The model contracts also validate descriptive metadata and fixed
sampling block ranges. Legacy HGP and vendored topological dependencies load
at the relevant operation. Core import and unrelated legacy command imports
passed with optional dependencies explicitly blocked. The installed-wheel
external client is part of P07.

## P02 Stim provider, DEM and fixed sampling blocks · 2026-12-03 JST

From the repository root in `qec-decoder-sim` with `PYTHONPATH="$PWD/src"`,
`python -m pytest tests/benchmark/test_stim_surface.py tests/benchmark/test_dem.py
tests/benchmark/test_sampling.py -q -rs --tb=short` exited 0 at 19:36:57 JST.
All 46 tests passed with no skips. The test source snapshot in
`P02-gate.json` has manifest SHA-256
`05b8d4ce2f3c2f0fbd7daf04c7d06bcf599af2f8c904204240eb572fbb790ce6`.
No files changed or were missing during verification. Targeted Ruff passed.

Both full and Z-only strict DEMs were generated at each of the 12 points.
Detecting regions classified the expected X/Z counts. Circuit measurement
replay confirmed the exact Z projection and shared truth. Sparse H and O
preserved detectorless logical mechanisms. The Bernoulli parity oracle
matched all projected full raw terms to Z-view raw probabilities within
`1e-15`. Seed fixtures pinned the block format. Slice, reordering, eviction
and tail tests reproduced Stim's packed samples. The full sampling model
preserves Stim's normal DEM loops.

The independent reviewer reran the 46 tests successfully and checked the
strict raw model, projection and sampling contract. Integration derives the
sampler identity and DEM text from one prepared physical point.

## P03 native decoder adapters · 2026-12-03 JST

From the repository root in `qec-decoder-sim` with `PYTHONPATH="$PWD/src"`,
`python -m pytest tests/benchmark/test_adapters.py
tests/benchmark/test_pymatching_native.py tests/benchmark/test_relay_native.py
-q -rs --tb=short` exited 0. The run started at 19:37:43 JST and took
1.04 seconds. All 17 tests passed with zero skips. The unchanged
`P03-verified.json` manifest SHA-256 is
`0b168d5cd6153ab960c6f1ea1fb6daaa75ae0bb277f6e6b941f52e60f7b2ec14`.
Ruff exited 0 after correcting the invalid-factory exception type.

PyMatching 2.4.0 native tests distinguished original merged-edge prior LLR
from the reweighted objective and verified a case whose selected correction
changes with correlation. Both PyMatching cases use strict decomposed view
DEMs. An additional native sweep via
`python build/verification/P03-pymatching-sweep.py` exited 0 with 24
constructions and 768 prediction comparisons at the 12 physical points.
Relay F64 used the Conda extension at upstream
`5eb5b8fc61b2169066962ef90e4a6826024b5565`. Tests checked observable parity,
prior LLR, native success, total iterations, the surviving unconverged
correction, and exact replay under split batches and inverted shot order.
Both descriptors point to persisted weight model representations.

An independent reviewer instantiated all 48 native cases and checked four
shared raw-DEM shots per physical point, including separate direct
PyMatching predictions. Review found no blocking defect. The initial
research probe confirmed all Relay result fields with exact raw DEMs and
observed about 111 MiB peak process RSS. The original native pins suffice.

## P04 four-arm serial execution · 2026-12-03 JST

The gate ran from the repository root in `qec-decoder-sim` with
`PYTHONPATH="$PWD/src"`. The command was `python -m pytest
tests/benchmark/test_serial.py tests/benchmark/test_statistics.py -q -rs
--tb=short`. It started at 19:39:09 JST, exited 0, and reported 6 passed,
0 failed and 0 skipped. The unchanged `P04-verified.json` manifest SHA-256
is `d4b29f200f83a28ca6001d5ce4d1283a4acf256b92ca95138baebd827ee3dcac`.
Targeted Ruff exited 0.

All four native arms received views of the same physical shots spanning two
independent sampling blocks. IDs, truth, predictions, original prior costs
and Relay metadata matched the direct native checks. Partitioned serial tasks
gave equal endpoint counts. Tests cover multiple observables, zero failures,
and inclusion of unconverged shots. The independent reviewer reproduced a
shape broadcast when an external decoder changed its descriptor during
decoding. The executor now snapshots its schema when it constructs the
decoder and validates each output against that snapshot. A regression test
requires rejection before copy or aggregation.

## P05 adaptive spawn runtime · 2026-12-03 JST

`PYTHONPATH="$PWD/src"` and the `qec-decoder-sim` environment selected this
checkout. From the repository root `python -m pytest
tests/benchmark/test_workers.py tests/benchmark/test_tuning.py
tests/benchmark/test_resources.py -s -q -rs --tb=short` started at 19:45:34
JST, exited 0 in 7.79 seconds, and reported 19 passed, 0 failed and 0 skipped.
Ruff exited 0. The unchanged test manifest in `P05-verified.json` has
SHA-256 `b2fd10b17a04003df205240236d8a57ccb2689b8972a87a5543dd5fa174806f8`.

Serial and one- and two-worker spawn runs reproduced native scientific
outputs using different work ranges and microbatches. Tests exercised byte
reservations with a slow consumer and wider metadata, process death and
replay, and draining submitted work on stop. The distance-9, (p=0.003)
native worker probe measured 114,806,784 bytes peak worker RSS. Discovery
observed 20 affinity CPUs and no hard job memory limit. Its fallback resolved
an eight-CPU request to seven workers plus the coordinator, with bounded
cache, IPC and writer reserves. The array budget is an admission estimate.

Independent review and probes confirmed ordinary crash recovery and draining
during concurrent spawn. The initializer ignores terminal SIGINT in the
workers so the coordinator can stop admission and drain. Scientific worker
results are validated against the assigned sample/case/range before transfer
to the sink.

## P06 transactional Parquet storage · 2026-12-03 JST

From the repository root in `qec-decoder-sim` with `PYTHONPATH="$PWD/src"`,
`python -m pytest tests/benchmark/test_storage_codec.py
tests/benchmark/test_storage.py tests/benchmark/test_resume.py -q -rs
--tb=short` started at 19:47:53 JST and exited 0 in 3.06 seconds.
There were 17 passes and no failures or skips. Targeted Ruff passed. The
unchanged `P06-verified.json` manifest SHA-256 is
`38dd5cd03bd16f4e336ea542f52b29e9d1068b964af6a2000a52fa375339ac22`.

Real Arrow and Parquet round trips exercised scalar and shaped numeric and
boolean metadata. Coalescing wrote two schema-based segments across 20
out-of-order deliveries, with multiple row groups per segment. Tests verified
partial and conflicting retry payloads, row-group write interruption, segment
rename interruption, interruption on either side of the durable manifest
switch, checksum checks, writer exclusion and compaction recovery. A spawned
native resume filled missing case-specific ranges in a new task layout and
matched all 1,072 serial reference rows exactly.

Independent review reproduced a manifest whose declared coverage differed
from the stored IDs despite valid file checksums. Reopening now streams the
committed IDs and checks them against the corresponding segment coverage and
schema. The gate covers the reproducer. The reader also caps decode chunks by
the persisted row-group sizing.

## P07 public integration and freeze · 2026-12-03 JST

The root ran the following checks from the repository root in
`qec-decoder-sim`. Source tests used `PYTHONPATH="$PWD/src"`.
The benchmark gate began at 19:50:40 JST.

| Actual command (abbreviated only for the Conda prefix) | Exit | Result |
| --- | ---: | --- |
| `python -m pytest tests/benchmark -q -rs --tb=short` | 0 | 169 passed, 0 failed, 0 skipped in 21.90 seconds. Native, process, storage, API, and actual rsmf/PDF/PNG preflight passed. |
| `ruff check src/qec_decoder_sim/benchmark tests/benchmark examples/surface_memory_z scripts/dev/check_benchmark_wheel.py` | 0 | All checks passed. |
| `python -m build --no-isolation --outdir "$PWD/build/P07-rc" build/P07-wheel-src` | 0 | Built sdist and wheel from a copy to isolate generated legacy metadata. All 22 wheel benchmark modules matched the verified checkout byte for byte. |
| `python scripts/dev/check_benchmark_wheel.py --wheel build/P07-rc/qec_decoder_sim-0.1.0-py3-none-any.whl` | 0 | Installed the project and external fixture wheels into a temp directory outside the checkout. Both coordinator and distinct spawn worker imported from the installed target in `-I -S` mode with `PYTHONPATH` absent. Read all 64 external rows with typed metadata. |
| `bash examples/surface_memory_z/run.sh examples/surface_memory_z/small.yaml` | 0 | All four native arms finished with 128 committed rows from 32 physical shots. |
| `python -m pytest tests/development tests/test_extended_memory_experiment.py tests/test_noise_gate_decomposition.py -q -rs --tb=short` | 1 | 60 passed, 5 failed, 0 skipped. The five tests exercise optional `ldpc` BPLSD. P00 reported 38 failures in this first-party baseline. |

Unchanged tested-file manifest SHA-256 values are
`e9d4c630b182964df4e9995a1623129c941bed84137ac6ac33620422230fe65c`
for `P07-benchmark.json`,
`ec4fa438264fe281c4ec3b67a934c3e2a52255158fa544c44fcd26f43f548157`
for `P07-legacy.json`, and
`e3b7ea1c7e3967fa132b438ba9b6656be67ac97d5d89fec59df2965d3df09ac1`
for `P07-small-run.json`. The verified wheel SHA-256 is
`21f05286c06b9a10839723db991a91d37986f2f581cdb50370309808c49e1060`.

An independent review confirmed installed-wheel isolation, the manifest and
reader identity checks, and the source API. Its actual CLI SIGTERM probe
(`python -u build/verification/P07-R-stop/probe.py`, exit 0) observed an
orderly exit 130 after 96 durable rows and a successful resume at a different
CPU budget to 1,536 unique rows. The science identity and every preexisting
payload were preserved. The final baseline YAML freezes 10,000 shots per
point, seed 20261203, and the agreed native settings. Its CPU budget is eight.

## P08 fixed experiment and rsmf report · 2026-12-03 JST

The coordinator executed published source revision
`6ecf31ba42ccc15a081518e6b0f8f09a9f978b73`. The run ID is
`ebcd6708607f8a23c8480b819c652ab3c0f729faa62b4336775a16cec73b76eb`.
It started at 19:51:53 JST, ran under the named Conda environment with
`PYTHONPATH="$PWD/src"` and single-threaded native pool settings, and
exited 0 in 273.71 seconds. The coordinator and seven workers ran within the
eight-CPU budget. The run had zero pool restarts. Its final generation 2
contains four Parquet segments from 1,523 task deliveries. The observed
maximum worker RSS was 209,883,136 bytes. Peak reserved IPC result bytes
were 3,196,416, and peak accounted writer bytes were 66,993,232.

| Actual command from the repository root in `qec-decoder-sim` | Exit | Verification |
| --- | ---: | --- |
| `bash examples/surface_memory_z/run.sh examples/surface_memory_z/baseline_10k.yaml --revision 6ecf31ba42ccc15a081518e6b0f8f09a9f978b73` | 0 | All 480,000 decoder rows committed. |
| `python examples/surface_memory_z/analyze.py --run-dir results/surface_memory_z_smoke --output-dir reports/surface_memory_z_smoke` | 0 | Checked all 120,000 valid physical inputs across 12 points, exactly 10,000 rows with IDs 0–9,999 for each of 48 cases, and all truth bits against the fixed raw Stim DEM replay. Generated the 48-row CSV and actual rsmf PDF and PNG. |
| `python examples/surface_memory_z/analyze.py --counts reports/surface_memory_z_smoke/summary.csv --output-dir build/surface_memory_z_redraw` | 0 | The independent redraw command succeeded. `cmp` confirmed identical PNG bytes. |
| `python -u build/verification/P08-R/audit.py results/surface_memory_z_smoke reports/surface_memory_z_smoke 6ecf31ba42ccc15a081518e6b0f8f09a9f978b73` | 0 | Independent direct Parquet and native replay audit verified all counts and 96 native spot checks, including original costs and applicable metadata. Exact beta-quantile intervals and parity-transformed values matched the CSV. |
| `python -u build/verification/P08-R/artists.py reports/surface_memory_z_smoke` | 0 | Verified panel order, legends, 29 observed intervals, and 19 disconnected zero-failure limits. PDF rasterization matched the PNG pixel for pixel. |

The root and independent reviewer inspected the visible 1,377 × 1,061 PNG
and confirmed the panel assignments, shared axes, distance legend and
interval markers. The run retained the 19 cases with no observed logical
errors and all 14 nonconverged Relay rows (13 in xyz and one in z-only).
Counts and statistics use all valid trials. Full per-case results and the
caption are in the [report](../../reports/surface_memory_z_smoke/README.md).

| Evidence | SHA-256 |
| --- | --- |
| `P08-run.json` tested-source manifest | `c20dc775dc278fbcbd1a1bf9c9b476a874737f5d6f70e37cd94849e361293caa` |
| `P08-analysis.json` tested-source manifest | `2d5b01e7b00f41dc12bc2c198b207efd4aa19a3d4aa76d146dabdac4923fcd37` |
| `P08-redraw.json` tested-source manifest | `e37e93fda0dda525292290f532c36f96a5b26f33167bdfffb9c9d6d5f66066a2` |
| `P08-R-independent-audit.json` evidence file | `38948f709088a512bc26f2cab551725dc5692f3990dab1d3bcd4b85e0618e27d` |
| `P08-R-independent-artists.json` evidence file | `661f9cbc7ec02e6e75c3765ba1ef841481e932485842ae8a25e1d7cae9d6f618` |
| Summary CSV | `5821639f2f4cb72419cb3c53ec952fa1f96d76fac411b72d58dcbb25c4646a12` |
| Vector PDF | `cd10c4ccf7e61821b4449348c397cac22373f3502a0696a6b82526b3b55ccd37` |
| Rendered PNG | `2c981f78d7ed82b5c60aa296077cb3b7dce1f50ff0552cf5eaffe1f12d45b75d` |

All source-manifest checks were unchanged with no missing paths. The report
inventory records raw Parquet checksums and environment and execution
provenance. The report was submitted for user review.

The report's CSV keeps the analyzer's CRLF record terminators in Git. The
path-specific attribute preserves the verified CSV bytes across checkouts.

Publication readback returned `7c9f8c83f0d6de55332c55650cfd10b266f760e7`
from `refs/heads/feat/benchmark-platform-v1` on `origin`, matching the P08
report commit. The committed summary CSV SHA-256 matched the verified
working copy. The status closure records `AWAITING_USER_REVIEW`.

## P08 user acceptance · 2026-12-03 JST

The user explicitly approved the published P08 result in the follow-up
conversation. [STATUS.md](../../STATUS.md) records `ACCEPTED` for the report
published at `7c9f8c83f0d6de55332c55650cfd10b266f760e7`.

## BeamSearch package boundary · 2026-12-04 JST

The feature branch is based on `ca3bab60a13f770c4afc274ccc0d0cd25d006d2f`.
The local wheel build used `conda run --no-capture-output -n qec-decoder-sim`
with `python -I -m build --wheel --no-isolation`. The source manifest SHA-256
is `872433007a322345db183f3420535d4d554c22afa398b8dff8bebb0453e93caf`.
The simulator wheel SHA-256 is
`a6e0d124fd335aa7c80b40c8ad42e6612f8a89cf21095061e2fe384725c48f8f`.
Tests ran from outside the checkout with `PYTHONPATH` unset and both the
simulator and archived BeamSearch `0.1.0+qec.1` wheel loaded from an isolated
environment. The BeamSearch wheel SHA-256 is
`3c5c1df6a2d8b045a1d6213fe917b9b139e472608eb278d392827e0c22611134`.

`python -I -m pytest -q -rs --tb=short` passed 174 tests with no skips. The
run covered the BeamSearch, extended native and matrix contract tests, the
platform registry, campaign, contract, inputs, legacy, MERO, PriorTilt and
historical Tesseract suites, and the cluster packaging, PBS deployment and
PBS runtime tests. `python -I -m pip check`, the BeamSearch package doctor
import, `ruff check` on changed Python files, and `git diff --check` passed.

An initial test run found that the inherited Chromobius build used the
original-prior API and that the schema-2 fixture needed a new audited source
snapshot. Rerunning with the official Chromobius wheel and the new snapshot
passed both formerly failing tests. The source audit confirmed that the
retained BeamSearch factory and its scoring source matched the base revision
and that all six protocol-1 source mappings resolved to their audited values.
The installed wheel inventory excluded the retired BeamSearch modules.

A local schema-4 surface pilot prepared with `beamsearch_matrix` committed
19 shots with one CPU, then continued to 64 with one spawned worker under a
two-CPU allocation. Shot IDs, truth, predictions, original-prior costs and
metadata matched a fresh 64-shot serial run. `open_dataset().verify()` also
read and verified 64 previously committed `beamsearch_upstream_matrix` rows.

The same installed-wheel suite passed 174 tests on the merge tree based on
`77193f354c3c96fde21de73c994b808fa1918ef1`. The package source manifest
matched the tested inputs.
