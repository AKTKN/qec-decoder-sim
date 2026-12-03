# Configuration, sweep selection, PBS, and paper reproduction

## 1. Schema and user-facing workflow

Add schema version 3 for dataset-based experiments. The sample in `examples/chromobius_dataset.example.yaml` is the target interface, not a config that can run on the unmodified baseline. Preserve the v1/v2 YAML parser and exact fixed-budget meaning of `shots_per_point`. Use typed validation, reject unknown keys/duplicates/nonfinite probabilities and invalid combinations, and resolve relative paths against the YAML directory. Do not use `eval`, shell expansion or arbitrary expressions. The new parser resolves the actual existing provider types: `stim.surface_code.rotated_memory_z` (existing PhysicalPoint/Stim route), `builtin.superdense_color_memory`, `builtin.gong_bb_memory`, and `builtin.relay_paper_memory`. Do not redesign circuits or rename existing adapter implementations. Make a small, tested conversion from the schema-v3 common circuit declaration into the existing physical point/provider objects.

`experiment.name` is the stable dataset collection name, not a per-point experiment label. `storage.path` is the dataset root. `sampling` has the adaptive fields specified in ADAPTIVE_SAMPLING.md. Existing execution and storage tuning remain available; introduce `execution.logging` as specified in LOGGING_STORAGE.md. V3 analysis defaults to Wilson at 0.95, retaining existing supported per-round transforms and optional Clopper-Pearson display interval. The policy's Wilson interval and the derived analysis interval are independent settings. A change to plotting settings does not invalidate scientific data or force resampling.

Support Cartesian sweeps over distances or BB constructions and p values as appropriate. Round count can be a positive integer, the existing `distance`/`nominal_distance` selector, or a validated `rounds: {distance_multiplier: 4}` mapping. Only a positive integer multiplier is accepted; validate the resolved rounds against the provider. No arbitrary expressions. For the surface route retain all four accepted noise knobs and their `p` substitution convention. For color retain the pinned noise profile and `convert_to_cz: false`; for Gong BB retain `hzh: false` and the existing construction registry. Keep the native providers and preparation semantics independent of data storage.

For Relay paper artifacts, extend the v3 sweep resolver to read the existing family `reference/sources.json` as the pinned artifact table, for example:

```
circuit:
  provider: builtin.relay_paper_memory
  provider_version: 1
  parameters:
    family: surface
    p_values: [0.001, 0.002, 0.003, 0.004, 0.005]
    rounds: 11
    memory_basis: Z
    noise_profile: relay.uniform_circuit.v1
    artifact_manifest: ../reference/sources.json
```

Resolve one exact circuit asset with its recorded SHA-256 per selected p/family from the existing schema. Use canonical decimal keys for matching; require unique entries, validate local path and manifest role, prevent path traversal, verify bytes, and keep the pinned source revision. Do not construct a new physical circuit by replacing strings in the artifact. Reuse `reproduction.common.references fetch/verify` on the login/build node; no worker downloads. Keep the current direct `path`/`sha256` v2 route for old configs. If actual manifest fields differ from this illustration, use the real source schema and document it. An independent circuit catalog remains out of scope.

## 2. Selection, overrides, CLI and Python API

One config defines the full scientific sweep, its common policy, decoder list and dataset output root. Invocation selects a subset, not a new dataset identity. Provide repeatable CLI flags (union within one dimension, intersection across dimensions), validate that every requested selector matches the config, and reject an empty selection. Use numeric/normalized p comparisons, not filenames. Include optional decoder/mode selection where it is unambiguous; full case-ID filtering is available through the dataset reader. Required commands:

```
qec-benchmark preflight reproduction/color_code/configs/chromobius.yaml --distance 5
qec-benchmark run reproduction/color_code/configs/chromobius.yaml --distance 5 --p 0.001
qec-benchmark run reproduction/color_code/configs/chromobius.yaml --distance 7 --distance 9
qec-benchmark run reproduction/color_code/configs/chromobius.yaml --distance 19 --max-shots 1000000000
qec-benchmark run reproduction/color_code/configs/chromobius.yaml --distance 19 --max-errors 3200 --target-relative-ci-half-width 0.035
```

