# PBS deployment and paper reproduction

Deploy from the published `main` branch for compute-node pilots of the three
paper workflows. The cluster owner submits the jobs and records scheduler
and run evidence before moving to `CLUSTER_PILOT_VERIFIED`. The full
reference-budget runs and their statistical comparisons are a separate
`REPRODUCTION_COMPLETE` gate. User review follows the completed comparison.

The [local pilot evidence](LOCAL_PILOTS.md) records all four installed-wheel
runs, including the BB144 checkpoint and resume, at the frozen R04 executable
revision `e07599674f8458418d9e87c494633ddc29fcf223`. The local BB144 continuation
used one-shot task and native microbatch widths to avoid serial calibration
for expensive decodes. The [R06 workstream record](STATUS.md) identifies the
original handoff published on `feat/pbs-paper-reproduction`.

## Prepare a clean worktree from the existing clone

Start in the old clone on a POSIX filesystem visible to the compute nodes.
Check that no active jobs are using the Conda installation you will update.
Run the following in Bash. It fetches `main`, verifies the remote tip and
checks that its executable inputs match the frozen pilot revision. A detached
sibling worktree pins that exact commit and keeps the existing checkout and
its local edits in place. The comparison excludes Markdown and the obsolete
generated setuptools metadata removed during integration.

```bash
qec_worktree=$(
  set -euo pipefail
  qec_old_clone=$(git rev-parse --show-toplevel)
  qec_origin=$(git -C "$qec_old_clone" remote get-url origin)
  case "${qec_origin%.git}" in
    https://github.com/AKTKN/qec-decoder-sim|git@github.com:AKTKN/qec-decoder-sim|ssh://git@github.com/AKTKN/qec-decoder-sim) ;;
    *) printf 'Unexpected origin: %s\n' "$qec_origin" >&2; exit 1 ;;
  esac
  git -C "$qec_old_clone" status --short --branch >&2
  qec_frozen=e07599674f8458418d9e87c494633ddc29fcf223
  git -C "$qec_old_clone" fetch --no-tags origin main >&2
  qec_tip=$(git -C "$qec_old_clone" rev-parse FETCH_HEAD)
  qec_remote=$(git -C "$qec_old_clone" ls-remote --exit-code --heads origin refs/heads/main | cut -f1)
  if [[ "$qec_tip" != "$qec_remote" ]]; then
    printf '%s\n' 'Remote main moved during verification. Retry the checkout block.' >&2
    exit 1
  fi
  git -C "$qec_old_clone" merge-base --is-ancestor "$qec_frozen" "$qec_tip"
  git -C "$qec_old_clone" diff --exit-code "$qec_frozen" "$qec_tip" -- \
    src requirements pyproject.toml environment.yml scripts/cluster reproduction \
    ':(exclude,glob)**/*.md' ':(exclude,glob)src/qec_decoder_sim.egg-info/**' >&2
  qec_pinned="${qec_old_clone%/*}/qec-decoder-sim-pbs-${qec_tip:0:12}"
  if [[ -e "$qec_pinned" ]]; then
    test "$(git -C "$qec_pinned" rev-parse --show-toplevel)" = "$qec_pinned"
    test "$(git -C "$qec_pinned" rev-parse HEAD)" = "$qec_tip"
    qec_edits=$(git -C "$qec_pinned" status --porcelain=v1 --untracked-files=no)
    if [[ -n "$qec_edits" ]]; then
      printf 'Pinned worktree has tracked edits: %s\n' "$qec_pinned" >&2
      exit 1
    fi
  else
    git -C "$qec_old_clone" worktree add --detach "$qec_pinned" "$qec_tip" >&2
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

If the frozen-source check reports an executable change, investigate the
difference before using that `main` revision for a paper run. The original
[R06 handoff](https://github.com/AKTKN/qec-decoder-sim/blob/bba3215e4c0eb17b684d3967e0506cf480b34cab/docs/development/cluster_reproduction/CLUSTER_HANDOFF.md)
records the previous deployment. Once jobs start, keep the checked-out
source, installed wheel and Conda prefix stable for the duration of the runs,
including any resumes.

## Install and fetch on the login or approved build node

Load the site Conda module if necessary, or set `CONDA_BASE` to the site's
shared Conda installation. Run these commands from the pinned worktree.
Bootstrap targets the `qec-decoder-sim` environment, prepares the pinned
native decoders and installs an immutable wheel built from committed source.
When a previous installation matches all release files and native binaries,
bootstrap reuses the verified wheel. This can happen after documentation edits.
For native source builds it uses at most four build jobs, with three by
default. The installation path and SHA-256 are logged under
`build/cluster/install.*/`. The verification command reads back the wheel
receipt and checks its source files and native binary identities.

```bash
export CONDA_BASE="${CONDA_BASE:-$(conda info --base)}"
. "$CONDA_BASE/etc/profile.d/conda.sh"
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only

conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references fetch \
  --family surface_code --family bb_code --role circuit
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.references verify \
  --family surface_code --family bb_code --role circuit
mkdir -p logs
```

Where the runtime dependencies and approved native decoders are already
installed, use `bash scripts/cluster/bootstrap.sh --offline` in place of the
online bootstrap. For initial native builds, use a compatible Linux build
node with a C++ compiler and Rust 1.92 or newer. The pinned Chromobius build
requires paths without whitespace. Use a Conda prefix shared by the build
and compute nodes. The batch launcher loads the installed wheel, and Relay
paper jobs read the verified `.stim` inputs from the worktree's ignored
reference cache. Color jobs generate their pinned circuits locally. TeX
and `pdftocairo` are needed on the analysis machine.

To explicitly rebuild and reinstall the project wheel, run this block from the
pinned worktree after bootstrap has prepared the named environment and its
native dependencies. Use the same login or build node.

```bash
(
  set -euo pipefail
  . "$CONDA_BASE/etc/profile.d/conda.sh"
  conda activate qec-decoder-sim
  qec_checkout=$(pwd -P)
  mkdir -p build/cluster
  qec_reinstall=$(mktemp -d "$qec_checkout/build/cluster/reinstall.XXXXXXXX")
  mkdir -p "$qec_reinstall/source" "$qec_reinstall/wheelhouse"
  git archive HEAD -- pyproject.toml README.md src | tar -xf - -C "$qec_reinstall/source"
  python -I -m build --wheel --no-isolation \
    --outdir "$qec_reinstall/wheelhouse" "$qec_reinstall/source"
  qec_wheels=("$qec_reinstall"/wheelhouse/qec_decoder_sim-*.whl)
  test "${#qec_wheels[@]}" = 1 && test -f "${qec_wheels[0]}" || exit 1
  sha256sum "${qec_wheels[0]}"
  python -I -m pip install --no-index --no-deps --force-reinstall "${qec_wheels[0]}"
  cd -- "$qec_reinstall"
  python -I -m qec_decoder_sim.benchmark.deployment record \
    --checkout "$qec_checkout" --wheel "${qec_wheels[0]}"
  bash "$qec_checkout/scripts/cluster/bootstrap.sh" --verify-only
)
```

## Submit and verify the three cluster pilots

Run these commands from the pinned worktree. Each pilot uses 256 shared
physical shots, an eight-CPU budget including the coordinator, and its own
output directory. The submissions request eight CPUs in one PBS chunk.
The launcher default remains `select=1:ncpus=96` with a 24 hour walltime.
Submit one pilot at a time if the site has a shared CPU or memory quota.
Keep the job IDs and log paths for the run record.
[PBS Professional resource request syntax](https://help.altair.com/2024.1.0/PBS%20Professional/PBSUserGuide2024.1.pdf#page=66)

```bash
qec_logs="$(date -u +%Y%m%dT%H%M%SZ)-$$"

