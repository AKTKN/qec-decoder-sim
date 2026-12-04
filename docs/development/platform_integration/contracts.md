# Platform integration contracts

## Decoder API and registry

`qec_decoder_sim.decoder_api` exports the existing `DecoderBatch`, `DecoderDescriptor`,
`CorrectionWeightSpec`, `MetadataField`, `MetadataSchema` and `PreparedView` types.
Legacy import and pickle paths reconstruct the same types. The independent
public layer also exports the following types and helpers.

| Public symbol | Fields or signature |
| --- | --- |
| `DecodeContext` | `sample_set_id, shot_ids, randomness`. The IDs are a read-only owned one-dimensional signed-int64 array, with one nonnegative value per row. |
| `RngIdentity` | `policy, rng_stream_id=None, requested_seed=None, effective_seed=None, native_version=None` |
| `DecoderPointContext` | `sample_set_id, source_id="", point_id="", view_id="", parameters={}`. Parameters describe the prepared physical condition. |
| `DecoderDescriptorV2` | Extends the existing descriptor with `protocol_version=2, metadata_roles=(), iteration_units=()`. Bindings are ordered tuples of `(role, field)` or `(field, native unit)`. |
| `ImplementationDependency` | `distribution, module`. The installed file origin is diagnostic and its content digest is scientific. |
| `ResourceContext` | `max_workspace_bytes=None` |
| `ResourceEstimate` | `retained_bytes, construction_peak_bytes, output_bytes_per_shot, temporary_bytes_per_shot, kind, threads=1`. Each byte count may be unavailable. Kinds are `exact_owned`, `conservative`, `measured` and `unavailable`. |
| `matrix_correction_weight` | `(model_hash) -> CorrectionWeightSpec` |
| `validate_detector_batch` | `(detectors, num_detectors, *, context=None) -> bool ndarray`. Check shape and binary values before conversion. |
| `derive_mero_seed` | `(requested_seed, sample_set_id, rng_stream_id) -> int` |

The registry in `qec_decoder_sim.decoders` exposes `DecoderSpec` (existing
adapter, parameters, metadata and preprocessing fields), `adapter_ids()`,
`decoder_requirements(spec)`, `resolve_decoder(spec, view, *, point=None,
randomness=None, profile="defaults") -> ResolvedDecoderSpec`,
`compile_resolved_decoder(resolved, view, *, resources=None)`,
`compile_decoder(spec, view, *, point=None, randomness=None, profile="defaults",
resources=None)`, and `estimate_resources(resolved, view)`. The resolved HPC
and standalone path uses one construction function. The resolved specification
has canonical adapter ID, effective parameters, selected metadata, optional
preprocessing, profile, `RngIdentity`, declared/scientific implementation receipt
and protocol version and the optional bound `sample_set_id` (required for global-shot RNG). `to_dict()` and `from_dict()` are its JSON round-trip
boundary. Keep requested parameters and user spelling in campaign provenance.

Implementations register immutable definitions by ID and alias, with
requirements, protocol version, compiler, default resolver, source footprint,
dependencies, and resource estimator. Listing adapters is lazy. An external
`module:factory` may expose `protocol_version` and explicit implementation
dependencies. Protocol 1 constructors retain `factory(view, parameters)` and
`decode_batch(detectors)`. Protocol 2 constructors use `factory(view, resolved,
resources)` and `decode_batch(detectors, context)`. The MERO registry record
points to `decoders.adapters.mero.create_mero` and uses
`resolve_mero(parameters, point, randomness) -> (parameters, RngIdentity)`
and `estimate_mero(view, resolved) -> ResourceEstimate` from the same module.
MERO declares `mero_bp._core`, `mero_bp.decoder` and `mero_bp.parameters` from `mero-bp`. Before native entry, MERO checks the supplied sampling ID and RNG policy against its resolved values. Only `policy` and `rng_stream_id` are configurable under `randomness`.
Use the original loaded module file and scope the receipt to the code and
packages a case consumes. Verify the prepared scientific receipt on load and in
each constructing process. Construction peak includes the retained allocation
of the decoder being built. Preflight validates dimensions and prior domain
through resource estimation or an explicit capability check. Include unrounded priors and the matrix hash via the
model and weight spec. Requesting an unsupported option or metadata field is a
preflight error. An omitted metadata selection requests scalar defaults; an
empty selection requests zero fields. MERO's defaults are
`mero_bp.iterations` (uint32, unit `bp_iteration`) and `mero_bp.converged`
(Boolean, role `syndrome_consistent`). Iteration bindings agree with each
`MetadataField.unit`. Matrix comparisons default to exact joint-support merging.

Only scalar nonnullable Boolean fields can bind `syndrome_consistent`
(corrected syndrome equals supplied syndrome over GF(2)) or
`native_converged` (documented native stop predicate). Report both and their
availability independently. Logical mismatch comes from evaluator truth.
For a v4 stopping policy, `logical_or_syndrome_inconsistent` uses the union of
logical mismatch and syndrome inconsistency. Its role must be present and
selected in every participating case. Preserve the old Relay-based
`logical_or_nonconverged` meaning on the historical path. For mismatch
`[false,true,false]`, syndrome consistency `[true,true,false]` and native
convergence `[false,true,false]`, the v4 union is 2 and the logical-or-native
union is 3.

