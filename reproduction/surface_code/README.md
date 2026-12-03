# Relay paper surface Z memory

The pinned CX artifact uses d = r = 11. Ordinary PyMatching uses the
decomposed Z-only model. Paper Relay F64 uses the decomposed Z-only model
and the raw full model, with the authors’ parameters. The source count
is a logical mismatch in the one Z observable.
[Reference and provenance](reference/README.md)

The [canonical sweep](configs/relay_surface.yaml) covers five
probabilities and 15 reference arms. For a selected condition, use

```bash
qec-benchmark preflight reproduction/surface_code/configs/relay_surface.yaml --p .005
qec-benchmark run reproduction/surface_code/configs/relay_surface.yaml --p .005
python reproduction/surface_code/analyze.py \
  --dataset reproduction/surface_code/outputs/relay_surface_z_uniform \
  --output-dir reproduction/surface_code/outputs/comparison
```

The comparison uses each arm’s committed counts. The Sparse Blossom
reference supplies timing data.
