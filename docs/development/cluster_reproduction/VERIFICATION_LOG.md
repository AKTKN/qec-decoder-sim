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
