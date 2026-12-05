# Install the simulator and selected decoders

For the shared container virtual environment and ordinary qsub, see the
[Apptainer workflow](APPTAINER.md).

Use a user-owned environment with a compatible Python on the host that will
run the jobs. The tested combination is CPython 3.12.16 on Linux x86-64 with
glibc 2.35. If the login node cannot run Python, use the compute environment
for installation and checks. Set `SIM`, `CATALOG` and `MERO` to the absolute
paths of the simulator, benchmark catalog and MERO checkouts. Check out the
compatible revisions named in the campaign's cluster guide. After installing,
the Python packages run from the selected environment.

## Install online

Run these commands with the intended Python active. Use the constraints file
to keep the tested shared numerical and parser versions across installs. Each
command also works without `-c "$CONSTRAINTS"` if you are resolving a different
compatible environment.

```sh
CONSTRAINTS="$SIM/docs/development/package_first/constraints-py312-linux-x86_64.txt"
python -m pip install -c "$CONSTRAINTS" "$SIM[benchmark]"
python -m pip install -c "$CONSTRAINTS" "$CATALOG"  # for catalog inputs
python -m pip install -c "$CONSTRAINTS" "$MERO"     # for MERO cases
python -m pip install -c "$CONSTRAINTS" --only-binary=:all: 'relay-bp==0.3.0'
python -m pip install -c "$CONSTRAINTS" --index-url https://pypi.org/simple \
  --only-binary=:all: 'tesseract-decoder===0.1.1.dev20261117025421'
```

The base simulator supports registry discovery without loading decoder
extensions. `benchmark` retains PyMatching 2.4.0 for existing callers and
adds Parquet and runtime dependencies. `matching`, `relay`, `chromobius`
and `tesseract` are individual simulator extras. `analysis` installs report
dependencies and `full` remains the legacy convenience extra. To add a
standard engine to an existing environment, install its distribution
directly. Use the official Chromobius wheel with `chromobius_stock`.

```sh
python -m pip install -c "$CONSTRAINTS" --only-binary=:all: 'pymatching==2.4.0'
python -m pip install -c "$CONSTRAINTS" --only-binary=:all: 'chromobius==1.1.1'
```

MERO builds its C++17 extension through scikit-build-core and pybind11. A
local build uses a C++17 compiler, CMake 3.23 or newer, and a build backend
such as Make or Ninja. In the tested online install pip acquired the CMake
build dependency automatically. A compatible prebuilt MERO wheel needs
only the runtime dependencies.

### PriorTilt

Install the upstream PriorTilt Rust package from the pinned decoder
subdirectory. This route uses Git, a Rust compiler, Cargo and a linker.
PEP 517 installs maturin in its build environment. The local test used
Rust/Cargo 1.89.0 and maturin 1.16.0. Setting a one-job Cargo build caps
build concurrency.

```sh
PRIORTILT='git+https://github.com/ionq-publications/PriorTiltDecoder.git@8eefd37d694b5942fe60ec6d5c82ce97f3d2a450#subdirectory=decoder'
CARGO_BUILD_JOBS=1 python -m pip install -c "$CONSTRAINTS" "$PRIORTILT"
```

