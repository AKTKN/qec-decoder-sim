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
