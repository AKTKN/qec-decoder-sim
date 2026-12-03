# Circuit and decoder boundaries

## 1. Extend the accepted runtime

The current `benchmark` namespace already separates adapters, serial execution, workers, storage, and readers. Keep these components. Generalize configuration/preparation and add provider metadata; do not introduce a parallel implementation of the simulation pipeline.

The existing `(B,K)` result contract and Arrow fixed-size observable lists support multiple observables. Add K=12 verification and additive per-observable aggregation. Replacing the entire result schema is unnecessary for this extension.

## 2. Independent values and runtime objects

Introduce the following small public concepts. Names are illustrative; existing suitable types should be extended instead of duplicated.

| Concept | Responsibility | Excluded responsibility |
| --- | --- | --- |
| `CircuitSpec` | Immutable, serializable resolved provider ID/version and one physical parameter point | Decoder selection, worker count, output paths |
| `CircuitProvider` | Validate parameters and generate an artifact with authoritative detector/observable metadata | DEM-specific decoder preprocessing, decoding |
| `CircuitArtifact` | Stim serialization, provider provenance, detector table, observable table, physical identity | Live native decoder state, per-shot data |
| `ViewSpec` | Requested detector information, e.g. `xyz` or `z_only` | Changing gates, noise, readout, or truth |
| `PreparedCircuit` | Canonical full raw sampling DEM plus requested prepared views/artifacts | Assuming a selected case named xyz exists |
| `DecoderSpec` | Immutable native implementation/factory identity, parameters, requested metadata | Circuit generation or scheduling |
| `DecoderRequirements` | Raw/decomposed model needs, annotation needs, input constraints | Choosing a different experiment silently |
| `Decoder` | Compiled, worker-local native object implementing existing `decode_batch` | Access to actual logical observables |
| Evaluation case | Bind a decoder spec to a view of a prepared circuit | Enforcing a fixed decoder per code family |

`CircuitSpec` should identify a resolved physical point, not a sweep with mutable lists. YAML expansion creates a sequence of such specs. Use plain finite JSON-compatible parameter values, immutable owned mappings, and explicit schema versions. A future catalog resolver can create the same `CircuitSpec` without changing the simulation API.

Keep large native structures worker-local. A frozen wrapper around a mutable `stim.Circuit` is not a durable immutable artifact. Store canonical text/bytes and expose a method that returns a fresh Stim object, or document ownership explicitly. Serialize compact metadata and model identities across `spawn`; do not pickle live native decoders.

## 3. Minimum circuit metadata

A `CircuitArtifact` must carry, directly or through content-addressed artifact references:

- Provider ID and implementation version; upstream repository, exact commit, relevant source hashes, license/notice location, and local patch identity.
- Code family, construction ID, n/k and nominal code distance when defined; syndrome-extraction rounds and the precise meaning of that count.
- Memory basis and an ordered observable table: index, logical basis, binary support or equivalent stable identifier, and construction provenance.
- Detector table keyed by full detector ID: semantic basis, check identity, round/boundary label, and optional color. Preserve original coordinate vectors separately; the meaning of coordinate positions is provider-specific.
- Noise-profile ID/version, all resolved probabilities, insertion/boundary policy, gate-schedule version, and flags such as `convert_to_cz` or `HZH`.
- Circuit serialization hash, coordinate/metadata hashes, and generator parameter identity.

For color, fourth-coordinate tags encode both basis and color and are required by Chromobius. For BB, upstream has no detector coordinates; the new provider must supply an explicit semantic table. Optional geometry is not the authority for BB basis classification. Do not reuse the legacy check-color integer as a Pauli-basis label.

Keep `nominal_code_distance` separate from a verified circuit fault distance. BB144's registered nominal distance is12; the upstream `.D` property is not its quantum distance. Neither a nominal label nor a successful circuit generation proves circuit distance.

## 4. Canonical sampling and optional model derivation

`PreparedCircuit` owns one full physical circuit and its strict raw sampling DEM, independent of decoder selection. Decoder views hold their own local-to-full detector map, stable observable identity, raw DEM, and requested optional artifacts.

The current `PreparedPoint.z_circuit` and `views['xyz']` coupling should become compatibility shims or explicit fields of a general representation. `PointExecutor` obtains samples from the canonical sampling model, even when every selected case uses only `z_only`.

Resolve decoder requirements before expensive preparation. A selected raw-DEM decoder does not request graphlike decomposition. A selected PyMatching adapter requests its decomposed model. Missing decomposition is an error for that case, not a reason to reject every raw-capable case. Do not pass an empty string or a raw hypergraph into a field labelled decomposed to satisfy the old dataclass.

Make optional model absence explicit, for example `decomposed_dem: str | None` or a typed artifact map. Update model hashing, resource estimates, artifact serialization, and validation accordingly. Distinguish not-requested, available, and failed-required derivations in preflight diagnostics.

