# Dataset, identity, persistence and reader contract

## 1. Design boundary

The existing run identity in `benchmark/api.py` includes all points, cases, sampling settings and executable identities. Reusing that run directory for a different subset or shot budget currently fails its manifest check. The new dataset layer removes that coupling. Reuse the current `CircuitArtifact`, `PreparedPoint`, independent decoder factories, deterministic sampler, point executor and Parquet coordinator. Do not implement a second decoding engine. Preserve the public v1/v2 `ExperimentSpec`, `run`, `open_run` and historical run layouts. Add a versioned dataset format and a new public `DatasetSpec`, `run_dataset`, `open_dataset`; the CLI `run` and `preflight` dispatch by input schema. An equivalent typed dispatch is acceptable if old callers retain behavior. Prefer small modules in `benchmark/dataset/` (identity, registry/repository, reader, orchestration); avoid circular dependencies and duplicated storage algorithms.

Dataset is a user-named collection. Physical point is a resolved physical circuit with its semantic detector/observable contract. Sample set is a deterministic sampling stream for that point. Decoder case is an independently identified decoding model applied to that sample stream. Job is merely a selected computation and resource allocation. A job or config file path must not define scientific identity.

## 2. Names and identities

Use SHA-256 over a versioned, domain-separated canonical serialization. Canonical mappings have sorted keys, explicit resolved defaults, deterministic ordering of semantic arrays, finite validated numeric values, and no path-dependent information. Equivalent input numbers such as `0.001` and `1e-3` resolve to one physical p. Do not round scientific parameters for hashing; use actual validated values, not pretty filename formatting. Persist all 64 lowercase hex digits and enough canonical inputs to verify them. Use typed identity objects or dedicated immutable records rather than ad-hoc string concatenation.

| Identity | Required contents / exclusions |
|---|---|
| Dataset identity | Validated collection slug and a once-created persistent dataset ID, format version. Neither sweep selection nor policy/decoder list defines the collection. |
| `physical_point_id` | Resolved provider/version, construction, noise and basis, d/n/k/r/p where meaningful, exact circuit and strict raw sampling DEM identity, ordered detector/observable semantics, generation provenance sufficient to identify the physical model. Exclude absolute input paths, view selection, seed, decoder, job, sampling budget. |
| `sample_set_id` | Preserve the established sample model / root seed / Stim version / backend / block size / seed scheme identity and fixed 256-shot generation. Independently record and verify the sampler compatibility fingerprint (actual native build, platform/SIMD where relevant); refuse an incompatible continuation rather than claim identical shot data. Exclude budget, execution tuning, decoder and config filename. |
| `point_store_id` | Hash of the full physical point ID and full sample set ID, with a versioned domain. Distinct root seeds or changed physical models coexist in the same dataset. |
| `decoder_case_id` | Full hash of the resolved decoder factory/adapter and scientific parameters, view, actual ordered view mapping and DEM/matrix/preprocessing identities, native/adapter implementation identity, metadata schema, correction-weight definition and model identity. Include relevant source and native binary provenance, not unrelated CLI/docs revisions. Exclude user alias, budgets, selection and execution tuning. |
| Policy identity | Full resolved stopping/error-metric settings and their version. Store separately from decoder/sample identity. |
| Job identity | PBS job ID or local invocation identifier, checkout revision, resource plan; observational metadata only. |

The existing `case.id` strings such as `relay_bp:xyz` are human aliases, not sufficient scientific keys. Resolve the full case fingerprint before registering or persisting a new-format case; adapt task-to-storage key mapping without changing the adapter contract. Different parameter versions with the same alias must not collide. A repeated identical case registration is idempotent. Preserve the decoder label and mode for search. For external factories, require a verifiable implementation/version/source fingerprint and reject unknown mutable code for durable reuse; do not identify a factory by import path alone. Record relevant dependency identity and conservative native compatibility checks. Keep full source revision for provenance, but unrelated docs/launcher changes must not change a physical/sample/case ID. If an implementation difference cannot safely be certified, create a distinct case or reject continuation, not silent equivalence.

