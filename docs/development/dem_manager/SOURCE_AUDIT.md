# Starting source audit (recheck during DM00)

The following statements are based on the actual source files reviewed at the listed revisions. They describe the starting state, not the implementation to be delivered. The root must compare them with its current main and update the audit if the checkout differs. Record exact file hashes and observed results, not just repository names.

## Verified DM00 baseline

Local and remote main resolve to
`cf17aaa89325b271b71d936b2982d4ad294d4046`. The kit's earlier main is an
ancestor. Between these two revisions the project adopted the official Relay
and Chromobius wheels, registered `chromobius_stock`, and selected it in the
canonical color sweep. The stock model reports quantized Möbius matching
weight. The historical original-prior adapter retains its own descriptor and
requires the historical native module. Both native paths remain in scope for
compatibility tests.

| Starting file | SHA-256 |
| --- | --- |
| `benchmark/dem.py` | `964f1054d476913b69f999ce2dff15fe1621438ab9f546b81dcf4393600e3561` |
| `benchmark/prepare.py` | `0c05722c5feac054e2fe105e98cf0d3445a3139a7af9cc05605f874d1084fa61` |
| `benchmark/adapters/relay.py` | `a1a8c86405d09619eac5e39fcb899631daa98675acd480ac4b9fb3ed63bee51c` |
| `benchmark/adapters/paper_relay.py` | `1914773036a43e46aa2b1beae61c511798eae65ed36bf209788b617bccfd0ab2` |
| `benchmark/adapters/pymatching.py` | `c1c2b4b3648e91233b28d298a189d8c613d6289681959b91f94b22fc28336dd6` |
| `benchmark/adapters/chromobius.py` | `b4e4c6cc9208c979750ac4dbeab07566b4f4718134cd8cdd4bb69cad893a2773` |
| `benchmark/adapters/chromobius_stock.py` | `d922cd0632eb678e44c1772db442c1c3c21afb89219c0f0abbf2f668db817271` |
| `benchmark/adapters/_paper_relay_vendor/beliefmatching_checks.py` | `4e9add487f42da62b5750b64f6265e5afcf8f929e07cdf79bd4339c82115ff43` |
| `benchmark/adapters/_paper_relay_vendor/relay_priors.py` | `4764034b4309134692adb445b2830216e6e9190526e9142c81675ff3f04a6eed` |
| `benchmark/dataset/identity.py` | `5b7ab93fbfb6c10ad787ae3e288aa909a2e0bb3f8ac003fa0ac381435974ce2b` |
| `utils/dem_utils.py` | `4561f90a346ad50847c107a81c4f2737452b25a1bee684626c23c3bada265599` |

Fixed-run `api._source_hashes` fingerprints the complete benchmark Python
tree. Comparison already checks the canonical case, artifact, and environment
records independently of that inventory. Dataset `_factory_identity` instead
fingerprints each native adapter and its scientific dependencies. Keep the old
raw and paper adapters and converter byte-identical. Add narrowly scoped
fixed-run transitions once the implementation bytes are known.

The legacy utility has no first-party converter invocations in the tracked
Python source. Its `decompose_errors` switch configures Stim when the input is
a circuit. BeliefMatching 0.2.0 supports only
`allow_undecomposed_hyperedges` after `dem`; unknown converter kwargs raise
`TypeError`. Paper Relay imports a distinct guarded vendor function directly.

## Verified source artifacts

| Pinned artifact | SHA-256 |
| --- | --- |
| BeliefMatching `belief_matching.py` | `03229b09559f7059aa6bd7bd6ce80ee1190b41e702f49625ef511074ff42238f` |
| BeliefMatching `LICENSE` and Relay `LICENSE.txt` | `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4` |
| Relay `check_matrices.py` | `4f3d763b1772531b7c93a9c12fda43ee7f24fc17b67671df61f828435aa55b79` |
| PriorTilt `priortilt/dem.py` | `0c2f3dee198735432d2c9b6fa39d9282a5eaeec4f5fda5488d340db98629bcbc` |
| PriorTilt `LICENSE` | `1349a4b6148492b44f629e64eed676612e234fe9a839e4f3b277c1482c8849f1` |
| MERO `python/mero_bp/integrations/qec_decoder_sim.py` | `e17a2ef571db6d5bc62a91e07fa83faa43d5e9343d1e8a2a821e093f2343f1a7` |

