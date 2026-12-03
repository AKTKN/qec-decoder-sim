# Required tests and evidence

These tests verify scientific transformations, independent interfaces, and persistence behavior. Use small targeted fixtures for unit tests and bounded native pilots. Do not multiply expensive tests without resolving an identified risk.

| Area | Concrete test | Required observation |
| --- | --- | --- |
| Configuration | Load original surface YAML and new provider YAML; reject unknown fields and invalid family parameters | Original surface recipe unchanged; BB even nominal distance accepted through recipe; selected view list is per decoder |
| Identity | Change schedule, noise/boundary, observable basis, model representation, provider/native source, or execution-only tuning separately | Scientific changes are traceable; CPU/task/output changes do not change canonical sample identities |
| Independent objects | Build circuit without importing a decoder; compile Relay independently from a prepared color or BB view | Provider has no decoder dependency; public native factory works outside run() |
| Optional DEM | Use a valid raw hypergraph whose graphlike decomposition fails | Raw-capable cases prepare and execute; graph-requiring case fails in preflight with reason |
| Color source fidelity | Compare pinned generator versus provider across d3/5/7/9 and all 4 p values | Identical physical/observable behavior and documented coordinate semantics |
| Color sectors | Correct Z tag3/4/5 and deliberately incorrect X tag0/1/2 view | Correct map/replay; wrong-sector fixture reproduces logical-only term and cannot be silently cleaned |
| Color noise/boundary | Compare moment/noise placement and first/middle/final construction; noiseless p=0 circuit | Source profile and total round count preserved; zero detector/observable flips in noiseless replay |
| BB code | Verify ordered blocks, H commutation/rank, logical supports/order, n/k and registered d | [[72,12,6]], [[144,12,12]]; upstream `.D` is not used for rounds |
| BB schedule/noise | Compare pinned source with annotations normalized; test initial/ideal-final boundary and HZH=false | Same physical gates/noise and measurement/observable record references |
| BB coordinates | r=1,2,d; inspect initial/bulk/final time labels | No duplicated initial time; final closure time is r, not 2r−1 |
| Views | Replay identical measurement records in full/view circuits for both families | Detector columns and all observables match exactly; physical stream unchanged |
| DEM algebra | Synthetic duplicate targets, duplicate full signatures, same syndrome/different logical targets, detectorless logical terms, repeats | Mod2 cancellation; logical-only columns retained; no +=p; no merging by syndrome alone |
| Representation | Compare declared raw instructions, repeat expansion, optional exact XOR-normalized distribution | H/O/prior variable order and model hash deterministic; different factor graphs not relabelled identical |
| Chromobius native | Full/Z-only compile and direct native decode at all 16 color points with bounded shots | Both views supported for pinned model; exceptions are surfaced, not counted as good zero predictions |
| Chromobius packing | C/F/strided arrays, singleton/batch, partial bytes, padding | Contiguous little-endian packing; exact K output bits; no stride-dependent prediction |
| Chromobius prior cost | Same-call edge witness, original double graph weights, corner p², merged/boundary/multiedge fixtures | float64 original LLR sum; same solution as returned obs; stock quantized weight not used as exact oracle |
| Chromobius fork regression | Old/new API and unchanged stock decoder on fixed shared samples | Exact observable prediction equivalence; no algorithm/default changes |
| Relay BB | Direct native and adapter output with K=12, both views | Oe mod2, prior cost, iterations, convergence agree; nonconverged samples retained |
| Relay color | d3 and 5, p=.001, rounds=d, both views, 256 shared shots per point | Independently composed public API and runtime produce native-consistent results and required metadata |
| K=12 transport | Observables spanning at least two bytes; row groups sliced at nonzero offsets | Exact bool[B,12] through worker IPC, Parquet reader, compaction, and lazy shot view |
| Retry/resume | Interrupt a small run with reordered tasks/retries; vary worker count and microbatch | Same committed case/shot coverage, truth, estimates, cost and metadata; no duplicated counting |
| Resource control | Largest BB/full and color models; bounded in-flight/output buffers | Model memory accounted; optional DEM not allocated; no per-task files or unbounded traces |
| External install | Build/install wheel, run client outside checkout without PYTHONPATH | Circuit/provider and decoder APIs import independently; no generic gen/clorco path injection; Relay-color usable |
| Counts | Synthetic K=1/K=12 mismatch vectors with correlated logical bits and nonconvergence | Exact block count, each observable count, N, and separate nonconvergence count |
| Metrics | CP interval edges; parity normalization for K=1; block survival for BB | Correct metric ID/round count; no divide by 12 or single-bit formula on any-of 12 event |
| Figures | Actual rsmf PDF and rasterized PNG plus plotted-array checks | Correct x values, curves, modes, captions, legible labels, honest zero-failure markers |
| Regression | Existing169-test benchmark suite in the actual native environment, plus new tests | Required native tests run; old surface behavior/report reader preserved; new failures triaged |

The169 count identifies the completed baseline suite, not a permanent expected total after new tests. Record the actual count and any selected subset. Separate known unrelated legacy failures from new regressions, without marking required tests passed through exclusions.

For native output determinism, compare data from the same pinned model and sample identity. Statistical agreement from separate Monte Carlo runs is not an equality test. The finite source probes shipped with this handoff are useful fixtures, but local implementation must generate fresh evidence for its actual code/build.

Final smoke gates and counts are defined in `SMOKE_AND_FIGURES.md`; small integration tests do not replace them.
