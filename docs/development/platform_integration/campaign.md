# Prepare and run a schema-4 campaign

A campaign YAML selects physical source conditions, decoder cases, sampling
budgets, and analysis metrics. A separate runtime YAML selects the dataset
location, CPU and memory limits, checkpoint behavior, and scheduler. Relative
paths are based on the file that contains them. The catalog is optional for
builtin sources. Install the selected native decoders in the same Python
environment as the simulator.

```sh
qec-benchmark prepare experiment.v4.yaml --output prepared/benchmark.lock.json
qec-benchmark preflight --lock prepared/benchmark.lock.json --runtime runtime.local.yaml
qec-benchmark run --lock prepared/benchmark.lock.json --runtime runtime.local.yaml
qec-benchmark verify results/
qec-benchmark summarize results/ --output counts.csv
```

The prepared directory contains the portable input, plan and implementation
receipts. Move the directory as a unit. Each point has a full shard ID in
the plan. The prepared sampler and case identities authenticate the input and
execution boundary. A runtime with a different worker count or durable output
path uses the same scientific identities. To extend a committed prefix, run the
same lock against the same durable destination with the new completion budget.

```sh
qec-benchmark submit --lock prepared/benchmark.lock.json --runtime runtime.pbs.yaml --dry-run
qec-benchmark submit --lock prepared/benchmark.lock.json --runtime runtime.pbs.yaml
```

A PBS submission runs the installed CLI on one physical point and includes all
of that point's cases. Dry-run output includes complete shell scripts, exact
queue arguments, and the full case and shard IDs. For a continuation, select the
same shard and durable destination and use a new attempt after inspecting its
previous job receipt. The resulting dataset is read with the same public reader
as a local campaign. The legacy positional run and preflight commands continue
to accept schemas 1–3.

From Python, use `prepare_campaign`, `load_campaign_lock`,
`load_runtime_profile`, `preflight_campaign` and `run_campaign` from
`qec_decoder_sim.campaign`. Process entry points that may start workers use
the standard Python main guard. For supplied syndromes, use `prepare_source` and
`prepare_view` from `qec_decoder_sim.inputs` and `compile_decoder` from
`qec_decoder_sim.decoders`. Protocol 2 cases receive `DecodeContext` with the
sample-set digest, absolute shot IDs and resolved RNG policy.

The development checks verified relocation, immutable input artifacts, dry-run
script quoting, readback of typed role statistics, and local prefix continuation.
The native surface pilot extended 128 to 256 shots with a changed worker count.
The 1,536 final rows agreed byte for byte with uninterrupted execution.
