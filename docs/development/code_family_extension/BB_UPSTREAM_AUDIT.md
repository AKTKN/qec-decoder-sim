# BB72 / BB144 circuit-provider audit

This audit specifies a reproducible Gong-derived BB circuit provider for the next qec-decoder-sim extension. It covers code construction, extraction schedule and boundaries, noise placement, detector views, DEM representation, and multi-observable statistics. It does not implement the provider or execute a decoder benchmark.

The proposed main BB figure uses the source-specific block normalization `1 - (1 - P_block)**(1 / rounds)`. Raw block counts, per-observable counts, total shots, and nonconvergence counts remain available separately. This choice follows the Gong IBM reproduction notebook and the cited BB paper; it does not reuse the single-observable surface-memory parity transformation.

## 1. Source identities and evidence scope

The upstream source is `gongaa/SlidingWindowDecoder` at commit **`05d6b1f478f2b044effdc7477278647dfb99db07`**, dated 2025-05-13. Circuit construction is in `src/build_circuit.py`; code construction is in `src/codes_q.py`. The upstream README explicitly describes `IBM.ipynb` as reproducing the first arXiv version of the IBM paper and notes that later paper versions changed numerical results. Therefore the provider should identify this source implementation, rather than claim agreement with every published IBM numerical curve. [G1–G4]

The local legacy code that was actually executed is `/workspace/scratch/edeec637ed68/qec-decoder-sim` at **`cea5670142301cf832a17da05586929034068dd0`**. Its old package organization must not be confused with the completed benchmark runtime at **`b0f320f88f2dba060e27310f99a74b4f08729544`**.

For a targeted current-source check, this audit also fetched the legacy BB builder and HGP import implementation at `b0f320f88f2dba060e27310f99a74b4f08729544`. The current legacy BB builder has Git blob `5f951a67070d7161dee909db63c44ab2c1675846`, byte-identical to the old builder used in the probe. Its coordinate construction defect therefore remains present in that source file. The old eager `quits` import problem has been fixed in the current HGP implementation by moving its imports inside the relevant functions; this audit does not claim that import defect persists. [Q1–Q2]

The reproducibility files are:

- [Probe script](evidence/bb/probes/probe_bb_provider.py).
- [Probe results](evidence/bb/results/probe_results.json), including Python/package versions, source identities, source and artifact SHA-256 values, counts, and assertions.
- [Actual command and exit status](evidence/bb/results/RUN_EVIDENCE.json).
- [Standard output](evidence/bb/results/probe_stdout.txt) and [standard error](evidence/bb/results/probe_stderr.txt).
- [Pinned-source manifest](evidence/bb/SOURCE_MANIFEST.json); each fetched source was verified against its Git blob SHA as well as a local SHA-256 digest.
- [Pinned upstream circuit source](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/build_circuit.py), [code construction](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/codes_q.py), and [GF(2) utilities](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/utils.py).
- [Current legacy builder snapshot](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/circuits/_bbcode_circuit_builder.py) and [current HGP source snapshot](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/circuits/hgpcode.py).

The recorded command was:

```bash
/workspace/scratch/edeec637ed68/qec-decoder-sim/.venv/bin/python \
  /workspace/scratch/edeec637ed68/bb-research/probes/probe_bb_provider.py \
  --legacy-root /workspace/scratch/edeec637ed68/qec-decoder-sim \
  --output /workspace/scratch/edeec637ed68/bb-research/results/probe_results.json
```

The actual exit code was **0**, with approximately 8.4 seconds elapsed. The script SHA-256 was `f4887230da57ae2fe6431d01094865673db596e397a6c532254f43b7600bb8ed`. Paths are recorded exactly as executed; relocating this audit requires changing the command paths, not editing the pinned source files.

## 2. Code recipes and logical-observable identity

Let `S_s[(i - 1) mod s, i] = 1`, and set

\[
x=S_l\otimes I_m,\qquad y=I_l\otimes S_m,
\]

