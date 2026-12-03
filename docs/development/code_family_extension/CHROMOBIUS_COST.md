# Chromobius adapter and original-prior cost

## 1. Required result contract

The accepted common field is

\[
W(\hat e)=\sum_j \hat e_j\log\frac{1-p_j}{p_j},
\]

with an explicitly declared decoder reference model. Existing PyMatching uses pre-correlation merged graph edges; Relay uses ordered raw DEM mechanism variables. For Chromobius, add the explicit domain `chromobius_mobius_graph_edge` and probability source `original_merged_mobius_graph`. This is an extension design decision, not a claim that all decoders return a raw physical-error likelihood.

The inferred edge set used for W must be the same native matching solution subsequently lifted to the returned observable prediction. The reference model includes Chromobius's own atomic/Möbius transformation and its probability rules, including its corner treatment. Record the Möbius DEM/model hash and the merge/weight convention.

## 2. Why the stock weighted API is insufficient

The [official API](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/doc/chromobius_api_reference.md) states that its returned weight is the underlying matching weight before lifting. Source inspection additionally found that the implementation sums quantized integer matching weights, divides by a normalization constant, and exports float32. Casting this value to float64 does not recover the original prior LLR sum.

The finite native audit verified this distinction on analytic inputs. Store that stock value only as explicitly described decoder-dependent metadata if useful, e.g. `chromobius.native_matching_weight`. It cannot occupy `correction_weight` under the accepted contract.

Do not replace the common weight by zero, NaN, null, a syndrome weight, or a second independently decoded solution. Do not weaken the schema to make this integration pass. The user already authorized an external fork when internal changes are required.

## 3. Minimal fork

At E04, first check whether the inspected upstream release already provides an equivalent exact API. Otherwise create or reuse a user-owned fork based on the tested Chromobius 1.1.1 release commit `efae0325e4a8fc13be981434d38e499aa06b989f`, with a narrow instrumentation patch. Use that unmodified release as the native prediction-regression oracle. The generator pin `c407dd3c8cbac1ace62dcf39d42b7df364461673` is a separately identified source snapshot and does not implicitly select the decoder build.

The patch must:

1. Use the same embedded PyMatching construction path as upstream. The inspected source embeds PyMatching 2.2.2 at its recorded CMake FetchContent pin; the Python PyMatching 2.4 used by the surface adapter is a separate dependency.
2. Retain the original double-precision weights of the `IntermediateWeightedGraph` produced from the generated Möbius DEM, before conversion to integer matching weights.
3. Run the unchanged native matching algorithm once. Obtain the exact matched edge set already used by the existing lifting routine.
4. Compute the original-prior sum for that edge set from the retained model, handling physical-boundary/corner cases as valid Möbius-node pairs and following the native representation's edge cancellation/selection rules consistently.
5. Perform the existing lift on that same solution and return the observable prediction and original-prior cost in one result. Expose double precision to Python.
6. Expose enough read-only model/provenance or optional diagnostic edge data for an independent cost test. Do not persist large per-shot edge traces by default.

An API such as `predict_obs_and_prior_cost_from_dets_bit_packed` is suitable; exact naming is decided during implementation. A read-only generated Möbius DEM plus matched edges from the same invocation is an acceptable intermediate implementation if bounded native batches keep memory predictable. Summing in native code and returning only `(B,)` costs is preferable for the production path after verification.

The patch must not alter matching weights, tie-breaking, lifting, atomic decomposition, native decoder settings, or prediction results. Pin the fork commit, CMake `FetchContent_Declare` / `GIT_TAG` values and actual fetched revisions, native build settings, and resulting distribution identity. These dependencies are fetched by CMake; `git submodule status` alone does not verify them. Do not link dynamically to Python PyMatching merely to approximate the embedded implementation's graph. A physical one-detector corner becomes an ordinary edge between the detector's two Möbius copies. Do not inject a generic matching boundary endpoint `-1` into Chromobius lifting; test such generic boundaries only in a separately scoped helper if needed.

## 4. Adapter behavior

Use `compile_decoder_for_dem` or the fork's compatible constructor with the validated raw annotated view DEM. Pack detector rows with `np.packbits(..., axis=1, bitorder='little')` and ensure `np.ascontiguousarray(..., dtype=np.uint8)`. The native audit found that strided packed arrays can be rejected after detector-column selection.

Unpack returned observable bytes with little-endian order, slice to exactly K, and return bool[B,K]. Validate byte padding and batch axes. Keep correction cost as float64[B]. The existing owned result arrays and bounded microbatch behavior remain in force.

Record native version, upstream source, fork patch identity, embedded PyMatching source, Möbius model hash, cost formula/domain, and optional metadata schema. These enter scientific/run provenance. Do not fabricate iteration or convergence metadata that the native implementation does not expose.

## 5. Mandatory verification

- Compare forked and stock observable predictions on identical full/Z-only samples at all 16 required color points with bounded probe shots.
- Verify the exact returned weight against independently summed retained original graph weights for the same returned edge set, including physical-corner and merged-edge fixtures.
- Use analytic fixtures from the audit: a corner transformation with p² and a two-detector construction; test values for which the old quantized float32 output differs from the original LLR.
- Check batch, singleton, reordered shots, and split microbatches return equivalent observable/cost results.
- Test C/F/noncontiguous input layouts, detector counts not divisible by8, zero-syndrome shots, and output padding.
- Ensure the common cost artifact identifies the exact reference graph; changing its model must invalidate the descriptor/manifest identity.
- Build/install the pinned fork in the actual Conda environment and run native tests without skips before the final smoke.

If this narrow patch cannot be implemented correctly, record the exact obstacle and continue independent provider/runtime work. Do not declare Chromobius fully supported or run the acceptance smoke with a substituted cost.