## Shot identities

The sampler keeps its full raw model, 256-shot sampling atoms, and current seed
scheme. The task evaluator creates context from the actual global shot IDs
before microbatch dispatch. Context and adapter input exclude actual observables.
MERO uses `mero-global-shot-v1`, with native RNG version `mero-keyed-offset-v1` and default stream ID `mero`. Validate the
full hexadecimal SHA-256 sampling ID, unsigned-64-bit requested seed, and a
nonempty stream ID of at most 4096 UTF-8 bytes. Hash
`b"qec-decoder-sim/mero-global-shot-v1\0"` (terminating NUL), requested seed
as eight little-endian bytes, decoded digest bytes, unsigned eight-byte
little-endian stream length, then exact UTF-8 stream bytes. Interpret the
first eight digest bytes as a little-endian unsigned integer. The resolved
MERO parameters contain this effective seed. Pass each global shot ID to
the native batch call after lossless conversion to uint64.

| Requested seed | Sampling ID | Stream | Effective seed |
| --- | --- | --- | --- |
| 0 | `0000000000000000000000000000000000000000000000000000000000000000` | `mero` | 4691206150900801915 |
| 18446744073709551615 | `ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff` | `🔬` | 12120256067147895992 |
| 42 | `0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef` | `mero-platform-smoke-v1` | 1557150922960248779 |

## Sources and views

`qec_decoder_sim.inputs.SourceSpec(kind, *, provider=None, provider_version=None,
recipe=None, snapshot=None, lock=None, lock_sha256=None, parameters={})` selects
one exact condition. The campaign owns its display label and sweep expansion. `prepare_source(spec, *, offline=False,
cache_dir=None)` returns a frozen `PreparedCircuitInput` or `PreparedDemInput`.
Both expose `input_kind`, immutable `payload: bytes`, `source_id`,
`num_detectors`, `num_observables`, optional `code_k`, `detector_annotations`,
`observable_annotations`, `parameters`, `provenance` and a detached JSON
`record`. Optional source-verified labels `distance`, `rounds` and `p` live
in the record. The circuit type adds `num_measurements` and `num_qubits`.
Keep tracked observable count separate from optional code k. Typed detector
annotations can include Y and unknown values. Only established bases or an
explicit detector map can drive restricted views. The optional catalog module
uses verified bundle types and preserves the portable lock and its assets.

`prepare_input(source)` returns a prepared full `SamplingModel` with exact
physical DEM text, dimensions and digest. `prepare_view(source, mode, *,
decomposed=False, color_coordinates=False, preprocessing=None, sampling_model=None, detector_map=None)`
returns the shared `PreparedView`. A reusable sampling model avoids repeating
full-model extraction for each view. The campaign shares one built view/model
per equivalent model requirement. `export_input(source, directory) -> Path`
writes `input.json` and relative content-verified payload files.
`load_input(path)` verifies the portable snapshot before returning the exact
source without recipe resolution. Catalog dependency is optional for builtin
sources. DEM projection uses whole-event parity across separators and preserves
logical-only events, declared dimensions, and observable order. Circuit views
use strict DEM extraction and documented coordinate semantics. Builtin science
keeps baseline schedules, seeds, and source derivation.

## Campaign and execution

The public `qec_decoder_sim.campaign` exports `prepare_campaign(spec, *, output,
offline=False) -> ResolvedCampaign`, `load_campaign_lock(path)`,
`load_runtime_profile(path)`, `preflight_campaign(plan, *, runtime, shard=None)`
and `run_campaign(plan, *, runtime, shard=None, max_shots=None, stop_requested=None)`.
The experiment input is a YAML path or mapping. Relative locators in each file
use its parent directory. Resolve point and sweep fields in user order and
reject duplicate scientific selections or unknown fields. Use the builtin
provider identifiers and scalar per-point parameters in the kit examples.
Artifact formats and runtime profiles have independent version 1. The lock
stores ordered points, case specifications, sampling policy and digests for
`plan.json`, `implementations.json` and `inputs/<source_id>/input.json`.
Input manifests check the digest of their contents. Use one point shard per
physical sample set with all its decoder cases. A resume can change execution
and completion budgets while matching the same sampling and case identities.

The prepared-point route extends the existing dataset coordinator and workers.
One supported v4 route with known builtins uses their established point metadata.
Generic points use a versioned source record and distinguish missing scientific
labels from zero. Point/case manifests authenticate full hashes; paths and
execution resources remain operational. Public readers accept old and new
datasets. Fixed-run source transitions require exact reviewed snapshots. For
schema 3, legacy factory identity changes require byte-specific compatibility
evidence tied to an unchanged numerical implementation. Preserve checked-in
historical row prefixes, serialization layouts and legacy digest algorithms.

A lightweight preflight checks input and executable identities before native
construction. An actual compute invocation records allocation, import origins,
thread constraints, storage and selected shard. PBS jobs call the installed
CLI and publish through the same coordinator as local execution.