With no selectors run all configured points. Document that the canonical color config contains the full 117 available Z-memory reference points; use filters for bounded production. A user can retain common defaults and override budgets on one selected subset without editing/reinstalling the config. Allow disabling both optional stopping criteria via documented `--max-errors none --target-relative-ci-half-width none` (or an unambiguous `--fixed-budget` flag); preserve cap. CLI overrides are recorded as resolved case policy, never as changes to the physical/decoder ID. Reject contradictions. Provide `--cpus`, `--revision` compatibility and optional execution-only memory/log level overrides where needed. Expose equivalent typed parameters for `run_dataset`, and preflight must check exactly the selected points, indicate already-complete/reopened/missing cases, resolved policies, resource limits and a conservative storage/shot upper bound. Do not initialize or mutate scientific state during a pure preflight. If user specifies a new cap below committed N, fail explicitly. A larger cap or tighter target resumes the existing prefix, not a fresh run. Do not require a new YAML per d/p or a separate suite launcher if v3 selection already fulfills the requirement.

Provide `qec-benchmark summarize DATASET` (or documented equivalent) with filtered typed summary export and `qec-benchmark verify DATASET` for explicit streaming integrity/recount. Report completion of selected policies separately from completeness of the full configured sweep. Never claim all dataset points complete merely because one subset job exits successfully. Return success when all selected policies are complete, 130 on graceful interruption, nonzero for validation/busy/runtime failures, consistent with the existing CLI. Preserve exact resume behavior for legacy YAMLs and run directories.

## 3. PBS compatibility and deployment

Maintain the user's PBS Professional-style directives in the shared script:

```
#!/usr/bin/env bash
#PBS -N qec_benchmark
#PBS -l select=1:ncpus=96
#PBS -l walltime=24:00:00
#PBS -o logs/qec_simulation.o
#PBS -e logs/qec_simulation.e
```

Extend `scripts/cluster/cluster_run_simulation.sh`, not an independent scheduler. Preserve activation from `CONDA_BASE` or site Conda, `PBS_O_WORKDIR`, `ulimit -s unlimited`, single native threads, `PYTHONNOUSERSITE=1`, unset `PYTHONPATH`, installed-wheel identity verification, `CONFIG_FILE`/`RESUME_CONFIG`, `QEC_CPUS`, and final `exec`. Pass safe arrays of flags, never eval. Add `QEC_DISTANCE` and `QEC_P` (one value or colon-delimited values to avoid qsub `-v` comma ambiguity), `QEC_MAX_SHOTS`, `QEC_MAX_ERRORS`, `QEC_TARGET_RELATIVE_CI_HALF_WIDTH`, optional `QEC_MEMORY_LIMIT`/`QEC_LOG_LEVEL` with clear validation if implemented. Unset variables leave the YAML defaults unchanged. `none` disables the optional stopping thresholds. Document the exact supported variable names and flag translation. Conflicting resume/config or invalid selectors fail before sampling. Example invocations from the verified checkout after `mkdir -p logs`:

```
qsub -N cc_d5 -o logs/cc_d5.o -e logs/cc_d5.e \
  -v CONFIG_FILE=reproduction/color_code/configs/chromobius.yaml,QEC_DISTANCE=5 \
  scripts/cluster/cluster_run_simulation.sh
qsub -N cc_d19 -o logs/cc_d19.o -e logs/cc_d19.e \
  -v CONFIG_FILE=reproduction/color_code/configs/chromobius.yaml,QEC_DISTANCE=19,QEC_MAX_SHOTS=1000000000 \
  scripts/cluster/cluster_run_simulation.sh
```

These are separate 96-CPU jobs using the same dataset, not simultaneous writer processes for one point. Rerunning the same selection verifies and skips completed cases, resumes incomplete ones, or extends cases under explicitly changed policy. Keep stdout/stderr paths distinct on repeated submissions; the supplied examples are illustrative, use fresh log names in actual handoff. SIGTERM/SIGINT must stop further admission, persist decided prefixes and safely resume. No auto-qsub, scheduler daemon or multi-node support. A PBS walltime kill may leave uncommitted work to replay; do not assert completion. Test fake-PBS execution and installed-wheel preflight locally; actual shared-storage lock semantics, scheduler limits, memory allocation, scratch and signal behavior remain user-cluster gates.

