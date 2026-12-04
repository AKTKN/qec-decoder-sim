# Benchmark public Tesseract

Use `tesseract_upstream` to benchmark Tesseract on the selected raw detector
error model (DEM) view. Tesseract receives the view's coordinates, local
detector numbering, logical IDs and error priors. It owns preprocessing,
order generation, search, beam climbing and correction selection. The
simulator samples the full physical DEM and projects the detector bits
to that view. [Package installation](../package_first/INSTALL.md#tesseract)

Use `tesseract_upstream_matrix` to compare decoders on the same prepared
matrix model. It transports one error per column of the raw exact
joint-support matrix. The transport uses an index-only coordinate policy.
Choose `tesseract_upstream` for Coordinate orders or for native preprocessing
that changes the shared model's variables, priors or ordinals.

## Configuration

Use a flat `parameters` mapping with the installed `TesseractConfig` keyword
names. The simulator supplies `dem` from the selected view. An unsupported
keyword or enum fails during preparation.

| Parameters | Tested public binding defaults |
| --- | --- |
| `det_beam`, `beam_climbing`, `no_revisit_dets` | `5`, `false`, `true` |
| `pqlimit`, `det_penalty` | `200000`, `0.0` |
| `merge_errors`, `sparsify_errors` | `true`, `false` |
| `sparsify_base_degree`, `sparsify_max_degree`, `sparsify_reactivate_limit` | `-1`, `-1`, `-1` |
| `det_orders`, `num_det_orders`, `det_order_method`, `seed` | 20 generated `Index` orders with seed `2384753` when unspecified |
| `verbose`, `create_visualization` | `false`, `false` |

Omitted settings on `tesseract_upstream` use the installed binding's
defaults. With sparsification enabled, supply a positive
`sparsify_base_degree`. A reactivation limit of `-1` requests the native
heuristic. The effective setting is recorded after compilation.
[Public binding documentation](https://github.com/quantumlib/tesseract-decoder/blob/e93559ae8cd6d1679acc9812805ab4f8ed564a9b/src/py/README.md)

Use one of these order specifications per case.

- `det_orders` supplies a list of complete permutations.
  `order[position]` is a local detector ID in the chosen view. Include unused
  and trailing IDs. Set up separate cases for views or physical points
  with different literal orders. The decoder receives the list in the
  supplied sequence, including repeats.
- `num_det_orders`, `det_order_method` and `seed` request generation by
  Tesseract. The tested binding supports `Index`, `BFS` and `Coordinate`
  as generated methods. An omitted or `null` setting uses its native
  default. In native order syntax, `det_orders: []` and
  `det_orders: null` allow generation. A nonempty literal list and
  non-null generation settings are mutually exclusive. The order seed is
  independent of `sampling.root_seed`.

The matrix route retains its legacy search defaults, including
`merge_errors: false` and `sparsify_errors: false`. Set
`det_order_policy: index` for one ascending order or request
`det_order_policy: explicit` with one `det_order` permutation. With no order
settings the matrix route uses one ascending order. To use the native order
options, leave out both legacy keys. Native sparsification is compatible
when the compiled variable model and ordinal mapping pass the shared-matrix
checks.

## Outputs and memory

Each shot uses the full configured native ensemble in one decoding call.
The decoder's selected correction supplies the observable prediction and
correction weight. The adapter records `tesseract.low_confidence` from the
same invocation and independently computes `tesseract.syndrome_consistent`.
Logical mismatch is evaluated against the sampled truth.

The raw DEM route reports `cost_from_errors` from the native retained
prior model, including the effect of native merging. The matrix route sums
original log odds from the shared matrix for the verified correction
columns. The descriptor declares the scoring domain and references the
case's `weight.json` model. Changes to the scoring model or native settings
belong to separate case identities.

The prepared plan maps `files["native.json"]` to the case artifact's
relative path and SHA-256. It contains the input DEM digest, verified
native implementation, effective settings, generation provenance and
complete realized detector permutations. Keep the prepared directory as
a unit. Workers verify the realized configuration against the prepared
artifact before decoding. Use the matching simulator and native
implementation to continue a lock prepared under an earlier revision.

Preflight admits worker counts according to the available allocation and
the per-case workspace. Sequential order trials reuse search memory.
Additional orders increase retained storage and may increase decoding time.
Estimates account for the model, retained orders, native search allocations
and isolated interpreter. Read the planned memory separately from measured
process-tree RSS. A worker-count reduction preserves the requested search
settings.

An unlimited queue or accumulating diagnostics have unknown memory growth.
The default reserves 512 MiB beyond the estimated model and known scratch. The tested 64-bit binding accepts
`pqlimit: 18446744073709551615` as the unlimited queue value. Set
`execution.tuning.native_workspace_bytes` in the runtime YAML to declare
a per-instance workspace, for example `2GiB`. Preflight charges the
reservation for each live Tesseract case in each worker alongside the
normal sampler, writer and IPC budgets. The child enforces its admitted
address-space limit subject to the operating system allocation. A native
allocation failure ends the run with an error. The workspace setting is
operational and preserves scientific case identity.

The public adapter discards native console diagnostics while keeping IPC
separate. `verbose: true` still incurs the native formatting and I/O cost.
`create_visualization: true` allows the native instance to accumulate
diagnostic state in its admitted workspace. The simulator stores only its
normal case and dataset artifacts.

## Run the examples

The examples use built-in surface-code DEMs. The long-beam example has
21 generated BFS orders and a 32-shot cap. The literal example uses two
asymmetric orders for all eight detectors of its full view. The matrix
example has 21 generated Index orders on the shared, coordinate-free model.

| Campaign | Adapter and order selection |
| --- | --- |
| [native-generated.v4.yaml](../../../examples/tesseract/native-generated.v4.yaml) | Native DEM, 21 generated BFS orders, beam 50 and queue limit 2,000,000 |
| [native-literal.v4.yaml](../../../examples/tesseract/native-literal.v4.yaml) | Native DEM, two literal permutations |
| [shared-matrix.v4.yaml](../../../examples/tesseract/shared-matrix.v4.yaml) | Shared matrix, 21 generated Index orders |

With the intended environment active, set `SIM` to the absolute path of
the simulator checkout. Choose a fresh working directory for each campaign.

```sh
examples="$SIM/examples/tesseract"
work="$PWD/tesseract-demo"
mkdir -p "$work"
cp "$examples/runtime.local.yaml" "$work/"
lock="$work/prepared/benchmark.lock.json"
runtime="$work/runtime.local.yaml"
qec-benchmark prepare "$examples/native-generated.v4.yaml" --offline --output "$lock"
qec-benchmark preflight --lock "$lock" --runtime "$runtime"
qec-benchmark run --lock "$lock" --runtime "$runtime"
qec-benchmark verify "$work/results"
```

For PBS, place the work directory on storage visible to compute nodes.
Edit the copied runtime profile to select the existing environment and
site resources. To use a virtual environment, set `kind: python` and
`executable` under `scheduler.environment` with its absolute `bin/python`
path. Generate the job script after saving those settings. The example
has one physical point and emits one script.

```sh
pbs="$PWD/tesseract-pbs"
mkdir -p "$pbs"
cp "$examples/runtime.pbs.yaml" "$pbs/"
runtime="$pbs/runtime.pbs.yaml"
jobs="$pbs/jobs"
qec-benchmark preflight --lock "$lock" --runtime "$runtime"
qec-benchmark submit --lock "$lock" --runtime "$runtime" --dry-run --output "$jobs"
shard=$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["jobs"][0]["point_store_id"])' "$jobs/job-plan.json")
qsub -o "$jobs/$shard.out" -e "$jobs/$shard.err" "$jobs/$shard.pbs"
# Run after the job completes.
qec-benchmark verify "$pbs/results"
```

## Historical color-code ensemble

The September 29, 2026 color-code timing experiments used the original
full X/Z `dem_xz` for triangular `tri_optimal` Z memory. They used rounds
equal to distance and uniform circuit noise `p=0.003`. Below are the
recorded Tesseract options with the effective defaults filled in from the
original binary. The surface-code campaigns above use their own DEMs.
[Original timing report](https://github.com/AKTKN/color_code_softoutput/blob/cbe2af21d2ef5f655855af522c9d0b8cae41ceef/notes/support/native_stage1_tesseract_timing_20260929/report.md)

```yaml
parameters:
  det_beam: 20
  beam_climbing: true
  no_revisit_dets: true
  pqlimit: 1000000
  det_penalty: 0.0
  merge_errors: true
  sparsify_errors: false
  sparsify_base_degree: -1
  sparsify_max_degree: -1
  sparsify_reactivate_limit: -1
  num_det_orders: 21
  det_order_method: Index
  seed: 2384753
  verbose: false
  create_visualization: false
```

The original workspace timing bundle
`color_code_softoutput/results/decoder_timing_native_stage1_tesseract_20260929_143813/`
contains the `dem_xz.dem` and `environment.json` for each tested distance.
The archived DEM digests match the canonical Stim text. The original
Tesseract `0.1.1.dev20260910235247` extension has SHA-256
`b4c11a5cc2dcef2599c28199180d9a90fc4d438c56be47128bca5a3e229e23b0`.
Compiling each DEM with that binary recovered all 21 permutations in this
sequence for every distance below. The tested public wheel compiled the
same arrays element for element.

```text
R F F R F F F R R F R R F R F F F R F F F
```

`F` expands to `[0, 1, ..., D-1]` and `R` to `[D-1, ..., 1, 0]`.
The table records SHA-256 over compact JSON arrays of these literal orders
with no trailing newline. The checks used compilation only. Read the
historical reports for the original sampling and timing measurements.

| Distance | D | Canonical model SHA-256 | Literal order list SHA-256 |
| ---: | ---: | --- | --- |
| 5 | 90 | `38b52faed721fd6c3c40f517c1614c497995c577ee3ffc790568eccd6bca2eed` | `f746e1c946d3c5d9aff13b02d3081e29de5d368bdf73587463555b4da3a6d2ff` |
| 7 | 252 | `a5b0102fcabb17d2d100c2715fd22d1afd84724a0803caa8603a531d9945fa7b` | `a89526e146fbdba53ecfcf407ebd742700e1cce87df73fd7f8275f4729d596a7` |
| 9 | 540 | `3e84dfac86cc5e0b7a4bdcaefb59de008fdc0642709da666e87a3e9bfe762ab2` | `e07124b0fdbc3cff7a9beb4fa937e78bd59ed1af92424a89296d9e55e158c00f` |
| 11 | 990 | `da38665500cd135cd2f91b5f7d75c6f86aff1a82e5c94e4172246fd362467656` | `cafc33291b883f4d709ba80ed336c704269a085eea4c318fd97daf04c3aa5c43` |
| 13 | 1638 | `2be2356ab78d6fc907f836d961e14710621ee28fb7a4bcfb90f2391a860dd728` | `00dcb5857d0800955c29681ac5c55a3af57f0bef20dabc1a57ac47260e4764c3` |
| 15 | 2520 | `7903d3517b9f98c3e49d7016540c8c89bd9f70e7c37f397aa236b5fa14a1ed6c` | `8631b75fed3be2e73ed8c0dfb7217cdaf0b592925071401536a4eaf5dedecd54` |
| 17 | 3672 | `051f815fc64af6eea92a09f8173ab2c73dfa2fccabbf91ff435637c089d8d507` | `ab68b1967688172d49c3020c31ac6caadf01ebdf30677712f82910ae8d2b248e` |

## Historical BB144 ensemble

The December 2025 `tesseract-long-beam` Sinter run used the same beam,
queue, climbing, revisit and merge settings on Z-only BB144 memory
(`[[144,12,12]]`, 12 rounds, SI1000, and `p=0.0005, 0.001, 0.002, 0.003`).
The reconstructed Z projection and Stim 1.15.0 DEM matched the four
archived Sinter strong IDs. Each DEM had 936 detectors, 12 observables and
8,784 error instructions. [Archived configuration and results](https://github.com/AKTKN/qldpc_bp_project/tree/83988504d9e676176017f3f96485c6c8584a641b/qldpc_bp/results/retesseract_benchmark/long_beam)

The original Tesseract `0.1.1.dev20251113222502` module
(`9f535d65dee10e714108ca76c0fca4dfc162ff1e2d33b826ea79da2dfc176e8a`)
generated the 21 Index directions below with seed `2384753`. Its random
stream produced a different sequence from the later color-code recipe.
Pass these orders as literal lists when using the current binding with the
recovered BB144 view.

```text
R F R F R F R R F R R R F F F R F F R R R
```

The compact JSON array of these complete 936-detector permutations has
SHA-256 `3ef0096d0b46eba0fb51e8a5deed5988aa602b458a07a7a3e7d5e4c9bc7398a4`.
The recovered DEM at `p=0.001` has SHA-256
`d47aa78e43eea1163039df6d928e0cbe2072af7c68a6456b16484471337845cf`.
A bounded smoke with the current official wheel used that DEM and the
recovered literal orders. The historical benchmark's performance and
sampling results remain those of the original run.
