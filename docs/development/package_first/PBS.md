# Prepare and submit campaigns on a shell-only PBS login node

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
