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
