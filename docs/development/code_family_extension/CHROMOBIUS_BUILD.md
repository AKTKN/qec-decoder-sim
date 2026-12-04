# Chromobius native build for the extension

This is the E07 original-prior build record. Its commands apply to the E07
checkout, which contains the corresponding fork requirement. Current
cluster installs use the official wheel and the stock color recipe.
[Current cluster handoff](../cluster_reproduction/CLUSTER_HANDOFF.md)

The original-prior API is pinned to
`AKTKN/chromobius@1332b24387d3fca0fe9788201594ed6b0ae65345` on top of
Chromobius 1.1.1 (`efae0325e4a8fc13be981434d38e499aa06b989f`). The
package reports version 1.1.1 and `original_prior_api_version == 1`.
The [native cost contract](CHROMOBIUS_COST.md) describes the returned score.

Use the existing `qec-decoder-sim` Conda environment. Build from the pinned
fork in [the extension requirement](../../../requirements/code-family-extension.txt).
For the verified Linux build, the compiler was GCC 11.4, with CMake 3.22.6,
Ninja 1.13.0, pybind11 2.11.2, CPython 3.12.16, and the CMake Release
configuration with IPO disabled. Those build tools can be installed into
an isolated pip target and placed on the build's `PYTHONPATH` and `PATH`.

CMake's FindPython consumes the mixed-case variable
`Python_EXECUTABLE`. Set it explicitly. The upstream wheel wrapper passes
an uppercase legacy flag, which let the first local build select system
Python 3.10 despite running the build under Conda Python 3.12. The corrected
build and native import use the Conda Python 3.12 headers and suffix.

```bash
conda run --no-capture-output -n qec-decoder-sim bash -c '
  export CMAKE_ARGS="-DPython_EXECUTABLE=$CONDA_PREFIX/bin/python -DCMAKE_BUILD_TYPE=Release -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF"
  export CMAKE_BUILD_PARALLEL_LEVEL=3
  python -m pip wheel --no-deps -r requirements/code-family-extension.txt -w build/chromobius
'
```

The verified build supplied these exact source archives to CMake via
`FETCHCONTENT_SOURCE_DIR_*` and used installed pybind11 2.11.2 headers.

| Dependency | Source revision | Archive SHA-256 |
| --- | --- | --- |
| Embedded Stim | `1320ad7eac7de34d2e9c70daa44fbc6d84174450` | `5c1cb841d465e3a60787ff91ea20e984276ed39ac9cdfebf64086a37311aebc0` |
| Embedded PyMatching | `08f4f03fc876bd3e13351b677241fc2e160b8b38` | `59ddde0e95b58b53f82cea9f7e37b62b6799a71a5a14f1df64637b9fe3364527` |
| GoogleTest release 1.12.1 | `58d77fa8070e8cec2dc1ed015d66b454c8d78850` | `c6ab3b6b33f51ef7465921f8f8c10c15d7cbc510761a15a18ad85babf6d73278` |
| pybind11 2.11.2 | `95d943ae0ebdf609bbd650d119fda539509929b6` | `83e3236452409fc9bb333a7a8545ed05c4af8b7ed0b1cbf42724e2a59d0c0003` |

The built wheel SHA-256 is
`b0997b8962e3026d7a2ad98fe19aed245b936023bcc4c28c10398d7f2cb144af`.
The installed CPython 3.12 native module SHA-256 is
`2fec6bc1a2ae3eaf8485e5b20b04603657cc14380725c1ce3c439ab35cdcf353`.
Wheel archive metadata can vary by build. Verify the import path and record
the actual binary digest in any new run.

For the stock-versus-fork gate, unpack the unmodified official Chromobius
1.1.1 wheel into an isolated directory and set `CHROMOBIUS_STOCK_PATH` to that
directory. The production adapter imports the fork from the named Conda
environment.