Keep the PriorTilt wheel and its CC BY-NC-SA 4.0 license in your permitted
research environment. [PriorTilt source](https://github.com/ionq-publications/PriorTiltDecoder/tree/8eefd37d694b5942fe60ec6d5c82ce97f3d2a450/decoder)

### Check platform and imports

The doctor reports the selected interpreter, ABI, architecture, C library,
pip-compatible tags, and the actual paths and SHA-256 values of requested
modules. Run it without package names to inspect the host before installation.
Use `--source` to check the build tools for MERO or PriorTilt. Each requested
package imports in its own process, and the command returns a failure status
for a missing package or failed import.

```sh
PYTHON=$(python -c 'import sys; print(sys.executable)')
sh "$SIM/scripts/cluster/package_doctor.sh" "$PYTHON" \
  --source mero-bp --source priortilt-rs
sh "$SIM/scripts/cluster/package_doctor.sh" "$PYTHON" \
  qec-decoder-sim qec-benchmark-catalog mero-bp relay-bp priortilt-rs \
  beam-search-decoder tesseract-decoder
```

### Tesseract

For a standalone Tesseract campaign, use the selected Python environment and
install the public Tesseract binding and simulator. Keep an already installed
compatible Tesseract distribution and skip its installation command. From
the simulator checkout, use `python -m pip install '.[benchmark]'`.

```sh
python -m pip install --index-url https://pypi.org/simple --only-binary=:all: \
  'tesseract-decoder===0.1.1.dev20261117025421'
python -m pip install "$SIM[benchmark]"
python -m pip check
```

The tested official Tesseract artifact is
`tesseract_decoder-0.1.1.dev20261117025421-cp312-cp312-manylinux_2_35_x86_64.whl`
with SHA-256 `24764b36bfbd7b5cacf9ea3f601d4141b8bfe6cfd928b83d84964c834e0149e0`.
The isolated adapter requires 64-bit Linux. The tested wheel uses the
CPython 3.12 ABI, glibc 2.35 or newer, and a C++ runtime providing
`GLIBCXX_3.4.30` and `CXXABI_1.3.13`. Pip selects wheels matching the
interpreter and platform tags. A compatible official source build can
also be installed using the upstream packaging workflow. Verify the
installed API and module identity in campaign preparation and preflight.
[Official PyPI release](https://pypi.org/project/tesseract-decoder/0.1.1.dev20261117025421/#files)

Select `tesseract_upstream` for native DEM benchmarks. Select
`tesseract_upstream_matrix` for comparison on a shared matrix model.
Both adapters load the native extension in a dedicated child process to
isolate its floating-point environment from the sampler and other decoders.
[Configurations, CLI commands and PBS](../extended_decoders/tesseract.md)

The historical `tesseract_matrix` case uses the patched wheel and metadata
contract in the `qec-platform-extended-pbs.tar.gz` reproduction environment.
[Historical native release](../extended_decoders/native_sources.md)

### BeamSearch

The stock adapter uses an isolated process on 64-bit Linux. Select the
environment's Python and a compiler with C++20 support.
From an external source directory, build the official repository revision
with its documented procedure.

```sh
git clone https://github.com/ionq-publications/BeamSearchDecoder.git
cd BeamSearchDecoder
git checkout 5100dc0520672ed2c5b3801f02e62eeb88bd3613
python -m pip install -r requirements.txt
cd decoder
python setup.py build_ext --inplace
```

The official requirements include `stimbposd==0.1.0`, whose dependency
metadata requires NumPy 2.2.6 or earlier. The shared simulator constraints
pin NumPy 2.5.5, so install the stock build in a separate environment if
your active workload needs that pin. The tested build used CPython 3.12.16,
GCC 11.4, Cython 3.3.2 and NumPy 2.2.6 on Linux x86-64.

The build writes the extension into the checkout's `decoder/` directory.
Cython can regenerate the tracked `_beam_search_decoder.cpp` during the
documented build. The setup file, wrapper and handwritten C++ headers
can be checked against the pinned revision.
Register that directory with the selected interpreter by writing its
absolute path to a `.pth` file in the environment's site-packages. The
file contains one path line. Keep the checkout at a stable path visible
from every node that runs the benchmark.

```sh
# From the BeamSearch checkout's decoder/ directory.
BEAM_DECODER_DIR="$(pwd -P)"
python - "$BEAM_DECODER_DIR" <<'PY'
import sys
import sysconfig
from pathlib import Path

root = Path(sys.argv[1]).resolve(strict=True)
if not (root / "beam_search_decoder" / "__init__.py").is_file():
    raise ValueError(f"BeamSearch package is missing from {root}")
if "\n" in str(root) or "\r" in str(root):
    raise ValueError("The checkout path must fit on one .pth line")
site = Path(sysconfig.get_path("purelib"))
(site / "beamsearch_upstream_checkout.pth").write_text(str(root) + "\n", encoding="utf-8")
PY

# Check normal imports from outside the external decoder's source directory.
cd "$SIM"
python -I - "$BEAM_DECODER_DIR" <<'PY'
import sys
from pathlib import Path

import beam_search_decoder
from beam_search_decoder import _beam_search_decoder

expected = Path(sys.argv[1]).resolve() / "beam_search_decoder"
for module in (beam_search_decoder, _beam_search_decoder):
    origin = Path(module.__file__).resolve()
    print(origin)
    if origin.parent != expected:
        raise SystemExit(f"BeamSearch is loaded from {origin}, expected {expected}")
PY
sh "$SIM/scripts/cluster/package_doctor.sh" "$(command -v python)" beamsearch-stock
python -m pip install '.[benchmark]'
python -m pip check
```

An existing patched package can take precedence over the path entry.
If the reported module origin belongs to that package, use a clean
environment for the stock build and keep the existing environment for
historical runs. A successful in-place build can have no distribution
metadata. The doctor reports the actual wrapper and extension origins,
hashes and any available distribution and checkout provenance. The
upstream build, license and third-party notices stay with the external
checkout. [Official build procedure and license](https://github.com/ionq-publications/BeamSearchDecoder/blob/5100dc0520672ed2c5b3801f02e62eeb88bd3613/README.md)

Select `beamsearch_stock_matrix` in new campaigns to use the public
binding. `beamsearch_matrix` remains the historical instrumented adapter for
`beam-search-decoder==0.1.0+qec.1` or a package with its reviewed native
contract v1. The retired `beamsearch_upstream_matrix` uses its recorded
simulator revision and decoder environment for continuation.
[Campaigns and migration](../extended_decoders/beamsearch-stock.md) ·
[Historical native release](../extended_decoders/native_sources.md)

## Install or replace individual wheels offline

On a compatible connected host, build the project and source-only wheels,
and download the published engine wheels into an ordinary directory. A
catalog checkout is needed here only if you want a catalog wheel. Include
only the packages and build commands your experiment needs.

```sh
WHEELS="$PWD/wheels"
mkdir -p "$WHEELS"
CMAKE_BUILD_PARALLEL_LEVEL=1 python -m pip wheel -c "$CONSTRAINTS" \
  --wheel-dir "$WHEELS" "$SIM[benchmark]" "$CATALOG" "$MERO"
python -m pip download -c "$CONSTRAINTS" --index-url https://pypi.org/simple \
  --only-binary=:all: --no-deps --dest "$WHEELS" \
  'relay-bp==0.3.0' 'chromobius==1.1.1' 'pymatching==2.4.0' \
  'tesseract-decoder===0.1.1.dev20261117025421'
CARGO_BUILD_JOBS=1 python -m pip wheel -c "$CONSTRAINTS" \
  --wheel-dir "$WHEELS" "$PRIORTILT"
```

Transfer the required wheels and their hashes and notices. On the compute
host, point `WHEELS` and `CONSTRAINTS` at the transferred directory and
constraints file. For an update, transfer the changed wheel and any changed
dependencies. Select the wheels for the engines in your campaign.

The PriorTilt source build leaves its top-level license outside the wheel.
Keep the pinned source license alongside that wheel. [PriorTilt license](https://github.com/ionq-publications/PriorTiltDecoder/blob/8eefd37d694b5942fe60ec6d5c82ce97f3d2a450/LICENSE)

```sh
python -m pip install --no-index --find-links "$WHEELS" -c "$CONSTRAINTS" \
  'qec-decoder-sim[benchmark]' qec-benchmark-catalog
python -m pip install --no-index --find-links "$WHEELS" -c "$CONSTRAINTS" \
  mero-bp relay-bp priortilt-rs \
  'tesseract-decoder===0.1.1.dev20261117025421'
python -m pip check
```

Run the same import check on the target host. Use `prepare --offline` when
the catalog data are already cached or staged. The wheels install Python
packages. Stage any separately retrieved scientific inputs before starting
simulation jobs.

## Update a single decoder and prepare again

Finish jobs using the installed environment first. Use separate environments
if old and new jobs need to run concurrently. If shared dependencies are
unchanged, reinstall just MERO from a local checkout or a compatible wheel.
Native C++ edits require recompilation. A Python editable install alone
does not recompile the extension.

```sh
python -m pip install --no-deps --force-reinstall "$MERO"
# Or reinstall one compatible wheel.
python -m pip install --no-deps --force-reinstall \
  /absolute/path/to/mero_bp-0.1.0.dev0-cp312-cp312-linux_x86_64.whl
python -m pip check
sh "$SIM/scripts/cluster/package_doctor.sh" "$PYTHON" mero-bp
```

Prepare into a new directory with the same campaign and desired runtime.
The new lock records the installed case implementations. Retain the old
lock and existing results for readback or continuation in their matching
environment. A changed MERO implementation gets a distinct case ID in
a compatible point store. An unchanged case can reuse its committed
prefix. A changed sampler or other shared numerical dependency can change
additional identities.

```sh
qec-benchmark prepare campaign.v4.yaml --output prepared-new/benchmark.lock.json
qec-benchmark preflight --lock prepared-new/benchmark.lock.json --runtime runtime.pbs.yaml
qec-benchmark submit --lock prepared-new/benchmark.lock.json --runtime runtime.pbs.yaml --dry-run
```
