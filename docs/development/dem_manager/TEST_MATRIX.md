# Mandatory verification matrix

These are required verification scenarios, not a claim of an already executed test count. Map each scenario to actual test names, commands, revisions and evidence; parameterize cases where sensible. Expected failures are tests of input validation, not permission to ignore runtime failures. Record all actual passes, failures and skips.

| ID | Gate | Required assertion |
| --- | --- | --- |
| M01 | Standalone import | Fresh interpreter constructs model with BeliefMatching, LDPC, PriorTilt, MERO, Relay, PyMatching and Chromobius imports blocked/absent. No benchmark runtime/storage import required. |
| M02 | Input ownership | Stim object and identical serialized text give same model; caller input unchanged. |
| M03 | Raw none | H/O/p exactly match legacy raw extraction (shape, values, ordering, dtype) for repeated and nonrepeated input. |
| M04 | Duplicate support | Same H/O columns with p=.01,.02 produce one column and p=.0296. Singleton probability preserved. |
| M05 | Many duplicates | Incremental parity recurrence equals independently computed high-precision result, stable for tiny p and many terms. |
| M06 | Exact joint distribution | Exhaustively enumerate small independent source Bernoulli vectors and merged vectors; compare every joint (syndrome, observable) mass. Include zero support and multiple observables. |
| M07 | Observable alias | Same H, distinct O remain distinct in exact mode; detector-only/error rejects. |
| M08 | Compatibility alias | Explicit last_wins retains final O and records conflict count and non-preservation; ordinary API never chooses it implicitly. |
| M09 | Logical-only | Retain H-empty, O-nonempty mechanisms and merge only equal O; compare exact distribution. |
| M10 | Parity duplicates | Within component and across components repeated D/L targets cancel mod 2. |
| M11 | Repeats | Nested REPEAT/shift_detectors/declared row bounds expand correctly; exact source order. |
| M12 | Raw separators | Raw mode rejects `^`; decomposed mode preserves one stochastic column per whole event. |
| M13 | Decomposed correlations | Enumerated joint mass and Stim error-vector replay match net event; demonstrate naive independent edges differ. |
| M14 | Empty dimensions | D=0, K=0, M=0, isolated trailing detector/observable rows retain shape; benchmark still requires valid logical width. |
| M15 | Prior endpoints | p=0,.5,1 and p>.5 handled mathematically; invalid/NaN/infinite p rejected. No hidden clipping or pruning. |
| M16 | Evaluate corrections | Sparse GF(2) predictions and original-prior costs match independent calculation; validate binary input/shape. |
| M17 | Infinite costs | Avoid zero-times-infinity NaN; reject undefined mixed infinities; native unsupported p endpoints fail before native decode. |
| M18 | Sparsity | H/O CSR uint8, canonical indices, no dense H/O; CSC copies agree; linear grouping and bounded memory. |
| M19 | Lineage | Complete source-to-column map, deterministic first-occurrence order, no missing original source index. |
| M20 | Identity | Full digest deterministic; changed policy, ordered H/O/p, input/map/lineage changes digest; paths, runtime and cap do not. |
| M21 | Ownership | Model state cannot be changed by mutable caller arrays or returned copies; explicit documented sparse immutability. |
| M22 | Upstream oracle | BeliefMatching six-field compatible output/order matches pinned converter on legal fixtures. PriorTilt-style H/O/p matches source equations on alias-free parity-unambiguous inputs. |
| M23 | Legacy utility | Existing actual call sites and supported kwargs work without importing BeliefMatching; historical special behavior explicit. |
| M24 | Edge relation | Validate graphlike H/O relation and partial undecomposed behavior in legacy compatibility; never claim component independence. |
| M25 | Paper Relay | Guarded vendor conversion, source-specific route, biases, clamp, priors and native predictions remain unchanged. |
| M26 | V3 config | Explicit preprocessing defaults and policy validation, raw/decomposed requirement, unsupported adapters rejected, no parameter leakage. |
| M27 | Legacy schemas | V1/v2/v3 without preprocessing retain canonical input, default descriptors and results. |
| M28 | Public factory | Legacy factory still works; opted-in matrix factory receives prepared model; direct compile API equivalent to YAML. |
| M29 | View isolation | XYZ/Z-only use correct provider detector IDs/maps and original logical order; co-selected decomposed consumer does not change raw case identity. |
| M30 | Shared model | Two opted-in consumers receive identical ordered H/O/p and model hash; differing policies separated. |
| M31 | Descriptor | Incorrect correction reference/model_hash/manifest/dem_kind fails before commit. No fake correction cost. |
| M32 | Native parity | Matrix Relay none matches existing raw Relay predictions, costs, iterations and convergence on same input/settings. |
| M33 | Native merged | Independently validate selected correction's observable and original-prior cost; zero and nonzero syndrome, forced nonconvergence. |
| M34 | Legacy persistence | Open actual baseline v1/v2 and v3 fixtures. Compatible resume/extend retains scientific IDs, committed rows, old manifest semantics. No duplicate legacy case. |
| M35 | Case persistence | New policy creates distinct case; physical/sample/store IDs unchanged. Actual manager spec/manifest verified and recoverable; prior data untouched. |
| M36 | Collision | Forced 12-hex prefix collision rejected by full-digest checks; old segment UUIDs unaffected. |
| M37 | Native pilots | Surface, superdense, Gong BB72/144 actual model inventories (xyz/z_only), bounded real decoder pilots and resource evidence. |
| M38 | Determinism | Same selected policy/seed yields identical accepted rows across serial/spawn, worker/task/microbatch sizes and out-of-order completion. |
| M39 | Adaptive resume | Independent case stops, exact shot cap, error/precision decisions, partial atom, stop/resume/extend; counts and coverage match streaming recount. |
| M40 | Fault and locks | Crash/retry/registration/atomic write checks; conflicting point writer rejected, disjoint points independent, no duplicate accepted prefix. |
| M41 | Output bounds | Default compact logging, no per-shot/task auxiliary files, bounded buffers/scratch, existing schema and compaction behavior. |
| M42 | Reader | Summary and verify, case metadata and model identity inspection from dataset API; old and new cases discoverable distinctly. |
| M43 | External wheel | Actual installed importable matrix-aware external factory runs outside checkout and in spawned workers, PYTHONPATH unset. |
| M44 | Release and PBS | Full applicable tests and mandatory real native checks; wheel content/licenses, pip check, deployment receipt and fake-PBS/preflight compatibility. |
| M45 | Documentation | Actual tested public API/YAML examples, source provenance, compatibility notes, resource evidence, no unsupported new claims. |

