# Repository status

## Stable main integration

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

## Integration verification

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
The production reproduction configuration is anchored to scientific
execution revision `e07599674f8458418d9e87c494633ddc29fcf223`.

## Pending work

The cluster workstream is `READY_FOR_CLUSTER_PILOT`. PBS launcher and installed
pilot behavior have local evidence. User-cluster scheduler, compute-node,
durable-output, and resume evidence is pending. Full publication-budget
reproductions follow that pilot. See the
[cluster handoff](docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)
for deployment and pilot commands.

## Dataset and adaptive sampling

Workstream D is active on a dedicated feature branch. The baseline regression
and design review passed. Follow the [dataset workstream status](docs/development/dataset_adaptive/STATUS.md)
for implementation gates and evidence.