**Path rule (user requirement):** every newly introduced hash-derived filename, directory name or suffix contains exactly the first 12 lowercase hexadecimal characters of its full digest, e.g. `d005_r020_p0p001--a83f19c42b7e`. Never use an 8-character or 64-character hash in such names. This is a display prefix, not a weakened identity. On open/create, verify the complete ID against the expected canonical identity. If two distinct full IDs map to one shortened name, fail explicitly with a collision error; never overwrite, auto-merge, or silently choose a longer suffix. Test collisions via injected digest/prefix fixtures. Keep full hashes in Parquet identity columns and manifest fields. Existing v1/v2 paths and random transactional segment UUIDs are not hash-derived names and need not be renamed. New hash-derived artifact and case directory names follow the same 12-character rule. No parsing of display names for science. Use safe, bounded lowercase slugs and a deterministic readable label; encode decimal p safely (e.g. `p0p001`), handle very small values without excessively long names, and never construct paths from unsanitized IDs, slashes, or traversal components.

## 3. Canonical layout

One dataset root is supplied by `storage.path` in schema v3. A user names the collection once, not per point, date, budget, PBS job or selection. Example (suffixes illustrative):

```
reproduction/color_code/outputs/chromobius_superdense_z_uniform/
  dataset.json
  points/
    d005_r020_p0p001--a83f19c42b7e/
      resolved_config.yaml
      run_manifest.json
      progress.json
      summary.json
      .coordinator.lock
      artifacts/
        circuit.stim
        circuit_metadata.json
        sampling.raw.dem
        views/...
        cases/<case-id-12>/...      # only where per-case artifact is needed
      segments/
        segment-<transaction-id>.parquet
    d019_r076_p0p001--b276a3d0f19c/
      ...
  summary.parquet                    # optional generated export, never shared worker state
```

Readable labels can include construction and n/k/d/r for BB, but always include the 12-character point-store suffix. The store suffix includes sample identity, so another seed for the same physical point creates a distinct store. The precise filename pattern is an implementation detail of the library, not a consumer API. Store exact values in metadata. There is one canonical directory per point/sample stream, regardless of how many decoder cases or jobs operate on it.

`dataset.json` is small and immutable after initialization, containing dataset ID, name, format version and creation provenance. It does not enumerate jobs or store a mutable global point index. Initialize atomically under a short dataset initialization lock (or equivalent race-safe create/read protocol); simultaneous valid first use must converge to the same record. Reject an existing incompatible dataset name/version or a legacy run directory. Discover valid stores by reading their manifests. Never interpret arbitrary directories as data. Distinguish incomplete initialization (recoverable under the point lock) from manifest corruption (fail closed). No global dataset lock held during simulation; each point/sample store has its own existing-style exclusive coordinator lock. Preserve shared-reader locking against compaction. Distinct stores can run concurrently on the shared filesystem. Competing jobs for the same store must refuse or skip with an explicit busy error/status, never use simultaneous writers. Assume working POSIX locking/rename/fsync semantics on the PBS shared filesystem and test on the actual cluster later.

`run_manifest.json` is immutable base science for the point/sample stream: physical and sample identities, compatibility and source provenance, immutable base artifact hashes. It no longer hashes the whole sweep, budgets, all future cases or execution plans. `resolved_config.yaml` is an initial resolved point snapshot, not the mutable current stopping policy; document this. Register cases and their full resolved scientific descriptors in a versioned checkpoint registry in `progress.json` (or immutable per-case artifact records referenced and hashed by that registry). Case-specific view/weight artifacts are written and synced before their registration is committed. An existing registry entry must never be mutated into a different scientific model. New cases can be appended without rewriting old rows or invalidating the base manifest. Deduplicate identical artifacts when practical; never overwrite an artifact referenced by committed state. Do not create files per task, block, or shot. Retain complete case metadata and policy revisions for reproducibility.

## 4. Run, extension and selection semantics

`run_dataset` resolves the selected physical points, prepares one point at a time, opens its store, registers the selected cases and applies their requested policy. It must not prepare native models for every unselected point or retain all large DEM/model objects for an entire sweep. The point-level execution uses the existing resource-aware executor. Execute selected points sequentially inside a single job, while parallelizing shots of the active point. Independent jobs may select disjoint points. New job order does not affect any sample sequence. Same point and seed share the deterministic prefix across all decoder cases, including a newly registered case that starts at shot 0 after other cases are complete.

The authoritative case checkpoint is a contiguous accepted prefix `[0,N)`, not an arbitrary bag of results. Its current policy and stop reason are stored separately. On re-entry:

- Identical science, same policy, complete: verified no-op (no new shots and no duplicate rows). Incomplete: continue missing prefix.
- Same science, larger cap or tighter precision/error target: re-evaluate the existing counts under the new policy. Reopen if not satisfied; otherwise no-op. Never discard old accepted data. A smaller cap below already committed N is an explicit error. A lower error threshold than the already committed count can be satisfied immediately; record that it was satisfied by prior data.
- Same point/seed with new decoder parameters or a new decoder: register a new case, not a modification of prior rows. Reuse the same shot sequence and only decode selected active cases.
- Different seed or physical identity: a different store. Different incompatible decoder/native identity: a different case or a clear error as defined above. Never concatenate different seeds automatically as if paired or independent; report their distinct identities.

Persist policy changes as a compact per-case history of distinct policy epochs (full policy, accepted prefix at transition, reason, revision and time/job provenance). Reissuing the same policy does not create one epoch per task or per resume. Do not promise counterfactual equality to a fresh run with a different policy: continuation retains the previously accepted prefix, including any former nonaligned cap tail. Fixed policy + fixed compatible native build must yield the same accepted prefix/rows/counts across worker counts, task widths, splits and interrupts; compare scientific data, not timing or UUIDs. Budget changes are not changes to data identity.

Legacy v1/v2 output directories and accepted reports remain readable via `open_run`. Keep their config interpretation and original hashes; do not rewrite them or pretend their existing noncontiguous coverage obeys new stopping semantics. Document a separate explicit migration/import only if implemented and tested; automatic migration is not required here. New reproduction configs and new research use v3. No requirement to pool multiple independent jobs for the exact same point in this update; point-level exclusive writer is intentional.

## 5. Public reading and summary

Expose a typed, documented interface from `qec_decoder_sim.benchmark`:

```python
from qec_decoder_sim.benchmark import DatasetSpec, run_dataset, open_dataset
spec = DatasetSpec.from_yaml("reproduction/color_code/configs/chromobius.yaml")
result = run_dataset(spec, distances=[5], p_values=[0.001, 0.002])
dataset = open_dataset(result.path)
table = dataset.summary(distance=5)  # pyarrow.Table, versioned schema
for batch in dataset.iter_batches(distance=5, p=0.001, decoder="chromobius", mode="xyz"):
    weights = batch.decoder.correction_weight
    truth = batch.actual_obs_value
```

Define exact documented argument names and use them consistently in code, examples and tests. `DatasetResult` exposes `path`, typed summary, and lazy batches/shot iteration; use a lightweight dataset batch context if needed to expose full point/store IDs while preserving access to existing `.decoder`, `.actual_obs_value`, `.shot_id`, `.sample_set_id` and `.decoder_case_id`. Filters support distance, p, rounds, construction/provider, decoder label/adapter, mode and full point/sample/case IDs or seed. Return all matching variants with full IDs, not silently deduplicated or pooled counts. Reject unknown/invalid filters, ambiguous singular selectors and malformed/corrupt identities. Sort summary deterministically by physical condition and case/sample identity. Read manifests/committed generations, not filename substrings or an untrusted glob of arbitrary Parquet files. For active stores, default to explicit busy failure (or clearly reported opt-in skip); never silently present omitted data as complete. A read across independent point stores is a collection of committed snapshots, not a distributed transaction.

Summary schema includes at least: dataset, physical_point_id, point_store_id, sample_set_id, decoder_case_id, decoder label, adapter, view/mode, provider, construction, distance, code_n/code_k (nullable where not defined), rounds, p, root_seed, shots (int64), errors (logical block mismatch), per-observable counts (ordered typed list), nonconverged_count (nullable), failure_count (union when convergence available), endpoint_ler, chosen interval method/level, bounds, relative precision, current policy/cap/error metric, precision_met (null if not requested), stop_reason, completion status, progress_generation, analysis metric and transformed estimate/bounds as applicable. `shots` and `errors` are counts of accepted committed scientific rows; use consistent units and null handling. Do not use `n` ambiguously for code size and shots. Separate stopping metric/interval fields from optional plotting transform; if stopping uses union failure, report its estimate and Wilson bounds separately from LER. Preserve original `summary.json` keys in the legacy API. Ensure versioned schema evolves explicitly. Export optional `summary.parquet` or CSV on demand using committed small summaries/count records, with IDs and generation provenance; write atomically, never append from concurrent jobs. It is a derived snapshot, not the resume source of truth. Do not load all per-shot rows for normal summary access or combine different Arrow schemas by silently dropping metadata.