## Scientific oracle recipe

For a tiny model with at most 12 source variables, enumerate all binary e. Compute probability as the product of p_j or 1-p_j, accumulate mass by the complete pair (He mod 2, Oe mod 2), using exact rational or high-precision arithmetic for selected fixtures. Repeat with the merged model; compare all masses, not merely detector marginals or LER. On raw `none`, replay native Stim DEM `return_errors=True` arrays with original flattened error ordering. On merged exact model, XOR source error bits within each lineage group, then verify the joint outputs shot-by-shot. For source-only approximate modes, test the declared difference explicitly. Include an alias fixture where the detector marginal agrees but logical probability differs, a detectorless logical fixture, and a decomposed event whose components always fire together.

## Pilot bounds

Use existing native environment and actual providers. Suggested points: surface d=5, superdense d=3 or 5, BB72 d=6 and BB144 d=12, p=0.003 or another existing valid value, rounds as provider-specific configured, both views when supported. Fix pilot caps in a separate ignored dataset; generally 16–256 shots per selected native case, <=8 CPUs; smaller for BB144 if necessary. Keep total walltime/resources bounded and record actual choices. Test both raw and exact merged models, inspect failure cases, use explicit nonzero syndrome fixtures. These pilots validate interfaces and scientific semantics, not LER superiority or complete paper reproduction. Required native paths must not be silently skipped due to a tiny pilot's lack of errors. Retain actual model inventory, output counts, hashes, measured walltime/RSS and test receipts. No 10^8-shot runs or qsub submissions.
