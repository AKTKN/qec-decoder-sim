# Apptainer with direct PBS submission

Run `qsub`, `qstat`, and job-directory setup on the host. Run package setup,
preparation, preflight, simulation, verification and analysis in allocated
compute jobs through the shared `qec-exec`. One container starts for each CLI
invocation. Spawned workers use the interpreter inside that container.

## Install the shared command and Python packages

Install the example from the simulator checkout. The deployed executable stays
under the shared home directory.

```bash
mkdir -p "$HOME/containers/qec-decoder/bin"
install -m 755 scripts/cluster/qec-exec.example "$HOME/containers/qec-decoder/bin/qec-exec"
```

Check `qstat -u "$USER"` before submitting a setup or package update. Wait for
jobs using the venv to exit. In a PBS setup job, reuse the existing SIF and venv.
Set `QEC_APPTAINER`, `QEC_IMAGE`, or `QEC_VENV` to use other absolute paths.
The default SIF is `$HOME/containers/qec-decoder/python312-trixie.sif` and the
default venv is `$HOME/containers/qec-decoder/venv`.

```bash
qec="$HOME/containers/qec-decoder/bin/qec-exec"
sim="$HOME/research/qec-decoder-sim"
constraints="$sim/docs/development/package_first/constraints-py312-linux-x86_64.txt"
if [[ ! -f ${QEC_VENV:-$HOME/containers/qec-decoder/venv}/pyvenv.cfg ]]; then
    "$qec" --create-venv
fi
sha256sum "${QEC_IMAGE:-$HOME/containers/qec-decoder/python312-trixie.sif}"
"$qec" python -I -m pip install -c "$constraints" "$sim[benchmark]"
"$qec" python -I -m pip install -c "$constraints" "$HOME/research/qec-benchmark-catalog"
"$qec" python -I -m pip install -c "$constraints" "$HOME/research/chromalift[reproduction]"
mero_build=$(mktemp -d "$PWD/mero-build.XXXXXXXX")
"$qec" python -I -m pip install -c "$constraints" \
    --config-settings="build-dir=$mero_build" "$HOME/research/mero-bp"
"$qec" python -I -m pip install --only-binary=:all: 'tesseract-decoder==0.1.1.dev20261117025421'
"$qec" python -I -m pip check
"$qec" python -I -VV
"$qec" python -I "$sim/scripts/cluster/package_doctor.py" \
    qec-decoder-sim qec-benchmark-catalog mero-bp tesseract-decoder
"$qec" python -I -c 'import chromalift; import importlib.metadata as m; print(m.version("chromalift"), chromalift.__file__)'
```

Run the checks from an allocated working directory outside the research
checkouts. ChromaLift and MERO source builds require the compiler in the
container. Pip's isolated build can supply CMake and Ninja wheels if needed.
Limit build parallelism with `CMAKE_BUILD_PARALLEL_LEVEL` within the allocation.
Use a verified wheel from the same source revision if the native build cannot
finish on the site filesystem.
For independent updates, reinstall only the changed package in a separate setup
job and rerun `pip check` plus the package-origin checks. Use the stock wheels
for Relay and Chromobius and the verified stock PriorTilt and BeamSearch
builds where the campaign needs them. See [native package installation](INSTALL.md).

The checkout-verified legacy-YAML path also needs a simulator wheel archive
receipt and the official Relay and Chromobius wheels. Start with an empty
wheel directory for each build, build the exact locally checked-out revision,
install the wheel by path, and then record its identity from the same venv.

```bash
wheel_dir=$(mktemp -d "$PWD/qec-wheels.XXXXXXXX")
"$qec" python -I -m pip wheel --no-deps --wheel-dir "$wheel_dir" "$sim"
wheels=("$wheel_dir"/qec_decoder_sim-*.whl)
[[ ${#wheels[@]} == 1 && -f ${wheels[0]} ]]
"$qec" python -I -m pip install --force-reinstall --no-deps "${wheels[0]}"
"$qec" python -I -m pip install --only-binary=:all: 'relay-bp==0.3.0' 'chromobius==1.1.1'
"$qec" python -I -m pip check
"$qec" python -I "$sim/scripts/cluster/container_deployment.py" record \
    --checkout "$sim" --wheel "${wheels[0]}"
"$qec" python -I "$sim/scripts/cluster/container_deployment.py" verify --checkout "$sim"
```

