# Native source and interface audit

| Build | Pinned source | License | Native interface |
| --- | --- | --- | --- |
| `priortilt-rs` | `8eefd37d694b5942fe60ec6d5c82ce97f3d2a450` | CC BY-NC-SA 4.0 | `priortilt_rs.PriorTiltDecoder` (F64 Rust) |
| BeamSearch upstream in-place build | `5100dc0520672ed2c5b3801f02e62eeb88bd3613` | CC BY-NC-SA 4.0 and upstream third-party notices | `beam_search_decoder.BeamSearchDecoder` (Cython/C++20) |
| Historical `beam-search-decoder` wheel | `5100dc0520672ed2c5b3801f02e62eeb88bd3613` + reviewed private patch | CC BY-NC-SA 4.0 and upstream third-party notices | `beam_search_decoder.BeamSearchDecoder` with private diagnostics |
| `tesseract-decoder` | `e93559ae8cd6d1679acc9812805ab4f8ed564a9b` | Apache-2.0 | `tesseract_decoder.tesseract` |

The offline research release includes the wheel hash lock, native source and
build receipts, binary hashes, and required notices. Use that release for the
licensed noncommercial environment. The simulator publishes the adapter code
and dependency names through its standard registry.

PriorTilt was built offline with Rust/Cargo 1.89 and maturin 1.12.6 from its
unchanged pinned decoder source. Its published native API accepts a full
schedule and initializes a per-shot RNG from an explicit seed. The adapter
tests compare corrections and immediately captured counters to directly
seeded native calls, including phase changes and nonconvergence.

The stock BeamSearch route uses the upstream in-place build. Its file
hashes identify the loaded wrapper, binary and LDPC helper. A Git checkout
witness reports the source tree observed at the import origin. The binary
digest independently identifies the artifact used during decoding.
[Official build and licensing](https://github.com/ionq-publications/BeamSearchDecoder/tree/5100dc0520672ed2c5b3801f02e62eeb88bd3613) ·
[Stock configuration and usage](beamsearch-stock.md)

The historical BeamSearch wheel was rebuilt byte-identically with GCC
11.4, C++20 and the locked Cython build dependencies. The private patch
packages the upstream headers,
validates shape and allocation bounds, initializes and releases owned graph
storage, resets per-shot state, and records counters at the actual sweep,
branch and round boundaries. A three-variable witness returns `001` after
14 sweeps, six branches and two rounds. The returned correction is valid.
The original last-branch diagnostic in that witness is false. The patched
selected-candidate diagnostic still represents its native predicate. Full
syndrome consistency always comes from the simulator's shared matrix.
Native sanitizer checks and 24 independent upstream golden cases passed.

Tesseract is built from the source associated with the upstream
`0.1.1.dev20261117025421` publication workflow. The release uses the
`0.1.1.dev20261117025421+qec.1` wheel. The pinned upstream Linux link
settings pulled in GCC's `crtfastmath` initializer, which set flush-to-zero
and denormals-are-zero on the loading thread. Compiling the native extension
applies the upstream optimization flags. Dropping those flags from the link
invocation preserves the caller's floating-point settings. The registry
checks the wheel version before loading it.

The Python binding returns
original flattened DEM ordinals even if the native error array omits an
entry. The adapter's verified positive-prior transport keeps every column
and thus fixes a one-to-one ordinal relationship at compile time. The
wheel audit checks actual artifacts and the shared `libstdc++` floor.
