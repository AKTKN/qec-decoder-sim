# Relay paper BB144 Z memory

The pinned BB144 circuit uses 12 rounds and preserves all 12 Z observables.
Both Relay F64 views use the paper's raw-DEM CheckMatrices route. The
endpoint numerator counts shots with any observable mismatch. The plot
passes the block rate and `values=12` to the source's Sinter transform.
Nonconvergence and its union with logical mismatch are separate counts.
[Reference and provenance](reference/README.md)

```bash
conda run --no-capture-output -n qec-decoder-sim \
  bash reproduction/bb_code/run.sh reproduction/bb_code/configs/pilot.yaml
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/bb_code/analyze.py \
  --run-dir reproduction/bb_code/outputs/bb_code_pilot \
  --output-dir reproduction/bb_code/outputs/pilot_report
```

The pilot uses p=0.005 and 256 physical shots, giving 512 rows across both
views. `configs/standard_bb72.yaml` exercises the separate standard Gong
BB72 provider. The Relay author CSV supplies primary BB144 counts.
