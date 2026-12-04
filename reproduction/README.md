# Paper reproduction datasets

Each schema-v3 configuration defines one scientific sweep and one dataset.
Separate local or PBS jobs can fill disjoint selections. Your simulation
budget and stopping criteria apply to the selected cases. Edit the YAML
to select points, detector views, decoder parameters and sampling limits.
The plan reports the configured row limit and the full published reference
inventory. The installed wheel can be reused after YAML edits.

| Track | Canonical config | Dataset under the family’s `outputs/` | Reference arms |
| --- | --- | --- | ---: |
| [Surface](surface_code/README.md) | [relay_surface.yaml](surface_code/configs/relay_surface.yaml) | `relay_surface_z_uniform` | 15 |
| [Superdense color](color_code/README.md) | [chromobius.yaml](color_code/configs/chromobius.yaml) | `chromobius_superdense_z_uniform` | 117 |
| [BB144](bb_code/README.md) | [relay_bb144.yaml](bb_code/configs/relay_bb144.yaml) | `relay_bb_z_uniform` | 10 |

The default policy stops each case at 10,000,000 accepted shots, 1,600
logical mismatches, or a 5% relative half-width of the 95% Wilson interval,
whichever condition is first met at a decision boundary. These defaults
are planning parameters. Use explicit selectors for bounded jobs.

## Verify the release and reference inputs

From the verified worktree in `qec-decoder-sim`, install and verify the
wheel on the login or build node. Fetch the ten pinned Relay circuits once.

```bash
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references fetch --role circuit
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references verify --role counts --role circuit
conda run --no-capture-output -n qec-decoder-sim python -m reproduction.common.plan
```

`qec-benchmark preflight` reports selected cases, resource allocation, and
an upper bound on remaining rows. Select several distances or probabilities
with repeated flags. Reissuing the same selection resumes or verifies it.
Raise the shot cap and adjust optional stopping criteria to continue a case.
Changing a decoder's parameters creates a distinct case in the dataset.
The [dataset usage guide](../docs/development/dataset_adaptive/USAGE.md) and
[PBS handoff](../docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)
provide commands and deployment checks.

## Export counts and render

For example, compare the available color cases against the pinned source.
The analyzer pairs committed results by circuit family, distance, rounds,
probability, decoder and view. It reports missing reference conditions
and records the actual settings and differences from the published recipe
in `plot_metadata.json`. Use `--seed` or a full `--case-id` to choose an
ambiguous variant. Use `--distance` or `--p` to narrow the reference selection.

```bash
python reproduction/color_code/analyze.py \
  --dataset reproduction/color_code/outputs/chromobius_superdense_z_uniform \
  --counts-only --output-dir reproduction/color_code/outputs/comparison_counts
python reproduction/color_code/analyze.py \
  --counts-dir reproduction/color_code/outputs/comparison_counts \
  --output-dir reproduction/color_code/outputs/comparison_report
```

The count export includes reference, simulation, and joined comparison
CSV tables, a caption and provenance. Transfer this directory for TeX
rendering on an analysis workstation. `--interval clopper_pearson` selects
a display interval. The default is nominal 95% Wilson, transformed using
the stated Sinter convention. Relay nonconvergence and its union with
mismatches are included as separate counts. Use `--pilot` for bounded
pilot results and `--allow-incomplete` to compare explicitly selected
incomplete committed prefixes. `--audit` streams and recounts the
committed data before reporting.

The published native executables remain unverified. The current reconstruction
uses the audited native pins. At color d=3 the historical collection used
a decomposed DEM and the current reconstruction uses the strict raw DEM.
The [scientific audit](../docs/development/cluster_reproduction/REPRODUCTION_SPEC.md)
records the exact reference contracts and qualifications.

The [historical plan](plan.json), fixed configurations, and `--run-dir`
analysis preserve archived workflows and reports. Completed legacy runs
can be compared using their own committed fixed counts.
