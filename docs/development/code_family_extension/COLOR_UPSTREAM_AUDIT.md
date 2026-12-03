# Superdense color-code and Chromobius integration audit

Audit date: 2026-12-03. Scope: the extension handoff after the user reported completing the surface-code benchmark. This audit supplies source evidence, small compatibility probes, and implementation requirements; it does not implement the extension or run its 10,000-shot experiment.

## 1. Recommended integration

Use the superdense planar Z-memory generator from a pinned `quantumlib/chromobius` source snapshot, together with that snapshot's `gen.NoiseModel.uniform_depolarizing(p)`. Add a dedicated color provider, retaining the upstream observable and detector coordinates. Use the full raw DEM for physical sampling, and derive the Z-only decoder view by removing X-type detector annotations only.

Chromobius can decode both resulting models. Its stock weighted API returns the quantized objective of its internal Möbius matcher as float32. Preserve the existing common prior-LLR contract by a small native fork that computes a float64 sum of the original merged Möbius graph weights over the exact edge set already selected by that same decode invocation. Return the existing stock objective only as optional namespaced metadata. A lifted raw-DEM correction vector is not needed for this explicitly declared Möbius-graph domain.

The proposed cost descriptor is `formula=prior_log_odds_sum`, `variable_domain=chromobius_mobius_graph_edge`, `probability_source=original_merged_mobius_graph`, with a reference-model hash and natural logarithms. These names are extension-schema proposals; the existing descriptor implementation must accept/document the added domain explicitly. Do not change the two common output fields into nullable fields merely to accommodate the stock API.

## 2. Source identities and package boundary

| Component | Identity used in this audit |
| --- | --- |
| Upstream generator/source snapshot | `quantumlib/chromobius@c407dd3c8cbac1ace62dcf39d42b7df364461673` |
| Native wheel used in probes | `chromobius==1.1.1`, CPython 3.12 Linux wheel, isolated target directory |
| Upstream tag corresponding to 1.1.1 | `efae0325e4a8fc13be981434d38e499aa06b989f` |
| Stim Python used in probes | 1.16.0 |
| NumPy used in probes | 2.3.5 |
| Chromobius embedded PyMatching source | `08f4f03fc876bd3e13351b677241fc2e160b8b38`, upstream v2.2.2 |
| Chromobius embedded Stim source | `1320ad7eac7de34d2e9c70daa44fbc6d84174450` |

The generator and native decoder pins are separate. Source `main` at the inspected commit reports a development version; the native wheel probe used released 1.1.1. The central `decode/decoder.cc` and `decode/pymatcher.cc` files have identical Git blob identities between the inspected source snapshot and tag 1.1.1. Other files differ. A fork based on the tested release is a conservative choice; its exact base and patch must be recorded and its native tests run. These probes do not certify a later fork build.