\[
A=x^3+y+y^2,\qquad B=y^3+x+x^2,
\]

\[
H_X=[A\mid B],\qquad H_Z=[B^\mathsf{T}\mid A^\mathsf{T}].
\]

The construction and **ordered** circuit blocks are specified by the upstream call

```python
create_bivariate_bicycle_codes(l, 6, [3], [1, 2], [1, 2], [3])
```

The resulting block order is `A_list=(x**3, y, y**2)` and `B_list=(y**3, x, x**2)`. Reordering the three B terms while retaining their algebraic sum changes the scheduled circuit and must produce a different provider identity. [G1–G3]

| Recipe | l | m | Data qubits n | Logical qubits k | Published code distance | Baseline rounds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BB72 | 6 | 6 | 72 | 12 | 6 | 6 |
| BB144 | 12 | 6 | 144 | 12 | 12 | 12 |

The probe verified CSS commutation and ranks `rank(HX)=rank(HZ)=30` for BB72 and `66` for BB144. HX, HZ, LX, and LZ were exactly equal between the pinned upstream construction and the old local `codes/code_factory.py` / `codes/gf2.py` implementation. LZ has shape `(12, n)` in both cases.

The upstream `css_code.D` property is not a certified quantum code distance. Its own source comments identify this limitation, and the probe returned `D=6` for **both** BB72 and BB144. Consequently `rounds="d"` must resolve through an explicit published recipe registry with distances 6 and 12. It must not read `code.D`. The published code distance also differs from the circuit-distance upper bound: the BB144 schedule in the paper has a circuit-distance upper bound of 10, while the requested `r=d` experiment uses 12 extraction rounds. [G2, P1]

The memory circuit includes all 12 logical Z observables through `OBSERVABLE_INCLUDE(0)` through `OBSERVABLE_INCLUDE(11)`. Preserve the full `(B, 12)` result axis. Store each logical operator's binary support and ordering in the prepared artifact, so that per-observable statistics retain an identified basis if the GF(2) implementation changes later.

## 3. Minimal provider boundary and physical noise profile

The default recipe should expose the pinned schedule with `z_basis=True`, `use_both=True`, and `HZH=False`. A suitable distinct noise-profile identifier is `gong.ibm_circuit_noise.v1`. The shared scalar `p` does not make this insertion convention identical to the four-knob standard Stim surface-code profile.

`num_repeat=r` means **r extraction rounds in total, including the first encoding/extraction round**. There is no additional initial ideal extraction round. The final data readout closes the measured stabilizers; there is no additional final extraction cycle. This round convention must be stored explicitly and used consistently in the plot normalization. The upstream sliding-window notebook mentions an alternative r−1 normalization in a comment; this extension selects r, matching the IBM notebook and the declared baseline. [G1, G3, G5]

Qubit registers are fixed as follows, with `h=n/2`:

| Register | Qubit indices |
| --- | --- |
| X-check ancillas | 0 through h−1 |
| Left data | h through n−1 |
| Right data | n through 3h−1 |
| Z-check ancillas | 3h through 2n−1 |

The extraction schedule contains seven CNOT layers followed by the X-ancilla measurement layer. Each cycle contains `6*n` CNOTs. The source-defined noise placement for the selected Z-memory, `HZH=False` profile is:

| Location | Channel |
| --- | --- |
| Initial reset of every ancilla | `R`, then `X_ERROR(p)` |
| Initial reset of every data qubit | `R`, then `X_ERROR(p)` |
| First-round preparation H on X ancillas | No depolarization on H in this profile |
| Every CNOT | `DEPOLARIZE2(p)` immediately after the CNOT |
| Left-data idle in the first layer | `DEPOLARIZE1(p)` in every extraction round |
| Right-data idle moved to the beginning of a round | `DEPOLARIZE1(p)` only for rounds after the first |
| Z-ancilla measurement | `X_ERROR(p)` immediately before `MR` |
| X-ancilla measurement | `Z_ERROR(p)` immediately before `MRX` |
| Ancilla preparation for subsequent rounds | `X_ERROR(p)` on Z ancillas and `Z_ERROR(p)` on X ancillas |
| Final data readout | Ideal `M`; the upstream pre-readout error insertion is commented out |