An isolated AST probe of the four original BeliefMatching converter
definitions matched all seven audit fixtures using Stim, NumPy and SciPy.
The historical converter uses set parity across components, overwrites
logical supports at each detector-support alias, and assigns edge IDs in
first-occurrence order. The first source instruction for a hyperedge
determines its relation, which is a set of graphlike edge IDs. With
`allow_undecomposed_hyperedges=True`, it skips each component with more
than two detectors and retains the other components in a partial relation.
For example, `error(.3) D0 D2 D3 ^ D1 L1` keeps the complete four-detector
event but relates it only to the `D1 L1` edge. A repeated edge component can
appear once in the relation despite having even parity in the full event.
The guarded paper extraction rejects repeated targets and hyperedge aliases.
Its strict graphlike route also rejects edge aliases.

Stim replay confirmed that repeated target occurrences cancel. In a
logical-only circuit with eight repeated `X_ERROR(.1)` events, flattening
the folded serialized DEM kept eight instructions. Re-extracting with
`flatten_loops=True` combined them to one event of probability 0.41611392.
The sampling artifact continues to use the accepted extraction policy.

## qec-decoder-sim

Observed main: [`9ee8234df27f7ae3bf44ac1d587e73d132980f2d`](https://github.com/AKTKN/qec-decoder-sim/tree/9ee8234df27f7ae3bf44ac1d587e73d132980f2d), commit message `Fix decoder parameters for reproduction.`

- [`benchmark/dem.py`](https://github.com/AKTKN/qec-decoder-sim/blob/9ee8234df27f7ae3bf44ac1d587e73d132980f2d/src/qec_decoder_sim/benchmark/dem.py): `strict_dem` uses non-approximate analysis with loop folding, and `dem_matrices` expands repeats and creates one column per flattened raw `error` instruction. H/O are CSR uint8 matrices and priors float64. Repeated targets cancel mod 2, detectorless logical mechanisms and declared dimensions survive, and `^` separators are rejected. It does NOT merge duplicate columns. Do not change its established semantics.
- [`benchmark/prepare.py`](https://github.com/AKTKN/qec-decoder-sim/blob/9ee8234df27f7ae3bf44ac1d587e73d132980f2d/src/qec_decoder_sim/benchmark/prepare.py): `prepare_circuit` builds the full strict raw sampling DEM. XYZ uses all detectors; Z-only removes X annotations using provider metadata and generates a new strict raw view DEM. For pinned Relay paper circuits the projection flattens the circuit first; other accepted providers preserve their existing loop policy. It also builds strict decomposed DEM derivatives on demand. Stim's circuit analyzer can itself combine some mechanisms; post-flatten matrix merging remains a distinct operation. Preserve projection semantics, detector map, observable order and the original full sampling model.
- `benchmark/models.py`: `PreparedView` stores view mode, dimensions, detector map, raw/decomposed DEM text, model hash and color annotation flag. `DecoderDescriptor` declares correction-cost reference and typed metadata. `DecoderBatch` requires bool[B,K] observable estimates, float64[B] cost, and namespaced typed metadata; NaN costs are rejected.
- `benchmark/adapters/__init__.py`: imports a builtin or `module:factory`, obtains `DecoderRequirements` and calls `factory(view, parameters)`. Older external factories without declared requirements request decomposition. `benchmark/serial.py` projects the common sampled syndrome before `decode_batch`. Actual observables are not decoder inputs.
- `benchmark/adapters/relay.py`: ordinary Relay uses `dem_matrices(view.raw_dem)` and raw-instruction prior cost. `benchmark/adapters/paper_relay.py`: opt-in paper adapter uses pinned CheckMatrices semantics, graphlike/merged-hyperedge routing, source-specific prior clamping and fixed-event biases. The pinned vendor code rejects hyperedge observable aliases, repeated intra-component targets, and certain edge aliases. The paper path and its numeric operation order are already audited. PyMatching and Chromobius use native graph/Mobius models and must not be routed through a generic independent-edge approximation.
- `benchmark/adapters/_paper_relay_vendor/SOURCES.json`: BeliefMatching 0.2.0 at `4458c278bbec273c8c1a26411dadccc49222f8ef`, upstream `src/beliefmatching/belief_matching.py`, source SHA-256 `03229b09559f7059aa6bd7bd6ce80ee1190b41e702f49625ef511074ff42238f`; Relay `5eb5b8fc61b2169066962ef90e4a6826024b5565`, upstream `src/relay_bp/stim/sinter/check_matrices.py`. Preserve Apache notices and the existing audited vendor bytes where possible.
- [`utils/dem_utils.py`](https://github.com/AKTKN/qec-decoder-sim/blob/9ee8234df27f7ae3bf44ac1d587e73d132980f2d/src/qec_decoder_sim/utils/dem_utils.py): the legacy `detector_error_model_to_check_matrices` wrapper imports BeliefMatching at call time, and accepts a Stim circuit or DEM, decomposition options and converter kwargs. Legacy basis filters are separate from accepted benchmark projection. Audit all call sites before migrating this wrapper. The actual BeliefMatching decoder itself is not a dependency to remove when a user explicitly chooses that decoder.
- `benchmark/dataset/identity.py`: physical/sample/case identities are separate. Builtin raw Relay fingerprints include `benchmark/dem.py` and the factory source. The case record includes descriptor, view and model artifacts. External factory identity includes package sources/native binaries discoverable within its module root; separately loaded dependency provenance remains the adapter author's responsibility. Source changes alone can fork an existing case if handled carelessly. Keep existing raw converter and accepted native adapter files byte-identical where practicable; otherwise prove compatibility under the exact known old source fingerprints. Do not substitute a different graph under an old ID.
- `benchmark/dataset/runner.py`, `storage/dataset.py`, `statistics.py`: per-case committed prefixes and counters, 256-shot decision boundaries, independent stopping, one writer per point/seed, typed Parquet, summary derived from progress, compact logging. Preserve these behaviors. Full IDs are SHA-256; scientific display suffixes are 12 lowercase hex characters. Segment UUIDs are not scientific hashes.
- `tests/benchmark/test_dem.py`: existing native Stim error-sampling replay, repeated targets, repeats/offsets, logical-only projection, separator rejection and empty dimensions are baseline tests, not to be weakened.

## BeliefMatching

Source: [`oscarhiggott/BeliefMatching@4458c278bbec273c8c1a26411dadccc49222f8ef`](https://github.com/oscarhiggott/BeliefMatching/blob/4458c278bbec273c8c1a26411dadccc49222f8ef/src/beliefmatching/belief_matching.py), release 0.2.0. The actual function name is `detector_error_model_to_check_matrices`, not `dem_to_check_matrix`.

It flattens the DEM, builds net hyperedge supports by XOR over the separator-delimited components, merges by detector support using incremental independent-event parity probability, and retains the last observable support in the original upstream function. It also constructs graphlike edge matrices and a hyperedge-to-edge incidence matrix. The edge representation is not an independent Bernoulli model of all decomposition components. `allow_undecomposed_hyperedges` controls its behavior on components with more than two detectors; inspect the actual handling of partially decomposed mechanisms rather than relying on the docstring alone. The vendored paper-Relay copy has intentional additional safety checks. Use the upstream's sparse layout and parity arithmetic as references. Use properly attributed Apache-2.0 source where code reuse is necessary, retain all notices, record modified files and package the license. Do not install the decoder to perform ordinary matrix conversion.

## PriorTilt

Source: [`ionq-publications/PriorTiltDecoder@8eefd37d694b5942fe60ec6d5c82ce97f3d2a450`](https://github.com/ionq-publications/PriorTiltDecoder/blob/8eefd37d694b5942fe60ec6d5c82ce97f3d2a450/priortilt/dem.py), paper [arXiv:2611.13373](https://arxiv.org/abs/2611.13373). README and source headers specify CC BY-NC-SA 4.0. Do not copy, vendor, or translate its code into this repository. Implement independently from the mathematical behavior and public specification. Cite the source and paper; no new PriorTilt dependency or license change is authorized.

`dem_to_matrices` merges flattened mechanisms by the net detector-support set. It XOR-combines probabilities and uses the observable set from the last merged instruction. Its output is CSC uint8 H/O and float64 priors. Its grouping converts each component to a set before XOR over components; the new exact parser must instead apply GF(2) parity to every target occurrence, including repeated targets inside a component. Thus equality with the source is expected on the ordinary alias-free, parity-unambiguous domain, not on every adversarial DEM. Record when the exact joint-support model differs. In particular, equal detector columns with unequal logical columns are not interchangeable. A `last_wins` compatibility model is an explicit source-specific approximation, never the scientific default.

## External client example motivating this upgrade

[`AKTKN/mero-bp@561de4b86fa22749badc9c450665a10275743df0`](https://github.com/AKTKN/mero-bp/blob/561de4b86fa22749badc9c450665a10275743df0/python/mero_bp/integrations/qec_decoder_sim.py): its factory receives an already projected PreparedView, calls the simulator's existing `dem_matrices`, constructs `MeroBPDecoder(H, O, priors, ...)`, and returns original-prior costs, observable predictions, iterations and convergence. It is not missing Z-only support. Its integration requirements currently pin the older simulator revision `ab548e71034f02f7458d0dd035e20768a6c8b319`. This upgrade creates a common matrix-native interface for a future adapter migration; modifying the MERO repository or implementing a full PriorTilt adapter is not within scope. Native decoder algorithms, generalized convergence-field declarations, shot-ID RNG context and physical-point-dependent decoder parameter resolution are separate potential upgrades.