The Python wheel packages the native `chromobius` module. `clorco` and `gen` are generator source-tree modules, not an installed public generator API supplied by that wheel. A provider therefore needs an explicitly pinned source package or a controlled vendored copy. The Chromobius CMake build embeds its own PyMatching source; installing Python `pymatching==2.4.0` for the surface baseline does not upgrade that embedded matcher. Sources: [setup.py](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/setup.py), [CMakeLists.txt, dependency pins](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/CMakeLists.txt#L70-L83), [v1.1.1 tag](https://github.com/quantumlib/chromobius/tree/efae0325e4a8fc13be981434d38e499aa06b989f).

## 3. Exact circuit recipe

The tested call is:

```python
from clorco._make_circuit import make_circuit
import gen

circuit = make_circuit(
    style="superdense_color_code_Z",
    diameter=d,
    rounds=d,
    noise_model=gen.NoiseModel.uniform_depolarizing(p),
    noise_strength=p,
    convert_to_cz=False,
    editable_extras={},
)
```

Use `d ∈ {3,5,7,9}` and `p ∈ {0.0008,0.001,0.002,0.003}`. Upstream calls this dimension `base_data_width` inside the superdense constructor and requires an odd value greater than two; the circuit constructor requires at least two rounds. Its construction is an initialized first round, `rounds-2` repeated middle rounds, and a time-reversed first round as the final round. The parameter `rounds` already counts those boundary rounds. Do not append another preparation/readout cycle and then still label the circuit as the upstream `rounds=d` recipe.

`convert_to_cz=False` is deliberate. The keyed constructor can transpile before inserting noise, and the top-level upstream function defaults to conversion. Changing it changes the noisy gate-level circuit. The legacy qec-decoder-sim wrapper also selected false by default for its uniform recipe. Sources: [constructor and layout, lines 24–78 and 257–284](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/color_code/_superdense_planar_color_code_circuits.py), [keyed superdense construction](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/color_code/_keyed_constructions.py), [make_circuit defaults](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/_make_circuit.py#L47-L78).

### Noise semantics

This upstream uniform recipe includes:

- Idle `DEPOLARIZE1(p)` in each eligible circuit moment.
- `DEPOLARIZE1(p)` after one-qubit Clifford gates and `DEPOLARIZE2(p)` after two-qubit Clifford gates.
- Measurement-result flip probability `p`, followed by depolarization of the measured qubits under the noise rule.
- Reset errors: `Z_ERROR(p)` after X reset and `X_ERROR(p)` after Z reset.

The full pinned noise inserter, moment boundaries, and circuit text define the recipe. **It is not the same insertion convention as the four equal Stim surface-generator noise arguments.** Keep a distinct recipe/provider identity and record the noise implementation source, `p`, conversion option, and circuit hash. Sources: [uniform_depolarizing, lines 172–200](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/gen/_core/_noise.py#L172-L200), [idle/moment insertion](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/gen/_core/_noise.py#L259-L356).

## 4. Detector basis, observables, and projection

The fourth detector coordinate is a basis-and-color tag:

| Value | Meaning |
| --- | --- |
| 0, 1, 2 | Red X, Green X, Blue X |
| 3, 4, 5 | Red Z, Green Z, Blue Z |

For a logical Z-memory experiment, retain coordinates **3, 4, 5** in the Z-only view. These are the Z stabilizer detectors that detect X-type faults. The projection removes only the opposite-sector `DETECTOR` annotations and renumbers detector IDs; it preserves all physical instructions, measurements, and observable annotations. Source: [superdense `f2c`, lines 238–254](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/color_code/_superdense_planar_color_code_circuits.py#L238-L254), [native coordinate contract](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/pybind/chromobius.pybind.cc#L332-L355).

The upstream Z logical observable is tracked by stabilizer flows and includes intermediate Z-ancilla measurement contributions. It must not be reconstructed as an arbitrarily chosen parity of final data-qubit measurements. Preserve every upstream `OBSERVABLE_INCLUDE(0)` and validate the full/view observables by replaying identical measurement records. Source: [Z observable flow, lines 202–229](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/color_code/_superdense_planar_color_code_circuits.py#L202-L229).

The observed detector counts at `rounds=d` were:

| d | Qubits including ancillas | Full detectors | X detectors | Z detectors | Observables |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 13 | 18 | 6 | 12 | 1 |
| 5 | 37 | 90 | 36 | 54 | 1 |
| 7 | 73 | 252 | 108 | 144 | 1 |
| 9 | 121 | 540 | 240 | 300 | 1 |

All 16 physical points constructed strict full and Z-only DEMs without detectorless logical error instructions. For each point, replay of 32 identical measurement records produced exactly matching selected detector columns and observables. The DEM options were `decompose_errors=False`, `approximate_disjoint_errors=False`, and `allow_gauge_detectors=False`.

### Why the wrong sector yields `error(p_eff) L0`

If the Z detectors are removed instead, logical-affecting X faults lose their detector support while their observable target remains. Marginalizing these faults produces a legitimate detectorless logical term. For the tested wrong X-only view at `p=0.001`, the merged term probabilities were:

| d | Detectorless `L0` probability in the wrong X-only view |
| ---: | ---: |
| 3 | 0.046405520793626844 |
| 5 | 0.10790748471387897 |
| 7 | 0.18277510759105592 |
| 9 | 0.2597829218917318 |

Deleting that term would change the physical observable distribution. Correct the retained detector sector instead. In general, a provider must preserve genuine logical-only mechanisms even when a particular baseline is expected not to have them.

The legacy `filter_dem_by_basis` utility also contains a comment treating the first `^` component as the actual event and later components as decompositions. That is not the DEM separator contract. The extension should use the accepted annotation-view/mapped-projection path and its existing strict DEM handling, rather than adopt that legacy helper.

## 5. Native Chromobius behavior

Use `chromobius.compile_decoder_for_dem(raw_dem)` and the direct native prediction APIs. Do not ask Stim to graph-decompose color-code hyperedges as though they were a surface-code graph. Chromobius performs its own atomic-error decomposition and constructs the Möbius matching model. It requires valid color/basis annotations, decomposable rainbow triplets, and compatible lifting structure. The native defaults include dropping Möbius errors involving remnant atoms and raising on decomposition failures; record these defaults with the decoder source identity. Sources: [decoder construction, lines 24–68](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/decode/decoder.cc#L24-L68), [DecoderConfigOptions](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/decode/decoder.h#L40-L60).

Composite errors are split into X/Z atomic parts, then mapped to the Möbius model. There is no public counterpart of Python PyMatching 2.4's `enable_correlations` toggle. In this extension, `xyz` identifies the full detector input view; it does not assert that Chromobius implements the same Y-correlation treatment as the surface baseline's correlated PyMatching arm. Source: [atomic decomposition and Möbius conversion, lines 231–398](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/graph/collect_composite_errors.cc).

### Input layout requirement observed in a probe

Packed input must be uint8, little-endian, with contiguous detector-byte axis. Fancy NumPy column selection followed by `np.packbits(..., axis=1)` produced a last-axis stride of 32 in the probe. The native error was:

```text
ValueError: Bit packed shot data must be contiguous in memory, but dets.stride[1] wasn't equal to 1.
It was 32.
```

`np.ascontiguousarray` on the packed result resolved the error. Pack only bounded microbatches and zero unused padding bits. The 16 full/Z-only pairs then compiled and decoded successfully with 32 DEM samples per physical point. Weighted and unweighted native methods returned identical observable predictions for all 1,024 compared arm outputs. The public weights had dtype float32. Source: [Python binding, lines 49–115](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/pybind/chromobius.pybind.cc#L49-L115).

## 6. Exact meaning of the stock weight

`predict_weighted_obs_flips_from_dets_bit_packed` returns observable predictions and a matching objective. The source calls the matcher once, obtains `matcher_edge_buf`, and lifts exactly that selected edge set into an observable prediction. The weight is computed before lifting. It is not a stored physical correction or raw-DEM mechanism likelihood. Sources: [same-invocation matching and lifting, lines 249–276](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/decode/decoder.cc#L249-L276), [public weighted-method contract](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/pybind/chromobius.pybind.cc#L236-L277).

The Möbius graph is a probability-derived reference model. Each transformed error supplies a probability; if its atom decomposition includes a one-detector corner, upstream replaces that event probability by `p*p`. Parallel graph edges are merged under the independent-error rule. Thus a merged edge probability is

\[
\pi_e=\frac{1-\prod_{j\in J_e}(1-2p'_j)}{2},
\qquad
w_e=\log\frac{1-\pi_e}{\pi_e},
\]

where `p'_j` denotes the Möbius transformation's event probability, including its corner rule. This is the declared Möbius-model prior, not the input raw-DEM prior. Sources: [corner transformation, lines 374–396](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/graph/collect_composite_errors.cc#L374-L396), [embedded PyMatching merge and LLR conversion](https://github.com/oscarhiggott/PyMatching/blob/08f4f03fc876bd3e13351b677241fc2e160b8b38/src/pymatching/sparse_blossom/driver/io.cc#L22-L80).

Embedded PyMatching constructs an `IntermediateWeightedGraph` with double weights, scales and rounds them to integers, and builds the matcher/search graphs. Chromobius's stock weight sums those integer selected-edge weights, divides by the normalization constant, and casts to float32. It does not recompute the original double prior sum. There is no observed uniform-weight replacement or adaptive per-shot reweighting on this path. Sources: [intermediate graph discretization](https://github.com/oscarhiggott/PyMatching/blob/08f4f03fc876bd3e13351b677241fc2e160b8b38/src/pymatching/sparse_blossom/driver/io.h#L112-L137), [Chromobius weight calculation](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/chromobius/decode/pymatcher.cc#L22-L40).

Two analytic models corroborated this distinction. With `error(p) D0 L0` and one red-X detector, the original transformed edge weight is `log((1-p*p)/(p*p))`. With `error(p) D0 D1 L0` and two red-X detectors, it is `2*log((1-p)/p)`. Both predicted `L0=1` for the corresponding syndrome. At `p=0.001`, the stock results were respectively `13.815509796142578` and `13.813509941101074`, while the original double sums were `13.815509557963773` and `13.813509557297108`. Eight such examples across the four probabilities showed float32 differences of approximately `7e-8`–`4e-7`. Casting the stock array to float64 does not recover the original sums.

## 7. Minimal native fork and precision gates

Preserve the matching and lifting algorithms. The narrow change is:

1. In `PymatchingMatcher`, build the same embedded `IntermediateWeightedGraph` from the generated Möbius DEM, retain a canonical endpoint-to-original-double-weight table, then call the same `to_mwpm(1 << 24, true)` path as upstream. Do not replace its edge-ordering or discretization rules.
2. When `match_edges` returns its edge buffer, compute the prior sum from that table. Use exactly this edge buffer for the existing lifting call. Never decode a second time to obtain a weight or substitute a separately found correction.
3. Add an additive detailed Python method that returns packed observables and float64 prior cost; optionally expose the stock float32 objective as `chromobius.native_matching_weight`. Keep the old methods and their behavior unchanged.
4. Expose a read-only model/edge-table artifact and a debug witness of selected edges for tests. Production output need not retain variable-length edges per shot.
5. Record the decoder fork commit, upstream base, embedded dependency pins, Möbius graph/model hash, merging rule, corner transformation, and precision convention.

The original graph is available before discretization in the embedded C++ library; no change to PyMatching's matching algorithm is required. If the implementation instead reconstructs weights in Python, it must prove agreement with the embedded 2.2.2 conversion and merging behavior. Using installed Python PyMatching 2.4 without that comparison is not sufficient evidence. Source: [embedded graph creation](https://github.com/oscarhiggott/PyMatching/blob/08f4f03fc876bd3e13351b677241fc2e160b8b38/src/pymatching/sparse_blossom/driver/io.cc#L137-L145).

Required cost tests are an independent double-precision sum over the same selected edge witness, analytic corner/parallel-edge examples, and nonzero multi-edge syndromes. Specify endpoint normalization and binary edge-incidence treatment explicitly; unexpected duplicate/missing edges must be diagnosed. Compare scientific predictions from the fork's old and new APIs against the unchanged decoder, including full and Z-only models. Compare bool arrays exactly and double cost against a documented floating-point summation tolerance, not against the stock float32 objective as an exact oracle. Native quantization may choose the correction, while the reported prior sum must use the unquantized model weights.

The existing C++ lifting stores observable masks rather than a full raw-DEM correction witness. Supporting a raw-DEM correction weight would require tracing atomic decompositions and lifting paths through those data structures. That larger feature is outside this proposed Möbius-domain extension. Current public APIs do not expose either the selected edge buffer or a raw error vector.

## 8. Vendored-source drift and alternative tools

The legacy checkout inspected was `/workspace/scratch/edeec637ed68/qec-decoder-sim`. Its `circuits/from_chromobius` tree matches 103 of 107 upstream `gen`/`clorco` source-and-test blobs from v1.1.1. Four differ: `gen/_core/_noise.py`, `_noise_test.py`, `_stabilizer_code.py`, and `gen/_layers/_layer_circuit.py`. Against the newer generator snapshot, 40 of those 107 blobs match. This identifies close lineage and concrete drift; it is not permission to relabel the entire local tree as unmodified upstream.

For the exact 16 uniform, non-CZ-converted Z-memory cases, the old vendored generator's serialized circuits and strict raw DEM hashes all matched the pinned generator used here. Preserve that evidence, then inspect the completed feature branch before choosing which source to retain. Do not overwrite unrelated local generator changes or silently change the existing legacy recipe.

For controlled vendoring, keep the upstream Apache-2.0 license, source notices, immutable base, a file/hash manifest, and any import-namespace patch separately recorded. Prefer a private provider namespace over runtime mutation of global `sys.path` to inject generic `gen` and `clorco` packages. The generator can be an optional provider dependency, with source preparation outside sampling workers. Source: [upstream license](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/LICENSE).

Stimflow supplies chunk/flow construction, verification, noise, and transpilation tools; its own README describes it as a toolbox rather than a ready-made code-generator catalog. The inspected source tree did not contain this superdense recipe. Porting the working clorco recipe to Stimflow would therefore be a separate migration, not an immediate drop-in dependency change. TQEC's stated scope is surface-code/lattice-surgery compilation, and the inspected tree did not establish a superdense planar color-code generator. Neither is needed to complete this bounded extension. Sources: [Stimflow README](https://github.com/quantumlib/Stim/blob/main/glue/stimflow/README.md), [Stimflow source](https://github.com/quantumlib/Stim/tree/main/glue/stimflow/src/stimflow), [TQEC README](https://github.com/tqec/tqec/blob/main/README.md).

## 9. Implementation gates for the extension handoff

- Prepare all 16 physical points with the exact source/noise/convert recipe. Verify the detector table, one observable, strict DEM generation, and no unintentional physical changes between full and Z-only views.
- Replay common measurement records through full/view converters. Preserve every observable annotation and logical-only mechanism. Include a wrong-sector fixture to catch reversed X/Z selection.
- Compile and decode full/Z-only models through the native API with contiguous little-endian uint8 packing. Exercise partial final bytes, single-shot calls, batch calls, and source-tree-independent worker imports.
- Complete the mandatory native prior-cost fork before enabling Chromobius as a decoder satisfying the two-field common contract. A stock float32 weight or fabricated zero is not an acceptable common cost.
- Freeze decoder scientific settings, source pins, model identity, and sampling scheme; verify scalar outputs under different microbatches, worker counts, retries, and resume.
- Reuse the existing fixed-block sampling and shared physical inputs. For the future 10,000-shot experiment, 16 points give 160,000 valid physical samples. The number of decoder result rows is `160,000 × number_of_decoder/view_arms`; determine the arm set in the extension specification instead of copying the old surface count of 480,000.
- Keep the new color noise recipe distinct from the surface recipe in YAML, manifests, labels, and the eventual report. These probes establish generator/native compatibility, not a measured logical error rate curve or a distance certificate.

Upstream's round-chunk tests verify flow consistency at d=3,5,7, and its noisy undetectable-error search tests cover d=3,5 with selected round counts. This audit generated and decoded d=9 as well but did not run an exhaustive distance proof. Source: [upstream superdense tests](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/src/clorco/color_code/_superdense_planar_color_code_circuits_test.py#L30-L76).

## 10. Probe artifacts and rerun commands

All research artifacts are under `/workspace/scratch/edeec637ed68/color-research/`:

- `COLOR_UPSTREAM_AUDIT.md`: this audit.
- `source_manifest.json`: upstream source identities and 74 Python source blob hashes.
- `upstream-chromobius/src/`: the pinned Python generator source used in probes.
- `upstream-chromobius/LICENSE`: upstream source license.
- `probe_color.py` and `probe_results.json`: strict DEM, projection, native input/output, and analytic-weight evidence.
- `probe_legacy_comparison.py` and `legacy_comparison.json`: 16-case legacy/pinned circuit and DEM hash comparison.

The isolated native wheel is installed at `/workspace/scratch/edeec637ed68/chromobius-probe-site/`. These probes used the existing research `.venv` interpreter; they did not change the production Conda environment. Run them from the research directory:

```bash
PYTHONPATH=/workspace/scratch/edeec637ed68/chromobius-probe-site:/workspace/scratch/edeec637ed68/color-research/upstream-chromobius/src \
  /workspace/scratch/edeec637ed68/qec-decoder-sim/.venv/bin/python \
  probe_color.py --output probe_results.json

PYTHONPATH=/workspace/scratch/edeec637ed68/qec-decoder-sim/src/qec_decoder_sim/circuits/from_chromobius \
  /workspace/scratch/edeec637ed68/qec-decoder-sim/.venv/bin/python \
  probe_legacy_comparison.py --reference probe_results.json --output legacy_comparison.json
```

The recorded successful run covered 16 physical conditions, 32 decoder/view cases, 512 distinct DEM samples, a separate 512 measurement records for projection checks, 1,024 weighted/unweighted prediction comparisons, and eight analytic weight examples. No 10,000-shot color experiment or production fork implementation was executed.

### Portable evidence in this handoff

The probe scripts, source manifest, and result JSON are included under [evidence/color/](evidence/color/). Upstream source itself is referenced by its pinned manifest rather than duplicated in the handoff. See [the evidence instructions](evidence/README.md) before rerunning a probe. Historical absolute paths above identify the actual audit environment. The production repeat-preserving view policy is defined in [DEM_AND_NOISE_CONTRACT.md](DEM_AND_NOISE_CONTRACT.md); the finite probe's comparison-only flattening is not the production factor-graph specification.
