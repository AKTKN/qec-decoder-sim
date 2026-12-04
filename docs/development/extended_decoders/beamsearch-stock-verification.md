# Public BeamSearch verification

The simulator started at `442f0c9e84467055a4537ecda566aff29aa5e75c`.
The official IonQ source was
`5100dc0520672ed2c5b3801f02e62eeb88bd3613`. The simulator's stock adapter
uses the public constructor and `decode`, model scoring and source-derived
workspace accounting. The supervised child owns the binding. The registry
and package doctor verify the actual import, and campaign preparation
records the checkout and origin witness separately from the case ID.
[Public build instructions](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/README.md) ·
[Setup](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/setup.py) ·
[Cython binding](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/beam_search_decoder/_beam_search_decoder.pyx)

## Installation and provenance

The official gate used a disposable venv based on Conda `qec-decoder-sim`.
The host ran CPython 3.12.16 on Linux x86-64 with glibc 2.35 and GCC/G++
11.4.0. The native build used Cython 3.3.2, NumPy 2.2.6, SciPy 1.18.1,
Stim 1.16.0 and LDPC 2.4.1. The requirements resolved NumPy to 2.2.6
because of `stimbposd==0.1.0`'s upper bound. Both the upstream and simulator
installations passed `python -m pip check`.

The successful commands were a clean `git clone`, checkout of the pinned
SHA, `python -m pip install -r requirements.txt` at the upstream root and
`python setup.py build_ext --inplace` under `decoder/`. The setup step
regenerated the tracked Cython `_beam_search_decoder.cpp`. The source
`.pyx`, `.pxd`, headers and `setup.py` matched Git. The registration was a
single path line in `beamsearch_upstream_checkout.pth` under the test venv's
`site-packages`. From an unrelated working directory, `python -I` loaded the
wrapper and binding from `BeamSearchDecoder/decoder/beam_search_decoder/`.
Named distribution metadata was absent. The doctor and a real spawned
worker verified those origins.

| Loaded file or artifact | SHA-256 |
| --- | --- |
| `beam_search_decoder/__init__.py` | `5c41f30a4127b81d1916ab53401f7b650cf3a0a6363d297281e8c972429953e5` |
| `_beam_search_decoder.cpython-312-x86_64-linux-gnu.so` | `3961c9da94c66c7effb8606701fed408520f82b7dc49da010be78d4a8b0d6df5` |
| `ldpc/helpers/scipy_helpers.py` | `fad998cfc8e5a050027709d7195794c12520a2431832efbf83238d27175c9561` |
| `qec_decoder_sim-0.1.0-py3-none-any.whl` | `a9d3660f55e7c3cd070d09c29be3850e24dc42bf3bc033474f56975cc76e3bca` |