The existing `benchmark/deployment.py` hashes committed release files including reproduction inputs and requires a verified installed wheel. Preserve this security/reproducibility behavior; do not bypass it to allow dirty configs. Use CLI/env overrides rather than editing tracked production YAML on cluster. Update `scripts/cluster/bootstrap.sh`, wheel package data/entry points and documentation only as needed. Build and install from committed source, record wheel hash, check native pinned identities and `pip check`, import from outside checkout without `PYTHONPATH`, include spawned workers. Retain dependency pins (Stim/Sinter 1.16.0, PyMatching 2.4.0, pinned Relay and AKTKN Chromobius fork) unless a demonstrated issue demands a recorded change. Preserve old verified release/frozen-source evidence; update current deployment instructions to the new tested SHA and executable input tree. Do not require the new implementation to be byte-identical to the old R04 frozen source. Do not reinstall the environment while cluster jobs are using it.

## 4. Canonical reproduction configurations

Retain `reproduction/{surface_code,color_code,bb_code}/reference/`, original public source files, normalized counts, licenses, checksums and scientific audits. Reuse the already implemented artifact-based reconstruction and tested native adapters; do not re-fetch/replace licensed data unnecessarily. Reproduction is not a demand to reproduce the same number of trials. **Remove any equality constraint `new_shots == published_shots`, any source-shot-based default max cap, and any fixed publication count as an acceptance gate.** The new source counts are reference observations only. The old 22 production YAMLs and `plan.json` are historical fixed-budget fixtures; retain as compatibility evidence or archive with a tested path migration. They are no longer the primary user interface and must not be required by the new analyzer. Keep old pilots/accepted reports readable. Do not rewrite reference observations. If legacy analysis is supported, validate its actual committed coverage rather than requiring equality to a publication's count.

The new canonical configs and dataset slugs are:

| Family | Config | Dataset slug | Scientific sweep |
|---|---|---|---|
| Surface | `reproduction/surface_code/configs/relay_surface.yaml` | `relay_surface_z_uniform` | d=r=11, p=.001,.002,.003,.004,.005; PyMatching z_only and paper Relay xyz/z_only |
| Color | `reproduction/color_code/configs/chromobius.yaml` | `chromobius_superdense_z_uniform` | odd d=3..19, r=4d, 13 reference p values; Chromobius xyz |
| BB | `reproduction/bb_code/configs/relay_bb144.yaml` | `relay_bb_z_uniform` | BB144 [[144,12,12]], r=12, p=.001,.002,.003,.004,.005; paper Relay xyz/z_only |

Use common production defaults max_shots=100,000,000, max_errors=1600, Wilson target relative half-width=0.05, confidence=0.95, root seed=20261203, error_metric=logical_mismatch. These are proposed operational defaults, not a promise of feasibility or sufficient precision for all points. The user can override for subsets. The original primary reference inventory of 37 arms (surface 15, color 12, BB144 10) remains useful for bounded comparison. The canonical color config includes all 117 available Z-memory points (9 distances x 13 p values: .0001,.0002,.0003,.0005,.0007,.001,.002,.003,.005,.006,.007,.008,.01). Record coverage of the selected and full reference sets separately. BB72 remains a supported standard-provider pilot, not a fabricated BB72 Relay publication target. Do not add GARI or BP-LSD reproduction or new decoders in this workstream.

Exact scientific contracts to preserve (verify against current pinned files rather than hard-code from an old chat):

