# Public Tesseract implementation and verification

The simulator baseline was `bb7c03503594e3d35008eada5e76f3507cf36447`. The
public Tesseract source was inspected at
`e93559ae8cd6d1679acc9812805ab4f8ed564a9b`.
The Python config constructor defines the native kwargs and ordinal API.
The implementation dispatches the ensemble internally and keeps the error
chain arena across shots. Detector-order utilities and the DEM preprocessing
code establish the original ordinal and prior mapping.
[Binding](https://github.com/quantumlib/tesseract-decoder/blob/e93559ae8cd6d1679acc9812805ab4f8ed564a9b/src/tesseract.pybind.h) ·
[Order utilities](https://github.com/quantumlib/tesseract-decoder/blob/e93559ae8cd6d1679acc9812805ab4f8ed564a9b/src/utils.pybind.h) ·
[Decoder and allocations](https://github.com/quantumlib/tesseract-decoder/blob/e93559ae8cd6d1679acc9812805ab4f8ed564a9b/src/tesseract.cc) ·
[DEM preprocessing](https://github.com/quantumlib/tesseract-decoder/blob/e93559ae8cd6d1679acc9812805ab4f8ed564a9b/src/common.cc)

The changes are in the public adapter, its process, and its resource
estimator. The registry and input preparation select the raw DEM or
shared-matrix route. Campaign staging and dataset storage bind the realized
configuration to a `native.json` case artifact and verify it at startup
and readback. The runtime planner charges one search's temporary workspace
per child independently of microbatch size. The legacy compatibility
inventory records the reviewed control-plane transition for unrelated
fixed runs. The native config fields, defaults, examples and operational
workspace override are in the [decoder guide](tesseract.md).

## Installed inputs

The test interpreter was CPython 3.12.16, Linux x86-64 with glibc 2.35.
An isolated virtual environment created from Conda `qec-decoder-sim`
used the independently installed public
`tesseract_decoder-0.1.1.dev20261117025421-cp312-cp312-manylinux_2_35_x86_64.whl`.
Its wheel SHA-256 is
`24764b36bfbd7b5cacf9ea3f601d4141b8bfe6cfd928b83d84964c834e0149e0`.
The loaded `tesseract_decoder.so` SHA-256 is
`d42af277429ae1a8e3c530ba5141f78186ceb2bee68c7d87fc54c313d771cc38`.
The interpreter and simulator were under the verification environment at
`env/bin/python` and
`env/lib/python3.12/site-packages/qec_decoder_sim/__init__.py`.
The native extension was under the same `site-packages` directory and
was verified from its isolated subprocess. The complete origins and
the simulator wheel hash are recorded in the local evidence directory.
The tested simulator wheel SHA-256 is
`bcfd20e39c5ee5e371047e1036c8c72e90e775e452d629a69205b5d787f3f364`.
All 268 packaged members matched the repository source bytes.

Build with `python -m build --wheel --no-isolation` and install the
wheel with `python -m pip install --no-deps --force-reinstall WHEEL` after
installing the benchmark dependencies. The normal user installation
commands are in the [package-first install guide](../package_first/INSTALL.md#tesseract).
The tests used NumPy 2.5.5, SciPy 1.18.1, Stim 1.16.0 and PyArrow 26.0.1.
Wheel tests and the CLI used a directory outside the source tree with
`PYTHONPATH` unset. Durable test outputs were on ext4.

## Native correctness and continuity

The direct oracle ran in a separate process on the identical DEM and
syndromes. It checked each realized permutation in sequence, including
21 literal orders with repeats, 21 generated orders, and larger lists.
It covered Index, BFS and Coordinate with projected detector IDs.
Native predictions, indices, confidence and syndrome consistency matched
exactly. Native costs matched with absolute and relative tolerance
`1e-14`. The matrix assertions used shared original log odds after ordinal
verification. The cases included zero prior pruning, duplicate symptoms,
repeat blocks, separators, trailing IDs, multiple observables and native
sparsification. Both routes decoded a beam-65535, queue-2,000,001 fixture.
The six-detector witnesses exercise changes in the selected correction
when adding a second order and when turning on beam climbing.

The installed 21-order BFS example produced the case artifact
`405f88979ae8164d87140a904350416d9c49df7691d3361345da497c066f07eb`.
The shared-matrix 21-order Index artifact digest is
`b784116e17e410444caab8c614252ea184775c148d82602d3cb54761878a0ee6`.
Both are portable members under `prepared/models/` and can be opened as
JSON for the full order lists. The test suite also rejects changed
artifact bytes and a mismatched worker compilation receipt.

The three-case Surface campaign committed 129 shots per case in serial,
continued to 259 with spawned workers and matched a fresh 259-shot run at
different task and microbatch sizes. The public reader verified 777 rows
per complete dataset. Sample set IDs, case IDs, global shot IDs,
predictions, truth, weights, metadata, mismatches and prefix segment hashes
matched. The run included PyMatching as a peer decoder. An installed catalog-DEM
portable campaign also verified eight shots with 21 Coordinate orders.
Its selected full view and physical sampling input matched the delivered
DEM at SHA-256 `911f84ccbe24f58916dc591fd514d2e865d096c4676bc5ab49e62a0e64b792c4`.

An earlier official matrix campaign continued its four-shot prefix to
eight with the baseline wheel and verified using the new public reader.
The new compiler rejected the earlier lock profile. The audited fixed
PyMatching/Relay regression continued 254 to 1,034 committed rows with
the identical run ID, prefix science and original segments. The baseline
and candidate used the same dependency binaries for that check.

The original 2026 color-code ensemble and 2025 BB144 long-beam recipe
were recovered separately. All 147 color-code permutations matched
between the recorded original and current public binaries. All four
reconstructed BB144 inputs matched their archived Sinter strong IDs.
The current process decoded three bounded samples of the recovered
`p=0.001` BB144 model using the 21 historical literal orders. All three
had a consistent syndrome and a false low-confidence flag. See the
[historical configurations and order hashes](tesseract.md#historical-color-code-ensemble).

## Resource and I/O observations

Each example ran installed `prepare --offline`, `preflight`, `run` and
`verify`, all with exit 0. A compatible existing-interpreter PBS profile
passed `submit --dry-run` and the generated script passed `sh -n`.
These were local runs and script checks.

| Run | Workers | Committed rows | Wall seconds | Peak sampled tree RSS, MiB | Rows/s | Data checkpoints | Parquet files |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Native BFS ×21, beam 50 and queue 2,000,000 | 0 | 32 | 2.25 | 188 | 14.2 | 1 | 1 |
| Native, two literal orders | 0 | 32 | 2.66 | 186 | 12.0 | 1 | 1 |
| Shared matrix Index ×21 | 0 | 32 | 2.50 | 189 | 12.8 | 1 | 1 |
| Native BFS ×21, queue 100,000, plus PyMatching | 2 | 518 | 4.53 | 560 | 114.2 | 1 | 2 |

The timings include setup and final publication. RSS was sampled every
25 ms and sums process RSS, which can count shared pages more than once.
The paired measurement wrote 9,886 bytes of Parquet. Its file inventory
contains the existing point and case artifacts, one progress file and
two Parquet segments. The worker path created zero files per shot or
order. Real host affinity allowed 20 CPUs and the auto preflight used a
2 GiB fallback allocation.

For the beam-50 example the adapter estimated 472,291,096 bytes retained
and during construction, and 594,141,832 bytes for the search. The measured
paired native case estimated 411,491,096 bytes retained, 412,862,384 bytes
during construction, and 31,741,832 bytes for the search. These are
workspace reservations, with the retained arena charged at its expected
capacity. The size of a short measured search can be much smaller.

On a simulated 96-CPU allocation, a beam-65535, queue-12,000,000,
31-order configuration admitted 75 workers at 350 GiB and two at 12 GiB.
At 1 GiB preflight exited 1 with 4,346,778,318 bytes required and
697,906,585 bytes available after coordinator and writer reserves. The
error identified the exact native configuration and receipt. These runs
compiled the model and planned capacity. Real PBS execution and
publication-sized allocation performance are unmeasured.

## Regression commands

- The pinned upstream Python oracle, utility and common tests used
  `python -I -m pytest` with the public wheel, 76 passes and four
  subnormal warnings, exit 0.
- The historical patched-wheel environment ran
  `python -m pytest tests/benchmark/test_platform_tesseract.py tests/benchmark/test_extended_native_integration.py`,
  24 passes, exit 0.
- The installed focus used `python -I -m pytest` on
  `test_platform_tesseract_{campaign,upstream,native}.py`,
  `test_platform_registry.py`, `test_resources.py` and `test_config.py`.
  It passed 124 tests and exited 0.
- The first-party suite used `python -m pytest tests -q -rs --tb=short`
  with the reviewed source tree and installed dependencies. It passed 864
  tests and skipped 35, exit 0. The skips cover archived original-prior
  Chromobius and Tesseract builds, two archived fixed-run dependency
  fingerprints and the missing-Chromobius import branch. The one warning
  was the existing legacy bit-flip round-count warning. The historical
  Tesseract skips were exercised by the separate patched-wheel gate above.
- `python -m pip check`, pinned circuit and count reference verification,
  the fixed-run replay, and the installed source byte comparison exited 0.

Raw logs, hashes, prepared examples, process-tree RSS summaries, replay outputs
and reconstructed historical order receipts are retained locally under
`build/tesseract-native-evidence/`.
