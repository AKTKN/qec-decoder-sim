# Rotated surface-code Z-memory benchmark

The fixed run preserves 10,000 valid physical shots at each of 12 points.
PyMatching and Relay-BP each evaluate the shared shots in `xyz` and `z_only`.
The audit verified 120,000 unique physical shots, 480,000 decoder rows and
48 aggregate cases. Every stored observable agreed with native replay of the
strict full DEM. Nineteen cases had zero logical failures. The experiment
retained all 14 nonconverged Relay-BP results, 13 in `xyz` and one in `z_only`.

The run executed revision `6ecf31ba42ccc15a081518e6b0f8f09a9f978b73` with
run ID `ebcd6708607f8a23c8480b819c652ab3c0f729faa62b4336775a16cec73b76eb`.
The CPU budget was eight, including the coordinator.

| Artifact | Contents |
| --- | --- |
| [PDF](logical_error_per_round.pdf) and [PNG](logical_error_per_round.png) | Four-panel rsmf figure and a rasterization of the PDF |
| [Caption](caption.md) and [plot metadata](plot_metadata.json) | Metric, interval method, zero-failure convention and render provenance |
| [Summary CSV](summary.csv) | Exact endpoint counts, per-round transform, confidence intervals and Relay nonconvergence |
| [Coverage audit](validation.json) | Checked shot IDs, row counts and exact truth replay |
| [Provenance](provenance.json) and [resolved science](resolved_config.yaml) | Source, package, model and sampling identities |
| [Run inventory](run_inventory.json) | Parquet checksums, storage policy and observed runtime measurements |

The raw Parquet segments, resolved configuration, runtime telemetry and
circuit/DEM/weight artifacts are retained in the local
`results/surface_memory_z_smoke/` directory. The report contains the exact
plot inputs. Use the run inventory to verify the local segments by checksum.

## Reproduce the run

With the [pinned Conda environment](../../docs/development/ENVIRONMENT.md),
run from the repository root. If the run directory already holds the
verified configuration, the same command resumes from its durable coverage.

```bash
export PYTHONPATH="$PWD/src"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 RAYON_NUM_THREADS=1

conda run --no-capture-output -n qec-decoder-sim \
  bash examples/surface_memory_z/run.sh examples/surface_memory_z/baseline_10k.yaml \
  --revision 6ecf31ba42ccc15a081518e6b0f8f09a9f978b73

conda run --no-capture-output -n qec-decoder-sim \
  python examples/surface_memory_z/analyze.py \
  --run-dir results/surface_memory_z_smoke \
  --output-dir reports/surface_memory_z_smoke
```

Regenerate the figure from the verified CSV on a machine with the pinned
rsmf and TeX setup.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python examples/surface_memory_z/analyze.py \
  --counts reports/surface_memory_z_smoke/summary.csv \
  --output-dir build/surface_memory_z_redraw
```
