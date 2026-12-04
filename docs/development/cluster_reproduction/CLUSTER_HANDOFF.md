# Dataset reproduction on PBS

The dataset workflow is available on `main`.
The workstream ledger records local installed-wheel, native pilot and fake-PBS
evidence. The compute-node pilot checks below require the site's PBS allocation
and shared filesystem. [Dataset status](../dataset_adaptive/STATUS.md) · [Verification record](../dataset_adaptive/VERIFICATION_LOG.md)

The accepted fixed-budget deployment has its own pinned checkout, commands
and evidence. [Original R06 handoff](https://github.com/AKTKN/qec-decoder-sim/blob/bba3215e4c0eb17b684d3967e0506cf480b34cab/docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)

## Pin the checkout

Use a Git checkout on persistent POSIX storage visible to the build and
compute nodes. From a fresh location, clone `main` as follows.
If you have an existing clone, start the next block in that clone.

```bash
git clone --branch main --single-branch \
  https://github.com/AKTKN/qec-decoder-sim.git qec-decoder-sim
cd qec-decoder-sim
```

The next block checks `origin`, compares the fetched `main` tip with its
remote readback, and pins the current committed revision in a detached
sibling worktree. Keep the existing development checkout and any local
edits there. Reusing a pinned worktree requires the same revision. Local
reproduction YAML edits can carry over between submissions from that worktree.

```bash
qec_worktree=$(
  set -euo pipefail
  qec_clone=$(git rev-parse --show-toplevel)
  qec_origin=$(git -C "$qec_clone" remote get-url origin)
  case "${qec_origin%.git}" in
    https://github.com/AKTKN/qec-decoder-sim|git@github.com:AKTKN/qec-decoder-sim|ssh://git@github.com/AKTKN/qec-decoder-sim) ;;
    *) printf 'Unexpected origin %s\n' "$qec_origin" >&2; exit 1 ;;
  esac
  qec_frozen=$(git -C "$qec_clone" rev-parse HEAD)
  qec_ref=refs/heads/main
  [[ "$qec_frozen" =~ ^[0-9a-f]{40}$ ]]
  git -C "$qec_clone" fetch --no-tags origin "$qec_ref" >&2
  qec_tip=$(git -C "$qec_clone" rev-parse FETCH_HEAD)
  qec_remote=$(git -C "$qec_clone" ls-remote --exit-code --heads origin "$qec_ref" | cut -f1)
  if [[ "$qec_tip" != "$qec_remote" ]]; then
    printf '%s\n' 'Remote main moved during verification. Retry this block.' >&2
    exit 1
  fi
  git -C "$qec_clone" merge-base --is-ancestor "$qec_frozen" "$qec_tip"
  qec_pinned="${qec_clone%/*}/qec-decoder-sim-dataset-${qec_frozen:0:12}"
  if [[ -e "$qec_pinned" ]]; then
    test "$(git -C "$qec_pinned" rev-parse --show-toplevel)" = "$qec_pinned"
    test "$(git -C "$qec_pinned" rev-parse HEAD)" = "$qec_frozen"
    qec_changes=$(git -C "$qec_pinned" status --porcelain=v1 --untracked-files=no -- \
      . ':(exclude,glob)reproduction/**/*.yaml' ':(exclude,glob)reproduction/**/*.yml')
    if [[ -n "$qec_changes" ]]; then
      printf 'Pinned worktree has tracked release edits at %s\n' "$qec_pinned" >&2
      exit 1
    fi
  else
    git -C "$qec_clone" worktree add --detach "$qec_pinned" "$qec_frozen" >&2
  fi
  printf '%s\n' "$qec_pinned"
)
if [[ -n "$qec_worktree" ]]; then
  cd -- "$qec_worktree" && git log -1 --format='%H %s'
else
  printf '%s\n' 'Checkout verification failed. Resolve the reported issue before continuing.' >&2
  false
fi
```

## Bootstrap and verify the paper inputs

Use a site-approved login or build node. Load the site's Conda module if
needed. The Conda prefix must be visible to the compute nodes. Stop jobs
using the environment before changing its installed packages. The bootstrap
installs the project wheel from committed inputs in the `qec-decoder-sim`
environment. It verifies the Stim and PyMatching runtime pins and installs
official CPython 3.12 wheels for Relay-BP 0.3.0 and Chromobius 1.1.1.
Their native binary digests distinguish release wheels from older
same-version installations. The Linux x86-64 Chromobius wheel requires
glibc 2.27 or newer. If the verified dependencies are installed, `--offline`
builds the project wheel without acquiring dependencies.

The canonical color YAML selects `chromobius_stock`. It uses the same raw
DEM and observable prediction and records the upstream quantized matching
weight under a distinct decoder case identity. Reports can read historical
original-prior color cases. Use a full case ID to select a result when both
variants are present for a reference condition.

```bash
export CONDA_BASE="${CONDA_BASE:-$(conda info --base)}"
source "$CONDA_BASE/etc/profile.d/conda.sh"
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only

qec_checkout=$(pwd -P)
(
  cd -- "${qec_checkout%/*}"
  env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim \
    python -I -m qec_decoder_sim.benchmark.deployment verify \
      --checkout "$qec_checkout" --log-identity
)

env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references fetch --role circuit
env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references verify --role counts --role circuit
mkdir -p logs
```

The reference commands acquire and verify the ten pinned Relay circuit files
and check the tracked counts for all three families. Keep the fetched files
on shared storage under the reference caches used by the canonical YAMLs.
Use the wheel receipt and the bootstrap log under `build/cluster/install.*/`
to record the actual installed wheel SHA-256 for this installation. The
PBS launcher checks the same receipt and emits installed and checkout
identity in the job logs. Reproduction YAMLs can be edited in that checkout
and submitted with the installed wheel. The dataset stores the resolved
configuration and scientific identities used by the run.

## Submit a bounded compute-node pilot

Run from the pinned worktree. The examples use fixed caps of 64 surface, 256 color, and 16 BB144 shots
per case, with eight PBS CPUs including the coordinator.
Use the site's job quota to decide whether to submit them one at a time.
The preparation step places pilot configs and durable stores under
`build/pbs-dataset-pilot/` on the shared worktree. Each submission prints a
job ID and uses a separate stdout and stderr path. The production launcher defaults to one 96-CPU chunk and
24 hours.

```bash
qec_launcher=scripts/cluster/cluster_run_simulation.sh
qec_color_cfg=reproduction/color_code/configs/chromobius.yaml
qec_logs=$(mktemp -d "$PWD/logs/dataset-pilot.XXXXXXXX")
qec_pilot_root="$PWD/build/pbs-dataset-pilot"
mkdir -p "$qec_pilot_root"

env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim \
  python -I - "$PWD" "$qec_pilot_root" <<'PYCONFIG'
import sys
from pathlib import Path
import yaml

checkout, pilot = map(Path, sys.argv[1:])
for name, rel in {
    "surface": "surface_code/configs/relay_surface.yaml",
    "color": "color_code/configs/chromobius.yaml",
    "bb144": "bb_code/configs/relay_bb144.yaml",
}.items():
    source = checkout / "reproduction" / rel
    config = yaml.safe_load(source.read_text(encoding="utf-8"))
    experiment = config["experiment"]
    experiment["name"] += "_pbs_pilot"
    params = experiment["circuit"]["parameters"]
    if "artifact_manifest" in params:
        params["artifact_manifest"] = str((source.parent / params["artifact_manifest"]).resolve())
    config["storage"]["path"] = str(pilot / experiment["name"])
    (pilot / f"{name}.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
PYCONFIG

qec_surface_pilot_cfg="$qec_pilot_root/surface.yaml"
qec_color_pilot_cfg="$qec_pilot_root/color.yaml"
qec_bb_pilot_cfg="$qec_pilot_root/bb144.yaml"

qec_benchmark() {
  env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim \
    python -I -m qec_decoder_sim.benchmark "$@"
}

qec_benchmark preflight "$qec_color_pilot_cfg" --distance 3 --p 0.003 --cpus 2 \
  --max-shots 256 --max-errors none --target-relative-ci-half-width none

qec_pilot() {
  local qec_label=$1 qec_config=$2 qec_distance=$3 qec_p=$4 qec_cap=$5
  qsub -N "$qec_label" -l select=1:ncpus=8 -l walltime=00:30:00 \
    -o "$qec_logs/$qec_label.o" -e "$qec_logs/$qec_label.e" \
    -v "CONDA_BASE=$CONDA_BASE,CONFIG_FILE=$qec_config,QEC_CPUS=8,QEC_DISTANCE=$qec_distance,QEC_P=$qec_p,QEC_MAX_SHOTS=$qec_cap,QEC_MAX_ERRORS=none,QEC_TARGET_RELATIVE_CI_HALF_WIDTH=none" \
    "$qec_launcher"
}

qec_surface_job=$(qec_pilot relay_surface "$qec_surface_pilot_cfg" 11 0.004 64)
printf 'Surface job %s · %s\n' "$qec_surface_job" "$qec_logs"
qec_color_job=$(qec_pilot chromobius "$qec_color_pilot_cfg" 3 0.003 256)
printf 'Color job %s · %s\n' "$qec_color_job" "$qec_logs"
qec_bb_job=$(qec_pilot relay_bb144 "$qec_bb_pilot_cfg" 12 0.005 16)
printf 'BB144 job %s · %s\n' "$qec_bb_job" "$qec_logs"
```

Use `qstat -f JOB_ID` for live allocation and `qstat -fx JOB_ID` or the
site's accounting command for the completed job. Check the following on
the actual compute node before recording `CLUSTER_PILOT_VERIFIED`.

- Record the job ID, node, allocated CPU and memory, exit status, wall time,
  and observed resource use. Compare `Resource_List`, `schedselect`, node
  limits and the compact runtime plan under committed progress. Confirm
  single-host operation, the unlimited stack, single native threads,
  and installed wheel imports in both coordinator and spawned workers.
- Confirm that the durable dataset stays visible from the login and compute
  nodes. Check the site's POSIX lock, atomic rename and fsync behavior on
  that storage by observing disjoint point writers and an explicit busy
  error for a competing writer on the same point. A reader for an active
  selected point also reports busy.
- Record whether the job had usable node-local `TMPDIR` staging. The
  durable segments and progress must be readable after the job exits.
  Confirm the segment checksums, accepted shot counts, observable width,
  and compact runtime counters with the commands below. The sampled
  process-tree RSS can include shared pages more than once.
- Use the site's approved procedure to deliver SIGTERM and SIGINT to a
  bounded test job. Check exit status 130 for a graceful signal and
  inspect the committed generation before resubmitting. A hard walltime
  kill can leave work to replay from the last committed prefix. Verify
  the continued case has unique contiguous shot IDs, and reissue the
  same completed selection to check that its scientific rows are reused.

### Resume or extend one selected point

Wait for the original job to exit. To resume an interrupted job, send its
original cap and other policy settings with `RESUME_CONFIG` and the same
selectors. This example raises the fixed BB144 pilot cap to 32. Preserving
the same circuit, seed and cases preserves the previous accepted prefix.

```bash
qec_resume_logs=$(mktemp -d "$PWD/logs/dataset-resume.XXXXXXXX")
qec_bb_resume=$(qsub -N bb144_extend -l select=1:ncpus=8 -l walltime=00:30:00 \
  -o "$qec_resume_logs/bb144.o" -e "$qec_resume_logs/bb144.e" \
  -v "CONDA_BASE=$CONDA_BASE,RESUME_CONFIG=$qec_bb_pilot_cfg,QEC_CPUS=8,QEC_DISTANCE=12,QEC_P=0.005,QEC_MAX_SHOTS=32,QEC_MAX_ERRORS=none,QEC_TARGET_RELATIVE_CI_HALF_WIDTH=none" \
  "$qec_launcher")
qstat -f "$qec_bb_resume"
```

For an adaptive case, a larger shot cap can leave its current precision
or error target satisfied by the existing counts. A tighter target can reopen
the case. A cap below the accepted prefix is rejected.

## Select disjoint production points after cluster validation

The color config selects conditions from the 117 source points. The following
examples share the `chromobius_superdense_z_uniform` dataset while selecting
all configured probabilities for d=5 and d=9 separately. Review the selected
preflight row and storage upper bounds and the site allocation before
submitting. To limit either invocation to specific probabilities, add
`QEC_P=0.001:0.002` to its `-v` list.

```bash
qec_sweep_logs=$(mktemp -d "$PWD/logs/color-sweep.XXXXXXXX")
qec_color_d5=$(qsub -N cc_d5 -o "$qec_sweep_logs/cc_d5.o" -e "$qec_sweep_logs/cc_d5.e" \
  -v "CONDA_BASE=$CONDA_BASE,CONFIG_FILE=$qec_color_cfg,QEC_DISTANCE=5" \
  "$qec_launcher")
qec_color_d9=$(qsub -N cc_d9 -o "$qec_sweep_logs/cc_d9.o" -e "$qec_sweep_logs/cc_d9.e" \
  -v "CONDA_BASE=$CONDA_BASE,CONFIG_FILE=$qec_color_cfg,QEC_DISTANCE=9,QEC_MAX_SHOTS=1000000000" \
  "$qec_launcher")
printf 'Color d=5 job %s\nColor d=9 job %s\n' "$qec_color_d5" "$qec_color_d9"
```

| PBS variable | Benchmark setting |
| --- | --- |
| `CONFIG_FILE` or `RESUME_CONFIG` | Path to the YAML for that run. Different values supplied together are rejected. |
| `QEC_DISTANCE`, `QEC_P` | Repeatable `--distance` and `--p`. Use a colon to separate values in `qsub -v`. |
| `QEC_MAX_SHOTS` | Positive hard cap per selected case. |
| `QEC_MAX_ERRORS`, `QEC_TARGET_RELATIVE_CI_HALF_WIDTH` | Optional stopping criteria. Use `none` to disable either. |
| `QEC_CPUS`, `QEC_MEMORY_LIMIT`, `QEC_LOG_LEVEL` | Execution-only overrides. CPU includes the coordinator. Memory can use `auto` or an explicit size within the allocation. Logging is `off`, `summary`, or `debug`. |

Unset overrides use the YAML defaults. Each case is evaluated in physical
shot order and can stop independently. The default summary logging and
committed count metadata keep task-level history out of ordinary output.
Use the public dataset reader to discover stores, variants and complete
prefixes. [Dataset usage](../dataset_adaptive/USAGE.md)

## Submit with a YAML path set in the PBS script

From the prepared checkout root, make a local copy of the
[submission script template](../../../scripts/submit_cluster_simulation_template.sh).
The `cluster/` directory is Git-ignored.

```bash
mkdir -p cluster logs
cp -n scripts/submit_cluster_simulation_template.sh cluster/cluster_run_simulation.sh
```

Set `CONFIG_FILE` in the local script to the YAML path, either absolute or
relative to the checkout root. Match the PBS host and CPU request to the
site and the experiment's `execution.cpus`. Use distinct stdout and stderr
paths for concurrent submissions. The local script sources Conda's
`activate` script from the job's `PATH` and calls the launcher under
`scripts/cluster/`. Set `CONDA_BASE` to point the launcher at an explicit
Conda installation. The launcher checks the installed wheel's deployment
receipt.

```bash
qsub cluster/cluster_run_simulation.sh
```

For a bounded dataset pilot, set the PBS CPU request to eight, use a YAML
generated in the pilot preparation step above, and add these exports to
the local script before its final `exec`.

```bash
export CONFIG_FILE='build/pbs-dataset-pilot/color.yaml'
export QEC_CPUS=8 QEC_DISTANCE=3 QEC_P=0.003 QEC_MAX_SHOTS=256
export QEC_MAX_ERRORS=none QEC_TARGET_RELATIVE_CI_HALF_WIDTH=none
```

## Summarize and recount committed rows

Use the same pinned checkout on the login or approved analysis node.
Summary exports carry committed point and case identities, counts, policies,
stop reasons and progress generations. Explicit verification streams the
committed Parquet and validates the prefix and counters. A subset summary
reports its named cases and their status, separate from full sweep coverage.

```bash
qec_surface="$qec_pilot_root/relay_surface_z_uniform_pbs_pilot"
qec_color="$qec_pilot_root/chromobius_superdense_z_uniform_pbs_pilot"
qec_bb="$qec_pilot_root/relay_bb_z_uniform_pbs_pilot"

qec_benchmark summarize "$qec_color" --distance 3 --output build/color-d3-pilot-summary.parquet
qec_benchmark verify "$qec_surface" --distance 11 --p 0.004 --rows-per-batch 4096
qec_benchmark verify "$qec_color" --distance 3 --p 0.003 --rows-per-batch 4096
qec_benchmark verify "$qec_bb" --distance 12 --p 0.005 --rows-per-batch 4096
```

## Export counts and redraw on a workstation

The family analyzers use the simulation's actual committed counts and the
reference's own counts. Exports include reference and simulation counts,
the comparison, digest and coverage metadata, and a caption. Add
`--allow-incomplete` to include incomplete committed prefixes explicitly.
Use `--seed` or a full `--case-id` to resolve an ambiguous variant. Wilson
intervals are nominal for sequentially stopped data. Keep the pilot label
on a bounded comparison.

Run the following on the cluster using the fixed pilot points above.
The comparison accepts tuned Relay settings at matching reference conditions.
The report records the actual decoder parameters and identifies variants that
differ from the published recipe.

```bash
qec_analysis() {
  env -u PYTHONPATH conda run --no-capture-output -n qec-decoder-sim python -I "$@"
}

qec_analysis reproduction/surface_code/analyze.py \
  --dataset "$qec_surface" --distance 11 --p 0.004 --seed 20261203 \
  --pilot --counts-only --output-dir build/dataset-pilot-counts/surface
qec_analysis reproduction/color_code/analyze.py \
  --dataset "$qec_color" --distance 3 --p 0.003 --seed 20261203 \
  --pilot --counts-only --output-dir build/dataset-pilot-counts/color
qec_analysis reproduction/bb_code/analyze.py \
  --dataset "$qec_bb" --distance 12 --p 0.005 --seed 20261203 \
  --pilot --counts-only --output-dir build/dataset-pilot-counts/bb144
```

Transfer the three small report directories to the same relative locations
in a workstation checkout of the pinned executable revision. Install the
wheel and rendering dependencies there. Define `qec_analysis` in that shell
using the block above, then redraw from the exported tables. The rendering
path uses TeX, `rsmf` and `pdftocairo`, and writes `reproduction.pdf` and
`reproduction.png`. [Rendering environment](../ENVIRONMENT.md)

```bash
qec_analysis reproduction/surface_code/analyze.py \
  --counts-dir build/dataset-pilot-counts/surface --output-dir build/dataset-pilot-figures/surface
qec_analysis reproduction/color_code/analyze.py \
  --counts-dir build/dataset-pilot-counts/color --output-dir build/dataset-pilot-figures/color
qec_analysis reproduction/bb_code/analyze.py \
  --counts-dir build/dataset-pilot-counts/bb144 --output-dir build/dataset-pilot-figures/bb144
```

Keep the reports labeled with their measured scope and record the cluster jobs,
allocation, wheel and worker identities, checkpoint generations, and observed
signals in the verification ledger. Cluster compatibility, a full sweep and
user acceptance are distinct gates. [Dataset verification ledger](../dataset_adaptive/VERIFICATION_LOG.md)