`DEPOLARIZE1(p)` assigns total probability p to the three nonidentity single-qubit Paulis, and `DEPOLARIZE2(p)` assigns total probability p to the 15 nonidentity two-qubit Paulis. The primitive-channel counts measured by the probe were:

| Recipe | DEPOLARIZE2 | DEPOLARIZE1 | X_ERROR | Z_ERROR |
| --- | ---: | ---: | ---: | ---: |
| BB72, r=6 | 2,592 | 396 | 540 | 396 |
| BB144, r=12 | 10,368 | 1,656 | 1,944 | 1,656 |

These are channel instances counted by target/pair, not instruction-line counts. Stim can merge adjacent instructions. `HZH=True` introduces explicit Hadamards and their additional gate noise, and is a different profile rather than a harmless syntax rewrite.

The provider should construct the code, circuit, detector map, logical-observable map, and provenance. It should not own decoding, sliding-window preprocessing, sampling workers, result storage, or plotting. Existing benchmark components should continue to own those responsibilities.

## 4. Detector semantics and full-to-sector equivalence

The upstream DETECTOR instructions have **no coordinates**. A basis selector must come from generator semantics, not from coordinate parity or a coloring heuristic. Generate explicit records containing at least `detector_id`, `check_basis`, `check_index`, `extraction_round`, and `boundary_kind`.

For Z memory, the full detector order is:

1. The initial Z-check block, of size h.
2. For each subsequent extraction round: its Z-check block, then its X-check block, each of size h.
3. The final Z-check closure block comparing final data parity to the last Z-ancilla readout.

The first X-check outcome is not fixed by Z-basis product-state preparation and therefore does not form an initial single-outcome detector. X-check detectors compare successive X-ancilla outcomes from the second extraction onward. Final Z-basis data readout supplies only the Z closure checks.

Thus

\[
D_Z=(r+1)n/2,\qquad D_X=(r-1)n/2,\qquad D_{\rm full}=nr.
\]

| Recipe / rounds | Full detectors | Z-only detectors | Observables | Physical qubits | Measurement records |
| --- | ---: | ---: | ---: | ---: | ---: |
| BB72 / 6 | 432 | 252 | 12 | 144 | 504 |
| BB144 / 12 | 1,728 | 936 | 12 | 288 | 1,872 |

The probe established exact circuit equality between (a) the full circuit with only its X DETECTOR annotations removed and (b) the upstream circuit generated with `use_both=False`, after repeat expansion. Physical operations and all logical-observable annotations are identical.

At r=1, r=2, and r=d for both codes, 16 actual measurement records were passed through the full and sector `compile_m2d_converter()` objects. All six cases produced exactly equal observable arrays and Z-detector arrays equal to the selected full-detector columns. This is a common-record equality check, not a claim that independently seeded DEM and circuit samplers emit identical shots.

The full undecomposed DEM remains the canonical sampler input. All decoder views use the same sampled physical shots, and the Z-only view selects detector columns. The actual logical observables are evaluation data and are not supplied to a decoder.

## 5. DEM representation, duplicate probabilities, and decoder input

Strict raw DEM extraction succeeded for both codes, both detector views, and all four baseline probabilities `0.0008, 0.001, 0.002, 0.003`: 16 cases in total. The extraction used `decompose_errors=False` and `approximate_disjoint_errors=False`.

Strict graphlike extraction with `decompose_errors=True` failed for both full BB circuits at p=0.001, with the error `Failed to decompose errors into graphlike components with at most two symptoms.` Relay must therefore be able to prepare and use a raw-hypergraph view without first constructing an unused PyMatching graphlike DEM.

The representation of repetitions affects the factor graph even when the probability distribution is unchanged. At p=0.001, Stim 1.16.0 produced:

