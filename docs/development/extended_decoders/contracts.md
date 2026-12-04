# Extended decoder contract

The extended entries use protocol 2 and existing schema 4. Each
adapter module provides `METADATA` as a MetadataSchema,
`resolve_<engine>(parameters, point, randomness)`,
`estimate_<engine>(view, resolved)` and
`create_<engine>(view, resolved, resources)`. The root owns registry and
implementation-scoped dependency declarations. Worker and standalone code
use the same resolved context and immutable view. Shared-matrix adapters
declare the prior and preprocessing specifications they accept. A decoder may
support additional exact model specifications with evidence.

Use `MatrixCorrectionScorer` for per-shot dense or distinct sparse native
corrections. Evaluate the same correction for prediction, original-prior
weight and syndrome consistency. The engine adapter owns native index
mapping and multiplicity checks. The common fixture at
`tests/benchmark/extended_fixtures/aliases.dem` includes aliased detector
supports, an exact duplicate pair, a logical-only variable and a trailing
observable. Tests use fixed syndrome/shot-ID pairs and independent native
comparison.

## PriorTilt

Select the `priortilt_rs.PriorTiltDecoder` float64 class. Default parameters
are 60 initial sweeps, round length 6, at most 6000 modified rounds, and
one uniform phase `[0.1, 0.5, 0.8, 2.0]`. The four components are positive
offset probability, positive offset coefficient, negative offset magnitude,
and threshold factor. The Rust kernel applies the minus sign to the third
component. Adapt the example phases to this native convention. A supplied
schedule replaces the uniform default, with the first phase also passed to
the constructor. Reject negative magnitude, invalid probabilities, nonfinite
coefficients, unsorted or nonpositive ends, and mismatched phase lengths.
The default requested seed is 0, stream `priortilt`.

The effective seed is `LE64(SHA256(payload)[0:8]) & (2**63-1)`, where
`payload` concatenates the ASCII domain
`qec-decoder-sim/priortilt-global-shot-v1` and one NUL byte, requested seed
as little-endian uint64, the decoded 32-byte sample-set digest, and the UTF-8
stream prefixed by its little-endian uint64 byte length. Stream bytes have
length 1–4096. Per-shot seeding uses the same mask and the ASCII domain
`qec-decoder-sim/priortilt-global-shot-v1/shot` with one NUL byte, the
effective seed as little-endian uint64, and the absolute shot ID as little-endian
uint64. Native seed assignment occurs immediately before one scalar decode.
The prepared lock records policy, stream, requested and effective seeds, and
native RNG identity. Worker compilation consumes the recorded seed.

Expose `priortilt.iterations` and `priortilt.rounds` as uint64 native
counters and `priortilt.native_converged` and
`priortilt.syndrome_consistent` as distinct Booleans. Freeze RNG vectors
below, including the highest nonnegative int64 shot ID.

## BeamSearch

Use a separately built `beam-search-decoder` wheel and
`beam_search_decoder._beam_search_decoder` extension. The canonical parameters
are initial_iters, iters_per_round, max_rounds, beam_width and num_results,
with pinned constructor defaults 30, 20, 10, 8 and 1. The patched API exposes
per-shot total BP sweeps across branches, branches explored, rounds executed,
solutions found, and a documented termination enum. Use uint64 for the four
counters and uint8 for the termination enum. Compute consistency from the
returned correction and bind a native convergence role only when its
retained diagnostic has a documented selected-candidate meaning. The
default policy is deterministic-v1, subject to native reuse evidence.

## Tesseract

`tesseract_upstream` passes the selected raw view DEM to the verified public
binding in an isolated process. The binding configures the ensemble, selects
one correction per shot and scores its original DEM ordinals against retained
native likelihoods. The adapter checks syndrome consistency independently
from the original ordinal supports.

`tesseract_upstream_matrix` compiles the public binding on the versioned
index-only transport of the shared matrix. The compiled model must preserve
every support, prior, ordinal and dimension. The shared scorer computes the
original-prior weight for the selected correction. Matrix cases include the
`transport.dem` and `transport.json` artifacts with model, transport and
mapping digests. `tesseract_matrix` retains the historical patched binding
for reproduction.

Both public routes record effective configuration and every realized
permutation in the hash-bound case artifact `native.json`. They expose
`tesseract.low_confidence` and `tesseract.syndrome_consistent` as distinct
Booleans under deterministic-v1. [Tesseract configuration guide](tesseract.md)

## Identity and resource policy

Declare shared correction scoring and any transport modules in the relevant
case footprint. The standard registry keeps the previous factories and
wrapper footprints. The old exact source receipts continue through a
reviewed byte-specific transition. Installed packages, not working-directory
locations, supply scientific implementation identity. Engine source commits,
build licenses, wheel SHA-256 and module hashes are deployment receipts.

Validate native numeric bounds and admit workers against the planned
workspace. Separate retained memory, construction peak, output and scratch.
Each worker owns one native instance per case. Report qualified estimates
and measured RSS with the allocation and configuration used.

## PriorTilt seed vectors

| Requested | Sample ID | Stream | Shot | Effective | Native |
| ---: | --- | --- | ---: | ---: | ---: |
| 0 | `0000000000000000000000000000000000000000000000000000000000000000` | `priortilt` | 0 | 1499289512064950346 | 3636685018968745222 |
| 0 | `0000000000000000000000000000000000000000000000000000000000000000` | `priortilt` | 9223372036854775807 | 1499289512064950346 | 8250276004894254397 |
| 18446744073709551615 | `abababababababababababababababababababababababababababababababab` | `β` | 7 | 8642745178101738573 | 8328916084127794686 |
| 18446744073709551615 | `abababababababababababababababababababababababababababababababab` | `β-alt` | 7 | 3292210673686892498 | 1082156928333775556 |
