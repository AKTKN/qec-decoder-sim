# Dataset and adaptive sampling verification

Detailed local logs, command records, and generated pilot data live under
`build/dataset-adaptive-evidence/` in the original clone. Commands use the
dedicated feature worktree. Prior P08, E07, R06 and stable-main verification
records are retained with their original results.

## D00 · 2026-12-04 JST

Verified the remote main tip, local ancestry and clean task-owned worktree.
Source baseline is `ab548e71034f02f7458d0dd035e20768a6c8b319`. Verified all
12 files against the supplied kit's manifest. Only the specifications
and example were imported. The original checkout and its local files
remain in place.

The existing `qec-decoder-sim` environment uses CPython 3.12.16, Stim and
Sinter 1.16.0, PyMatching 2.4.0, Relay-BP 0.3.0, Chromobius 1.1.1 and
PyArrow 26.0.1. The tracked requirements and native VCS pins remain intact.
Verified local pinned reference counts and ten circuit files using
`python -m reproduction.common.references verify --role counts --role circuit`
(exit 0).

The first two evidence-runner invocations exited 2 because the required
`--cwd` was omitted. The corrected commands specify `--cwd .`.

Independent D00 research reviewed the existing sampler seed and 256-shot
atom, exact view hashing, bounded worker results, storage coordinator,
installed wheel smoke scripts, and legacy analysis dependencies. Independent
verification ran the sampling and reference tests, 15 passed, and matched the
normalized inventory row by row to the pinned CSVs. It found 15 surface, 117
color (12 prior primary), and 10 BB144 arms, all with zero source discards.
It computed independent Wilson values at 1 and 100,000,000 shots and audited
the Relay raw/decomposed case routes. Independent design review checked the
retry ordering and exact legacy source compatibility conditions. Both findings
are covered by the D00 decisions and later tests.

| Command under the named Conda environment | Exit | Result |
| --- | --- | --- |
| `python scripts/dev/run_logged.py --cwd . --record …/D00-native.json --hash-path src --hash-path requirements -- python scripts/dev/check_native.py` | 0 | Stim sampling, PyMatching correlated matching, and Relay F64 detailed decode passed. Audited source hashes matched before and after. |
| `python scripts/dev/run_logged.py --cwd . --record …/D00-baseline.json --hash-path src --hash-path tests --hash-path requirements --hash-path pyproject.toml -- python -m pytest tests -q -rs --tb=short` | 0 | 433 passed, one conditional legacy missing-Chromobius skip, one expected bit-flip model warning in 105.36 s. Stock-versus-fork comparison enabled. Audited source hashes matched. |

The tests used explicit feature-worktree source imports, the existing isolated
LDPC and tqdm test overlay, and a separate official Chromobius 1.1.1
comparison extension. The independent Stim probe selected `stim._stim_sse2`
with binary SHA-256
`97494a730aa9c2bbc8aae4053cd1beb21aca5f076f4ae95e440733baa8fa2d89`.

D00 was pushed and read back at `3b790febbd4152b2aa8f16f16159642ef8160363`.
A separate immutable source export of stable main produced a 28-row interrupted
legacy test checkpoint (run ID
`bd8eb968f1c511342bcce1a6bc9a24301758f3b23cb051b7d3971c647d5b9edf`).
D02 uses this same checkpoint to test compatibility.

## D01 · 2026-12-04 JST

The config gate resolved 117 color points and prepared all ten pinned Relay
circuit assets. The root repeated the combined config, identity, and
reference tests with the audited worktree source in `qec-decoder-sim`:

```bash
python -m pytest tests/benchmark/test_dataset_config.py tests/benchmark/test_dataset_identity.py \
  tests/benchmark/test_config.py tests/benchmark/test_paper_config.py \
  tests/reproduction/test_references.py tests/reproduction/test_plan.py -q -rs --tb=short
```

Exit 0, 113 passed with identical audited source hashes before and after.
Ruff and `git diff --check` passed. Evidence is in `D01-root.json` and
`D01-config-float-review.json`. A preliminary evidence-reader snippet
failed on the recorded manifest's list shape. The corrected checks verified
both test exit codes and both before/after identities.

Independent review exercised a real Relay case with and without a
co-selected decoder requiring a decomposed DEM. Full case and point IDs
were stable across that selection and a cap change. Review found a slug
validation mismatch, unreported float underflow in YAML, missing native
wrapper fingerprints, and orphaned case stages after a hard kill. The
fixes align parser and repository rules, validate the v3 numeric lexeme,
hash the native package's Python code, and clean interrupted stages under
the point lock. Regressions cover wrapper identity changes, injected 12-hex
collisions, incompatible sampler fingerprints, and real concurrent root
initialization. Accepted reports and pinned reference files have no diffs.

