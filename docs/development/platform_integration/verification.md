# Platform integration verification

## Source and installation

| Component | Verified executable or consumer source |
| --- | --- |
| Simulator executable | `f4b618bd7cdbb4e4fcc904748b78d70f8e66c8e2` |
| Installed smoke simulator | `43a0a1bac012b1cbf9b44e3e84b71cb1b9e9c1c7` |
| Catalog | `06f02b22915da8e59ae7ab961a602fe740096f6f` |
| MERO native source | `407bfe093052d608a46dfc593bb7f3cc0326b9fa` |
| MERO campaign and report source | `326e973d7f8ae55b66133d324dc1767879b53d8a` |

The smoke wheel and final executable differ in pinned-paper locator handling
and PBS fallback allocation. The final wheel reopened all 36 prepared smoke
points and independently verified their 184 one-shot decoder cases. Regular
smoke used official Relay 0.3.0, official stock Chromobius 1.1.1, PyMatching
2.4.0 and the accepted native MERO wheel. Full module and wheel hashes are
in the prepared and deployment receipts.

## Local gates

- Simulator benchmark and DEM regression with official stock Chromobius,
  the existing Relay compatibility binary, and the local pinned paper
  reference cache passed 589 tests. Twenty-two tests skipped in that
  configuration. The separate historical Chromobius fork check passed 21 tests.
- The final installed simulator, catalog and native wheels passed 34 focused
  contract, inputs, adapter, matrix and campaign tests in a clean environment.
- Archived schemas 1, 2 and 3 reproduced their row digests. Schema-2 and
  schema-3 continuation matched their baseline outputs and preserved existing
  Parquet prefix hashes.
- The independent installed client verified 1,152 committed rows across
  builtin, catalog, relocated-catalog and DEM-only runs, and 32 standalone
  native predictions. Its external adapter fixture independently counted
  27 logical mismatches, 37 syndrome inconsistencies, and a union of 41.
- The optional pinned paper source also ran through the portable frontend.
  Its local relative artifact path produced 17 verified decoder rows.
- The final 41-wheel bundle installed offline after relocation and rendered
  39 shell scripts. In local PBS emulation the catalog pilot extended from
  512 to 1,024 rows with a changed CPU profile and matched a fresh run exactly.
  The final runtime observed the 2 GiB fallback under an 8 GB request.

The release archive is `qec-platform-pbs.tar.gz`, SHA-256
`15293eb2bbe352507aebe7b2dc09c15ee94727952d31a28d439cbfa8035ca36b`.
The simulator wheel SHA-256 is
`a627be6f92c293d01bcbac72da214dfb7755eb13d5ceec150cc4b0cf86570799`.

## Cluster checkpoint

The configured cluster SSH alias timed out during banner exchange, and the
alternate configured SSH login rejected the available public-key credentials.
The offline bundle contains the bounded prefix, resume, uninterrupted
reference and fixed-grid commands. Launch receipts and local emulation
are recorded separately from compute-node jobs.

## Fixed-shot results and continuation

The installed workstation campaign completed 24 of the 36 points at 10,000
physical shots per point. The verified subset includes 240,000 physical shots
and 1,280,000 decoder rows. An additional 35,328 decoder rows form durable
prefixes at three points. The public reader verified 1,315,328 committed rows
across the full local stores, including those prefixes.

| Family | Complete points | Complete decoder rows | Durable partial point |
| --- | ---: | ---: | --- |
| Surface | 11 of 12 | 660,000 | d9 at p = 0.003, 1,792 shots |
| Superdense color | 10 of 16 | 500,000 | d7 at p = 0.002, 2,048 shots |
| Bivariate bicycle | 3 of 8 | 120,000 | BB72 at p = 0.003, 3,584 shots |

The portable bundle stages all 36 points at the original budgets. Twelve
points remain below the local fixed budget, including the three paused points.
The local stores and installation-specific receipts are preserved separately
from compute-node outputs. New figures await explicit user review.
