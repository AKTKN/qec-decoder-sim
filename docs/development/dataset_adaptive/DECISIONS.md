# Dataset and adaptive sampling decisions

| ID | Decision | Rationale |
| --- | --- | --- |
| D-D01 | Use a dedicated feature worktree based on `ab548e71034f02f7458d0dd035e20768a6c8b319`. | The primary checkout has unrelated local PBS work and the supplied kit. |
| D-D02 | Keep `ExperimentSpec`, `run`, `open_run` and the old science and sample identities. Add `DatasetSpec` and dataset format 1. The CLI dispatches by YAML schema. | Existing callers and accepted records retain their format. |
| D-D03 | Reuse `SamplingSpec` internally with the active cap. `DatasetSpec.policy` carries the durable typed stopping policy. Distances, probabilities and case aliases are invocation selectors. Split sample, physical, store and case IDs. | Selection, policy and aliases cannot change scientific content. |
| D-D04 | Base store artifacts describe the full strict sampling circuit, raw DEM and ordered semantics. Case registration owns its actual view/model artifacts and a full case hash. Exclude unused decomposed views from raw case identity and use narrowly scoped scientific source fingerprints. Reject a different sampler binary/profile on continuation. | Adding a decoder, relocating an asset, or changing a launcher cannot change existing scientific keys. |
| D-D05 | Use committed progress version 2 for dataset stores with an immutable case registry, incremental additive counts, policy epochs and stop states. Reuse the Parquet writer, checksums, compaction and exclusive lock. On ordinary reopen validate segment checksums and footer schema and counts. Explicit verification decodes committed rows and recounts. | Rows and stopping decisions share one generation. A lost or stale summary is derived from committed data. |
| D-D06 | Consume results in submission order for adaptive runs with bounded result reservations retained until delivery. Preserve legacy completion-order execution. Assemble partial decision atoms in separately reserved coordinator memory. Extend the prefix only at global 256-shot boundaries or the requested final cap. | Decision order is independent of native microbatch size and process completion order. |
| D-D07 | Keep detailed task callbacks for existing explicit Python clients. Summary/off modes do not write task events. Explicit debug files have fixed rotation limits. | Existing instrumentation calls remain usable independently of persisted telemetry. |
| D-D08 | Legacy resume validates its recorded manifest and artifacts plus the current science, dependency and scientific source entries. A narrowly scoped migration allows known accepted control-plane source changes. | Logging and scheduling changes should not invalidate a compatible legacy fixed run or allow an unrelated decoder change. |
| D-D09 | Store analysis settings alongside case policy provenance as derived report preferences. Changing them does not change scientific identity or require decoding. | Stopping always uses Wilson. Plotting can change independently. |
| D-D10 | Use one canonical schema-v3 config per paper family. Keep the old fixed configurations, source data and plan as historical inputs. Reference N and simulation N enter comparison independently. | Coverage and reference matching remain strict while stopping budgets are configurable. |

The public selection accepts repeatable values in each dimension and checks
every member before intersecting the dimensions. Schema-v3 parsing builds
resolved lightweight point specifications. Model and asset loading are deferred
to preparation of the selected points. The stopping implementation supports
95% confidence. The analysis interval also supports Clopper–Pearson and can
have an independently configured confidence level.

The ordered scheduler retries the earliest range first. After a failed result
it requeues later work before admitting any more data. Dataset readers hold
shared point locks while reading committed snapshots. The coordinator emits
one durable transaction for a decision prefix and its counts, with bounded
coalescing between commits.

D02 review found that concurrent first use through the legacy API and the
dataset initializer could publish two incompatible headers. The dataset
initializer now uses the same root file lock as legacy execution while
publishing its header. After initialization, dataset jobs only lock point
stores. Optional legacy runtime observations never make a derived summary
a required or authoritative resume input.
