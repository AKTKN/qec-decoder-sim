# DEM manager test evidence

This index maps the [mandatory verification matrix](TEST_MATRIX.md) to the
executed checks. The [verification ledger](VERIFICATION_LOG.md) records
commands, revisions, exit codes, test counts, and review findings.
Measurements and fixture digests are in the
[bounded pilot inventory](PILOT_INVENTORY.json) and
[baseline fixture receipt](BASELINE_FIXTURES.json). Receipt paths beginning
with `dm` refer to ignored files under `build/dem-manager-evidence/` in the
development workspace.

## Independent conversion

[DM01](VERIFICATION_LOG.md#dm01--standalone-model) records the passing
conversion suite, the independent rational and binary64 oracles, native
Stim replay, and separate-process sparse resource measurements.

| Scenario | Executed checks |
| --- | --- |
| M01 | [`test_standalone_manager_requires_no_native_decoder_or_benchmark_import`](../../../tests/dem_manager/test_distribution.py#L418) blocks decoder and benchmark imports from a fresh process and constructs a model. The installed-wheel subprocess repeats the blocked-import witness in `dm06/standalone-installed.log`. |
| M02 | [`test_identity_and_ownership_include_order_text_policy_and_detector_map`](../../../tests/dem_manager/test_distribution.py#L301) checks the input Stim object stays intact and matches the same text. Caller edits leave the model unchanged. |
| M03 | [`test_raw_none_matches_legacy_csr_and_native_flattened_error_order`](../../../tests/dem_manager/test_distribution.py#L278) and [`test_mechanism_columns_match_native_error_samples_and_repeat_offsets`](../../../tests/benchmark/test_dem.py#L10) compare raw CSR and ordered priors with the legacy converter and Stim. |
| M04 | [`test_parity_recurrence_matches_independent_high_precision_product`](../../../tests/dem_manager/test_distribution.py#L204) uses the ordinary fixture with 0.01 and 0.02 and checks that the singleton keeps its binary64 value. |
| M05 | The same high-precision product test covers tiny, mixed, fixed, half, and near-one prior fixtures. The DM05 pilot independently checks the Decimal product on all eight prepared views. |
| M06 | [`test_joint_distribution_keeps_aliases_logical_only_and_empty_support`](../../../tests/dem_manager/test_distribution.py#L104) enumerates exact rational joint outcome probabilities, including multiple observables and an empty support. |
| M07 | [`test_last_wins_is_explicit_and_changes_the_joint_distribution`](../../../tests/dem_manager/test_distribution.py#L130) checks that equal detector supports with conflicting observables are distinct in the joint distribution and rejected by strict detector-only merging. |
| M08 | [`test_last_wins_counts_each_observable_change_and_warns_once`](../../../tests/dem_manager/test_model.py#L98) and [`test_policy_rejects_unknown_values_and_implicit_last_wins`](../../../tests/dem_manager/test_distribution.py#L413) check final observable support, conflict count, warning, and explicit opt-in. |
| M09 | [`test_joint_distribution_keeps_aliases_logical_only_and_empty_support`](../../../tests/dem_manager/test_distribution.py#L104) checks logical-only columns and their probabilities in the same joint oracle. |
| M10 | [`test_nested_repeats_flatten_in_order_and_cancel_repeated_targets`](../../../tests/dem_manager/test_distribution.py#L157) covers detector and logical cancellation both within and across components. |
| M11 | The nested repeat test checks both merge policies, resolved offsets, declared dimensions, lineage, and native replay. |
| M12 | The nested repeat test rejects separators in raw mode. [`test_decomposition_components_are_correlated_parts_of_one_event`](../../../tests/dem_manager/test_distribution.py#L181) retains one column in decomposed mode. |
| M13 | [`test_decomposition_components_are_correlated_parts_of_one_event`](../../../tests/dem_manager/test_distribution.py#L181) compares a whole-event rational oracle and native Stim replay with the result of treating components as independent. |
| M14 | [`test_empty_and_isolated_dimensions_survive`](../../../tests/dem_manager/test_distribution.py#L237) covers empty model dimensions and trailing rows. [`test_decoder_batch_rejects_shape_dtype_and_invalid_cost`](../../../tests/benchmark/test_models.py#L35) covers the benchmark's positive logical width. |
| M15 | [`test_invalid_probabilities_are_rejected`](../../../tests/dem_manager/test_distribution.py#L222) and [`test_evaluate_corrections_scores_selected_variables_and_handles_infinities`](../../../tests/dem_manager/test_distribution.py#L250) test the probability domain and preservation of endpoint, half, and greater-than-half priors. |
| M16 | [`test_evaluate_corrections_scores_selected_variables_and_handles_infinities`](../../../tests/dem_manager/test_distribution.py#L250) checks binary shape validation, GF(2) outputs, and selected prior costs. [`test_correction_parity_with_more_than_255_incident_columns`](../../../tests/dem_manager/test_model.py#L117) checks wide parity. |
| M17 | The evaluator test checks empty selection, signed infinity, and rejection of mixed infinities. [`test_native_adapter_rejects_effective_prior_endpoints_before_construction`](../../../tests/benchmark/test_relay_matrix_native.py#L202) verifies the native boundary in [DM04](VERIFICATION_LOG.md#dm04--native-relay-and-installed-external-client). |
| M18 | [`test_model_owns_sparse_and_vector_buffers_across_copies_and_pickle`](../../../tests/dem_manager/test_model.py#L14) checks canonical CSR uint8 storage, writable CSC copies, and retained bytes. The DM01 BB144 and DM05 pilots measured sparse conversion and worker memory with real inputs. |
| M19 | The exact joint-distribution and nested repeat tests assert complete first-occurrence lineage and replay each source bit into its assigned column. |
| M20 | [`test_manifest_covers_policy_and_map_provenance_with_equal_arrays`](../../../tests/dem_manager/test_model.py#L68), [`test_identity_and_ownership_include_order_text_policy_and_detector_map`](../../../tests/dem_manager/test_distribution.py#L301), and [`test_manifest_tracks_ordered_matrices_priors_and_lineage_independently`](../../../tests/dem_manager/test_distribution.py#L367) check the model digest. [`test_store_science_is_independent_of_policy_selection_alias_and_revision`](../../../tests/benchmark/test_dataset_identity.py#L58) checks budget and alias independence. The DM05 adaptive runtime replay compares the IDs across output paths and execution settings. |
| M21 | [`test_model_owns_sparse_and_vector_buffers_across_copies_and_pickle`](../../../tests/dem_manager/test_model.py#L14) mutates caller inputs, writable copies and detached manifests and verifies immutable model state after serialization. |

## Historical conversion and benchmark integration

[DM02](VERIFICATION_LOG.md#dm02--historical-conversion) records the pinned
converter comparisons and unchanged paper artifacts.
[DM03](VERIFICATION_LOG.md#dm03--benchmark-preparation-and-identities)
records the integration tests and actual old-store continuation.
[DM04](VERIFICATION_LOG.md#dm04--native-relay-and-installed-external-client)
records the official native Relay and external client checks.

| Scenario | Executed checks |
| --- | --- |
| M22 | DM02 compares all six CSC fields and ordered float64 priors with the pinned BeliefMatching converter and checks PriorTilt on the alias-free domain. [`test_prior_tilt_equations_on_alias_free_whole_event_supports`](../../../tests/dem_manager/test_beliefmatching_compat.py#L192) checks the equivalent mathematical grouping. [Source audit](SOURCE_AUDIT.md) |
| M23 | [`test_legacy_wrapper_exposes_the_stim_circuit_decomposition_option`](../../../tests/dem_manager/test_beliefmatching_compat.py#L173) and [`test_legacy_wrapper_imports_and_converts_with_decoder_packages_blocked`](../../../tests/dem_manager/test_beliefmatching_compat.py#L214) cover the callable wrapper, forwarding, and decoder-free conversion. |
| M24 | [`test_graphlike_edges_and_merged_hyperedges_keep_distinct_source_orders`](../../../tests/dem_manager/test_beliefmatching_compat.py#L60) and [`test_partially_undecomposed_terms_keep_their_usable_edges_if_allowed`](../../../tests/dem_manager/test_beliefmatching_compat.py#L156) cover edge relation order and partial decomposition. |
| M25 | [`test_paper_relay_edge_factor_graph_preserves_separator_mapping_and_order`](../../../tests/benchmark/test_paper_relay.py#L28), [`test_paper_relay_same_solution_cost_scores_before_clamp_and_applies_bias`](../../../tests/benchmark/test_paper_relay.py#L70) and [`test_paper_relay_rejects_lossy_dem_aliases`](../../../tests/benchmark/test_paper_relay.py#L126) cover paper models and guarded native output. DM02 also reruns `test_relay_paper_artifacts.py` against pinned inputs. |
| M26 | [`test_v3_yaml_resolves_preprocessing_separately_from_parameters`](../../../tests/benchmark/test_matrix_preparation.py#L242), [`test_v3_rejects_malformed_explicit_preprocessing`](../../../tests/benchmark/test_matrix_preparation.py#L278), and [`test_matrix_preprocessing_requires_declared_adapter_capability`](../../../tests/benchmark/test_matrix_preparation.py#L322) cover explicit defaults, policies, input derivatives and adapter checks. |
| M27 | [`test_fixed_schema_case_serialization_stays_legacy_and_rejects_preprocessing`](../../../tests/benchmark/test_matrix_preparation.py#L288), [`test_old_slotted_dataclasses_restore_absent_preprocessing_fields`](../../../tests/benchmark/test_matrix_preparation.py#L228) and the actual baseline fixture resumes check legacy configuration, deserialization, identity and results. |
| M28 | [`test_executor_shares_selected_model_and_isolates_derivatives_and_pickle`](../../../tests/benchmark/test_matrix_preparation.py#L333) compares the direct compile API with the dataset case. The YAML resolution test also exercises a legacy external factory. |
| M29 | [`test_bb_observable_order_and_projected_detector_indices_are_unchanged`](../../../tests/benchmark/test_matrix_preparation.py#L411) and the raw/decomposed executor test cover original ordering, detector maps and co-selected decomposition. DM05 inventories both views for each pilot point. |
| M30 | The raw/decomposed executor test proves equal-policy matrix reuse and separation of a distinct derivative. The DM04 installed probe sends the same matrix and model hash to Relay and the external factory. |
| M31 | [`test_rejects_mismatched_matrix_descriptor_or_artifact_before_writing`](../../../tests/benchmark/test_matrix_preparation.py#L400) covers correction reference, model hash, manifest and DEM kind errors. DM04 tests the native adapter's score against its actual selected correction. |
| M32 | [`test_native_matrix_none_passes_legacy_arrays_and_returns_identical_rows`](../../../tests/benchmark/test_relay_matrix_native.py#L89) compares original arrays, native settings, predictions, costs, iterations and convergence. DM05 replays both views of all four points. |
| M33 | [`test_native_merged_output_scores_the_selected_original_prior_correction`](../../../tests/benchmark/test_relay_matrix_native.py#L133) uses native detailed calls and independent selected-prior calculations on zero and nonzero syndromes, including forced nonconvergence. |
| M34 | Actual v1, v2, and v3 stores captured on the original main were resumed or extended in DM03 and DM05 using [capture_dem_baseline.py](../../../scripts/dev/capture_dem_baseline.py). [`test_fixed_run_resume_requires_the_reviewed_source_snapshot`](../../../tests/benchmark/test_matrix_source_compat.py#L8) checks the fixed-run fingerprint rule. |
| M35 | [`test_spawned_cases_reproduce_artifacts_and_share_existing_sample_prefix`](../../../tests/benchmark/test_matrix_preparation.py#L442) and [`test_matrix_and_raw_native_adaptive_stops_resume_and_extend`](../../../tests/benchmark/test_matrix_dataset_runtime.py#L129) verify the new case records, exact prior prefixes and common point, store and sample IDs. |
| M36 | [`test_policy_identity_and_forced_artifact_prefix_collision`](../../../tests/benchmark/test_matrix_preparation.py#L509) forces a 12-character hexadecimal case prefix collision and proves the original artifacts survive. [`test_injected_display_prefix_collisions_fail_without_overwrite`](../../../tests/benchmark/test_dataset_identity.py#L120) also checks point and case paths. The unchanged [segment allocation code](../../../src/qec_decoder_sim/benchmark/storage/coordinator.py#L574) still uses independent UUIDs. |

## Runtime, installation, and documentation

[DM05](VERIFICATION_LOG.md#dm05--bounded-pilots-and-dataset-continuation)
records the executed fixture caps, worker modes, output inventories and
reader receipts. The DM06 entry in the [verification ledger](VERIFICATION_LOG.md)
is the final release gate record.

| Scenario | Executed checks |
| --- | --- |
| M37 | [audit_dem_manager_pilots.py](../../../scripts/dev/audit_dem_manager_pilots.py) ran official Relay F64 on both views of surface, superdense, Gong BB72 and BB144. The 312-row [inventory](PILOT_INVENTORY.json) includes model sizes and hashes, nonzero-syndrome correction checks, worker memory and point walltime. |
| M38 | [`test_matrix_and_raw_native_adaptive_stops_resume_and_extend`](../../../tests/benchmark/test_matrix_dataset_runtime.py#L129) checks serial and spawned rows across task and microbatch changes. [`test_delayed_first_result_keeps_successors_charged_and_range_lazy`](../../../tests/benchmark/test_dataset_scheduler.py#L131) exercises delayed and out-of-order completion in the shared scheduler. |
| M39 | The adaptive matrix runtime test checks separate error and Wilson-precision stops, an interrupted partial atom, resumed execution, and cap extensions. [`test_partial_atom_replayed_and_policy_extension_keeps_prefix`](../../../tests/benchmark/test_dataset_execution.py#L145) independently covers the shared admission path. |
| M40 | [`test_case_registration_recovers_after_unpublished_matrix_manifest`](../../../tests/benchmark/test_matrix_preparation.py#L550), [`test_row_count_and_stop_decision_recover_together`](../../../tests/benchmark/test_dataset_transactions.py#L142), and [`test_actual_pool_death_replays_only_unadmitted_ranges`](../../../tests/benchmark/test_dataset_scheduler.py#L293) cover fault publication and retry. [`test_lazy_batches_keep_width_truth_and_point_context`](../../../tests/benchmark/test_dataset_reader.py#L241) checks exclusive-lock refusal. [`test_reader_respects_independent_busy_store`](../../../tests/benchmark/test_dataset_reader.py#L291) and [`test_dataset_root_initialization_converges_for_two_processes`](../../../tests/benchmark/test_dataset_identity.py#L142) check point-lock isolation and two writers initializing disjoint point stores. |
| M41 | The adaptive matrix runtime test checks reservation and writer bounds, coalesced Parquet and scratch cleanup. [`test_compact_mode_no_serialization_or_files`](../../../tests/benchmark/test_compact_runtime_logging.py#L31) and [`test_compaction_preserves_counts_and_generation_on_recovery`](../../../tests/benchmark/test_dataset_transactions.py#L244) cover logging and compaction. |
| M42 | [`test_spawned_cases_reproduce_artifacts_and_share_existing_sample_prefix`](../../../tests/benchmark/test_matrix_preparation.py#L442) regenerates persisted models. [`test_summary_preserves_variants_and_applies_all_filters`](../../../tests/benchmark/test_dataset_reader.py#L160) and [`test_artifact_snapshots_are_identity_checked_and_never_traverse`](../../../tests/benchmark/test_dataset_reader.py#L272) check reader selection and artifact validation. |
| M43 | The DM04 wheel probe installed the separate [external factory](../../../examples/dem_matrix_client/) and simulator wheels, checked outside-checkout coordinator and spawned import origins with `PYTHONPATH` unset, and verified 96 rows. The DM06 release wheel repeated the 96-row check. Receipts `dm04/installed-client.json` and `dm06/installed-client.json`. |
| M44 | DM02 verified the packaged license and source inventory. DM04 verified installed-wheel imports, native decoders and `pip check`. DM06 verified the installed release wheel `6a6e06f1dde6a4801dd06f87300475cb8bb34e089458a6d726418a0bbb56b244` and its deployment receipt. Two local simulated PBS launcher runs verified 48 matrix rows and 16 stock color rows. Final source-suite results are in the DM06 [verification ledger](VERIFICATION_LOG.md). |
| M45 | DM05 executed the README and guide Python snippets against the installed wheel, parsed both YAML cases and inline policies, and validated shell syntax and saved-model regeneration. Receipt `dm05-doc/check.log`. [Matrix usage guide](USAGE.md) · [Source audit](SOURCE_AUDIT.md) · [Pilot inventory](PILOT_INVENTORY.json) |
