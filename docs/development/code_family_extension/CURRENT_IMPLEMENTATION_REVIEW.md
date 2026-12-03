# Runtime extension audit

Reviewed repository: `AKTKN/qec-decoder-sim`, branch `feat/benchmark-platform-v1`, commit `b0f320f88f2dba060e27310f99a74b4f08729544` (2026-12-03 review).

The read-only snapshot contains all 50 benchmark source/test/example files and root README, AGENTS, pyproject, and package initializer. `evidence/current/SNAPSHOT.json` records the Git blob hashes; every fetched file was checked against its hash. This document reports source inspection, not a fresh execution of the reported 169-test suite or the 10,000-shot experiment.

## Reusable implementation

The new runtime already has distinct decoder protocols/factories, serial reference execution, process scheduling, sampling identities, typed immutable result arrays, columnar storage, checkpointing, and an external client API. Extend these components instead of building another simulation loop. `models.Decoder`, `models.DecoderFactory`, `DecoderDescriptor`, `adapters.create_decoder`, `serial.PointExecutor`, and `api.run/open_run` are the relevant seams.

`DecoderBatch.estimated_obs_value`, `SampleBlock.actual_obs_value`, `EvaluatedBatch.logical_mismatch`, and `storage.codec.BatchLayout` already use a general `(B, K)` observable axis. Relay retains the sparse observable matrix and computes `(O @ correction) & 1`, so there is no intrinsic single-observable restriction in this adapter. Existing codec tests cover two observables. BB needs K=12 boundary tests and new aggregate metrics, rather than a wholesale result-storage rewrite.

`dem.dem_matrices` preserves zero-detector logical mechanisms and cancels repeated targets modulo two. It does not sum probabilities across mechanisms with duplicate syndrome support. Preserve this behavior when integrating upstream code.

## Concrete extension blockers

| Area | Current source behavior | Required extension |
| --- | --- | --- |
| Configuration | `config.py` permits only `stim.surface_code.rotated_memory_z`, requires odd distances, and requires the four Stim surface-noise knobs. `PhysicalPoint` has distance/p/rounds/noise but no code/provider identity. | Add a versioned provider specification with family-specific validation and a canonical construction/noise/boundary identity. BB must be selectable by n or construction ID, not forced into an odd-distance list. Preserve v1 YAML loading and existing artifacts. |
| Preparation | `prepare.py` imports `providers.stim_surface` directly; `PreparedPoint` requires `z_circuit`; `prepare_point` always produces both xyz and z_only. | Dispatch through a circuit provider; separate the canonical full sampling artifact from requested decoder views. Views must carry validated detector maps and unchanged observable identities. |
| DEM derivation | `_prepare_view` always requests both raw DEM and `decompose_errors=True` with decomposition failures forbidden. `PreparedView.decomposed_dem` is mandatory text. | Make graphlike decomposition a requested capability/artifact. Raw-hypergraph-only decoders must not fail because an unused PyMatching decomposition cannot be produced. Keep strict raw DEM analysis. |
| Detector classification | Surface `detector_bases` infers X/Z from detecting regions on final measured data qubits. | Keep it surface-specific. Use provider-native semantics for superdense color and a documented explicit detector map for Gong BB. Do not generalize by guessing coordinate positions. |
| Case expansion | `_cases` takes one global mode list and expands every decoder against every mode. PyMatching correlations are tied to xyz versus z_only. | Permit per-decoder requested views/capabilities and reject incompatible combinations during preflight with a concrete reason. Keep the original surface policy as the v1 preset. |
| Sampling coupling | `serial.PointExecutor` and `runtime.resources.case_resources` identify the full sampling model as `views['xyz']`. | Give the prepared circuit a dedicated canonical sampling model. Retain shared physical shots across all views; do not make sampling depend on whether xyz is a selected decoder case. |
| Decoder input/output | The factory accepts a prepared view and parameters; `decode_batch` takes only boolean detectors. `correction_weight` is a required float64 vector, rejects NaN, and is non-nullable in Arrow. | Reuse the independent adapter interface. Chromobius native packed input is an adapter detail. Resolve its genuine correction-cost provenance before calling it supported; the existing schema cannot silently represent an unavailable cost. |
| Provenance | `api._environment` knows Stim/numeric runtime plus PyMatching and Relay only. `_source_hashes` hashes benchmark source and external decoder import packages, but has no provider/dependency hook. | Record provider source revision, generator module content, noise/schedule revision, native decoder build/version and external provider source identity in the scientific manifest. |
| Resource estimation | `case_resources` uses raw+decomposed text sizes, with Relay- and PyMatching-specific branches and a generic third-party placeholder. | Support optional artifacts and capability/resource estimates for Chromobius. Keep bounded bytes/backpressure; use measured RSS checks for larger BB and color models. |
| Aggregation | `statistics.count_batch` computes `any(axis=1)` and returns one block mismatch count. `api._write_summary` has fixed distance-based fields/sorting. | Retain block counts and add additive per-observable counts/identities for K=12. Include n/k/construction identity and avoid treating block failures as one binary logical observable. |
| Analysis example | `examples/surface_memory_z/analyze.py` deliberately checks the fixed surface matrix, decoder IDs, versions, and `num_observables == 1`. | Preserve the accepted surface reproduction script. Factor reusable interval/plotting utilities or add new family-specific analysis scripts with declared observables, counts, and conventions. |

