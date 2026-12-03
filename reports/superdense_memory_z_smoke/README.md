# Superdense color Z-memory benchmark

The fixed experiment used 10,000 physical shots at each of 16 points.
Both Chromobius detector views share the same shots and observable truth.
The audit verified 160,000 unique physical shots, 320,000 decoder rows,
and 32 cases. All cases had observed logical failures. The smallest
endpoint counts were 3 in `xyz` and 2 in `z_only` at distance 9 and
p=0.0008. Every curve increased over the four sampled p values.

The run executed revision `7f179948b7623b6504a0e1cba055e908b026f43c` with
run ID `d127875907315e15d3b420c636ba32da7c427fd6a8729060b75dd7f66afe07a3`.
The eight-CPU budget includes the coordinator. The runtime committed 2
Parquet files containing 10 row groups and 2,348,138 bytes. The execution
telemetry recorded a peak worker RSS of 188,080,128 bytes and a peak
writer buffer of 66,868,576 bytes against a 67,108,864-byte buffer budget.

| Artifact | Contents |
| --- | --- |
| [PDF](logical_error_per_round.pdf) and [PNG](logical_error_per_round.png) | Two-panel rsmf figure and its 200 dpi rasterization |
| [Caption](caption.md) and [plot metadata](plot_metadata.json) | Construction, metric, exact interval convention and plotted coordinates |
| [Summary CSV](summary.csv) and [validation](validation.json) | Exact endpoint counts, per-round transform and committed coverage |
| [Provenance](provenance.json) and [resolved configuration](resolved_config.yaml) | Provider, native build, circuit, sampling and execution identity |
| [Run inventory](run_inventory.json) and [runtime summary](runtime_summary.json) | Local artifact checksums, Parquet inventory and observed resource use |
| [Independent audit](independent_audit.json) | Exact coverage, native comparison selections and PDF raster check |

Raw segments, circuit/DEM/model artifacts and telemetry are retained in
`results/superdense_memory_z_smoke/`. The run inventory gives relative file
paths and SHA-256 digests. Run-based analysis verifies the segment and
artifact hashes and replays every committed shot's truth from the full DEM.

## Reproduce the run

Run from the repository root with the pinned Conda environment and the
original-prior Chromobius build. The same command can resume a compatible
durable run directory. [Environment setup](../../docs/development/ENVIRONMENT.md) · [Chromobius build](../../docs/development/code_family_extension/CHROMOBIUS_BUILD.md)

```bash
export PYTHONPATH="$PWD/src"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 RAYON_NUM_THREADS=1

conda run --no-capture-output -n qec-decoder-sim \
  bash examples/superdense_memory_z/run.sh examples/superdense_memory_z/baseline_10k.yaml \
  --revision 7f179948b7623b6504a0e1cba055e908b026f43c

conda run --no-capture-output -n qec-decoder-sim \
  python examples/superdense_memory_z/analyze.py \
  --run-dir results/superdense_memory_z_smoke \
  --output-dir reports/superdense_memory_z_smoke
```

Redraw from the checked-in counts with the same rsmf and TeX setup.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python examples/superdense_memory_z/analyze.py \
  --counts reports/superdense_memory_z_smoke/summary.csv \
  --output-dir build/superdense_memory_z_redraw
```