- Relay authors' CSVs and `.stim` assets at `trmue/relay@5eb5b8fc61b2169066962ef90e4a6826024b5565`; reference p/family manifest and artifact checksums. Surface ordinary PyMatching (no correlations), decomposed Z-only route. Surface paper Relay uses `paper_relay_check_matrices`, `alpha=1.0`, `gamma0=0.65`, `gamma_dist_interval=[-0.25453802248,0.98518104204]`, pre_iter=80, num_sets=300, set_max_iter=60, stop_nconv=5; xyz raw, z_only decomposed. BB144 paper Relay uses alpha=1.0, gamma0=0.15 (preserve actual normalized native float), gamma interval [-0.22628432386414646,0.6216020925981884], same iteration/stop settings, both views raw. Keep all resolved defaults, upstream matrix priors/bias and correction-weight semantics. Do not replace paper circuits with standard Stim/Gong circuits.
- Chromobius reference at `quantumlib/chromobius@c407dd3c8cbac1ace62dcf39d42b7df364461673`, `assets/stats.csv`, `superdense_color_code_Z`, `noise=uniform`, `gates=all`, r=4d, full view. Maintain current verified generator and fork; preserve the existing R06 qualification that historical executable identities are unverified and historical d=3 collection used decomposed DEM while current reconstruction uses strict raw DEM. Do not claim a stronger equivalence than evidence supports. No changes to scientific preprocessing to force agreement.
- Primary counts are endpoint logical mismatch, not union with nonconvergence. Preserve both counts in the new output. Preserve published N,k,discards and source identity exactly. Preserve the author's Sinter piece-error-per-round convention (BB144 uses the existing 12-observable source transform); do not conflate it with accepted standard BB block-survival normalization.

## 5. Dataset-based reproduction analyzer

Replace the single-point exact-budget binding in `reproduction/common/analyze.py` (including `_bind_plan` and `summarize_run` constraints) with a dataset reader and strict scientific reference matching. Family wrappers expose:

```
python reproduction/color_code/analyze.py \
  --dataset reproduction/color_code/outputs/chromobius_superdense_z_uniform \
  --output-dir reproduction/color_code/outputs/chromobius_report
```

Support `--counts-only`, `--counts-dir` redraw and optional subset/seed/case filters. Keep old `--run-dir` as a compatibility entry point if feasible; it must no longer require published N equality. Use canonical normalized reference records and actual model/preprocessing/observable identities to match; do not infer science from dataset name, path, d/p alone, or an arbitrary decoder alias. Verify source and artifact pins, resolved parameters, view/DEM route, metric, and native version qualifications. If multiple incompatible case/seed variants match the same reference row, report ambiguity and require an explicit selection, not an accidental sum. Do not silently ignore missing reference conditions; report exact available/missing/incomplete/ambiguous coverage. Include valid completed policies with N different from reference; permit explicit partial committed comparisons labeled incomplete, or reject incomplete by default with a useful diagnostic. A cap-complete but precision-not-met point is valid and should be visibly identified, not rejected or falsely labeled precise.

For each matched condition compute reference rate using its own N_ref,k_ref,discards and simulation rate using its own accepted N_sim,k_sim; compare endpoint counts before transformation. The primary data have zero discards; verify actual reference fields rather than assuming. New ordinary summary/report generation uses committed counters; an optional audit invokes streaming recount. Use 95% Wilson by default for both independent raw count estimates, allow explicitly selected Clopper-Pearson display, and preserve historical report data. Transform estimate and interval endpoints with the existing source-specific function, retaining valid domain conventions and zero-error upper-limit markers. Document nominal interval interpretation under adaptive stopping. Do not run a fixed-N formal significance test on adaptive/source error-target-stopped data without an appropriate justified method. Do not retune models, change stopping targets based on agreement, or insist that CI overlap proves equivalence.

Retain the compact report/export flow: reference_counts.csv, simulation_counts.csv, comparison.csv, provenance/plot metadata and caption/figures as applicable. Include full IDs, effective policy, actual counts, stop reason, precision status, CI method/level, source metric and verified generation. Use rsmf PDF and rasterized PNG from the PDF, actual plotted data checked against the CSV, honest reference vs simulation labels and zero-error limits. Counts-only must work on a cluster without TeX; redraw from the small portable export on the workstation. Never require transferring all Parquet to render a figure. Generated outputs stay in ignored directories. Update README and CLUSTER_HANDOFF with real commands tested on the installed version.
