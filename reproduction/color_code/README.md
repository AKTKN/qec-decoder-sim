# Superdense color Z memory

This recipe uses the pinned uniform CX generator with full detector input
and four extraction rounds per unit of distance. The native Chromobius fork
supplies the original Möbius prior cost alongside the predicted observable.
The historical d=3 decomposition-first tasks used a different graph from the
strict raw DEM selected here. [Reference and provenance](reference/README.md)

```bash
conda run --no-capture-output -n qec-decoder-sim \
  bash reproduction/color_code/run.sh reproduction/color_code/configs/pilot.yaml
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/color_code/analyze.py \
  --run-dir reproduction/color_code/outputs/color_code_pilot \
  --output-dir reproduction/color_code/outputs/pilot_report
```

The pilot uses d=3, r=12, p=0.003 and 256 physical shots. The primary
production cases cover d=3/5/7/9 and p=0.001/0.002/0.003. The reference
selection preserves all 117 source rows.
