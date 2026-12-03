# qec-decoder-sim

This repository contains Stim-based circuit generation, sampling, and Sinter
experiments for quantum error correction. The metadata-aware benchmark platform
v1 is in development. Its initial target is rotated surface-code Z memory,
evaluated on shared samples by PyMatching and Relay-BP.

## Existing entry points

| Path | Responsibility |
| --- | --- |
| `src/qec_decoder_sim/circuits/` and `codes/` | Circuit and code builders, including bivariate bicycle, HGP, and topological circuits |
| `src/qec_decoder_sim/noise/` and `sampling/` | Circuit noise insertion and legacy sampling |
| `src/qec_decoder_sim/runner/` and `decoder/` | YAML-driven Sinter experiments and decoder selection |
| `scripts_shell/` | Circuit generation, sampling, and experiment launchers with example configurations |
| `relay-post-selection/` | Separate decoder post-selection experiments |
| `generated_circuits/`, `sampled_data/`, `results/`, and `plots/` | Existing experiment inputs and outputs |

The benchmark will introduce a separate `qec_decoder_sim.benchmark` namespace
with typed decoder output, repeatable sample identities, bounded execution,
resumable storage, and a public Python API. The first integration phases audit
legacy imports and packaging while keeping existing entry points usable.

## Development

- [Current status](STATUS.md) records the phase, verification, and next action.
- [Benchmark design](docs/architecture/benchmark_platform_v1_design.md) defines the scientific and runtime contracts.
- [Environment setup](docs/development/ENVIRONMENT.md) creates the `qec-decoder-sim` Conda environment and checks the native and plotting dependencies.
- [Development controller](docs/development/CONTROLLER.md), [phase gates](docs/development/PHASES.md), and [test matrix](docs/development/TEST_MATRIX.md) govern implementation and publication.
- [Implementation prompt](docs/development/prompts/01_implement.md) continues from the verified bootstrap. Use the [resume prompt](docs/development/prompts/02_resume.md) after an interruption.