An ordinary pip experiment on a separate unmodified source copy built
`UNKNOWN-0.0.0` without the public initializer. The public import failed.
The supported user workflow is the README build and path registration in
the [installation guide](../package_first/INSTALL.md#beamsearch).

An identical relocated module verified the prepared lock, decoded two
shots in each of its two cases and passed reader verification. A second
official source build selected a different ELF build identifier through
the linker. Its binary SHA-256 was
`e284dd2d9b9b908571f706c1b30bb5bfe43d263394c9adccbc043bae6788ade5`.
Preflight rejected the original lock with exit 1. Preparing again changed
the stock BeamSearch case ID. The peer Relay case and physical sample ID
matched. The doctor diagnosed both a genuine historical wheel shadow and
unassociated distribution metadata. The historical doctor selector
verified the archived wheel in its matching environment.

## Native behavior

Independent probes performed 2,717 direct native calls in 99 isolated
processes. Positive initial iteration settings replayed exactly across
reused and fresh instances within the tested histories. With zero initial
iterations, one feasible two-detector syndrome returned an earlier
correction in a reused instance after an interleaved zero syndrome.
Fresh construction reproduced the same correction across all tested
histories, including the zero-sweep settings. The adapter makes that
lifecycle choice inside the persistent child.

With `H = [[1,1,1],[0,1,1],[0,0,0]]` and `p = [.11,.13,.17]`,
zero initial iterations exercise a history-dependent search. With two
branch iterations, two rounds, beam two and one requested result, decode
`[1,0,0]`, `[0,0,0]` and `[1,1,0]` in order. The last returned
correction was `[1,0,0]` with reuse and `[0,0,0]` with fresh instances.

The same matrix returns
`[0,0,1]` for syndrome `[1,1,0]` with a false native convergence
flag at initial iterations 3, branch iterations 2, rounds 2, beam 2 and
9 requested results. The independently computed syndrome consistency
is true. Tests compared exact corrections, logical predictions and
consistency to direct public calls. Original-prior costs matched with
relative and absolute tolerances of `1e-14`. The fixtures also covered
inconsistent corrections, tied priors, logical-only columns, finite priors
at and above one half, invalid shapes and the paper-wide settings.

The pinned source increments an uninitialized sparse bookkeeping
counter. Search degrees come from separate initialized headers. The
observed replays qualify this build and the tested inputs. The supervisor
contains native crashes and allocation failures as execution errors.
No allocator environment workaround was used. The stock metadata schema
exports only `beamsearch.syndrome_consistent`.
[Native allocation and search](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/src_cpp/beam_search.hpp) ·
[Sparse headers](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/decoder/src_cpp/sparse_matrix_base.hpp)

## Bounded execution

The installed CLI prepared a paired Gong BB72 campaign, ran a 64-shot
serial prefix, and continued to 128 shots in both the BeamSearch and Relay
cases through a rendered PBS script. The script ran locally against a
`qstat` fixture that declared three CPUs and 2 GiB. The plan admitted two
workers and reserved 256 MiB for IPC results with a target of four slots.
The serial fresh run matched
the continuation in global shot IDs, sample and case IDs, truth,
predictions, weights, mismatch and metadata. Both original prefix segment
SHA-256 values matched. The final reader verified 256 rows across four
Parquet files totaling 19,529 bytes.

The BB144 wide case used beam 64, 32 requested results, 20 rounds,
40 initial iterations and 30 branch iterations. Preflight admitted both
views in a serial 2,240 MiB profile. A two-shot installed run committed
four rows and the public reader verified both cases. No scheduler was
contacted for either pilot.

| Installed CLI run | Workers | New rows | Wall time | Rows/s | Peak sampled tree RSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| BB72 serial prefix | 1 | 128 | 3.87 s | 33.03 | 199.7 MiB |
| BB72 simulated PBS continuation | 2 | 128 | 4.10 s | 31.21 | 432.3 MiB |
| BB72 serial fresh | 1 | 256 | 3.91 s | 65.54 | 200.3 MiB |
| BB144 wide serial, both views | 1 | 4 | 41.78 s | 0.10 | 1,112.9 MiB |

The run times include startup, sampling and committing the dataset. RSS
is the sum across the process tree sampled every 25 ms and can count
shared pages multiple times. The wide-case estimates reserved 1,261,539,848
bytes for XYZ and 472,039,112 bytes for Z-only per worker, plus the
existing planner's per-shot scratch and result buffers.

| Identical inputs | Exact returned corrections | Direct construction | Adapter construction | Direct decode | Adapter decode and scoring |
| --- | ---: | ---: | ---: | ---: | ---: |
| BB72 Z-only, default settings | 64/64 | 0.0020 s | 1.487 s | 0.148 s | 0.135 s |
| BB144 Z-only, wide settings | 2/2 | 0.0072 s | 1.645 s | 0.449 s | 0.476 s |

Adapter construction includes dependency checks and isolated startup.
Direct construction starts after native import. In a separate 144-shot
BB72 test, cumulative native construction took 0.228 s with a fresh
instance per shot and 0.00167 s with a reused instance. Decode took 0.289
s and 0.271 s, respectively. Direct-process RSS was 95–99 MB in that test.

The source estimate includes the linked native graph, allocation and
teardown copies, and `4 * beam_width` slots containing one float64 vector
of `nnz(H)` edge messages and two int32 index/value vectors of length
`max_rounds + 1`. It also includes interpreter, model transport and other
native scratch. Each live child's full ceiling is charged once because
its allocator can keep pages after a search. Python scratch and result
buffers follow the existing memory planner. These reservations are
separate from measured process-tree RSS.

## Regression and compatibility

- Focused installed checks ran `python -I -m pytest` from outside the
  checkout with `PYTHONPATH` unset. These included both stock test files,
  registry, resources and campaign tests. All 54 passed, with no skips or
  failures.
- The full suite ran `python -m pytest tests -q -rs --tb=short` with the
  reviewed source tree and installed packages. It passed 858 tests,
  skipped 37 and had zero failures. The historical wheel, archive
  continuation and figure-writing skips are listed in the run log.
  One warning came from the existing single-round bitflip circuit test.
- A separate archived-engine environment passed 58 tests across historical
  BeamSearch, Tesseract and the five-engine matrix integration.
- The old fixed PyMatching/Relay run continued from 254 to 1,034 rows with
  the same run ID and matching prefix science and segment bytes. An
  existing public Tesseract lock continued from 32 to 40 rows and passed the
  reader. Pinned circuit and count references verified.

The local evidence under `build/beamsearch-stock-evidence/` includes
command logs, import origins, lifecycle probes, simulated PBS artifacts,
compact pilot datasets and machine-readable receipts. PBS results refer
to the local simulation.
