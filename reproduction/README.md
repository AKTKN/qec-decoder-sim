# Paper reproduction experiments

The primary tracks reconstruct the Relay authors' rotated surface Z memory
and BB144 Z memory, and the Chromobius authors' superdense color Z memory.
The [published case plan](plan.json) links 37 primary reference records
to 22 fixed-budget configurations with 56,015,512 total decoder rows.
Arms with the same circuit and budget share the full physical sample.
The three local pilots each use 256 physical shots at one selected point.

| Track | Reference inputs | Configurations |
| --- | --- | --- |
| [Surface] | [Relay CSV and Sparse Blossom timing](surface_code/reference/README.md) | [Surface YAMLs](surface_code/configs/) |
| [Superdense color] | [Chromobius collection CSV](color_code/reference/README.md) | [Color YAMLs](color_code/configs/) |
| [BB144] | [Relay CSV and Gong/BP-LSD references](bb_code/reference/README.md) | [BB YAMLs](bb_code/configs/) |

[Surface]: surface_code/README.md
[Superdense color]: color_code/README.md
[BB144]: bb_code/README.md

## Prepare and verify inputs

Run from the repository root with the existing `qec-decoder-sim`
environment. On a login or build node, install and verify the wheel
before using the installed launchers.

```bash
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references fetch --role circuit
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references verify --role counts --role circuit
```

The fetch command verifies the SHA-256 and Git blob of all ten circuits.
The package loads a checksum-pinned local copy before spawning workers.
The generator can reproduce the checked-in primary YAMLs and case plan
with `python -m reproduction.common.plan`. Use `--extended` to materialize
the optional 105 further color configurations under `color_code/configs/extended/`
and their ignored `extended_color_plan.json` inventory. The configured
outputs and logs are ignored by Git. Preserve each durable output for resume.

Inspect one planned production configuration against an explicit row budget.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.plan \
  --inspect reproduction/surface_code/configs/d11_p0p005.yaml --max-decoder-rows 15000
```

## Run and compare

Pass an explicit YAML to each family runner or use its default local pilot.
The PBS launcher requires an explicit `CONFIG_FILE` or `RESUME_CONFIG`.
Consult the deployment handoff before submitting production jobs.
[Workstream status](../docs/development/cluster_reproduction/STATUS.md)

The family analyzers bind committed run identities to the case plan and
source records. They export endpoint counts, nonconvergence and the union
separately, exact Clopper–Pearson intervals, and the stated Sinter transform.
The figures distinguish published points from local or PBS observations.
Comparisons are descriptive. The source's achieved counts can reflect
batched error-target stopping.

On a host without TeX, add `--counts-only` to the analysis command. The
analyzer verifies the committed rows and exports five small files. Copy
that report directory to an analysis machine and render with the same
published source using `--counts-dir DIR --output-dir FIGURE_DIR`.

The historical decoder executables are unverified. The configuration uses
the current pinned implementations with explicitly selected paper routes.
Distance-three historical color tasks used a decomposed DEM. The selected
color reconstruction uses the strict raw DEM and the current native fork.
[Scientific contracts](../docs/development/cluster_reproduction/REPRODUCTION_SPEC.md)
