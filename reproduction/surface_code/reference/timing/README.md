# Sparse Blossom timing reference

These four original `pymatching_v2.csv` datasets give elapsed microseconds
per shot for PyMatching v2.0. The [source manifest](sources.json) identifies
the immutable PyMatching benchmark commit
`e4a451ca26e02b50a1b902273690d3cb6d4360be` and exact raw bytes. The CSVs are
secondary timing references under the [upstream Apache-2.0 license](raw/LICENSE).
[Paper](https://doi.org/10.22331/q-2025-01-20-1600)

| Physical p | Published rows | CSV |
| --- | ---: | --- |
| 0.001 | 9 | [raw/p_0.001.csv](raw/p_0.001.csv) |
| 0.005 | 9 | [raw/p_0.005.csv](raw/p_0.005.csv) |
| 0.008 | 9 | [raw/p_0.008.csv](raw/p_0.008.csv) |
| 0.01 | 6 | [raw/p_0.01.csv](raw/p_0.01.csv) |

The source folder for p=0.008 contains `p_0.008_1` in its name. The p=0.01
file is headerless and ends at distance 23. The three columns in source
order are distance, physical error probability, and microseconds per shot.
Read all 33 records using the original file layout.

The timing protocol uses the Stim rotated X-memory circuit with `rounds=d`,
all four generation noise rates set to p, both detector types, and a
decomposed DEM for ordinary PyMatching. The benchmark timed in-memory
`decode_batch` after a warm-up, using at least 10,000 shots on a single M1 Max
core. The paper displays time per round after dividing the tabulated time
by d. These tables contain elapsed time only. The Relay paper's surface
Z-memory reference supplies the logical failure counts for reproduction.
[Upstream timing protocol](https://github.com/oscarhiggott/PyMatching/blob/e4a451ca26e02b50a1b902273690d3cb6d4360be/benchmarks/surface_codes/README.md)
