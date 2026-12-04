# Benchmark integration and backward compatibility

## 1. Explicit matrix-aware adapter contract

The independent manager can be used without the benchmark. The benchmark integration should eliminate repeated converter code in new decoder packages, not force every decoder into one representation. Preserve `factory(view, parameters)` and `decode_batch(detectors)`; do not pass actual observables or future information to the decoder. Add an optional typed `matrix_model` on the prepared view delivered to a matrix-aware factory. Existing factories continue to receive the same raw/decomposed DEM artifacts and `matrix_model=None` unless an explicit preprocessing contract is selected. The field must not make old serialized views, comparison, spawn or pickling ambiguous; verify old constructors and imports.

Add `matrix_input: bool = False` to `DecoderRequirements` (or an equivalent documented capability) and support a `DemMatrixSpec | None` preprocessing field on the public `DecoderSpec` and per-case configuration. Define the explicit declaration `create_decoder.requirements = DecoderRequirements(decomposed=False, matrix_input=True)` for new raw matrix consumers. A matrix-aware factory declares that it accepts the optional prepared matrix model. It may require it and fail when not provided. Do not infer acceptance from method signatures or quietly ignore an explicit preprocessing request. In the new schema-v3 YAML the matrix-aware case must select `preprocessing`; the legacy absence of this block retains the old path. A matrix-aware decoder supplied through the new alias below requires explicit preprocessing. A request for preprocessing on an unsupported adapter is an error. Validate before spawning workers. `DecoderRequirements.decomposed` and explicit `input_dem` requirements must both be honored. If a matrix-aware factory also requires a decomposed derivative, provide it; if the requested input DEM is decomposed, request strict decomposition on demand. Do not extract decomposition unnecessarily for raw-only BP.

Schema-v3 example (see the complete YAML in `examples/merged_bp.example.yaml`):

```yaml
decoders:
  - id: relay_merged
    adapter: relay_bp_matrix
    views: [z_only]
    preprocessing:
      input_dem: raw
      merge_policy: detector_and_observable
      observable_conflicts: error
    parameters:
      stop_nconv: 1
```

The `preprocessing` block belongs to the simulator, not the decoder's algorithm parameter dictionary. `parameters` retains the decoder's native contract. Do not introduce point-dependent parameter resolution or new mode override semantics in this change. Use separate decoder entries when different preprocessing policies are wanted. Version 1/2 config parsing and existing v3 configurations without `preprocessing` must retain their exact semantics and identity; explicitly reject a new v3-only option in older schemas rather than silently ignore it. Defaults inside an explicit preprocessing block resolve to the new exact merged model.

Provide Python API parity:

```python
from qec_decoder_sim.benchmark import DecoderSpec, compile_decoder
from qec_decoder_sim.dem_manager import DemMatrixSpec

spec = DecoderSpec(
    adapter="my_decoder.integration:create_decoder",
    parameters={},
    preprocessing=DemMatrixSpec(),
)
decoder = compile_decoder(spec, prepared_view)
```

The factory accesses `view.matrix_model.H`, `.O`, `.priors` and `.model_hash`. It can use `model.evaluate_corrections` or its native equivalent. A recommended example creates a descriptor with `CorrectionWeightSpec(formula="prior_log_odds_sum", variable_domain="dem_matrix_variable", probability_source="dem_matrix_original_priors", model_hash=model.model_hash)`, actual `dem_kind`, typed metadata, and proven `batch_invariant` behavior. `weight_artifact`, when returned by the decoder, equals the manager's canonical manifest; the simulator may attach the same artifact itself for matrix-native cases. Validate descriptor/model agreement instead of relying on a misleading adapter claim. Do not use a raw-mechanism descriptor for a merged graph. Native implementations that use a genuinely different prior reference need their own separately identified adapter/model; do not mark them as this matrix consumer.

Build and validate matrices in the coordinator's case preparation and in the worker's model construction, at most once per unique selected view/spec within a preparation lifetime, not per microbatch or shot. Prefer sharing read-only model data when multiple cases select the same model; if sharing is unsafe, use bounded owned copies and account for them. Do not send unnecessary dense matrices to workers or repeatedly parse huge DEMs. Keep the authoritative full raw DEM sampling sequence, detector-map projection in `PointExecutor`, observable order and source artifact bytes unchanged. Record sparse/model memory estimates and validate actual resident resource behavior with bounded pilots. Keep task admission, backpressure, exact shot caps and deterministic accepted prefixes intact.

`PreparedView` currently derives from one detector view whereas preprocessing is case-specific. Do not mutate a shared base view to install a case's matrices. Construct a case-specific view using a copy or equivalent immutable wrapper. `prepare_point`, `decoder_requirements`, `view_for_case`, `compile_decoder`, `PointExecutor`, preflight and `build_case_identity` must agree on the actual input derivative and matrix model, including raw-only views that share a point with decomposed consumers. Resolve a model once and use it for both adapter construction and identity evidence. Never identify a different model by recomputing with unrelated defaults. Support both `preflight_dataset` and spawned runtime; do not change public decoder input shape or native truth isolation.

## 2. Native and external consumers

