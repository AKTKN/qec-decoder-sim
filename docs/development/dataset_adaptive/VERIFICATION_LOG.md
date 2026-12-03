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