| Recipe / view | Error instructions with default loop preservation | Error instructions with `flatten_loops=True` during extraction | Duplicate-signature groups after merely expanding the first DEM |
| --- | ---: | ---: | ---: |
| BB72 / full | 16,164 | 16,164 | 0 |
| BB72 / Z-only | 2,592 | 2,232 | 360 |
| BB144 / full | 69,912 | 67,752 | 2,160 |
| BB144 / Z-only | 10,368 | 8,784 | 1,584 |

Calling `dem.flattened()` expands repeat blocks but preserves separate error instructions. Regenerating a DEM from a flattened circuit, or requesting `flatten_loops=True` during extraction, can combine equal detector/observable signatures. BP then sees a different variable representation. The default Gong-compatible baseline should preserve the source circuit's repetition structure for both full and Z-only views and freeze the extraction options and column policy in the artifact identity. A generator can produce both views directly from the same code/profile and verify physical-operation equivalence; it need not flatten the physical circuit merely to remove annotations.

The upstream `dem_to_check_matrices` helper combines duplicate signatures using `priors += p`. This is an approximation. For independent mechanisms with an identical detector/observable signature, exact parity aggregation is

\[
p_{\rm merged}=\frac{1-\prod_j(1-2p_j)}{2}.
\]

The probe's two-term example returns 0.30000000000000004 from the upstream helper for probabilities 0.1 and 0.2, while the exact XOR probability is 0.26. Do not adopt this helper as the platform's default DEM converter. Preserve one variable per raw error instruction, as the platform contract specifies, or explicitly select an exact aggregation policy and record that policy as part of the view identity.

For comparison of physical distributions only, the probe projected full-DEM detector signatures onto the Z detector set and combined identical signatures using exact XOR probabilities. The resulting signature sets matched those of the regenerated Z-only DEM for both codes. The maximum probability difference was `1.3010426069826053e-18`. This supports the view's marginal-distribution equivalence; it does not equate the factor graphs or their decoder costs.

No observable-only error terms occurred in the tested d-round BB circuits at p=0.001. The general converter must still preserve such terms when they occur, including terms introduced by other projections. It must also apply target multiplicity modulo two. A fixture that explicitly contains an observable-only term is required even though this finite BB probe did not encounter one.

The upstream sliding-window examples additionally reorder columns into temporal regions, truncate matrices, and optionally append synthetic syndrome-boundary columns. Those operations belong to that decoder/preprocessor. A full-window Relay baseline should use its declared raw DEM H/O/prior representation, without copying the sliding-window transformations. [G1, G5–G6]

## 6. Legacy findings and their current scope

The following findings were obtained by inspection or execution of the old `cea5670142301cf832a17da05586929034068dd0` checkout:

| Finding | Observed evidence | Scope for implementation |
| --- | --- | --- |
| `_bbcode_spec.py` is empty | File has zero lines | The functioning construction is in `codes/code_factory.py`; do not use the empty file as the implementation source. Current-state status of this empty file was not separately checked. |
| `(n,k,d)` lookup is unfinished | `_bbcode_spec_from_code_parameter` raises `NotImplementedError` | Introduce the two explicit recipes. This inspection applies to the old checkout. |
| IBM inline profile is physically faithful | With `hzh=False`, full circuits match the pinned Gong source after coordinate removal and repeat expansion | Reuse the verified construction logic with clear provenance and provider boundaries. |
| Repeat detector times are incorrect | First repeat starts at time 0 again; final boundary receives both an absolute round and accumulated shift | Confirmed by execution at old HEAD and by byte-identical builder source at current `b0f320f88f2dba060e27310f99a74b4f08729544`. |
| Existing detector color is not basis | Third coordinate comes from graph coloring | Generate an explicit basis map; do not infer X/Z from the color value. |
| Generic `uniform-cln` differs from inline IBM profile | Generic inserter has its own reset, measurement, idle, and H handling | Keep separate profile identities; do not silently reassign the meaning of an existing configuration. |
| Old circuit import path required `quits` eagerly | Old `hgpcode.py` imported `quits` at module scope | Fixed in the current source. This is historical context, not a remaining current blocker. |

