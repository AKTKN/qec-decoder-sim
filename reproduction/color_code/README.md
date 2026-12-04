# Superdense color Z memory

The pinned uniform CX generator uses four rounds per unit of distance.
The canonical configuration uses the official Chromobius 1.1.1 wheel to
evaluate the full detector view. Its correction weight is the native
quantized Möbius matching weight, declared in the decoder case descriptor.
The archived fixed-budget configurations use the historical original-prior
cost adapter. The historical d=3
collection used a decomposed graph. The current reconstruction uses the
strict raw DEM. [Reference and provenance](reference/README.md)

The [canonical sweep](configs/chromobius.yaml) selects from 117 reference
combinations of distance and probability. The original primary subset includes 12
arms. For example

```bash
qec-benchmark preflight reproduction/color_code/configs/chromobius.yaml --distance 5 --p .001
qec-benchmark run reproduction/color_code/configs/chromobius.yaml --distance 5 --p .001
python reproduction/color_code/analyze.py \
  --dataset reproduction/color_code/outputs/chromobius_superdense_z_uniform \
  --output-dir reproduction/color_code/outputs/comparison
```
