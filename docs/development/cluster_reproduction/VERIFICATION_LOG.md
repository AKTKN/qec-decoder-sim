# Workstream verification ledger

## R00 baseline audit · 2026-12-03 JST

The accepted code-family checkout was at
`81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae`. Remote readback agreed. The
initial staged set was empty. The workstream's supplied `SHA256SUMS` check
exited 0 for all eleven files. The new feature branch starts at the accepted
commit. Source, tests and accepted reports remained byte-identical during
the documentation import. Agents use the existing research, implementation,
verification and review roles in flat assignments with a three-agent budget.

The independent R00 packaging audit verified Python 3.12.16 and native
Stim/Sinter 1.16.0, PyMatching 2.4.0, Relay F64 from the pinned commit,
Chromobius original-prior API 1 and rsmf 0.2.1. `pip check` exited 0. The
current project install is editable and resolves into `src` even from
outside the checkout. R03 will verify an installed wheel independently.
The local environment has no PBS command-line client.

The checkout gate ran `python -m pytest tests/benchmark -q -rs --tb=short`
in `qec-decoder-sim` with checkout imports and the separate official stock
Chromobius wheel for comparison. Exit 0, 270 passed, zero skips. The
unchanged source manifest digest is
`42f29a2f790c64b11de6f76dfcd75d6d2018272a4b0b88b0c48c685d10bc4dc3`.
The command record is `build/reproduction/evidence/R00-baseline.json`.
Remote readback matched R00 `d841324836b603e3529e5ce4c0afd568464a0f57`.

## R01 pinned sources and exact counts · 2026-12-03 JST

Separate Relay and color source audits acquired immutable public CSVs,
verified exact Git blobs, and compared their source recipes and licenses.
`python -m reproduction.common.references fetch --role circuit` and
`python -m reproduction.common.references verify --role circuit` exited 0
for the ten Relay artifacts. `python -m reproduction.common.references
normalize` exited 0 with 15 surface, 117 color and 10 BB rows. Of these,
37 initial primary records specify 56,015,512 decoder rows and zero
discards. Four Sparse Blossom timing CSVs contain 33 timing records.
The pinned manifests also identify Gong and the Zenodo BP-LSD BB72/144
data as separate reference sources.

The independent review re-parsed every published primary count and checked
the normalized rows, provenance and source checksums. Its cache symlink
finding was fixed and added to the parser test. `python -m pytest
tests/reproduction/test_references.py -q -rs --tb=short` exited 0 with 11
passes and zero skips. The unchanged source digest in
`build/reproduction/evidence/R01-final.json` is
`72bd47969b9ffb2526c06891593fe27b3a367ee7fc230d5291f4a79a4fa4b28e`.

The strict current color DEM is an explicit reconstruction. The published
distance-three task IDs can be recovered by the historical decomposition-first
recipe, which produces a different native Möbius graph. The selected current
and historical flattened raw parity events agree. The local workstream
uses the current pinned generator and strict raw DEM as specified.

Remote readback matched R01 `8ca52e67f95573be85bf46d28c6160aec72e95f5`.

## R02 science-compatible preparation · 2026-12-03 JST

The named Conda checkout gate ran `python -m pytest tests/benchmark -q -rs
--tb=short --ignore tests/benchmark/test_cluster_packaging.py --ignore
tests/benchmark/test_pbs_deployment.py`. Those two new R03 modules have
their own following gate. Exit 0, 308 passed, zero skips. The selected
unchanged source digest in `build/reproduction/evidence/R02-gate.json` is
`eec10d77ea9b4af68c3b666b63d2515914bae49ef8710237571999da6b67a173`.
Targeted Ruff and staged diff checks passed. The current reader opened all
three accepted P08/E07 runs and read committed batches with their original
execution revisions and row counts.

The artifact provider rechecks the ten exact approved bytes, logical order,
dimensions and source filter. Tests replayed the same measurements through
both views of each circuit. Independent review compared 20 paper Relay
views to original pinned CheckMatrices and BeliefMatching code. Ordered
matrices, priors and biases agreed. It also checked native F64 predictions,
iteration counts, convergence and original prior costs on the same selected
corrections. The production inputs contained no ambiguous aliases or
logical-only mechanisms. A synthetic test retained unambiguous logical-only
events and separate tests rejected lossy aliases. The independent native
evidence SHA-256 is
`89c4ce324a5ccc230f110dcfb8b95e125518440a3d6539d7912db0dd42561bc5`.