Introduce a distinct opt-in builtin `relay_bp_matrix`, with native Relay F64 dependency and existing accepted Relay parameter resolution. It consumes the generic manager's raw H/O/p and uses the same native detailed correction/output semantics as ordinary Relay. Preserve the Relay iteration/convergence metadata and original-prior cost, including the existing behavior on nonconvergence. Reuse appropriate native output logic from the old adapter without changing its accepted factory bytes unless strictly necessary. Reject unsupported prior endpoints or input modes clearly; the initial matrix-native Relay path is raw only. Register the alias in the adapter registry, case validation, metadata defaults and dataset/native fingerprint machinery. The original `relay_bp` and `paper_relay_check_matrices` continue using their respective historical paths; no old YAML is silently switched. `relay_bp_matrix` is a deliberate new alias to preserve old scientific identities while making the common merged graph readily usable. A `none` preprocessing case must match ordinary raw Relay's actual H/O/p, predictions and costs for the tested identical settings. The new case identity may differ because the explicit representation/adapter differs.

Keep PyMatching and Chromobius native graph/Mobius preparation unchanged. Reject generic matrix preprocessing on them unless explicitly supported in a future feature. Do not replace the paper Relay path's clamp, bias, automatic routing or edge relation with merged raw H/O/p. All existing reproduction configs and reference matching remain unchanged.

Add a small installed/importable external matrix-native example (toy decoder is enough for the generic contract test) with an actual typed metadata schema. Use it from outside the checkout and with spawn. Show an external BP package migration recipe using the factory signature and manager model; no actual MERO-BP or PriorTilt dependency is required. Demonstrate that the same matrix identity and ordered arrays reach two different matrix-aware consumers. If native external packages happen to be installed, their optional validation is additional evidence only. Do not modify or publish their repositories, install CC BY-NC-SA code into this package, or require the user to adopt an external wrapper. Native decoder algorithms and generic convergence-field/RNG-context extensions are out of scope. Existing generic statistics still recognize `relay_bp.converged`; document this if showing non-Relay metadata. Do not claim automatic failure-union stopping for external metadata names that are not supported.

## 3. Scientific identity and persistence

Reuse the current dataset and legacy run formats whenever possible. Preserve dataset root ID, physical-point ID, sample-set ID, raw detector map, sampler fingerprint and shot ordering for all unchanged cases, even when the same point is run with a new preprocessing case. Adding a model to a case cannot alter the physical/sampling identity. Cases with different preprocessing must have distinct full `decoder_case_id` even if the resulting arrays happen to match; execution/logging/policy settings remain excluded. Case aliases do not define scientific identity. The full case record for new cases includes the resolved preprocessing policy, manager model hash, original DEM digest, sparse array/lineage hashes and native implementation fingerprint. Use the existing artifact transaction to persist canonical model metadata; prefer one `matrix_model.json` or the existing `weight.json` containing the manager manifest, not multiple redundant reports. Keep enough information (input DEM, map, ordered semantics, versions, checksums) to regenerate and verify the model; no mandatory duplicate H/O dump. If storing optional sparse arrays, use bounded compressed binary, atomic writes and checksums, no per-shot or per-task file creation. Document actual choice. Include model spec and identity in reader case metadata; add a nonbreaking way to inspect them (e.g. case snapshot artifact) without requiring folder name parsing. Do not change the existing common per-shot Parquet columns.

The original source fingerprints in accepted records matter. Baseline fixtures captured from the actual unmodified main must include a legacy v1/v2 fixed run and a schema-v3 store with raw Relay, and applicable paper and native descriptors. Verify read, resume/extension with compatible settings, full original case ID and sampling ID, and no duplicate prefix. Keep the raw converter and original Relay and paper adapter sources byte-identical where practicable. Adding default dataclass fields or changing case serialization must not change old canonical identity input bytes. For known compatible control-plane changes, use a narrow, auditable migration keyed to the exact old source fingerprints and verified equal model/descriptor rather than globally ignoring source checks. Never alias changed scientific data to an old ID, rewrite historical data to disguise a difference, or accept arbitrary changed binary/source fingerprints. If a true incompatibility is discovered, stop and explain the exact issue; don't hide it by silently creating a second legacy case. Old datasets must remain readable without migrations that discard rows.

New runs preserve the existing 12-lowercase-hex display suffix scheme and full hash collision checks; existing segment UUIDs stay unchanged. Manager model identity is independent of runtime job IDs, policy epochs and output path. Preserve atomic checkpoint and case registration, incremental counts, policy extension, concurrency locks, resume, compact logging and source/artifact verification. A new case at an existing point starts at shot ID 0 on the same deterministic sample sequence; it never overwrites an earlier case. Parallel jobs must continue to obey the point-store writer lock. No additional JSONL logging. Existing summary and verify commands remain authoritative and bounded.

## 4. Documentation and deployment

Update root README, relevant public API docs, AGENTS.md as needed, and developer docs under `docs/development/dem_manager/`. State explicitly:

- how to prepare a DEM directly without installing any decoder;
- how to choose the new merged default or explicit unmerged/compatibility mode;
- why equal detector supports with differing observables must not be merged in the exact mode;
- how to use already projected XYZ/Z-only models and pass H/O/p to a native/external decoder;
- how to select a per-case preprocessing policy in v3 and inspect it from a dataset;
- how the old entry points and paper-specific models are retained;
- why a decoder's cost refers to its own original model prior and a merged cost may differ from the original raw cost;
- how future temporal-window processing can build new explicitly mapped models without using future truth.

Update wheel package-data and license inclusion for new sources, if needed. Run isolated installation and spawn tests from outside the checkout with PYTHONPATH unset. Existing cluster bootstrap, deployment receipt and PBS launcher remain compatible; any needed packaging metadata updates must be tested and recorded. Do not install optional decoder packages solely for the manager. Retain existing historical reports and pinned references; a new feature pilot uses a separate ignored dataset. Publication-budget reproduction and actual PBS compute-node testing are not required or authorized. Provide exact local pilot and deployment instructions based on the actual implemented interface, not a guessed command.
