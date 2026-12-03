# Verified reference-count inventory (planning aid)

These are factual counts read from the three pinned public CSVs listed in `REPRODUCTION_SPEC.md`, not new simulations. The local agent must retrieve the original bytes, verify provenance and license, and reproduce the selection with its parser. This document is not a substitute for the original files. All 37 selected records had zero discards. The initial matched-reference budgets are 33,345,000 surface decoder rows, 440,512 color rows, and 22,230,000 BB rows (56,015,512 decoder rows total). Physical sample count may be smaller where equal-budget arms share samples. CPU hours and output size require actual pilot measurements. Do not submit all rows by default.

## Surface (Relay authors, Z memory, d=r=11)

| p | Shots per arm | PyMatching Z-only errors | Relay Z-only errors | Relay XYZ errors |
|---|---:|---:|---:|---:|
| .001 | 10000000 | 2 | 9 | 5 |
| .002 | 1000000 | 29 | 57 | 12 |
| .003 | 100000 | 12 | 70 | 11 |
| .004 | 10000 | 13 | 22 | 6 |
| .005 | 5000 | 18 | 40 | 12 |

## Superdense color (Chromobius authors, Z memory, full detector input)

| d | r | p | Shots | Errors |
|---:|---:|---|---:|---:|
| 3 | 12 | .001 | 37244 | 1001 |
| 3 | 12 | .002 | 10847 | 1022 |
| 3 | 12 | .003 | 5882 | 1050 |
| 5 | 20 | .001 | 34731 | 1021 |
| 5 | 20 | .002 | 8277 | 1002 |
| 5 | 20 | .003 | 4089 | 1006 |
| 7 | 28 | .001 | 88071 | 1038 |
| 7 | 28 | .002 | 10493 | 1010 |
| 7 | 28 | .003 | 4218 | 1037 |
| 9 | 36 | .001 | 217741 | 1029 |
| 9 | 36 | .002 | 14805 | 1014 |
| 9 | 36 | .003 | 4114 | 1047 |

## BB144 (Relay authors, Z memory, r=12, K=12)

| p | Shots per arm | Relay Z-only errors | Relay XYZ errors |
|---|---:|---:|---:|
| .001 | 10000000 | 2 | 1 |
| .002 | 1000000 | 23 | 7 |
| .003 | 100000 | 40 | 14 |
| .004 | 10000 | 44 | 39 |
| .005 | 5000 | 205 | 359 |

The original source notebook/plot script defines the normalization; compare raw counts first. In particular the BB paper notebook plots per round/qubit, unlike the accepted standard Gong block-per-round smoke.