Use `scripts/cluster/cluster_run_apptainer.sh` for directly submitted legacy
experiment YAML. It keeps the existing selector, stopping, logging, CPU and
memory overrides and checks the installed wheel and native packages against
the checkout receipt before starting. The submission template selects the
eight-CPU/eight-GiB surface reproduction pilot. The existing
`cluster_run_simulation.sh` and `bootstrap.sh` are the Conda reproduction
entry points. Their committed bytes are part of historical checkout receipts.

## Prepare the lock and submit

Use a fresh durable prepared directory after changing implementations. The
lock records model, sample and decoder implementation identities. Resume with
the original lock, runtime and dataset while the implementation still matches.
Prepare in a PBS job from checked local or cached input.

```bash
"$qec" qec-benchmark prepare examples/tesseract/native-generated.v4.yaml \
    --offline --output work/apptainer-pilot/prepared/benchmark.lock.json
```

From the repository root on the login node:

```bash
mkdir -p logs
pilot='LOCK_FILE=work/apptainer-pilot/prepared/benchmark.lock.json,RUNTIME_FILE=examples/runtime.apptainer-pilot.local.yaml'
qsub -v "$pilot,PREFLIGHT_ONLY=1" scripts/cluster/run_prepared_apptainer.pbs.sh
# After preflight succeeds:
qsub -v "$pilot" scripts/cluster/run_prepared_apptainer.pbs.sh
qstat -fx JOB_ID
```

The 96-CPU template below expects a separately prepared experiment in the
given work directory. Preflight with the same request first.

```bash
full='LOCK_FILE=work/study/prepared/benchmark.lock.json,RUNTIME_FILE=examples/runtime.apptainer-96.local.yaml,QEC_CPUS=96,QEC_MEMORY_GIB=350'
qsub -l select=1:ncpus=96:mem=350gb -v "$full,PREFLIGHT_ONLY=1" \
    scripts/cluster/run_prepared_apptainer.pbs.sh
# Submit once the preflight and run plan have been reviewed:
qsub -l select=1:ncpus=96:mem=350gb -v "$full" scripts/cluster/run_prepared_apptainer.pbs.sh
```

The ordinary qsub runtime is local with explicit application limits. Use a
runtime whose CPU and memory limits match the launcher checks. A lower
documented application budget may be needed if the actual node affinity,
cgroups, or available memory constrain the plan. CPUs include the coordinator.
The preparation job needs the full simulation allocation only if it also
performs an allocation-matched preflight. In an allocated verification job:

```bash
"$qec" qec-benchmark verify examples/results/apptainer-pilot
"$qec" qec-benchmark summarize examples/results/apptainer-pilot
```

## Filesystem and scheduler details

`--cleanenv` leaves PBS metadata on the host. The helper checks the real
single-node `qstat` CPU and memory request before running in local mode.
`PBS_NP` is an MPI-slot count. The container applies one-thread native
ceilings and forwards catalog cache, MERO workspace cap and selected cache
and build variables. Home is bound at its existing absolute path.

Use `QEC_BIND_PATHS` with a comma-separated list of additional absolute
directories if required. Any node-local staging must use a verified writable
same-path bind and an explicit `storage.scratch` path in the private runtime.
Keep the runtime file in the same directory or use absolute durable paths.
Without explicit node-local staging, the runner stages within the durable
storage directory and reports the path at preflight. Keep prepared data and
results in durable storage.

Existing automatic `pbs_campaign.sh` and `qec-benchmark submit --dry-run`
workflows keep their Python/Conda executables and `scheduler.kind: pbs`
profiles. The manual helper does not transport a PBS runtime's allocation
metadata. Use the direct templates with the local profiles for Apptainer.
[Generated PBS workflows](PBS.md)


## Measured worker admission

For a dedicated allocation with validated worker memory, set
`execution.tuning.worker_admission: measured` and an explicit
`execution.memory_limit` in the runtime profile. With 96 CPUs the plan starts
up to 95 worker processes and reserves one CPU for the coordinator. It limits
concurrent model startup and still bounds writer and IPC buffers. The default
`estimated` mode retains estimate-based worker admission.

The coordinator polls the RSS sum of its process tree. When the sample reaches
95% of the effective memory budget, it stops the pool and commits the available
complete decision prefix before exiting with an error. Use the same compatible
lock and dataset to resume. The guard samples memory, so a rapid allocation
between samples can still be interrupted by the kernel or PBS. Do not use an
unbounded or shared host allocation for this mode.
