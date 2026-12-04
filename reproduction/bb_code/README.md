# Relay paper BB144 Z memory

The pinned BB144 circuit uses 12 rounds and 12 ordered Z observables. Both
Relay views use the raw-DEM CheckMatrices route. Endpoint errors count
shots with any observable mismatch. Figures use the source Sinter
transform with `values=12`. The analysis reports Relay nonconvergence
and its union with mismatches separately. [Reference and provenance](reference/README.md)

The [simulation YAML](configs/relay_bb144.yaml) selects the Z-only view
at five probabilities. The published inventory covers 10 reference arms
across both views.

```bash
qec-benchmark preflight reproduction/bb_code/configs/relay_bb144.yaml --p .005
qec-benchmark run reproduction/bb_code/configs/relay_bb144.yaml --p .005
python reproduction/bb_code/analyze.py \
  --dataset reproduction/bb_code/outputs/relay_bb_z_uniform \
  --output-dir reproduction/bb_code/outputs/comparison
```

[Standard BB72](configs/standard_bb72.yaml) is a separate Gong-provider
pilot. The Relay publication reference applies to BB144.
