# Independent DEM manager: scientific contract and public API

## 1. Scope and ownership

Create `src/qec_decoder_sim/dem_manager/` as the reusable public DEM subsystem. It may depend on Stim, NumPy, SciPy and the standard library. It must not import decoder packages, benchmark scheduling, dataset storage, circuit providers, plotting or optional GPU/ML dependencies. Importing and using the manager from a clean process requires none of Relay, PyMatching, Chromobius, BeliefMatching, PriorTilt, LDPC or MERO-BP. Audit package-level imports to enforce this boundary. Do not introduce circular imports.

Suggested implementation layout:

```
qec_decoder_sim/dem_manager/
    __init__.py             # stable public exports
    models.py               # typed versioned specs, prepared matrix model
    mechanisms.py           # normalized full event and component parser
    matrices.py             # sparse construction, merging and evaluation
    identity.py             # canonical hashes and manifests
    beliefmatching.py       # explicit source-compatible extended conversion
    LICENSES/               # notices where actually required
```

Names within this package may be consolidated after audit; the public symbols below are the required interface. This is not a new execution engine. Preserve the current circuit-to-DEM and detector-view preparation path for accepted configurations. The new manager consumes a selected DEM and optional explicit detector ID map. It does not infer detector basis from unreliable coordinates, generate circuits, choose a decoder or sample its approximate model as physical truth.

The original full raw DEM remains the benchmark's sampling authority. A prepared matrix model is a decoder input artifact. Do not substitute a merged matrix model for the existing Stim sampling model even when their joint distributions agree. Existing source-specific decomposition, noise, observables, seeds and accepted reports remain unchanged.

Future temporal operations should be expressible as transformations of a versioned input model and explicit maps. Keep detector order, declared dimensions, full detector IDs, source error ordinal lineage, observable order and transformation provenance available. Document how a future window stage could select local detectors, propagate boundary state and return a separately identified model. Do not implement temporal windowing, streaming decode, boundary closure, conditional priors, time slicing, graph partitioning or changes to the sampler in this workstream. In particular, dropping future rows is marginalization, not conditioning on future syndrome.

## 2. Statistical model

For independent Bernoulli error mechanisms `e_j ~ Bernoulli(p_j)`, let H have D rows, O have K rows, and M be the number of mechanisms. All matrix products used for syndrome and observable parity are over GF(2):

```
s = H e mod 2
o = O e mod 2
H.shape = (D, M)
O.shape = (K, M)
p.shape = (M,)
```

An exact merge groups mechanisms only when their **joint** columns `(H[:, j], O[:, j])` are identical after normalizing parity. For each group G the merged variable is the XOR of the original events and its prior is

```
p_G = (1 - product(1 - 2*p_j for j in G)) / 2
```

For numerical stability use a deterministic incremental parity recurrence, initialized with the first probability (or equivalent zero accumulator): `p <- p*(1-q) + q*(1-p)`. Use original flattened-instruction order, float64 arithmetic, validate finite probabilities in [0,1], and preserve exact singleton values. Avoid catastrophic cancellation for tiny probabilities. No sum-of-probabilities approximation. A versioned arithmetic rule is part of identity. Check precision against high-precision/small exact oracles, including p near 0, p=0.5, p=1, and both tiny and large probabilities. Do not clip probabilities in the generic manager. Fixed event pruning or bias transformations are separate models and are not silently applied.

Disjoint groups are independent; replacing each group by its parity therefore preserves the distribution of `(s,o)`. It does not preserve the original microscopic error vectors or their individual most likely representative. A correction cost in the merged model is defined on its own original effective priors. Do not compare unmerged and merged costs as identical physical quantities.

Example:

```
error(0.01) D0 D1 L0
error(0.02) D0 D1 L0
```

The new standard model has a single column with detector support (0,1), observable support (0), and p=0.0296. In contrast, `error(0.01) D0 D1` and `error(0.02) D0 D1 L0` remain distinct. A detectorless logical mechanism is an observable-only variable, not an irrelevant event. Preserve it. Keep even empty-support source mechanisms in the normal representation (merging identical empty supports is allowed); any later removal must be an explicit named transformation. Never drop a logical-only mechanism.

