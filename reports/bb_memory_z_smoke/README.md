# Gong bivariate bicycle Z-memory benchmark

The fixed experiment used 10,000 physical shots at each of eight points.
The two Relay-BP detector views share the same physical shots and all 12
logical Z observables. The audit verified 80,000 unique physical shots,
160,000 decoder rows, 16 block cases and 192 per-observable summary rows.
Eight cases had zero block failures. The single nonconverged row was
retained in the BB144 Z-only case at p=0.003.

At p=0.003, BB72 had 36 full-view and 110 Z-only block failures. BB144 had
zero full-view and five Z-only block failures at the same p. These are
endpoint counts for the fixed shot budget and the published noise model.
The plot displays the round-normalized block probability and shows zero
cases at the transformed upper endpoint of the two-sided 95% interval.

The run executed revision `7f179948b7623b6504a0e1cba055e908b026f43c` with
run ID `2994dc60e99aa05ecac23e739698233c8752040fd0b515358fef1a6e777d5049`.
The CPU budget was eight, including the coordinator. The final compaction
coalesced 22,071 completed tasks into one durable Parquet file containing
six row groups and 1,969,425 bytes. Peak worker RSS was 263,208,960 bytes.
The peak writer buffer was 40,033,316 bytes with a 67,108,864-byte budget.

| Artifact | Contents |
| --- | --- |
| [PDF](logical_error_per_round.pdf) and [PNG](logical_error_per_round.png) | Two-panel rsmf figure and its 200 dpi rasterization |
| [Caption](caption.md) and [plot metadata](plot_metadata.json) | Construction, block metric, exact interval convention and plotted coordinates |
| [Block summary](summary.csv) and [per-observable summary](per_observable_summary.csv) | Exact any-of-12 block counts, all 12 endpoint counts, intervals and Relay convergence totals |
| [Validation](validation.json), [provenance](provenance.json) and [resolved configuration](resolved_config.yaml) | Coverage and truth checks, native build, circuit and sampling identity |
| [Run inventory](run_inventory.json) and [runtime summary](runtime_summary.json) | Local artifact checksums, Parquet inventory and resource measurements |
| [Independent audit](independent_audit.json) | Exact coverage, native comparison selections and PDF raster check |

Raw segments, circuit/DEM/model artifacts and telemetry are retained in
`results/bb_memory_z_smoke/`. The run inventory gives relative file paths
and SHA-256 digests. Run-based analysis verifies segment and artifact hashes
and replays every committed shot's truth from the full DEM.

## Reproduce the run

Run from the repository root with the pinned Conda environment and Relay-BP
F64 build. The same command can resume a compatible durable run directory.
[Environment and Relay build](../../docs/development/ENVIRONMENT.md)

```bash
export PYTHONPATH="$PWD/src"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 RAYON_NUM_THREADS=1

conda run --no-capture-output -n qec-decoder-sim \
  bash examples/bb_memory_z/run.sh examples/bb_memory_z/baseline_10k.yaml \
  --revision 7f179948b7623b6504a0e1cba055e908b026f43c

conda run --no-capture-output -n qec-decoder-sim \
  python examples/bb_memory_z/analyze.py \
  --run-dir results/bb_memory_z_smoke \
  --output-dir reports/bb_memory_z_smoke
```

Redraw from the checked-in counts with the same rsmf and TeX setup.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python examples/bb_memory_z/analyze.py \
  --counts reports/bb_memory_z_smoke/summary.csv \
  --output-dir build/bb_memory_z_redraw
```