For the coordinate defect, the observed Z-block times were `0,0,1,2,3,4,11` for r=6 and `0,0,1,...,10,23` for r=12. Correct block times are `0,1,...,r`. The repeated body uses `round_index=0`, then appends `SHIFT_COORDS(0,1,0)`; the final detector uses absolute `num_rounds` after those shifts. This explains both duplicated initial time and excessive final time. Coordinate correction must leave physical instructions, detector record targets, and observable record targets unchanged.

The legacy comment suggesting that REPEAT retains every original gate error as a separate variable is too strong. Stim can merge mechanisms during extraction; the relevant reproducibility object is the resulting declared DEM representation, with explicit source, options, and hashes.

## 7. Multi-observable statistics and the main BB figure

For shot i, define the 12-bit mismatch vector `delta_i = estimated_obs_value_i XOR actual_obs_value_i`. The platform should retain

\[
E_B=\sum_{i=1}^N\mathbf 1[\delta_i\ne0],\qquad
E_a=\sum_{i=1}^N\delta_{i,a},\qquad a=0,\ldots,11,
\]

along with N. The corresponding estimators are `P_block=E_B/N` and `P_obs[a]=E_a/N`.

The main BB figure should plot the explicitly named source-convention quantity

\[
p_{B,\mathrm{round}}=1-(1-P_{\rm block})^{1/r}.
\]

This matches the Gong IBM notebook and the BB paper's declared normalization, with r equal to the total number of extraction rounds. It is a normalization of the measured block probability. It is not an exact inference of an independent per-round logical-vector transition probability. A GF(2)^12 error vector can return to zero through many vector combinations, so the single-bit parity formula cannot be applied to the event `delta != 0`. [G3, P1]

Do not divide the block-error count by 12. If a mean bit-error probability is desired in later analysis, compute `sum(E_a)/(12*N)` and give it a distinct name. Its uncertainty must respect the shared shot: the 12 bits are not automatically independent binomial trials. Per-observable error rates each have denominator N.

For the block figure, compute an interval from `E_B` and N, then transform both endpoints monotonically using the declared block formula. Retain an upper interval endpoint for zero observed failures; do not replace a zero count with a pseudocount for a logarithmic plot. Each shot remains in N even when Relay does not converge.

The upstream examples use two failure definitions. `IBM.ipynb` counts any logical mismatch and reports syndrome-inconsistent corrections separately. `guessing.py` and the sliding-window notebook count the union of syndrome inconsistency and logical mismatch. The extension should use raw logical block mismatch for the main figure and retain `nonconverged` separately; an upstream-comparison analysis can explicitly construct the union metric when that is the selected comparator. [G3, G5–G6]

For Relay, both estimated observables and `correction_weight` must come from the same selected correction vector e. The cost remains the original-prior sum `sum_j e_j*log((1-p_j)/p_j)` in the identified decoder-view variable representation. Different views or duplicate-aggregation policies do not share an identical variable basis. Existing per-shot iterations and convergence metadata are retained.

## 8. Implementation and acceptance gates

The extension should add the provider and its recipes to the existing runtime. A fork of the complete Gong package is not required: its circuit construction is pure Python and can be minimally adapted with source attribution. Its Cython GDG implementation, sliding-window engine, CUDA-Q imports, and notebooks are not runtime dependencies of the BB provider. Preserve the source commit, license notices, and change description for any adapted code. Native Relay changes should be considered only if its current matrix/observable interface cannot satisfy the required contract; this provider audit identified no such need.

The implementation gates are:

1. Recipe identity: validate l/m and ordered blocks, HX/HZ commutation and rank, all 12 logical operators, published distance metadata, and baseline rounds. Changing construction, schedule, boundaries, noise profile, or DEM representation changes the identity.
2. Circuit fidelity: compare the provider with the pinned upstream circuit under canonical annotation normalization. Include r=1,2,d and the p=0 boundary case. Correct time coordinates without changing record targets.
3. View fidelity: full and Z-only views share physical operations and all observables. Measurement replay and explicit detector maps establish sample-column equivalence. Include synthetic detectorless logical terms and modulo-two target cancellation.
4. Raw-only preparation: all 16 BB code/view/p conditions prepare strict raw DEMs without requiring graphlike extraction. An incompatible decoder request fails during preflight with the retained native decomposition reason.
5. DEM representation: freeze repeat/flatten policy, duplicate handling, H/O column mapping, priors, and hashes. Test the duplicate-probability example and full-to-sector marginal distribution after exact parity aggregation.
6. Native Relay: compare direct native and adapter decoding for fixed K=12 batches. Check logical predictions, selected-correction prior cost, iteration semantics, and convergence for both views. No native tests were run as part of this audit.
7. Transport/storage: verify `(B,12)` through immutable result batches, IPC, packed observable conversion, Parquet, resume, compaction, and analysis. Twelve observables cross a byte boundary; include trailing-bit handling.
8. Statistics: verify raw block and all 12 per-observable counts, complete denominators, nonconvergence counts, block normalization, and zero-error intervals.
9. Frozen smoke: after integration gates pass, run 10,000 physical shots at each of the eight BB physical points. This is 80,000 physical shots and, for Relay XYZ plus Z-only, 160,000 result rows. Modes share the physical samples and use no error-count early stop. Produce the figure with the declared block normalization for user review.

## 9. Finite-probe limitations and licensing

The executed probe verified two constructions, 16 strict raw-DEM extraction cases, six shared-measurement replay cases with 16 shots each, four eight-shot DEM samples, and two eight-shot noiseless samples. It also established exact structural comparisons and the observed source defects. It did not execute native Relay, estimate a logical error rate, run 10,000 shots per point, measure HPC memory/I/O, or run the current benchmark regression suite. Those are later phase gates, not evidence supplied by this audit.

The upstream repository includes an MIT license credited to Anqi Gong. The pinned `src/utils.py` separately carries an NVIDIA copyright notice and `SPDX-License-Identifier: Apache-2.0`; do not remove that notice or assume the top-level MIT text replaces file-level notices. The snapshot retains these original files and notices and includes the [Apache-2.0 license text](https://www.apache.org/licenses/LICENSE-2.0.txt). A product implementation can use the existing local GF(2) routines, whose outputs were compared here, instead of importing the entire upstream utility module. If redistributing upstream-derived files, preserve the applicable notices and license text. [G7–G8]

## Primary sources

- G1: [Pinned circuit generator and DEM helper](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/build_circuit.py).
- G2: [Pinned code constructors and `css_code.D` implementation](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/codes_q.py).
- G3: [Pinned IBM reproduction notebook](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/IBM.ipynb).
- G4: [Pinned README](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/README.md).
- G5: [Pinned sliding-window OSD notebook](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/Sliding%20Window%20OSD.ipynb).
- G6: [Pinned GDG example](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/guessing.py).
- G7: [Pinned MIT license](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/LICENSE).
- G8: [Pinned utility source and file-level license notice](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/src/utils.py).
- P1: [Bravyi et al., High-threshold and low-overhead fault-tolerant quantum memory, Nature 627, 778–782 (2024)](https://www.nature.com/articles/s41586-024-07107-7), DOI `10.1038/s41586-024-07107-7`. The code table and the definition `p_L = 1 - (1 - P_L(N_c))**(1/N_c)` with `N_c=d` support the recipe metadata and the main figure convention.
- P2: [Gong, Cammerer, and Renes, Toward Low-latency Iterative Decoding of QLDPC Codes Under Circuit-Level Noise](https://arxiv.org/abs/2403.18901).
- Q1: [Current legacy BB builder at b0f320](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/circuits/_bbcode_circuit_builder.py).
- Q2: [Current HGP optional-import implementation at b0f320](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/circuits/hgpcode.py).