These restrictions are consistent with the completed surface-only v1 scope. They become blockers if the new generators are inserted without extending the contracts.

## Acceptance tests to add

1. Provider identity and YAML migration: existing surface configurations still resolve to their intended model; BB72/144 and color3/5/7/9 produce different deterministic identities; changing construction, schedule, noise, or boundary policy changes identity.
2. Raw-only preparation: a valid hypergraph DEM whose graphlike decomposition fails remains usable by a raw-DEM decoder. A decoder that requires decomposition fails before scheduling, with the actual decomposition error retained.
3. Views: every local detector ID maps once to a valid full detector ID; projected samples equal full samples restricted to that map; observables and physical operations remain unchanged. Classify and trace all logical-only mechanisms, including introduced ones, rather than deleting them.
4. K=12: exercise Relay output, immutable transport, Parquet round trip, resume/compaction, row-group slicing, counts, and analysis. Choose non-byte-aligned detector counts and at least two observable bytes to test packed input/output boundaries.
5. Decoder independence: construct a circuit artifact and Relay decoder outside `run`; run Relay on both color and BB through the same interface; native direct decoding must match the adapter on a fixed batch.
6. Cost semantics: output observable and prior LLR must come from the same selected correction in the declared reference model. A Chromobius internal matching score is not automatically that cost. Record any contract decision as an explicit schema/ADR change before final smoke.
7. Provenance: changes to external circuit-provider sources or decoder native builds invalidate resume; execution-only tuning still does not change sample identity.
8. Regression: run the current benchmark tests with required native dependencies, then the new family tests; keep the existing accepted surface figure/report intact. Run the new fixed-budget smoke only after integration tests and independent review pass.

## Source entry points

All source links below are pinned to the reviewed commit:

- [models.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/models.py)
- [config.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/config.py)
- [prepare.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/prepare.py)
- [serial.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/serial.py)
- [dem.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/dem.py)
- [api.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/api.py)
- [statistics.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/statistics.py)
- [runtime/resources.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/runtime/resources.py)
- [storage/codec.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/src/qec_decoder_sim/benchmark/storage/codec.py)
- [surface analyze.py](https://github.com/AKTKN/qec-decoder-sim/blob/b0f320f88f2dba060e27310f99a74b4f08729544/examples/surface_memory_z/analyze.py)

## Independent selected-test rerun during handoff preparation

The root reviewer subsequently executed ten current benchmark test modules from this snapshot, including native PyMatching, after retrieving the required YAML fixture from the same commit. The actual result was 121 passed, no failures or skips, and one external pytest-plugin deprecation warning, with exit code 0. The selected command and its scope are recorded in [VERIFICATION_LOG.md](VERIFICATION_LOG.md). This does not replace the actual local 169-test native baseline or rerun the accepted surface experiment.