D01 was pushed and read back at `2a8cb1b78045f65366c97aa4f078aebdd0cc33f6`.

## D02 · 2026-12-04 JST

```bash
python -m pytest tests/benchmark/test_{api,family_runtime,storage,storage_codec,dataset_statistics,statistics,dataset_transactions,dataset_identity,compact_runtime_logging}.py -q --tb=short
```

Exit 0, 67 passed with unchanged audited benchmark and test inputs
(`D02-final.json`). The previous 66-pass attempt overlapped the addition of
an after-row-group hook and test. The source audit flagged the change and
the final run includes that case. The focused transaction gate passed 41
tests, and the compact logging gate passed seven. Ruff passed.

Independent review used 920 high-precision Wilson comparisons and measured
a maximum absolute discrepancy of `2.22e-16`. It forced a pre-add flush and
a failure after progress replacement, then reopened and recounted. A
257-to-513 extension retained its former nonaligned prefix and matched the
independent expectation of 31 mismatches. The transaction suite injected
faults around registration, row-group writes, segment rename, progress
replacement, policy-only changes and compaction. Tests also proved
metadata-only reopen, duplicate retry accounting, and explicit recount
failure on corrupted or duplicate rows.

Review reproduced a torn legacy summary and concurrent cross-format
initialization. The fixes and focused reruns passed. An initial root
regression test used an unqualified helper name and exited 1. The test now
uses the repository API and passed with the final gate. The stable-main
checkpoint resumed to 148 rows under the upgraded legacy API, retaining
the same run ID, source revision and all three historical runtime files
byte for byte (`D02-legacy-migration-final.log`).

D02 was pushed and read back at `77deabf1a94aa9c2f56ca14250b203b0bbc991a0`.

## D03 · 2026-12-04 JST

```bash
python -m pytest tests/benchmark/test_{workers,dataset_scheduler,dataset_execution,dataset_transactions,sampling,serial,api,family_runtime}.py -q --tb=short
```

Exit 0, 48 passed in 41.28 s with identical audited source before and after
(`D03-final.json`). The ordered worker handoff passed 29 tests, including
actual spawn and worker death/restart, delayed early delivery, a simulated
95-slot queue, a single-result wide metadata budget, and a large cap with
bounded retained work. Root integration exercised separate 256- and
777-shot case stops, unique prefixes, a partial atom replay, a 257-to-513
extension, a later case registration and no-op completion. A native
PyMatching run matched the accepted legacy sampling and cost arrays.

The first integration attempt failed during collection on a misplaced
lazy import. The correction passed its focused gate. The independent
review identified two issues. Partial atoms now validate incoming
metadata before assembly, and preflight checks committed segment bytes
and footers before reporting completion. The reviewer exercised both
fixes and passed a 12-test independent rerun. A final format check and
test rerun followed. Runtime observations record the data generation
before the separate compact telemetry publication.

D03 was pushed and read back at `4ddc518d3e7eb9f520198b6494e38613070f20ae`.

## D04 · 2026-12-04 JST

```bash
python -m pytest tests/benchmark/test_{dataset_reader,dataset_cli,pbs_deployment,dataset_config,packaging,api}.py -q --tb=short
```

Exit 0, 121 passed with unchanged audited source (`D04-final.json`).
Independent review reran the 15 reader tests and the 51 CLI/PBS tests.
Reader tests cover typed schema and list round trip, filtering unrelated
busy stores, a real local spawn lock, manifest and segment corruption,
and explicit recount. Two initial reader failures concerned the synthetic
record's canonical list form and Arrow's nested column name on a Parquet
round trip. Both fixes passed. Review also found a signal arriving during
a successful final drain and a dash-prefixed relative YAML path. The final
tests verify exit 130 with independently reported completion and literal
config argument handling. Shell syntax and Ruff passed.

