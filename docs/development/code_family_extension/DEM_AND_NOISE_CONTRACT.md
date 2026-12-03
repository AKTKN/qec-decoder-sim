# Circuit, noise, views, and DEM contracts

## 1. Source-specific physical recipes

Retain three distinct profile identities:

| Provider | Profile | Physical rule |
| --- | --- | --- |
| Existing Stim surface | Existing four-knob baseline | The four recorded Stim generator probabilities all equal p |
| Superdense color | `chromobius.uniform_depolarizing.v1` | Pinned `gen.NoiseModel.uniform_depolarizing(p)` applied to the pinned superdense CX construction |
| Gong BB | `gong.ibm_circuit_noise.v1` | Pinned `build_circuit` gate/reset/idle/readout placement with `HZH=False` |

Do not convert these to a single generic noise inserter. Color includes idle noise according to its moment rules; Gong has its own initial preparation and ideal final data-readout convention. The audit files specify the exact source paths and insertion details. A later alternative profile needs a new identity and separate validation.

The selected color construction is `superdense_color_code_Z`, `convert_to_cz=False`, distance as diameter, rounds=d. The selected BB construction uses `z_basis=True`, `use_both=True` for canonical sampling, and `HZH=False`; r counts all extraction rounds including the first encoding/extraction round.

## 2. Full sampling model

Generate the full physical circuit once per resolved point. Its raw sampling DEM must use explicit strict conversion settings:

```python
decompose_errors = False
approximate_disjoint_errors = False
allow_gauge_detectors = False
flatten_loops = False
```

The last setting records the existing platform policy. Record every conversion option actually passed. Keep Stim 1.16 and the fixed sampling-call convention for this extension unless an explicit dependency change is needed and verified. A change of extraction representation changes artifact/model identity.

All selected decoders and views receive the same full detector samples and actual observable flips. The native decoder receives only the selected detector columns. The actual observable vector is held by the runtime for evaluation and cannot enter compilation or decoding.

## 3. View construction and deterministic projection

Create `z_only` by removing X-type `DETECTOR` annotations while preserving physical operations, measurements, resets, noise, and every `OBSERVABLE_INCLUDE`. Retain the provider's Z detector order and an injective local-to-full ID map. Preserve coordinate shifts or reconstruct absolute coordinates consistently; dropping detector declarations must not accidentally drop a `SHIFT_COORDS` with effects on retained annotations.

View validation has two independent checks:

1. For a comparison-only normalization, strip only `DETECTOR`, `QUBIT_COORDS`, and `SHIFT_COORDS`, then compare the remaining instruction stream with the full circuit, including repeat semantics and measurement ordering. Preserve and separately compare every `OBSERVABLE_INCLUDE` argument, target list, and position relative to measurement records; it is not removed by this normalization.
2. Feed the same measurement records through full and projected `compile_m2d_converter()` instances. The projected detector results must equal the full results restricted by the map, and all observable results must agree exactly.

Use this same-record check, not two independent random samples with coincidentally similar rates. Include initial, bulk, and final-boundary detectors.

For color, retain coordinate tag3/4/5 for Z memory's Z-only view. Tags0/1/2 are X. The source generator's coordinates are part of the Chromobius input contract. Unknown labels are a validation error; do not apply the surface generator's final-data-support heuristic to color.

For Gong BB, semantic labels come from emitted detector blocks. With h=n/2 and r extraction rounds, the full count is nr, Z count is (r+1)h, and X count is (r−1)h. Round 0 has Z detectors; each later extraction emits Z then X; the final closure emits Z detectors. Preserve all 12 logical observables in both views.

The new provider default is `annotation_projection_preserve_repeats.v1`: retain the source repeat structure when removing detector annotations. Implement a validated recursive projector or a source provider's equivalent repeat-preserving view builder. Finite audit scripts sometimes flatten circuits for equality/projection checks; that is not permission to change the production BP factor graph. The existing v1 surface projection policy remains its compatibility behavior. Record the actual view policy in each artifact and recheck native compilation for the production representation.

## 4. Logical-only mechanisms

An error instruction with zero detector support and nonzero logical support remains a valid mechanism of the specified DEM. Dropping detectors can create one. Preserve it in H/O/prior extraction, sampling, and decoder input where supported; do not remove it to obtain a desired rate or make a decoder compile.

For the pinned color Z-memory smoke recipes, the finite audit found no such terms in full or correctly selected Z-only DEMs, and found them after incorrectly retaining only X. Turn this observation into a regression fixture and fault-tracing diagnostic, not a universal ban on logical-only errors for arbitrary circuits or projections.

When a new recipe unexpectedly creates such a term, record its exact target/probability, original/view IDs, basis map, and a circuit fault explanation using Stim's error-explanation API when available. Check sector selection, time/boundary handling, and observable preservation. A structural projection can lose information even if the full circuit had no undetectable mechanism; this must remain visible to the caller.

## 5. Raw hypergraphs and optional decomposition

Color and BB may have raw errors involving more than two detectors. Relay consumes the raw mechanism model. Chromobius consumes its own raw annotated DEM and performs its native atomic/Möbius transformation internally. Neither should be forced through Stim's graphlike decomposition as an unused preprocessing step.

Keep decomposition separators `^` only in a decoder's decomposition artifact. The raw H/O extractor must reject them, as it does now. A separated graphlike component is not a new independently sampled raw event. If PyMatching is selected, obtain the appropriate strict decomposed DEM and preserve its correlation structure.

The full input mode `xyz` means both detector sectors are supplied. It does not by itself assert a particular algorithmic use of Y correlations. Preserve surface PyMatching's explicit correlation settings. Chromobius's native transformation and matching behavior must be described by its own source/version, not by a nonexistent `enable_correlations` flag.

## 6. Variable representation and probabilities

Preserve the accepted default: each error instruction of the loop-expanded raw DEM is a separate independent binary variable; targets cancel modulo two within an instruction. Keep zero-detector columns when their logical support is nonzero. H and O must preserve declared detector and observable dimensions even when some rows have no incident errors.

Do not copy upstream Gong's `priors += p` duplicate handling. If a separately named model variant merges independent mechanisms with the identical full `(detector, observable)` signature, its exact probability is

\[
p_{\mathrm{xor}}=\frac{1-\prod_j(1-2p_j)}2.
\]

Matching detector support alone is insufficient: different logical supports must remain distinct. Merging is not the default of this extension because it changes the BP factor graph and the meaning of correction cost even when the marginal distribution is unchanged.

`dem.flattened()` expands existing repeats. It is different from extracting a fresh DEM with `flatten_loops=True`, which can combine mechanisms differently. Record representation policy and hashes of raw DEM, H, O, ordered priors, and observable basis. The BB audit gives concrete differing column counts.

## 7. Error handling and runtime invariants

Preflight must reject nondeterministic observables/gauge detectors under the strict policy, invalid detector maps, unsupported coordinates, incompatible native decoder input, and missing required artifacts before the final run. Preserve the actual exception and recipe ID; do not retry with approximations silently.

Native decoding failures are distinct from a valid returned correction with a convergence=false label. Keep Relay nonconverged results and their metadata. Unexpected Chromobius lifting/runtime exceptions are execution failures with reproducible sample identity, not silently successful zero corrections or discarded shots.

Sampling blocks remain versioned and fixed; adaptive tasks may group/slice them. Retry reproduces the same shot IDs. Cache only bounded prepared models, native objects, and sample blocks. Keep one durable manifest coordinator and coalesced output segments; no files per shot/task/model invocation.
