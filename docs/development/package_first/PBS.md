# Prepare and submit campaigns on a shell-only PBS login node

For the shared container virtual environment and ordinary qsub, see the
[Apptainer workflow](APPTAINER.md).

Create a research project directory on storage visible to both login and
compute nodes. Put a schema-4 campaign YAML and a PBS runtime YAML in the
project. Set the runtime's `scheduler.environment` to the chosen Python
executable or Conda environment. Paths in either YAML resolve from that file's
directory. The prepared lock verifies the selected case implementations when
jobs start. A strict deployment receipt is optional.

```sh
launch="$SIM/scripts/cluster/pbs_campaign.sh"
cp "$SIM/scripts/cluster/pbs_site.env.example" "$PWD/site.env"
```

Set `QEC_PYTHON` in `site.env` to the absolute path of the compute
environment's interpreter. For Conda, set `QEC_CONDA` and `QEC_CONDA_ENV`
instead. Keep site preparation allocations within your site's limits.
Simulation jobs take their allocation and scratch settings from the runtime.
[Package installs and host checks](INSTALL.md)

## Install packages through PBS when needed

With an existing environment you can prepare the campaign immediately.
To install through PBS, write a standard pip requirements file with the
selected application and engine distributions. The setup job changes to
the requirements file directory so its relative paths resolve there.
`QEC_BOOTSTRAP_PYTHON` can create a user-owned venv when its `bin/python`
does not yet exist. Set `QEC_WHEEL_DIR` for an offline install from
independent wheels. Use `--replace` with a single wheel requirement when
reinstalling an engine with unchanged dependencies.

```sh
sh "$launch" setup site.env requirements.txt setup-work
```

Check the returned job's exit status and the logs under
`setup-work/setup/attempt-1/`. The setup job runs pip and checks the
installed dependencies. Schedule updates after jobs using that environment
have finished.

## Prepare, submit and verify

Use a site allocation with resources for the selected models. With cached
catalog data, builtin generators or a verified portable input, add
`--offline` to preparation. A permitted preparation node can acquire
catalog sources before rendering job scripts.

```sh
sh "$launch" prepare site.env campaign.v4.yaml runtime.pbs.yaml work --offline
# After preparation exits successfully, submit the generated point jobs.
sh "$launch" submit work
# After the point jobs exit successfully, verify and summarize the dataset.
sh "$launch" verify site.env runtime.pbs.yaml work
```

Preparation calls the installed simulator's `prepare`, `preflight` and
`submit --dry-run`. `work/prepared/benchmark.lock.json` and the
`work/jobs/attempt-1/` inventory bind the inputs, runtime and exact
generated commands. The preflight JSON includes the selected module
origins and fingerprints. `submit` checks the hashes on the login node
and calls `qsub` once per physical point. Look in the stage or point's
submission directory for the exact arguments, scheduler ID and logs.
Paths with spaces stay single arguments. Use scheduler-supported shared
paths for the job script and logs.

## IPC budget and task sizing

Leave execution settings on `auto` for the requested allocation to be used
subject to job, affinity, cgroup and host limits at execution time. This
runtime profile requests one 96-CPU node with 350 GiB of memory. Set the
storage path to the durable dataset directory.

```yaml
schema_version: 1
storage:
  path: /shared/qec/results
execution:
  cpus: auto
  memory_limit: auto
  tuning:
    task_shots: auto
    decoder_microbatch_shots: auto
    max_in_flight_tasks: auto
    ipc_buffer_bytes: auto
scheduler:
  kind: pbs
  cpus_per_node: 96
  memory: 350gb
  walltime: "02:00:00"
  environment:
    kind: conda
    name: qec-decoder-sim
```

The auto budget starts at one eighth of the usable memory, nominally
43.75 GiB here. The planner can clip it to leave room for more workers
or increase it to admit enough explicitly sized tasks. One CPU is
reserved for the coordinator in multiprocessing runs. The default
in-flight window is twice the worker count. Auto task sizing uses
its timing target, the writer's task capacity and a per-slot share of
the IPC budget. The planner reduces the target slot count if the
full roster at minimum task size cannot fill the window.

