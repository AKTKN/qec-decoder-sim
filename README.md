# qec-decoder-sim

`qec-decoder-sim` benchmarks quantum error correction decoders on Stim
circuits. It shares physical shots across decoder cases, records per-shot
predictions, correction weights, and decoder metadata, and checkpoints runs
for local multiprocessing and single-node PBS jobs. The package also retains
its legacy Sinter experiment tools.

## Install

Activate a Python environment and install the simulator with pip.

```sh
python -m pip install '.[benchmark]'
```

Install the catalog and the selected decoder implementations independently.
Use `tesseract_upstream` for native Tesseract benchmarks and
`tesseract_upstream_matrix` for shared-matrix comparisons.
[Tesseract configuration and campaigns](docs/development/extended_decoders/tesseract.md)

For IonQ's upstream BeamSearch binding, select `beamsearch_stock_matrix`
after building the external module in the selected environment.
[BeamSearch installation](docs/development/package_first/INSTALL.md#beamsearch) ·
[BeamSearch campaigns](docs/development/extended_decoders/beamsearch-stock.md)

### Reproduce the historical cluster environment

From a committed checkout, run the bootstrap on a local machine or a
site-approved login or build node with Conda available.

```bash
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only
```

The bootstrap uses the Python 3.12 Conda environment `qec-decoder-sim`, builds
and installs a wheel, and records the installed package and native binary
identities. Runtime pins include Stim and Sinter 1.16.0 and PyMatching 2.4.0.
The bootstrap installs the official Relay-BP 0.3.0 and Chromobius 1.1.1
wheels and verifies their native binary digests. An existing same-version
source build is replaced by the release wheel. See the
[runtime requirements](requirements/cluster-runtime.txt) and
[decoder wheel requirements](requirements/cluster-decoder-wheels.txt).

See the [development environment guide](docs/development/ENVIRONMENT.md) for
worktree testing and the TeX and PDF rasterizer setup used to render the
`rsmf` reports. Decoding runs need no TeX installation.

## Circuit providers and decoders

| Circuit recipe | Validated decoder pairings |
| --- | --- |
| Stim rotated surface Z memory | PyMatching and Relay-BP in `xyz` and `z_only` |
| Superdense color Z memory | Upstream Chromobius via `chromobius_stock` in both views, with Relay-BP also verified through the public API |
| Gong bivariate bicycle Z memory | Relay-BP in both views for BB72 and BB144, with all 12 logical observables retained |
| Pinned Relay paper circuits | PyMatching and the opt-in Relay CheckMatrices adapter for surface, and the CheckMatrices adapter for BB144 |

Circuit recipes and decoder choices are independent. PyMatching requires a
strict graphlike decomposition. Chromobius requires a compatible color-code
DEM with detector basis and color annotations. The [preflight command](#run-locally)
checks that the selected cases can compile before workers start.

## Run locally

The small surface example shares 32 physical shots across four decoder/view
cases. Run from the repository root after installation.

```bash
qec-benchmark preflight examples/surface_memory_z/small.yaml
qec-benchmark run examples/surface_memory_z/small.yaml
```

`python -m qec_decoder_sim.benchmark` provides the same commands. YAML sets
the circuit, sampling budget and seed, decoder settings, execution budget,
and output path. Version 1 supports the accepted surface configuration.
Version 2 makes the circuit provider and each decoder's selected views
explicit. See the [surface](examples/surface_memory_z/baseline_10k.yaml) and
[Gong BB](examples/bb_memory_z/baseline_10k.yaml) fixed-budget examples and the
[superdense color dataset](reproduction/color_code/configs/chromobius.yaml).
The [accepted fixed-budget color example](examples/superdense_memory_z/baseline_10k.yaml)
uses the historical original-prior installation.
Relative paths resolve from the YAML directory. `execution.cpus` includes
the coordinator. CPU and batching changes preserve physical sample identity.

### Runtime allocation

Omit these settings or use `auto` to size the worker pool, tasks and IPC result
queue from the discovered CPU and memory allocation.

```yaml
execution:
  cpus: auto
  memory_limit: auto
  tuning:
    task_shots: auto
    decoder_microbatch_shots: auto
    max_in_flight_tasks: auto
    ipc_buffer_bytes: auto
```

`execution.tuning.ipc_buffer_bytes` accepts a positive integer in bytes or a
size using `B`, `KiB`, `MiB`, `GiB` or `TiB`. It sets a memory reservation limit for outstanding
results. A `64MiB` cap reproduces the previous queue limit for comparisons.
The [PBS runtime guide](docs/development/package_first/PBS.md#ipc-budget-and-task-sizing)
shows a 96-CPU example, plan diagnostics and continuation commands.

## Portable campaigns

Schema 4 prepares builtin and catalog sources for the same installed local
and PBS workflow. It records resolved decoder parameters, input identities and
implementation fingerprints in a relocatable lock. Standard adapters and
MERO-BP share the public decoder API. The numerical engines are installed as
separate packages.

See the [portable campaign guide](docs/development/platform_integration/campaign.md)
for preparation, execution, resume, and public API entry points.
Use the shell launcher to prepare and submit campaigns on a PBS site with
Python available on compute nodes. [PBS workflow](docs/development/package_first/PBS.md)

## Python API and external decoders

Client code can import the installed package from its own repository. Pass
the path to the [small surface YAML](examples/surface_memory_z/small.yaml)
to run this example. Keep the `__main__` guard when using spawned workers.

```python
from sys import argv

from qec_decoder_sim.benchmark import ExperimentSpec, run

if __name__ == "__main__":
    result = run(ExperimentSpec.from_yaml(argv[1]))
    for batch in result.iter_batches(decoder="relay_bp", mode="xyz"):
        print(batch.shot_id, batch.decoder.metadata["relay_bp.iterations"])
```

Register a custom adapter in YAML as `module:factory`. The module must be
importable in the worker environment. The factory receives a `PreparedView`
and resolved parameters. It returns a decoder with a `DecoderDescriptor`
and a `decode_batch(detectors)` method returning a `DecoderBatch`. The
[external adapter example](examples/surface_memory_z/external_client.py)
declares and reads a typed custom metadata column. The
[Relay-on-color example](examples/relay_color/external_client.py) shows how
to compose `CircuitSpec` and `DecoderSpec` using `build_circuit`,
`prepare_circuit`, and `compile_decoder`.

## Prepare DEM matrices

The core package converts a Stim detector error model (DEM) without decoder
packages.

```python
from qec_decoder_sim.dem_manager import build_dem_matrices

model = build_dem_matrices("error(0.01) D0 L0\nerror(0.02) D0 L0")
H, O, priors = model.H, model.O, model.priors
```

The default combines mechanisms with equal detector and observable supports
using their XOR probability. Use `DemMatrixSpec(merge_policy="none")` to keep
one column per flattened error instruction. Correction costs sum log odds
from the chosen model's original effective priors. Raw and merged models
have different correction variables when merging combines columns.

Opt in to matrix Relay-BP per case in a schema-version-3 configuration.
The empty `preprocessing` mapping selects the exact default.

```yaml
decoders:
  - id: relay_merged
    adapter: relay_bp_matrix
    views: [z_only]
    preprocessing: {}
```

An opted-in external factory reads `view.matrix_model` for its already
projected detector view. Physical shots still come from the full raw DEM.
The [surface example](examples/dem_matrix_client/small.yaml) pairs native
Relay-BP with an installable external adapter on the same prepared model.
The [BB72 example](examples/dem_matrix_client/merged_bp.yaml) runs the legacy,
explicit unmerged, and exact merged Relay cases. See the
[DEM matrix guide](docs/development/dem_manager/USAGE.md) for installation,
adapter migration, and saved model inspection.

## Read results and resume

`open_run(path)` opens committed results without decoding again.
`iter_batches()` reads contiguous shot ranges from typed Parquet segments.
Each batch carries evaluated truth, `estimated_obs_value` (`bool[B, K]`),
`correction_weight` (`float64[B]`), and any declared metadata. The decoder
receives only detector data. The `xyz` and `z_only` views draw from the
same strict full-DEM sample, with `z_only` selecting Z detectors.

Each manifest records the correction weight definition, model hash and
metadata schema for its cases. PyMatching scores original prior log odds for
pre-correlation merged graph edges. Standard Relay-BP scores them for raw DEM
mechanisms. The stock Chromobius adapter records the quantized Möbius
matching weight from the same invocation as the observable prediction. The
historical Chromobius adapter scores original merged Möbius graph edges.
The paper Relay adapter uses the pre-clamp CheckMatrices
effective priors for its stochastic variables. Relay records
`relay_bp.iterations` (`uint32[B]`) and `relay_bp.converged` (`bool[B]`).
Endpoint counts include all evaluated shots. BB reports include block and
per-observable counts.

Keep the run directory on persistent POSIX storage. Reissue the same `run`
command to resume from the durable checkpoint. The coordinator validates
the scientific and installed dependency identities and commits bounded,
coalesced segments. Node-local scratch can stage writes. After an
interruption, read committed batches or resume to refresh the summary.

## Datasets and PBS reproduction

Schema-v3 sweeps store independent physical point and seed combinations
under one named dataset. Select conditions with repeated `--distance`
and `--p` flags. Each case can stop by a shot cap, a mismatch threshold,
or nominal 95% Wilson precision. The [dataset guide](docs/development/dataset_adaptive/USAGE.md)
covers subsets, policy changes, compact runtime logging, and the typed
`open_dataset` summary and batch methods.

The [paper reproduction guide](reproduction/README.md) contains the
canonical Relay surface and BB144 and Chromobius superdense color
configurations. Comparisons use the simulation's actual committed
counts and the pinned reference's own counts.

Follow the [PBS deployment handoff](docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)
for installation, job allocation and continuation. The
[dataset status](docs/development/dataset_adaptive/STATUS.md) records
local validation and the remaining compute-node pilot.

## Accepted benchmarks and development

The accepted [surface](reports/surface_memory_z_smoke/README.md),
[superdense color](reports/superdense_memory_z_smoke/README.md), and
[Gong BB](reports/bb_memory_z_smoke/README.md) reports contain rendered
figures, verified counts, provenance, and rerun commands.

See the [benchmark design](docs/architecture/benchmark_platform_v1_design.md),
[code-family architecture](docs/development/code_family_extension/ARCHITECTURE.md),
and [repository status](STATUS.md) for implementation contracts and
verification records. The legacy Sinter runner is under
[`src/qec_decoder_sim/runner/`](src/qec_decoder_sim/runner/), with circuit
generation, sampling, and experiment launchers in
[`scripts_shell/`](scripts_shell/). Decoder post-selection experiments live
under [`relay-post-selection/`](relay-post-selection/).