Built and installed the committed executable inputs at
`d9fb0c9df129294432c3e79b08836c50d6f3e1c1` with
`bash scripts/cluster/bootstrap.sh --offline`, followed by `--verify-only`
and `pip check`. Wheel SHA-256
`785253f0e6db2887091abf7a0e4b9509a7b635a693f9e1773b04410a0b9c33ae`.
The installed preflight ran from an external directory with `PYTHONPATH`
unset, selected d=3 and two probabilities, and created no output.
The actual launcher executed against a local fake scheduler allocation
with `QEC_P=.001:.002`, a 16-shot fixed cap, and two CPUs. Exit 0 with
32 committed native Chromobius rows in two point stores. The installed
CLI recounted all 32 rows, and both points recorded spawned imports from
the installed package with compact default logging. Evidence files are
`D04-bootstrap*.log` and `D04-installed-*`. This test used a local fixture.

D04 was pushed and read back at `9da0d2c5d7aef1f243999ee254558ffd6ff984fe`.

## D05 · 2026-12-04 JST

```bash
python -m pytest tests/reproduction tests/benchmark/test_{dataset_identity,dataset_config,paper_config,paper_relay}.py -q -rs --tb=short
python -m reproduction.common.references verify --role counts --role circuit
python -m reproduction.common.plan
```

Exit 0, 115 passed in 21.97 s with unchanged audited source and test
inputs (`D05-final.json`). The canonical inventory reports 15 surface,
117 color, and 10 BB144 arms and retains all 37 original primary reference
arms. All ten pinned Relay circuits and tracked reference counts verified.
The historical plan, fixed configs, source data, native requirements and
accepted reports were compared against stable `main`.

An actual color run at d=3, r=12, p=.003 used 13 accepted shots and
observed 3 mismatches. Its shot-cap policy completed with requested
precision unmet. The pinned reference remained 1,050 mismatches in
5,882 shots. Counts-only with audit and a portable redraw both exited 0
and produced PDF and PNG (`D05-smoke-counts/`, `D05-smoke-figure/`).
The independent 10-test analysis gate separately exercised unequal budgets
through the dataset and legacy CLIs, actual rsmf redraw, stale-generation
and forged-manifest rejection, incomplete data and ambiguous seed
variants, Wilson and Clopper–Pearson, and the source BB observable
transform. The analyzer binds audited generations and checks the pinned
model-building sources. An initial lint run flagged a set construction.
The final lint and diff checks passed.

D05 was pushed and read back at `f39bd757ae53cdde7fab52b8b042b7bd875dc42d`.

## D06 · 2026-12-04 JST

Frozen simulation revision `f39bd757ae53cdde7fab52b8b042b7bd875dc42d`.
The D06 evidence is under `build/dataset-adaptive-evidence/D06/` in the
original clone.

| Gate | Command and observed result |
| --- | --- |
| First-party and native regression | `python -m pytest tests -q -rs --tb=short` in `qec-decoder-sim` exited 0. 593 passed, one conditional legacy missing-Chromobius skip, and one expected bit-flip model warning in 206.37 s. The official Chromobius comparison extension and isolated legacy overlay were enabled. All required native tests ran. Identical 351-file source manifests before and after. |
| Immutable install | `bash scripts/cluster/bootstrap.sh --offline` and `--verify-only` exited 0 with `pip check` and native pin receipts. Wheel SHA-256 `edc22bdde8faabbba4448e58a7a792fcab64548a840d0f47d85e0c5e91b9bf06`. Independent comparison matched 213 package files and installed native binaries byte for byte. |
| Installed external clients | `python -I scripts/dev/check_benchmark_wheel.py --wheel … --fixture {surface,relay-color,cluster-native}` exited 0 for all three separate invocations. Committed 64, 64 and 160 rows respectively. The fixture, coordinator and spawned processes imported installed artifacts from outside the source tree. |
| Legacy continuation | The installed wheel reopened the stable-main partial checkpoint, preserved its run ID and original revision and reached 148 rows. Prior task event, plan and observation files remained byte-identical. |
| Native dataset pilots | `python -I …/run_pilots.py CHECKOUT OUTPUT f39bd757ae53cdde7fab52b8b042b7bd875dc42d paper` exited 0. See the counts and scope below. The executable and spawned workers resolved to the installed Conda package, with `PYTHONPATH` unset. |
| Portable reports | Family CLI `--dataset … --pilot --audit --counts-only` and `--counts-dir …` exited 0 for surface, color and BB144. Actual rsmf PDF and PNG were generated. Independent review compared source CSV counts and coordinates, verified zero-error markers, and independently rasterized each PDF to the matching PNG. |

### Bounded native results

All displayed intervals are nominal 95% Wilson bounds on endpoint logical
mismatch. Every simulated case below completed its requested local policy.