The 12 primary color recipes matched the pinned 4d generator and official
stock Chromobius predictions on 384 shared samples. A separate historical
check found one differing prediction out of 256 at d=3, p=.002 between the
prescribed strict raw DEM and the original decomposition-first d=3 task.
Their Möbius models differ. The historical native executable identity
remains unknown.

Remote readback matched R02 `ccabfb94ba7aa61857cf36375edec8ed3304d143`.

## R03 package and PBS integration · 2026-12-03 JST

The source gate ran `pytest` on `test_pbs_deployment.py`,
`test_pbs_runtime.py`, `test_cluster_packaging.py`, `test_api.py`,
`test_resources.py`, `test_resume.py` and `test_workers.py` in the named
Conda environment. Exit 0, 51 passed, zero skips. The unchanged code
manifest digest in `build/reproduction/evidence/R03-final-pool.json` is
`fb4d5df406267d70fac427f55d2e45c6c3de2f7882f705c999b691fe473032c7`.
The independent test reviewer exercised mocked allocations, launcher quoting,
explicit config/resume, inherited environment, and signal and exit forwarding.
A new launcher identity argument required updating two test expectations.
Short native tasks also required a final live-pool observation so that
sampled aggregate RSS included workers before teardown. Both paths were
reverified on the final code. Ruff, shell syntax and staged diff checks passed.

The clean staged candidate `e3e801e8c174b01fc752d6de022298fcc1ed2944`
ran `bash scripts/cluster/bootstrap.sh --offline` and `--verify-only`,
which both exited 0 including `pip check`. The wheel archive SHA-256 is
`add0f494f5e2bd468a9193dce3c5bed9b41d7d6f9e73cdf0d93af2c1a6670c9a`.
`scripts/dev/check_benchmark_wheel.py --fixture cluster-native` installed
that wheel and a separate client outside the checkout with `PYTHONPATH`
unset. Exit 0, native PyMatching, Relay and Chromobius committed 160 rows.
The external coordinator and spawned workers imported their installed wheels.
Bootstrap verified the provider and converter source notices and all 202
installed project records against checkout bytes. It reused the previously
verified pinned native builds. Independent verification additionally fetched
and checked the four immutable Chromobius build source archives.

The actual batch launcher executed locally with fake PBS job metadata and
the real installed package. Exit 0, 128 durable rows. The local harness
observed one qstat query, selected three configured CPUs despite a one-slot
nodefile, measured a 243,302,400-byte sampled process-tree RSS peak, and
removed its private staging directory. The simulated allocation and these
logs provide no compute-node evidence. The bootstrap, external-client and
fake-PBS logs are `R03-final-*.log` under `build/reproduction/evidence/`.

Remote readback matched R03 `b102d2dad35a62ca15530b7cd49207c98ef7e81b`.

## R04 executable reproduction recipes · 2026-12-03 JST

`python -m pytest tests/reproduction -q -rs --tb=short` in the named
Conda environment exited 0 with 27 passes and zero skips. The unchanged
source manifest digest in `build/reproduction/evidence/R04-verified.json`
is `16b804411f8633953f1ada5456aa3618b8f9c7b81d35b691fe9b6dc60ddfe8c0`.
Ruff, individual shell syntax and staged diff checks passed. The plan
expanded to 22 production YAMLs and 3 separate 256-shot pilots, with
explicit budget guards, distinct outputs and an optional 105-case extension.
The BB72 standard pilot has a separate configuration and output.

Independent review resolved the 25 plan YAMLs and compiled all 37
production native arms at their exact probabilities and rounds with zero
shots. It checked destinations, requested budgets, immutable circuit
checksums, model/decoder options, exact Beta-quartile interval endpoints
and the Sinter transform. The evidence is
`build/reproduction/package/r04/exact-plan-models.log`.

All three reference-only CLI reports rendered real rsmf PDFs and PNGs.
The analysis implementer inspected all three. A separate 256-shot native
color run from the source checkout passed the strict join and rendered
reference versus pilot points. From that durable run, `--counts-only`
exported the five-file transfer bundle and `--counts-dir` redrew it with
byte-identical simulation CSV. Tests rejected altered input digests and
changed publisher counts even when supplied a replacement digest.
These probes are R04 evidence. The installed-wheel pilots belong to R05.