## 3. Parsing and preprocessing policies

The input may be a `stim.DetectorErrorModel` or its serialized text. Snapshot the exact input text for provenance. Do not modify the caller's model. Resolve repeat blocks, relative detector IDs and shift offsets using Stim's flattened representation. Preserve declared D/K dimensions including isolated detector/observable IDs, D=0, K=0 and M=0 in the standalone API (benchmark-level K>=1 remains). Do not call `circuit.detector_error_model(flatten_loops=True)` as an implicit replacement for expanding an already existing DEM. Stim's extraction-time merging can differ from flattening the serialized DEM.

Normalize every target occurrence mod 2, including duplicates in one component, and maintain deterministic sorted sparse row indices. A separator `^` marks decomposition components of the SAME Bernoulli event. For `input_dem: raw` reject any separator as the existing raw converter does. For `input_dem: decomposed`, retain one complete event per error instruction and form the net H/O column by XOR over all target occurrences across all components. Do not split components into independent stochastic variables, multiply their probabilities or count an error once per component. A graphlike edge mapping is a separate optional representation with correlated-event provenance, not an independent sampling model.

New API policies:

| `merge_policy` | Meaning |
| --- | --- |
| `none` | One column per flattened error instruction; preserve order. For raw input it is exactly the legacy conversion. |
| `detector_and_observable` | New default. Exact merge by joint normalized detector and observable support. |
| `detector_only` | Source-style grouping by detector support, with explicit conflict policy. |

`observable_conflicts: error` is the default and must reject detector-only groups with multiple observable supports, giving enough source ordinal/support information to identify the alias. `observable_conflicts: last_wins` is permitted only with `merge_policy: detector_only`, explicitly requested as an approximate historical compatibility option. In this option retain the last source observable support and record the conflict count, policy and `joint_distribution_preserved=false` when any such alias occurs. Emit a bounded warning per model, not per shot. Never silently downgrade an exact model to this mode. Exact parsing of repeated targets is used by the manager; original upstream set-before-XOR edge cases are covered only by the explicitly legacy BeliefMatching compatibility API below. Do not advertise full source equivalence outside the documented domain.

Keep first-occurrence group order; each group contains ascending flattened source error ordinals. Maintain a compact numeric `source_to_column` vector (or equivalent CSR-style lineage) and source mechanism count. Avoid one Python object or JSON record per shot, huge dense matrices, or O(M^2) grouping. A normalized source mechanism/optional decomposition inspection API may be lazy; do not hold multiple unbounded copies unnecessarily. Document time and memory complexity in terms of flattened error count, total target occurrences and matrix nonzeros. No global mutable model cache.

## 4. Public interface

The following interface is normative. Implement types, docstrings and tested examples. Do not add a mutable singleton manager or a new mandatory installation extra.

```python
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

spec = DemMatrixSpec(
    input_dem="raw",
    merge_policy="detector_and_observable",
    observable_conflicts="error",
)
model = build_dem_matrices(dem, spec=spec)
H, O, p = model.H, model.O, model.priors
H_csc = H.tocsc()
O_csc = O.tocsc()
```

`build_dem_matrices(dem, *, spec=DemMatrixSpec(), detector_map=None) -> DemMatrixModel`. `detector_map` is an optional ordered tuple mapping local rows to unique full IDs; if omitted use local identity. Validate its length, integer uniqueness and nonnegative values. A provided map changes the model identity. If no explicit map exists, do not claim temporal or physical detector meaning.

`DemMatrixSpec` is frozen, versioned (initial version 1), JSON-serializable and rejects unknown or invalid policies. `DemMatrixModel` owns sparse CSR uint8 H and O, contiguous float64 priors, dimensions, input DEM digest, resolved spec, detector map, lineage and immutable semantic identity. Also expose `check_matrix` and `observables_matrix` property aliases for ease of migration. Canonicalize sparse matrices by sorting indices, eliminating stored zero values and normalizing GF(2) support; no duplicate sparse entries. Public callers may obtain CSC copies without changing scientific identity. Provide defensive ownership/read-only buffers, document mutation rules and test that mutating input arrays or copies cannot alter published model identity. Do not promise that arbitrary external mutation of a SciPy object is safe. Resource estimates should include native model preparation and retained sparse bytes where applicable.