| Point | Decoder and view | Mismatches / shots | Interval | Stop | Nonconverged / union |
| --- | --- | ---: | --- | --- | --- |
| Surface d11, p=.005 | PyMatching Z only | 0 / 64 | [0, .05662] | Shot cap | — |
| Surface d11, p=.005 | Paper Relay full | 0 / 64 | [0, .05662] | Shot cap | 0 / 0 |
| Surface d11, p=.005 | Paper Relay Z only | 1 / 64 | [.00276, .08334] | Shot cap | 0 / 1 |
| Color d3, p=.003 | Chromobius full | 57 / 256 | [.17601, .27751] | Precision | — |
| Color d3, p=.005 | Chromobius full | 178 / 513 | [.30706, .38917] | Shot cap | — |
| BB144, p=.005 | Paper Relay full | 2 / 16 | [.03498, .36023] | Shot cap | 2 / 2 |
| BB144, p=.005 | Paper Relay Z only | 0 / 16 | [0, .19361] | Shot cap | 0 / 0 |
| Standard BB72, p=.003 | Relay full | 0 / 64 | [0, .05662] | Shot cap | 0 / 0 |
| Standard BB72, p=.003 | Relay Z only | 0 / 64 | [0, .05662] | Shot cap | 0 / 0 |

The color precision target was .30 under a 768-shot cap. The case
achieved relative half-width .22793 at the first 256-shot boundary.
The coordinator discarded 64 speculative decoder rows. The other pilots
used fixed caps. BB144 used 16 shots per case given the native paper
decoder cost. It took about 222 seconds locally. These pilots cover three
surface, two color and two BB144 reference arms out of the configured
15, 117 and 10. BB72 exercises the standard Gong provider.

| Point | Generation | Committed Parquet files / bytes | Sampled process-tree peak RSS |
| --- | ---: | --- | ---: |
| Surface | 6 | 2 / 9,690 | 415,793,152 |
| Color p=.003 | 3 | 1 / 5,799 | 188,190,720 |
| Color p=.005 | 6 | 2 / 11,795 | 191,078,400 |
| BB144 | 3 | 1 / 4,812 | 557,649,920 |
| Standard BB72 | 3 | 1 / 6,029 | 236,199,936 |

The pilot compression range was about 23–150 bytes per decoder row. At
those ratios 100 million rows would take about 2.3–15 GB per case,
including the pilot's row-group and footer overhead. Real storage depends
on the point, decoder, checkpoint cadence and data. Review the preflight
storage upper bound before a production job. These short local throughput
samples characterize these points only. Default point stores contained no
task JSONL or separate runtime-plan or observation files.

### Continuing, selecting, and verifying rows

Two processes wrote disjoint color distance-3 and distance-5 stores under
one dataset root. Direct replay matched the 128 scientific rows from a
single invocation selecting both distances. On the surface point, adding
two Relay cases preserved all 64 PyMatching rows. At color p=.005 an
extension from 257 to 513 shots retained all 257 earlier rows. Reissuing
the completed policy preserved both progress generation and data.

An actual installed CLI run handled SIGTERM with exit 130 and preserved
512 rows. A competing process for the same store exited 1 with the busy
diagnostic. The resumed process exited 0 with 2,048 unique rows and 970
mismatches, retaining the original prefix byte for byte. The first local
harness attempt expected busy exit 2 and stopped at that assertion. The
corrected, separate signal fixture captured actual statuses 130, 1 and 0.

Independent reviews replayed strict raw Stim truth for every native pilot
and validated the compiled model and weight artifact identities, contiguous
Parquet coverage, counters, Wilson decisions and full IDs. They checked
portable report inputs against raw reference rows and the 12-observable
BB Sinter transform. Detailed counts, report coordinates, audited identities,
command records and PDFs/PNGs are under `pilots/` and `reports/`.
The study's compute-node, full-sweep and user acceptance gates are separate.

The consolidated independent audit passed from the installed environment.
It checked 5,283 rows, including replay witnesses, across 20 case variants
and 11 datasets or snapshots (`independent-pilot-audit-all.json`). Its first receipt probe included a
development Markdown note outside the declared wheel payload. The
corrected audit checks the installed package inventory and executable
files. A preliminary Sinter comparison exposed a sub-femtoscale rounding
difference in the pinned transform. The final audit used an independent
50-digit Decimal transform and checked compatibility with the pinned
floating implementation. All three PDF rasters were pixel-identical
and the counts-only and redraw CSVs matched byte for byte
(`independent-figure-raster-audit.json`).

