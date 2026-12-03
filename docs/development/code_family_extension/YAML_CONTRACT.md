# Versioned experiment configuration

These examples specify the v2 interface to implement in E01 and instantiate as real YAML files in E06. The reviewed v1 parser does not accept them yet. Keep the existing v1 surface YAML and its loader. Provider-specific sweep validation expands into independent resolved `CircuitSpec` values; workers never parse a sweep or fetch source code.

Each decoder declares its own requested views. A fixed list in a particular example is a preset, not a restriction coupling that provider to one decoder. Provider source/fork pins come from the installed validated provider/native manifests and dependency lock, and are copied into resolved run provenance.

## 1. Color smoke

Target file: `examples/superdense_memory_z/baseline_10k.yaml`.

```yaml
schema_version: 2
experiment:
  name: superdense_memory_z_smoke
  circuit:
    provider: builtin.superdense_color_memory
    provider_version: 1
    parameters:
      distances: [3, 5, 7, 9]
      rounds: distance
      p_values: [0.0008, 0.001, 0.002, 0.003]
      memory_basis: Z
      noise_profile: chromobius.uniform_depolarizing.v1
      convert_to_cz: false

sampling:
  backend: dem
  shots_per_point: 10000
  root_seed: 20261203

decoders:
  - id: chromobius
    adapter: chromobius
    views: [xyz, z_only]
    parameters: {}
    metadata: []

execution:
  cpus: 8
  memory_limit: auto

storage:
  path: ../../results/superdense_memory_z_smoke
  format: parquet
  scratch_directory: auto
  checkpoint_interval: auto
  compaction: auto
  save_detectors: false

analysis:
  metric: logical_bit_parity_per_round
  confidence_level: 0.95
  interval: clopper_pearson
```

The Chromobius adapter resolves only to a build satisfying the original-prior cost interface. Empty decoder parameters mean the recorded pinned native defaults; do not add a fictitious correlation flag. A diagnostic native matching weight can be requested through a documented metadata schema if implemented, but it is not required for this smoke.

## 2. BB smoke

Target file: `examples/bb_memory_z/baseline_10k.yaml`.

```yaml
schema_version: 2
experiment:
  name: bb_memory_z_smoke
  circuit:
    provider: builtin.gong_bb_memory
    provider_version: 1
    parameters:
      codes: [bb72, bb144]
      rounds: nominal_distance
      p_values: [0.0008, 0.001, 0.002, 0.003]
      memory_basis: Z
      noise_profile: gong.ibm_circuit_noise.v1
      hzh: false

sampling:
  backend: dem
  shots_per_point: 10000
  root_seed: 20261203

decoders:
  - id: relay_bp
    adapter: relay_bp
    views: [xyz, z_only]
    parameters:
      implementation: RelayDecoderF64
      alpha: null
      alpha_iteration_scaling_factor: 1.0
      gamma0: 0.1
      data_scale_value: null
      max_data_value: null
      pre_iter: 80
      num_sets: 300
      set_max_iter: 60
      gamma_dist_interval: [-0.24, 0.66]
      explicit_gammas: null
      stop_nconv: 1
      stopping_criterion: nconv
      logging: false
      seed: 0
      min_log_prior_ratio: null
    metadata: [relay_bp.iterations, relay_bp.converged]

execution:
  cpus: 8
  memory_limit: auto

storage:
  path: ../../results/bb_memory_z_smoke
  format: parquet
  scratch_directory: auto
  checkpoint_interval: auto
  compaction: auto
  save_detectors: false

analysis:
  metric: logical_block_survival_per_round
  confidence_level: 0.95
  interval: clopper_pearson
```

Resolve `bb72` to n=72,k=12,d=6,l=6,m=6 and `bb144` to n=144,k=12,d=12,l=12,m=6. Both use the ordered construction from the audit. The resolved model has `use_both=True` for canonical sampling, irrespective of selected decoder views. Expose a Z-only view as a separate information selection, not a different physical sample source.

## 3. Relay on color

An external client or additional example may replace/add the decoder entry in the color configuration with the Relay entry above. No generator/runtime source edits should be required. Provide a bounded validation preset with d3/5, p=.001, rounds=d,256 physical shots per point, and both views. This is separate from the fixed Chromobius color acceptance smoke.

If a caller selects only `z_only`, preparation still constructs the full canonical sampler. The user need not add a dummy xyz decoder case. Per-decoder view overrides should preserve existing external factory support and metadata validation.

## 4. Validation and resolution rules

- Reject unknown provider/version/profile, unknown YAML keys, duplicate decoder IDs/views, nonfinite parameters, unsupported basis, and invalid distances/rounds before model construction.
- Color distance is odd and at least3; the selected upstream construction requires rounds at least2. BB's registered distances are even and must not pass through the surface odd-distance validator.
- `distance` and `nominal_distance` are explicit supported selectors for these recipes, not arbitrary expressions to eval. The resolved configuration records numeric rounds for each point.
- Record complete resolved native defaults, including parameters omitted by the user. Retain the accepted Relay implementation/source/precision/accuracy settings.
- Separate the physical sampling configuration from decoder choices, execution tuning, paths, and analysis formatting. Changing selected decoders or CPU count does not resample existing physical identities.
- `analysis` describes a reproducible report transformation of stored endpoint data. Give it a report/analysis identity; changing an interval or rendering choice does not require new physical shots. Preserve its exact settings in the report metadata.
- Paths retain the existing configuration-relative semantics. Default fine-grained scheduling, buffers, segments, checkpointing, and compaction remain automatic; existing advanced overrides remain available.

The exact field organization can be adapted to the current code only with a documented mapping and parser/example tests. Keep the above physical parameters, decoder independence, defaults, and budgets unchanged.
