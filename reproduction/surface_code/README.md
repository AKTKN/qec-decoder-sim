# Relay paper surface Z memory

The pinned CX artifacts use d = r = 11. Ordinary PyMatching uses the
decomposed Z-only model. Paper Relay F64 uses the decomposed Z-only model
and the undecomposed full model, with the authors' settings. The source
count is a logical mismatch in the one Z observable.
[Reference and provenance](reference/README.md)

```bash
conda run --no-capture-output -n qec-decoder-sim \
  bash reproduction/surface_code/run.sh reproduction/surface_code/configs/pilot.yaml
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/surface_code/analyze.py \
  --run-dir reproduction/surface_code/outputs/surface_code_pilot \
  --output-dir reproduction/surface_code/outputs/pilot_report
```

The pilot uses p=0.005 and 256 shared physical shots. Its three arms
produce 768 decoder rows. The production YAMLs use the source's exact
achieved shot budgets at each p. The Sparse Blossom reference is timing data.
