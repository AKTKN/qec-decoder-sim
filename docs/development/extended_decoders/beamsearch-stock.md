# Benchmark the upstream BeamSearch decoder

`beamsearch_stock_matrix` uses IonQ's public
`beam_search_decoder.BeamSearchDecoder` on a prepared matrix model.
Build BeamSearch separately in the Python environment that runs the jobs,
then install the simulator. The in-place build is importable through that
environment's path-only registration. [Build and import instructions](../package_first/INSTALL.md#beamsearch)

## Settings and outputs

The campaign's `preprocessing` selects the matrix model for each detector
view. The examples use the raw DEM with exact merging by detector and
observable support. BeamSearch receives the prepared check matrix
and its priors. The simulator samples the full physical DEM and selects
the syndrome for each view using its detector map. The correction is
scored against the same prepared model, including tracked logical
observables.

| Public parameter | Default | Effective value when set to zero |
| --- | ---: | ---: |
| `initial_iters` | 30 | 0 |
| `iters_per_round` | 20 | 0 |
| `max_rounds` | 10 | 1 |
| `beam_width` | 8 | 8 |
| `num_results` | 1 | 5 |

`num_results` controls the native search and each call returns one
correction. Prepared cases record the requested and effective values, and
worker compilation checks the binding's read-back settings. Unknown
parameters and configurations outside the supported native dimensions or
numerical domain fail explicitly. Priors must be in `(0, 1)` with finite
native odds. Preflight estimates per-case workspace from the model, beam
width, round count and native allocation layout. The supervised child
uses a 64-bit Linux ABI with 32-bit native integers.

The simulator multiplies the returned correction by `O` over GF(2) to
predict observable flips and sums the selected variables' original-prior
log odds for the correction weight. The Boolean
`beamsearch.syndrome_consistent` records whether the correction matches the
input syndrome. BeamSearch's branch-local diagnostics and the historical
patched counters are unavailable through this adapter. The benchmark's
generic elapsed timing includes adapter work.

The lock records the loaded wrapper, extension and consumed helper
dependencies by file hash. Preflight reports where it found those files.
After changing BeamSearch, prepare a new lock with the environment that
will run it.

## Native lifetime

Each worker owns a persistent child process for stock BeamSearch. Positive
`initial_iters` uses one native decoder instance for that case in each
worker. With `initial_iters: 0`, the worker constructs a fresh instance
for each shot inside the same child. In direct tests the stock binding
could retain a previous correction when no initial sweep rewrote it.
Fresh construction reproduced the same correction across the tested
histories.

The pinned upstream source increments an uninitialized sparse bookkeeping
field during graph insertion. The search reads row and column degrees
from separate headers. Bounded replay checks establish observed agreement
for the tested build and settings. The process boundary contains native
crashes and allocation failures, which end the run with an execution
error. [Upstream sparse matrix implementation](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/src_cpp/sparse_matrix_base.hpp) ·
[Upstream native search](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/src_cpp/beam_search.hpp)

## Run the examples

The [BB72 example](../../../examples/beamsearch_stock/bb72.v4.yaml) selects
the Z-only view of the builtin Gong BB72 memory circuit at six rounds and
`p=0.003`. The [wide example](../../../examples/beamsearch_stock/bb144-wide.v4.yaml) applies the
`beam64_32res_640iters` search settings to both annotated views of the
builtin Gong BB144 memory circuit. In that example, `xyz` uses the full
detector set and `z_only` uses the Z-detector projection. Its budget is eight
physical shots, shared across the two views.
[Wide-beam settings in the upstream study](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/simulation_functions.py)

Set `SIM` to the simulator checkout and activate the environment with the
external BeamSearch build. Choose a fresh directory for each campaign.
Use `bb144-wide.v4.yaml` in the same commands for the wide configuration.
The tested wide model needed a larger allocation than the automatic 2 GiB
fallback. For a local host with sufficient available RAM, set
`execution.memory_limit: 2240MiB` in the copied runtime profile. The PBS
example requests 8 GiB. Preflight checks the available allocation before
starting the workers.

```sh
examples="$SIM/examples/beamsearch_stock"
work="$PWD/beamsearch-bb72"
mkdir -p "$work"
cp "$examples/runtime.local.yaml" "$work/runtime.yaml"
lock="$work/prepared/benchmark.lock.json"
runtime="$work/runtime.yaml"

qec-benchmark prepare "$examples/bb72.v4.yaml" --offline --output "$lock"
qec-benchmark preflight --lock "$lock" --runtime "$runtime"
qec-benchmark run --lock "$lock" --runtime "$runtime"
qec-benchmark verify "$work/results"
```

## Submit with PBS

Place the prepared directory, BeamSearch checkout, Python environment
and results path on storage visible to compute nodes. Edit the copy of
`runtime.pbs.yaml` to select site resources and the environment you
already prepared. For a venv, set `kind: python` and the absolute
`bin/python` path under `scheduler.environment`. For Conda, set the
environment name. Perform the installation and build on a site-approved
node.

```sh
pbs="$PWD/beamsearch-pbs"
mkdir -p "$pbs"
cp "$examples/runtime.pbs.yaml" "$pbs/runtime.yaml"
runtime="$pbs/runtime.yaml"
jobs="$pbs/jobs"

qec-benchmark preflight --lock "$lock" --runtime "$runtime"
qec-benchmark submit --lock "$lock" --runtime "$runtime" --dry-run --output "$jobs"
shard=$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["jobs"][0]["point_store_id"])' "$jobs/job-plan.json")
qsub -o "$jobs/$shard.out" -e "$jobs/$shard.err" "$jobs/$shard.pbs"
# Run after the job completes.
qec-benchmark verify "$pbs/results"
```

Each example has one physical point and renders one PBS script. The
rendered job uses the selected interpreter in isolated mode, so the
environment's absolute registration path must resolve on the compute
node.

## Existing cases

Select `beamsearch_stock_matrix` when preparing a new experiment against
the upstream module. If you copy a historical configuration, update its
adapter ID and remove any requests for patched metadata or select only
`beamsearch.syndrome_consistent`. Prepare a separate lock so the dataset
records the new implementation and metadata contract.

`beamsearch_matrix` denotes the instrumented binding used for historical
experiments. Use its recorded environment to continue those runs. Cases
prepared with the retired `beamsearch_upstream_matrix` also require their
recorded simulator and decoder environment.
[Historical native release](native_sources.md)