surface_job=$(qsub -l select=1:ncpus=8 -l walltime=24:00:00 \
  -o "$PWD/logs/surface-pilot.$qec_logs.o" -e "$PWD/logs/surface-pilot.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/surface_code/configs/pilot.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh)
printf 'Surface pilot %s\n' "$surface_job"

color_job=$(qsub -l select=1:ncpus=8 -l walltime=24:00:00 \
  -o "$PWD/logs/color-pilot.$qec_logs.o" -e "$PWD/logs/color-pilot.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/color_code/configs/pilot.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh)
printf 'Color pilot %s\n' "$color_job"

bb_job=$(qsub -l select=1:ncpus=8 -l walltime=24:00:00 \
  -o "$PWD/logs/bb144-pilot.$qec_logs.o" -e "$PWD/logs/bb144-pilot.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/bb_code/configs/pilot.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh)
printf 'BB144 pilot %s\n' "$bb_job"

qstat -f "$surface_job" "$color_job" "$bb_job"
```

The supplemental BB72 job tests the accepted Gong provider and standard
Relay adapter. Its outputs are separate from the BB144 publication arm.

```bash
bb72_job=$(qsub -l select=1:ncpus=8 -l walltime=24:00:00 \
  -o "$PWD/logs/bb72-pilot.$qec_logs.o" -e "$PWD/logs/bb72-pilot.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/bb_code/configs/standard_bb72.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh)
printf 'Standard BB72 pilot %s\n' "$bb72_job"
```

| Pilot | Physical point | Expected decoder rows | Durable run directory |
| --- | --- | ---: | --- |
| Surface | d=11, r=11, p=.005 | 768 across three arms | `reproduction/surface_code/outputs/surface_code_pilot` |
| Color | d=3, r=12, p=.003 | 256 in the full view | `reproduction/color_code/outputs/color_code_pilot` |
| BB144 | d=12, r=12, p=.005 | 512 across two views | `reproduction/bb_code/outputs/bb_code_pilot` |
| Standard BB72 | d=6, r=6, p=.003 | 512 across two views | `reproduction/bb_code/outputs/bb72_standard_cluster_pilot` |

Check stdout and stderr and, where PBS history is enabled, inspect completed
job accounting with `qstat -xf "$bb_job"` and the corresponding other job
IDs. Some sites expose completed-job exit status and resource use in a
separate accounting tool. Require exit status zero, `summary.json` with
`complete: true`, and the specified arms and counts. Check the installed
wheel and revision in job logs. The durable run contains
`run_manifest.json` with resolved model and seed identities,
`runtime_plan.json` with affinity and allocation evidence, worker and
buffer limits, and `runtime_observations.json` with sampled aggregate RSS,
OS thread counts, CPU seconds, writes and final Parquet file counts.
Compare observed resource use with the actual PBS allocation. Aggregate RSS
includes shared pages and is a sampled process-tree measure.

Keep the durable run path on shared storage. A valid PBS `TMPDIR` can stage
Parquet writes with sufficient free space. The planner intersects process
affinity, cgroup and verified scheduler limits. In the absence of a
trustworthy memory allocation, automatic memory planning uses a conservative
2 GiB fallback, further bounded by available host memory. With a verified
128 GiB or larger job allocation, an execution-only `memory_limit: 96GiB`
is a possible site budget. Keep the default `auto` during the pilot.
A sibling local YAML copy with only execution settings changed can preserve
relative artifact and output paths for a site override.

To exercise resume, use a pilot interrupted after it writes durable progress
under the site's approved signal procedure. Wait for the prior job to exit
before reissuing the exact configuration. A handler exit of 130 records
incomplete coverage. A hard kill may replay work beyond the last durable
checkpoint. A run with the same science and output path resumes, and the
coordinator lock prevents concurrent writers.

```bash
bb_resume_job=$(qsub -l select=1:ncpus=8 -l walltime=24:00:00 \
  -o "$PWD/logs/bb144-pilot-resume.$qec_logs.o" -e "$PWD/logs/bb144-pilot-resume.$qec_logs.e" \
  -v "RESUME_CONFIG=reproduction/bb_code/configs/pilot.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh)
printf 'BB144 pilot resume %s\n' "$bb_resume_job"
qstat -f "$bb_resume_job"
```

Record the resume's final coverage with no missing or duplicate shots. The
same submission command with the exact production YAML resumes a production
case; use a fresh log prefix and retain the same durable run path.

## Submit with a YAML path set in the PBS script

From the prepared checkout root, make a local copy of the
[submission script](../../../scripts/submit_cluster_simulation.sh).
The `cluster/` directory is Git-ignored.

```bash
mkdir -p cluster logs
cp -n scripts/submit_cluster_simulation.sh cluster/cluster_run_simulation.sh
```

Set `CONFIG_FILE` in the local script to the YAML path, either absolute or
relative to the checkout root. The example selects the eight-CPU surface
pilot. When switching YAML files, align the PBS CPU request with `execution.cpus`
and use distinct stdout and stderr paths for concurrent submissions. Set
`CONDA_BASE` in the script if `conda` is unavailable on the compute node's `PATH`.
The local script calls the launcher under `scripts/cluster/`, whose tracked
contents are checked against the installed wheel's deployment receipt.

```bash
qsub cluster/cluster_run_simulation.sh
```

## Analyze committed runs

Run analysis from the pinned checkout in the Conda environment on a
designated analysis machine with rsmf, TeX and `pdftocairo`. The machine
needs read access to the committed run directories. These commands compare
pilot counts with their pinned reference cases and render rsmf PDF and PNG
reports. Pilot sample sizes support pipeline validation and descriptive
comparison.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/surface_code/analyze.py \
  --run-dir reproduction/surface_code/outputs/surface_code_pilot \
  --output-dir reproduction/surface_code/outputs/surface_code_pilot_report

conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/color_code/analyze.py \
  --run-dir reproduction/color_code/outputs/color_code_pilot \
  --output-dir reproduction/color_code/outputs/color_code_pilot_report

conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/bb_code/analyze.py \
  --run-dir reproduction/bb_code/outputs/bb_code_pilot \
  --output-dir reproduction/bb_code/outputs/bb_code_pilot_report
```

Use the same wrappers with completed production run paths and a separate
report directory. Pass one `--run-dir` per completed case in the same family
to assemble a larger comparison. Keep raw Parquet on the data filesystem
and transfer the small generated comparison and provenance files and plots.

If the cluster analysis node lacks TeX, export counts there and transfer
the entire five-file `bb_pilot_counts` directory to your workstation.
Run the second command on the workstation from the same published checkout
after placing the transferred directory at `build/bb_pilot_counts`.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/bb_code/analyze.py --counts-only \
  --run-dir reproduction/bb_code/outputs/bb_code_pilot \
  --output-dir reproduction/bb_code/outputs/bb_pilot_counts

conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/bb_code/analyze.py --counts-dir build/bb_pilot_counts \
  --output-dir build/bb_pilot_report
```

## Select production cases after cluster pilot verification

Once the cluster pilots and resource checks pass, choose an individual
reference-budget case. The three examples below use the exact high-p
configurations also exercised at pilot scale. Resource parameters default
to 96 CPUs including the coordinator, one node and a 24 hour request.
A case can require continuation on the same durable output path. Use pilot
throughput and actual resource accounting to choose queue and walltime
within the site's policy. The reference budgets remain fixed.

| Example | Physical shots | Decoder rows | Planning storage |
| --- | ---: | ---: | ---: |
| Surface d11 p=.005 | 5,000 | 15,000 | 138,057,728 bytes |
| Color d3 p=.003 | 5,882 | 5,882 | 135,723,520 bytes |
| BB144 d12 p=.005 | 5,000 | 10,000 | 136,777,728 bytes |

The [case plan](../../../reproduction/plan.json) lists CPU and walltime
requests, exact arm budgets, distinct outputs and estimated storage for
every planned case. Its storage estimates allow 256 bytes per decoder row
plus 128 MiB per run. Check quota and free space before submission and compare
the estimate with pilot observations. The primary plan has 22 experimental
points and 37 decoder arms, for 56,015,512 planned decoder rows in total.

The [per-case resource table](RESOURCE_PLAN.csv) combines exact installed
model preflights with local pilot decode task measurements. Its CPU-hour
scenario applies each measured per-arm rate across that family's planned
points. The ideal wall estimate divides by 95 workers and excludes model
preparation, IPC, writer overhead and cluster scheduling. Different
probabilities or model sizes can change throughput substantially. Treat
these numbers as planning scenarios and use the actual cluster pilot to
size each submission. The memory columns are model and scratch estimates,
and the preflight reports the worker count chosen under the job allocation.

Check a selected primary configuration against your approved row budget
before requesting a production slot. This example checks the BB144
high-p case against its 10,000 decoder row budget.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python -m reproduction.common.plan \
  --inspect reproduction/bb_code/configs/d12_p0p005.yaml --max-decoder-rows 10000
```

```bash
# Run only the selected case after recording CLUSTER_PILOT_VERIFIED.
qsub -o "$PWD/logs/surface-d11-p005.$qec_logs.o" -e "$PWD/logs/surface-d11-p005.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/surface_code/configs/d11_p0p005.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh

qsub -o "$PWD/logs/color-d3-p003.$qec_logs.o" -e "$PWD/logs/color-d3-p003.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/color_code/configs/d3_p0p003.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh

qsub -o "$PWD/logs/bb144-d12-p005.$qec_logs.o" -e "$PWD/logs/bb144-d12-p005.$qec_logs.e" \
  -v "CONFIG_FILE=reproduction/bb_code/configs/d12_p0p005.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh
```

For an incomplete BB144 production case from that example, wait for the
original job to exit. Resume with the same commit and configuration.

```bash
qec_logs="$(date -u +%Y%m%dT%H%M%SZ)-$$"
qsub -o "$PWD/logs/bb144-d12-p005-resume.$qec_logs.o" \
  -e "$PWD/logs/bb144-d12-p005-resume.$qec_logs.e" \
  -v "RESUME_CONFIG=reproduction/bb_code/configs/d12_p0p005.yaml,CONDA_BASE=$CONDA_BASE" \
  scripts/cluster/cluster_run_simulation.sh
```

After this BB144 run completes, render its comparison on the analysis
machine. The plan provides the exact run paths for the other cases.

```bash
conda run --no-capture-output -n qec-decoder-sim \
  python reproduction/bb_code/analyze.py \
  --run-dir reproduction/bb_code/outputs/bb_code_production_d12_p0p005 \
  --output-dir reproduction/bb_code/outputs/bb_code_production_d12_p0p005_report
```
