# Relay paper surface Z memory

The pinned CX artifact uses d = r = 11. The published PyMatching reference
uses the decomposed Z-only model. The published Relay F64 reference uses
the decomposed Z-only model and the raw full model. The source count is a
logical mismatch in the one Z observable.
[Reference and provenance](reference/README.md)

The [simulation YAML](configs/relay_surface.yaml) selects the Z-only views.
The published inventory has 15 reference arms across five probabilities.
Select a probability from the YAML for a bounded run.

```bash
qec-benchmark preflight reproduction/surface_code/configs/relay_surface.yaml --p .004
qec-benchmark run reproduction/surface_code/configs/relay_surface.yaml --p .004
python reproduction/surface_code/analyze.py \
  --dataset reproduction/surface_code/outputs/relay_surface_z_uniform \
  --output-dir reproduction/surface_code/outputs/comparison
```

The comparison uses each arm’s committed counts. The Sparse Blossom
reference supplies timing data.
