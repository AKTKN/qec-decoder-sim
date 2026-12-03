# Verified local pilot results

The named Conda environment installed project wheel SHA-256
`6ce9a99c07b5afb04df812c6b6f2216632f4e0a42afd28c4d00366c208b56ab6`
from frozen revision `e07599674f8458418d9e87c494633ddc29fcf223`.
All four pilots used that installed revision from an external working
directory with `PYTHONPATH` unset. Each point used exact valid shot
IDs 0 through 255, with common physical inputs for arms at the same point.

| Local pilot arm | Mismatches / shots | Nonconverged | Mismatch or nonconverged | Selected published endpoint |
| --- | ---: | ---: | ---: | ---: |
| Surface d11 p=.005, PyMatching Z only | 0 / 256 | — | — | 18 / 5,000 |
| Surface d11 p=.005, Relay full | 0 / 256 | 0 | 0 | 12 / 5,000 |
| Surface d11 p=.005, Relay Z only | 1 / 256 | 0 | 1 | 40 / 5,000 |
| Color d3 p=.003, Chromobius full | 57 / 256 | — | — | 1,050 / 5,882 |
| BB144 p=.005, Relay full | 19 / 256 | 21 | 21 | 359 / 5,000 |
| BB144 p=.005, Relay Z only | 7 / 256 | 4 | 7 | 205 / 5,000 |
| Standard BB72 p=.003, Relay full | 1 / 256 | 0 | 1 | — |
| Standard BB72 p=.003, Relay Z only | 2 / 256 | 0 | 2 | — |

The three primary pilots contain 768 physical shots and 1,536 decoder rows.
The supplemental standard BB72 pilot adds 256 physical shots and 512
native decoder rows. The comparisons are descriptive. The reported
denominator includes nonconverged results, and the BB mismatch count marks
a shot if any of its 12 observables differs from truth.

| Pilot | Run ID | Wall seconds | Sampled peak process-tree RSS | Final Parquet files and bytes |
| --- | --- | ---: | ---: | ---: |
| Surface | `9377a4f7235d0745f70e2cecedd84b78f87d841e0bda59bacbd8969ed9873a29` | 91.17 | 940,404,736 | 2 / 16,342 |
| Color | `ec632f9a8e9cd63a8e3c55df26a15a548886e155864bd66192773353209f64bb` | 0.86 | 203,997,184 | 1 / 5,558 |
| BB144 | `3cff086fecbe9244c1fe676b4d7f83ac0bb1dcd4fd1da67623d34ae385e194f7` | 1,190.64 for resume | 915,587,072 on resume | 1 / 12,460 |
| Standard BB72 | `1e65e1450a3921815e8e6f79525157102ad3f95373efe030bbd4fd67a7d67540` | 9.82 | 603,865,088 | 1 / 10,599 |

The BB144 checkpoint test returned 130 after receiving SIGTERM during
native work. It retained 64 rows in generation 2 after 602.69 wall seconds.
The tuned continuation
returned 0 and compacted the full 512 rows into one file in generation 81.
The continuation recorded a 21,408-byte peak writer buffer, a 64 MiB
writer allocation, and one observed OS thread per child. The pilot's
10-second checkpoints generated 80 temporary durable generations before
compaction. Production uses a five-minute interval.

The PDF and 200 dpi PNG files, captions, exact counts and comparison tables
are local outputs in the following directories.

- `reproduction/surface_code/outputs/surface_code_pilot_report/`
- `reproduction/color_code/outputs/color_code_pilot_report/`
- `reproduction/bb_code/outputs/bb_code_pilot_report/`

See the [family workflow commands](../../../reproduction/README.md) for
run and redraw instructions and the [verification ledger](VERIFICATION_LOG.md)
for command logs and artifact digests.