The model exposes `manifest()` returning a detached JSON-compatible semantic record, `model_hash` (SHA-256 of its canonical manifest), and `evaluate_corrections(corrections)` returning `(estimated_obs_value, correction_weight)` for a binary error-vector batch of shape (B,M). The latter may be implemented via smaller public helpers; require bool[B,K] and float64[B] output. Calculate parity with sparse arithmetic and the cost from the selected correction only, using `log1p(-p) - log(p)` with original effective priors. Never apply decoder-tilted priors or use the number of selected variables as cost. Validate binary vectors, shape, and finite/extended-real cost behavior. For p=0 or p=1 preserve the mathematical prior in the model, avoid `0*inf` and refuse undefined sums containing both +inf and -inf. A native adapter that cannot accept endpoint priors must reject them explicitly before native construction, with no silent clamping. Do not materialize M-wide corrections for every benchmark shot in storage; the helper operates on bounded batches and does not require storing corrections. The decoder may compute the exact same quantities natively.

The manifest must cover schema/conversion version, exact input text SHA-256, spec, arithmetic and ordering version, D/K/M and source M, detector map (or a canonical map digest with its separately recoverable map), ordered normalized H/O/prior digests, lineage digest, alias count and preservation classification. Hash canonical little-endian fixed-width arrays with shape and domain separators; include all row/column semantics and probabilities. Use deterministic canonical JSON, `sort_keys=True`, separators `(',', ':')`, `allow_nan=False`. Keep full 64-character SHA-256 internally. Any generated scientific hash suffix in a path is exactly 12 lowercase hex characters; check the full digest before reuse. Do not change segment UUID names to hashes. Exclude walltime, filesystem paths, CPU count, shot budget, process IDs and cosmetic adapter aliases from scientific model identity. Test same text/object/format on equivalent ordered model, different column order or policy, detector map differences, mutation and forced prefix collisions. Hashes must describe the actual model the decoder receives.

## 5. BeliefMatching extended compatibility

Retain a separate compatibility API for known legacy consumers of `utils.dem_utils.detector_error_model_to_check_matrices`:

```python
from qec_decoder_sim.dem_manager import beliefmatching_check_matrices

legacy = beliefmatching_check_matrices(
    dem, allow_undecomposed_hyperedges=True
)
```

Return the six compatible fields: `check_matrix`, `observables_matrix`, `edge_check_matrix`, `edge_observables_matrix`, `hyperedge_to_edge_matrix`, `priors`, with the audited CSC layout and source ordering. Audit the installed/used legacy versions and actual caller kwargs before migration. The old utility retains its documented signature (circuit or DEM, `decompose_errors`, `allow_undecomposed_hyperedges`, converter kwargs). Route supported calls to the independent compatibility helper without importing BeliefMatching. Preserve legacy source behavior for the valid domain and explicitly name and test any exceptional compatibility semantics, including last-wins aliases and the upstream behavior on undecomposed components; do not silently drop supported options. If retaining an exceptional external-only option is unavoidable, document and fail explicitly without affecting the independent default path. The upstream behavior is historical, not the new exact parser's contract. Do not claim that the returned edge columns constitute independent events; record the decomposition relation and known limitations. For new scientific use recommend `build_dem_matrices`. Maintain Apache-2.0 notices and source manifest for any reused/modified upstream code. Prefer a single new parser for the exact path and an explicitly isolated compatibility implementation where historical byte/order behavior requires it. Preserve the already audited paper-Relay vendor implementation (including its stricter guards) as a frozen compatibility path; do not redirect it to the unguarded legacy converter.

The old `benchmark.dem.dem_matrices` import and default outputs remain unchanged. Keep that file byte-identical if possible to preserve existing source fingerprints; designate it a frozen legacy entry point rather than the recommended new manager API. New functionality and all new matrix-aware consumers use the standalone subsystem. Do not delete historical converter implementations merely for deduplication if this changes accepted identities. A later removal can be a separately planned migration.