The existing factory `(PreparedView, parameters) -> Decoder` remains a useful compatibility boundary. Add a way to declare static preparation requirements before construction, e.g. a registered factory descriptor. Preserve legacy external factories with a documented v1 compatibility path; new raw-only factories must not need a Sinter subclass.

## 5. Independent public composition

The public API must allow the following flow outside `run()`. This is an interface sketch to implement and test, not code supported by the reviewed v1 release:

```python
circuit = build_circuit(CircuitSpec(
    provider="builtin.superdense_color_memory",
    parameters={"distance": 5, "rounds": 5, "p": 0.001,
                "memory_basis": "Z",
                "noise_profile": "chromobius.uniform_depolarizing.v1",
                "convert_to_cz": False},
))
decoder_spec = DecoderSpec(adapter="relay_bp", parameters=relay_parameters)
requirements = decoder_requirements(decoder_spec)
prepared = prepare_circuit(circuit, views=(ViewSpec("z_only"),),
                           requirements=requirements)
decoder = compile_decoder(decoder_spec, prepared.views["z_only"])
batch = decoder.decode_batch(detector_rows)
```

The caller may retain the circuit while changing decoders, or retain a decoder specification while generating another code family. Compilation depends on the selected view and must occur again for a different model; a native decoder instance is not a universal reusable object across incompatible H/DEM dimensions.

The benchmark `run()` path must call these same preparation and adapter components. Test with a small installed-wheel external client outside the checkout and without `PYTHONPATH`; a source-tree-only example is insufficient evidence of the intended product boundary.

## 6. Capability validation

Validate selected combinations before launching workers. Required combinations are color/Chromobius and BB/Relay in full and Z-only views, plus Relay/color through the public API. Chromobius additionally requires valid basis/color annotations and a compatible color-code syndrome structure. A provider name alone does not prove those properties; native compilation is a preflight gate.

Do not advertise a universal all-code/all-decoder matrix. Preserve PyMatching's existing surface cases. An unsupported graph decomposition or incompatible Chromobius input should produce a clear case-specific error. No provider should contain `if decoder == ...` or import the native decoder.

The current `decode_batch(bool[B,D])` protocol may remain. Chromobius packs each bounded native microbatch internally with little-endian bit order and contiguous uint8 storage. Add an optional packed fast path only if it is justified by measurement and does not complicate correctness; it is not required for the first extension.

## 7. Module ownership map

| Current location | Planned work |
| --- | --- |
| `benchmark/config.py` | v1 loader compatibility; v2 provider expansion; per-decoder view selection; resolved circuit/decoder specs |
| `benchmark/models.py` or focused adjacent modules | Artifact/protocol types; optional DEM artifacts; existing result types preserved |
| `benchmark/providers/` | Existing Stim provider adapter; new superdense and Gong BB providers; provider registry |
| `benchmark/prepare.py` | Provider dispatch; canonical sampling model; view validation; capability-driven DEM derivation |
| `benchmark/adapters/` | New Chromobius adapter; expose existing native factories through independent public API |
| `benchmark/serial.py`, `runtime/resources.py` | Remove xyz-as-sampler assumption; optional artifact sizes; bounded native microbatches |
| `benchmark/api.py` | Provider/native dependency provenance, v2 manifests, family-neutral point fields, existing reader compatibility |
| `benchmark/statistics.py` | Block and per-observable counts with stable observable identities |
| New family examples | YAML/shell/public-client examples, report audit, declared metric and rsmf plots |
| Legacy circuit/code modules | Verified reuse/refactor, coordinate fixes, compatibility wrappers; no unrelated rewrites |

Avoid a second code-construction registry with conflicting BB values. Establish one authoritative registered construction and bridge old entry points deliberately. Keep vendored generator dependencies under a private namespace; remove `sys.path` mutation from the new path. Preserve notices and source manifests for copied upstream code.

## 8. Identities, compatibility, and catalog integration

Separate physical identity, annotated artifact identity, decoder-view/model identity, native implementation identity, and execution settings. Adding a decoder case must not change the canonical samples. Changing a schedule, noise profile, memory basis, observable basis, DEM representation, or native algorithm is scientific provenance and must be visible in the appropriate identity.

Old v1 configurations and accepted report files remain readable. Preserve the old sampling call convention for unchanged surface recipes. A new source revision legitimately changes execution/run provenance; do not forge the old source identity or silently append new-code results into the accepted run. Use a fresh run directory for extension experiments.

The future catalog supplies declarative provider IDs, parameters, source/recipe revision, and reference hashes. It is resolved before worker startup. Do not fetch live URLs per shot or permit catalog data to execute arbitrary Python. Provider registration and trusted external import paths remain a runtime/application concern. This extension needs only a small built-in recipe registry and a serializable resolved record; the independent catalog schema can evolve separately.