The installed legacy reader also opened the accepted 480,000-row surface,
320,000-row color, and 160,000-row Gong BB results and sampled a committed
batch from each. The initial probe passed a dataset-only batch-size
keyword to the legacy method. The corrected probe exited 0
(`accepted-legacy-read-final.log`).

D06 was pushed and read back at `42b4ee3509a8d91a8a5de4e57761088809a32e4b`.

## D07 · 2026-12-04 JST

The executable release is `97a7dc5d2f438ec1463e7d31be2ee63473d8ddfc`.
Independent review found that the pilot caption should also apply to
compute-node data and that surface labels were crowded. The final
renderer uses a neutral pilot label and fewer surface tick labels while
plotting every reference coordinate. D06 and D07 have byte-identical
simulation inputs and all 213 installed package files. The final
`bootstrap.sh --offline` and `--verify-only` exited 0 with `pip check`,
the same native receipts, and wheel SHA-256
`0dab116229fcfb20929e7bc6322034b312d50f532b043d5c594be9a1b1238d0d`.

```bash
python -m pytest tests/reproduction tests/benchmark/test_{dataset_config,dataset_reader,dataset_cli,pbs_deployment}.py -q -rs --tb=short
```

Exit 0, 158 passed in 24.28 s with unchanged audited inputs
(`D07/affected.json`). All three final reports were regenerated from
the installed wheel outside the checkout. The new counts-only and redraw
CSV files match the D06 exports byte for byte. Independent review
reproduced all final PNGs from their PDFs, checked the coordinates and
scope labels, and inspected rendering. Final reports and portable count
directories are in `D07/reports/`.

All nine Bash blocks in the [cluster handoff](../cluster_reproduction/CLUSTER_HANDOFF.md)
passed syntax checks. The documented config preparation script produced
three relocated pilot configs. Their installed preflights succeeded.
The final installed local fake PBS invocation selected two color points,
committed 32 rows, and passed recount and typed summary export. The CLI
uses `verified_cases` in recount JSON. An initial evidence assertion
used a different key, then verified the completed artifact with the
correct key. The final simulation hashes, published inputs and historical
reports were compared with their frozen or stable-main counterparts.
PBS compute-node and shared-storage checks remain at the
`READY_FOR_CLUSTER_PILOT` gate.

## Main integration · 2026-12-04 JST

Merged the published dataset tip `511af7d2db982096b83f529ab88c6db5e1763817`
and PBS submission tip `a859ffe2bfe3d954cf41167e5ea5fbc3867d9ba4` into
`main`, preserving both histories. Deployment checkout
`d7051273a81d44eb6af568b1eb2a67569f9f03c9` contains both features. The
handoff resolution keeps the dataset commands and explains how to select
a YAML in the editable PBS script.

Git comparisons verified that the deployment's package, tracked launcher,
dependency requirements, and reproduction inputs match the D07 release
`97a7dc5d2f438ec1463e7d31be2ee63473d8ddfc`. The original accepted reports,
decoder adapters, circuit providers and pinned references matched the prior
main baseline. Shell syntax passed for both launch scripts and all 12
documented Bash blocks. Reference verification passed for the pinned counts
and ten cached Relay circuits.

`bash scripts/cluster/bootstrap.sh --verify-only` passed on the integrated
checkout with `pip check`. The existing wheel and native build receipts
verified, including wheel SHA-256
`0dab116229fcfb20929e7bc6322034b312d50f532b043d5c594be9a1b1238d0d`.
From outside the source tree, with `PYTHONPATH` unset, a local PBS fixture
ran the editable submission script using a YAML path containing a space.
The script invoked the verified launcher and selected two schema-v3
Chromobius cases at d=3, p=.003 and p=.005. Both reached a 16-shot fixed cap.
The installed CLI recounted 32 committed rows. Both stores recorded
spawned-worker imports from the installed wheel and used compact logging.

The full first-party suite ran in `qec-decoder-sim` with the merged worktree
source, the existing isolated legacy test overlay, and the stock Chromobius
comparison extension. `python -m pytest tests -q -rs --tb=short` exited 0
with 594 passes, one conditional skip for the missing-Chromobius import path,
and the expected bit-flip-model warning in 183.47 seconds. The audited input
snapshot contained 354 files and matched before and after the run.
The `pytest.json` report SHA-256 is
`39fd4ca8d3e75e11675073e45cc54d46d94f49c618990e3267888b088741f71c`.

Evidence is under `build/dataset-pbs-main-evidence/` in the original clone.
Actual compute-node PBS execution remains a separate pilot gate.
