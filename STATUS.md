# Repository status

## Original stable-main integration

The stable baseline contains the three completed workstreams in their
original order. The previous `origin/main` at
`cea5670142301cf832a17da05586929034068dd0` is an ancestor of all three tips.
They form one linear history.

| Workstream | Original tip | State |
| --- | --- | --- |
| `feat/benchmark-platform-v1` | `b0f320f88f2dba060e27310f99a74b4f08729544` | P08 surface benchmark accepted |
| `feat/code-family-extension` | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` | E07 superdense color and Gong BB benchmarks accepted |
| `feat/pbs-paper-reproduction` | `abe4fc743bea21333a5837ba846ba53a9c76dbfe` | R06 published and ready for a compute-node pilot |

The metadata-aware benchmark supports deterministic shared shots, typed
decoder results, adaptive single-node multiprocessing, durable checkpoints,
resume, and compacted columnar storage. Built-in circuit providers cover
surface, superdense color, and bivariate bicycle codes. Built-in decoder
adapters cover PyMatching, Relay-BP, and Chromobius with the
[supported pairings](README.md). Reproduction workflows add pinned reference
circuits and counts, PBS resource detection, and analysis configurations.

## Baseline integration verification

The tested application and experiment inputs match the R06 tip above.
Integration refreshes documentation and removes five obsolete generated
setuptools metadata files. The tested package tree is
`929a14cfe922e8f73edc452a9c19366ed664d231` in Git.

| Gate | Result |
| --- | --- |
| Reference acquisition and verification | `python -m reproduction.common.references fetch --role circuit` and `verify --role counts --role circuit` exited 0. Ten pinned circuit files and the tracked count sources verified. |
| First-party regression | `python -m pytest tests -q -rs --tb=short` exited 0 with 433 passes, zero failures, and one skip. The legacy missing-Chromobius import test skips when Chromobius is installed. Required native tests ran, including the stock-versus-pinned Chromobius comparison. One expected legacy bit-flip model warning was reported. |
| Build and install | `python -I -m build --wheel --no-isolation` built `qec_decoder_sim-0.1.0-py3-none-any.whl` from isolated release inputs. An isolated install passed `pip check`, both CLI entry points, a 128-row preflight, and the vendor package-data readback. |
| External client and native smoke | `scripts/dev/check_benchmark_wheel.py` passed the `surface`, `relay-color`, and `cluster-native` fixtures from outside the checkout with `PYTHONPATH` unset. Spawned workers imported the installed wheel. The fixtures committed 64, 64, and 160 rows respectively. |

The regression used CPython 3.12.16 in `qec-decoder-sim` with an isolated
`ldpc==2.4.1` and `tqdm==4.67.1` test overlay for optional legacy BPLSD
coverage, plus a separate stock Chromobius 1.1.1 module for native comparison.
The test runner recorded identical 328-file snapshots before and after
execution. The manifest SHA-256 is
`4a3237cd0b964b7ce89ccdc6128ba03807da91b8852e00b5ea8fd47c51001afe`.
The verification wheel SHA-256 is
`6ef80f52f42be9f967f46fd289d47d9e27e695c0479e5a8b6c2688494f3e6a27`.
Independent science and deployment reviews checked the preserved history and
reports, the release input hashes and wheel contents, and the documented
installation and PBS commands. Both reviews found no release blockers.
Local raw logs and manifests are under `build/main-verify/`.

## Accepted benchmarks

| Report | Valid physical shots | Decoder rows | Aggregate cases |
| --- | ---: | ---: | ---: |
| [Surface rotated-memory Z](reports/surface_memory_z_smoke/README.md) | 120,000 | 480,000 | 48 |
| [Superdense color Z memory](reports/superdense_memory_z_smoke/README.md) and [Gong BB Z memory](reports/bb_memory_z_smoke/README.md) | 240,000 total | 480,000 total | 48 total |

Earlier implementation and verification records remain in the
[surface status](docs/development/SURFACE_STATUS.md),
[surface verification ledger](docs/development/VERIFICATION_LOG.md),
[extension status](docs/development/code_family_extension/STATUS.md), and
[cluster reproduction status](docs/development/cluster_reproduction/STATUS.md).
The fixed-budget R06 reproduction configuration is anchored to scientific
execution revision `e07599674f8458418d9e87c494633ddc29fcf223`.

## Cluster and dataset status

The stable-main workflow retains its historical R06 gate and pilot
evidence. See the [original R06 handoff](https://github.com/AKTKN/qec-decoder-sim/blob/bba3215e4c0eb17b684d3967e0506cf480b34cab/docs/development/cluster_reproduction/CLUSTER_HANDOFF.md).

Workstream D and the configurable PBS submission script are integrated on
`main`. The pinned deployment checkout is `d7051273a81d44eb6af568b1eb2a67569f9f03c9`. The
installed wheel built from `97a7dc5d2f438ec1463e7d31be2ee63473d8ddfc` verifies against that checkout.
Dataset sweeps support adaptive continuation, compact logs, and reference
comparisons using each simulation's committed counts.

The status is `READY_FOR_CLUSTER_PILOT`. The
[dataset verification ledger](docs/development/dataset_adaptive/VERIFICATION_LOG.md)
records the merge validation, installed pilots and portable comparisons.

Actual PBS allocation, compute-node execution, and shared-filesystem
checkpoint behavior are the remaining cluster pilot checks. Follow the
[current cluster handoff](docs/development/cluster_reproduction/CLUSTER_HANDOFF.md).

## Upstream decoder wheels

The upstream-wheel bootstrap is integrated on `main` and uses official
PyPI wheels for Relay-BP 0.3.0 and Chromobius 1.1.1. The canonical color
sweep uses `chromobius_stock`, whose correction weight is the native
quantized matching weight. The original-prior adapter remains available
for historical runs.

The tested executable revision is
`127bfe444fac9093d337e13de423bfb67c49819e`. Local bootstrap migration,
fresh Conda installation, installed-wheel checks, and three bounded
simulated PBS launches passed. The current tuned Relay configurations
ran successfully locally. At that revision, the analyzer required the
published Relay recipes for comparison. The
[verification record](docs/development/cluster_reproduction/VERIFICATION_LOG.md#upstream-decoder-wheels--2026-12-04-jst)
details the reference fixtures and the remaining compute-node gate.

## Editable reproduction configurations

The editable reproduction workflow is integrated on `main`. Executable
revision `e1506f4fb7aa7ef4853559b0fef55ad2af49be3c` passed local wheel and
simulated PBS checks with the edited Surface, Color and BB144 YAMLs. The
planner uses the configured points, views and shot cap. Dataset comparisons
use each case's committed settings and record differences from the published
recipe.
The deployment status is `READY_FOR_CLUSTER_PILOT`.
[Verification record](docs/development/cluster_reproduction/VERIFICATION_LOG.md#editable-reproduction-configurations--2026-12-04-jst)

## DEM manager integration

The DEM manager is integrated on `main`. It adds standalone sparse
DEM conversion, v3 matrix preparation and an opt-in native Relay F64
consumer. It preserves the accepted sampling and legacy decoder models.
Eight baseline stores retained their original identities and committed
prefixes during continuation. The release checks include a verified wheel,
312 bounded native pilot rows, and two local simulated PBS launches.
The merged tree passed 660 tests on the tracked reproduction configurations.

See the [integration handoff](docs/development/dem_manager/HANDOFF.md) and
[verification status](docs/development/dem_manager/STATUS.md).

## Platform integration

The platform feature branch is **READY_FOR_CLUSTER_PILOT**. It owns the
standalone decoder registry and API, catalog and portable DEM inputs, MERO
matrix adapter, and common schema-4 local and PBS frontend. The final
executable is `f4b618bd7cdbb4e4fcc904748b78d70f8e66c8e2`. The locally
verified fixed-shot subset covers 24 points and 1,280,000 decoder rows.
See the [verification and release receipts](docs/development/platform_integration/verification.md)
and the [prepared campaign commands](docs/development/platform_integration/campaign.md).

The offline deployment bundle and local PBS continuation checks passed.
Actual compute-node scheduler validation awaits a working cluster login.
Figure state is **AWAITING_USER_REVIEW**.

## Extended decoder integration

`feat/extended-decoders` adds PriorTilt, BeamSearch and Tesseract to the
standard registry. The extended MERO campaign uses the shared raw matrix
model and schema-4 dataset with all five decoders. The Tesseract case also
verifies its matrix-linked DEM transport and error-index mapping.

The extended offline release records the exact native wheels, installed
files and platform requirements. Its bounded BB72 and BB144 verification,
cluster preparation and PBS launch instructions are part of the paired
MERO `feat/extended-decoder-campaign` handoff. See the [native audit](docs/development/extended_decoders/native_sources.md)
and the [adapter contract](docs/development/extended_decoders/contracts.md).

## Package-first deployment

Install the simulator, catalog and selected native decoders independently
with pip. Schema-4 preparation records the current case implementations,
and the shell launcher prepares and submits generic PBS campaigns. The
extended archive remains available for reproducing its historical cases.
[Installation](docs/development/package_first/INSTALL.md) · [PBS workflow](docs/development/package_first/PBS.md)

## BeamSearch package ownership

The BeamSearch package ownership change is integrated on `main`. Use
`beamsearch_matrix` with an externally supplied BeamSearch package that
implements the reviewed native contract v1. The BeamSearch wheel builder
and the allocator workaround for `beamsearch_upstream_matrix` were removed.
Stored upstream-case results remain readable. Continuing those cases uses
their original simulator and decoder environment.
[Installation guide](docs/development/package_first/INSTALL.md#use-an-externally-supplied-beamsearch-package)

Local installed-wheel verification passed 174 tests, including native BeamSearch
agreement and historical schema-2 and schema-3 continuation. A 64-shot local
BeamSearch run matched a fresh run after continuation with a spawned worker.
[Verification record](docs/development/VERIFICATION_LOG.md#beamsearch-package-boundary--2026-12-04-jst)

## Lee tri-optimal catalog input

The catalog bridge recognizes the Chromobius coordinate declaration for
`color/666/color-code-stim-tri-optimal` from catalog provider
`color_code_stim_tri_optimal` and Lee source revision
`0eb35935c1e5ff30ba3db9def30a9d35bca2f16d`. It checks each fourth
coordinate against the declared detector basis and derives ordered colors.

The bridge is integrated on `main`. Prepare the source with catalog revision
`21c784829d33a489a3ee350652865293ab7d5b14` or load its verified portable lock.
`prepare_view(source, "full", color_coordinates=True)` keeps the raw DEM, full
detector ordering, and source observable labels.

Verification used both installed wheels in an isolated environment based on
Conda `qec-decoder-sim`. The catalog offline suite passed 235 tests and the
simulator catalog, campaign, and matrix-preparation suites passed 41 tests.
Stock Chromobius 1.1.1 decoded 128 shots in each X and Z memory basis at
distance and rounds 5 with `p=0.001`. The adapter's observable predictions
and correction weights matched the direct native call for all 256 shots.

## Allocation-aware IPC result budgeting

Automatic IPC sizing uses the resolved CPU and memory ceilings alongside
resident model, native scratch and writer requirements. Preflight for the
96-CPU, 350-GiB Lee/ChromaLift example resolves 95 workers, 190 target slots
and a 43.75 GiB IPC cap. The installed-wheel run and local PBS rehearsal
verified scientific output and continuation. The real compute-node
performance gate is `NOT_MEASURED`.
[Verification record](docs/development/IPC_BUDGET_VERIFICATION.md) ·
[PBS continuation](docs/development/package_first/PBS.md#update-the-simulator-and-continue-a-prepared-campaign)

## Public Tesseract native configuration

`tesseract_upstream` benchmarks the selected raw DEM with the official
binding's native preprocessing, ordered ensemble and retained-prior cost.
The shared-matrix adapter accepts multiple literal and generated orders
while verifying its original-prior score. The prepared lock binds the
effective settings and realized permutations, and workers check that
receipt before decoding. The feature branch is
`feat/tesseract-native-configuration`.

Installed public-wheel checks verified both routes, long-beam settings,
and continuation with two spawned workers and a PyMatching peer. Both
historical 21-order recipes have independently recovered configuration and
order evidence. Local PBS script generation passed.
[Install and run](docs/development/extended_decoders/tesseract.md) ·
[Verification record](docs/development/extended_decoders/tesseract-verification.md)

## Public IonQ BeamSearch

`beamsearch_stock_matrix` benchmarks IonQ's installed public binding from
its documented in-place build. The isolated process accepts the public
search settings, returns the native correction, and independently scores
it in the prepared matrix. Its dependency receipt records the files that
were actually loaded. The feature branch is `feat/beamsearch-stock`.

The installed verification used the official pinned source, including
BB72 continuation with spawned workers and a bounded wide-beam BB144 pilot
on both views. The rendered PBS job completed in a local simulation with
a scheduler fixture. The instrumented and retired IDs retain their existing
migration and archived-environment contracts.
[Install and run](docs/development/extended_decoders/beamsearch-stock.md) ·
[Verification record](docs/development/extended_decoders/beamsearch-stock-verification.md)

## Direct PBS Apptainer migration

The direct PBS Apptainer helper, allocation-matched runtime profiles and
legacy YAML runner are now part of the tracked source. The package payload
and historical Conda entry points retain their existing behavior.

The local deployment, adapter and runtime regression group passed 82 tests;
the wheel built from the integration staged tree imported from an isolated
environment outside the source checkout. The migration deployment manifest
was checked on CPUcluster-PRISM. The existing legacy-YAML launch checkout
stays pinned to the installed wheel receipt at `0d80951699fe`. Before using
the legacy YAML runner from the new main, record and verify the deployment
against its expanded executable inventory on an allocated compute node.
See the [direct PBS Apptainer runbook](docs/development/package_first/APPTAINER.md).


## Measured worker admission

A dedicated runtime can use `execution.tuning.worker_admission: measured`
to size the worker pool from its CPU allocation. Model startup is staggered,
result buffering stays bounded, and reaching 95% of the memory budget in
sampled process-tree RSS stops workers and preserves the committed prefix.
The historical source compatibility inventory includes this exact
runtime-only transition. The local regression suite passed 91 tests,
including native continuation after the new memory stop.
