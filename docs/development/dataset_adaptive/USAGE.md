# Dataset execution and inspection

Schema-v3 configurations define a named collection, its circuit sweep, and
the default stopping policy. An invocation selects a subset and can override
the policy for those cases. Distinct point and seed combinations have their
own stores. Each store admits one writer and uses the full physical DEM
and common sample prefix across its decoder cases.

## Run or continue a subset

```bash
config=reproduction/color_code/configs/chromobius.yaml
qec-benchmark preflight "$config" --distance 5 --p 0.001 --cpus 2
qec-benchmark run "$config" --distance 5 --p 0.001 --cpus 2
qec-benchmark run "$config" --distance 5 --p 0.001 --cpus 2 \
  --max-shots 1000000000 --max-errors 3200 --target-relative-ci-half-width 0.035
```

Repeat `--distance` or `--p` to select several values in one dimension.
The selection intersects the dimensions. Repeat `--decoder`, `--mode`, or
`--construction` to select those configured values. Every requested value
must be present. For a fixed budget, use `--max-shots N --max-errors none
--target-relative-ci-half-width none`. Policy updates keep the rows
already accepted. A cap below the committed count is rejected. Reissuing
a completed policy verifies the checkpoint and skips decoding.

The final `run` JSON record reports completion for the selected cases and
counts the selected and configured points and case labels separately.
Preflight checks only selected stores and estimates their maximum remaining
rows and planning storage. It leaves scientific state untouched.

```bash
dataset=reproduction/color_code/outputs/chromobius_superdense_z_uniform
qec-benchmark summarize "$dataset" --distance 5 --output build/color-summary.parquet
qec-benchmark verify "$dataset" --distance 5 --rows-per-batch 4096
```

The summary uses committed counters and validates Parquet metadata.
Verification checks committed bytes and streams the selected stores to
recount the data. The resulting snapshot carries full IDs and progress
generations. A query that needs a point with an active writer receives an
explicit busy error. Different seeds or native case variants appear as
separate rows.

## Python clients

```python
from dataclasses import replace

from qec_decoder_sim.benchmark import DatasetSpec, open_dataset, run_dataset

spec = DatasetSpec.from_yaml("reproduction/color_code/configs/chromobius.yaml")
cap = replace(
    spec.policy, max_shots=256, max_errors=None, target_relative_ci_half_width=None
)
local = replace(spec, execution=replace(spec.execution, cpus=2))
execution = run_dataset(local, distances=[5], p_values=[0.001], policy=cap)

dataset = open_dataset(execution.path)
summary = dataset.summary(distance=5)
for batch in dataset.iter_batches(distance=5, p=0.001, decoder="chromobius", mode="xyz"):
    weights = batch.decoder.correction_weight
    truth = batch.actual_obs_value
```

Reader filters are `distance`, `p`, `rounds`, `construction`, `provider`,
`decoder`, `adapter`, `mode`, `seed`, `physical_point_id`, `point_store_id`,
`sample_set_id`, and `decoder_case_id`. ID filters take full SHA-256 values.
`DatasetRunResult.complete` describes the selected invocation.
`summary()`, `iter_batches()`, and `iter_shots()` read current committed
data from the collection.

Dataset-format directories use an immutable `dataset.json` and independent
point manifests under `points/`. The 12-hex display suffix is a shortened
identity. Consumers use the reader and its typed fields for filtering.
`progress.json` is authoritative for committed counts, scientific case
descriptors, coverage and policies. `summary.json` is derived from that
generation. The initial point snapshot is in `resolved_config.yaml`.
Versions 1 and 2 continue to use `ExperimentSpec` and `open_run`.

Summary logging is the default. Use `--log-level off` for final status only
or `--log-level debug` for bounded event files. Debug retains three files
of up to 16 MiB each by default. Compact runtime evidence includes the
allocation, sampled process-tree RSS, time, decoder rows, discarded work
and durable Parquet sizes. RSS includes shared pages and metrics only
accumulate observations that were recorded.

A Wilson decision uses the committed prefix at a global 256-shot
boundary or the final cap. The shot cap is exact. An error threshold can
be crossed within the last accepted decision block. Sequential stopping
uses nominal Wilson precision.