Set `execution.tuning.ipc_buffer_bytes` to a positive integer in bytes
or a size such as `2GiB`, `4GiB` or `64MiB`. An explicit cap reserves
room in the memory plan. Allocation of result memory happens as tasks
run. A fixed `task_shots` must fit both an empty IPC queue and the writer
capacity. A low cap can limit concurrent tasks even when more workers
fit the allocation. Writer buffering still follows `storage.tuning`.

Preflight reports `result_bytes`, `requested_ipc_buffer_bytes` (null for
auto), `workers`, `max_in_flight_tasks`, `ipc_target_slots`, full-roster
`task_capacity_shots` and `fair_share_task_shots` for auto-sized tasks.
Point summaries record the actual plan, peak reserved bytes, peak
in-flight task count and backpressure counts by cause. The counts are
refill attempts that met a limit. The count-limit tally uses known work
without reading ahead. `ordered_wait_seconds` sums coordinator wall time
inside successful oldest-future retrievals. It includes worker completion
and IPC wait. `writer_seconds` is synchronous result delivery time,
including any checkpoints triggered during delivery. It excludes final
flush and compaction. Sampled process-tree RSS can count shared pages
in more than one process.

### Update the simulator and continue a prepared campaign

After the previous jobs have stopped, build a simulator wheel from the
updated checkout on a build host and transfer it to the cluster.

```sh
python -m pip wheel --no-deps --wheel-dir /shared/qec/wheels "$SIM"
conda activate qec-decoder-sim
python -m pip install --no-deps --force-reinstall /shared/qec/wheels/qec_decoder_sim-0.1.0-py3-none-any.whl
python -m pip check
```

Keep the existing prepared lock, native decoder installations and durable
storage path. Edit a copy of the runtime profile for the next launch. If
the profile names a strict deployment receipt, refresh that receipt for the
updated installation. Preflight and render fresh scripts so they bind the
updated runtime hash.

```sh
lock="$PWD/work/prepared/benchmark.lock.json"
runtime="$PWD/runtime.resume.pbs.yaml"
jobs="$PWD/work/jobs/ipc-resume-2"
qec-benchmark preflight --lock "$lock" --runtime "$runtime"
qec-benchmark submit --lock "$lock" --runtime "$runtime" --shard "$SHARD" \
  --attempt 2 --dry-run --output "$jobs"
qsub -o "$jobs/$SHARD.out" -e "$jobs/$SHARD.err" "$jobs/$SHARD.pbs"
```

Set `SHARD` to the full `point_store_id` from preflight. The standard
launcher commands below can also render and submit the new attempt. To
compare budgets, use separate fresh dataset paths and identical prepared
inputs, shot limits and writer settings. Regenerate the scripts for each
profile. Set `ipc_buffer_bytes` to `64MiB`, `auto`, or a larger explicit
cap that fits the allocation.

## Continue and retry

Use a new attempt after inspecting the previous scheduler jobs. With an
unchanged campaign and matching implementations, prepare the same work
directory with a fresh runtime file and a larger completion budget.
Keep the runtime's durable storage path the same.

```sh
sh "$launch" prepare site.env campaign.v4.yaml runtime.resume.pbs.yaml work \
  --offline --attempt 2 --max-shots 128
sh "$launch" submit work --attempt 2
sh "$launch" verify site.env runtime.resume.pbs.yaml work --attempt 2
```

If a submission response is uncertain, check the scheduler and the recorded
`qsub` output before starting a new attempt. Repeating the same attempt
returns its recorded job IDs. Use a fresh work directory after changing
the campaign or installed implementations. The new lock can reuse compatible
cases in the same durable dataset. [Single-package update](INSTALL.md#update-a-single-decoder-and-prepare-again)
