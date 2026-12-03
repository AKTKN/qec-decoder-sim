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
