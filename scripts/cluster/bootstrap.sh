#!/usr/bin/env bash
# Build and install the benchmark on a site-approved login or build node.
set -euo pipefail

qec_repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
qec_env=qec-decoder-sim
qec_mode=online
case "${1:-}" in
    '') ;;
    --offline|--verify-only) qec_mode="${1#--}"; shift ;;
    -h|--help)
        printf '%s\n' 'Usage: bootstrap.sh [--offline | --verify-only]' \
            'Offline mode requires an existing environment with approved native packages.' \
            'Verify-only checks a previous wheel installation and performs no installation.'
        exit 0
        ;;
    *) printf 'Unknown bootstrap option: %s\n' "$1" >&2; exit 2 ;;
esac
(( $# == 0 )) || { printf '%s\n' 'Pass at most one bootstrap mode.' >&2; exit 2; }
if [[ -n "${PBS_JOBID:-}" && "$qec_mode" != verify-only ]]; then
    printf '%s\n' 'Bootstrap installs on a login or site-approved build node outside PBS jobs.' >&2
    exit 2
fi

if [[ -n "${CONDA_BASE:-}" ]]; then
    qec_conda_base="$CONDA_BASE"
elif command -v conda >/dev/null 2>&1; then
    qec_conda_base=$(conda info --base)
else
    printf '%s\n' 'Load the site Conda module or set CONDA_BASE.' >&2
    exit 1
fi
qec_conda_sh="$qec_conda_base/etc/profile.d/conda.sh"
[[ -r "$qec_conda_sh" ]] || { printf 'Conda activation script missing: %s\n' "$qec_conda_sh" >&2; exit 1; }
# shellcheck source=/dev/null
source "$qec_conda_sh"
export PYTHONNOUSERSITE=1
unset PYTHONPATH
qec_verify="$qec_repo/src/qec_decoder_sim/benchmark/deployment.py"
"$qec_conda_base/bin/python" -I "$qec_verify" check-checkout --checkout "$qec_repo"

if ! conda activate "$qec_env"; then
    if [[ "$qec_mode" != online ]]; then
        printf 'Mode %s requires an existing %s Conda environment.\n' "$qec_mode" "$qec_env" >&2
        exit 1
    fi
    if [[ "$(uname -s)-$(uname -m)" == Linux-x86_64 ]]; then
        conda create --yes --name "$qec_env" --file "$qec_repo/requirements/locks/conda-linux-64.explicit.txt"
    else
        conda env create --file "$qec_repo/environment.yml"
    fi
    conda activate "$qec_env"
fi
export PATH="$CONDA_PREFIX/bin:$PATH"
qec_python="$CONDA_PREFIX/bin/python"
"$qec_python" -I -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' ||
    { printf '%s\n' 'The cluster wheel requires Python 3.12 in qec-decoder-sim.' >&2; exit 1; }
if [[ "$qec_mode" == verify-only ]]; then
    "$qec_python" -I -m pip check
    exec "$qec_python" -I -m qec_decoder_sim.benchmark.deployment verify --checkout "$qec_repo"
fi

qec_jobs=${QEC_BUILD_JOBS:-3}
[[ "$qec_jobs" =~ ^[1-4]$ ]] || { printf '%s\n' 'QEC_BUILD_JOBS must be between 1 and 4.' >&2; exit 2; }
qec_build="$qec_repo/build/cluster"
mkdir -p -- "$qec_build"
qec_staging=$(mktemp -d "$qec_build/install.XXXXXXXX")
exec > >(tee "$qec_staging/bootstrap.log") 2>&1
printf 'Cluster bootstrap mode=%s prefix=%s log=%s\n' "$qec_mode" "$CONDA_PREFIX" "$qec_staging/bootstrap.log"
git -C "$qec_repo" rev-parse HEAD
"$qec_python" -I -VV
uname -sm
if [[ "$qec_mode" == online ]]; then
    "$qec_python" -I -m pip install -r "$qec_repo/requirements/cluster-runtime.txt"
fi
"$qec_python" -I "$qec_verify" check-native runtime
if ! "$qec_python" -I "$qec_verify" check-native relay; then
    [[ "$qec_mode" == online ]] || { printf '%s\n' 'Offline mode requires the pinned Relay VCS install.' >&2; exit 1; }
    command -v rustc >/dev/null && command -v cargo >/dev/null ||
        { printf '%s\n' 'Install Rust and Cargo >=1.92 in qec-decoder-sim before bootstrapping.' >&2; exit 1; }
    rustc --version
    cargo --version
    rustc --version | "$qec_python" -I -c '
import re, sys
version = re.match(r"rustc (\d+)\.(\d+)\.", sys.stdin.read())
sys.exit(not version or tuple(map(int, version.groups())) < (1, 92))
' || { printf '%s\n' 'The pinned Relay build requires Rust >=1.92.' >&2; exit 1; }
    qec_relay=$(grep -E '^relay-bp @ git\+https://' "$qec_repo/requirements/benchmark-baseline.txt")
    CARGO_BUILD_JOBS="$qec_jobs" MATURIN_PEP517_ARGS=--locked \
        "$qec_python" -I -m pip install --force-reinstall --no-deps "$qec_relay"
    "$qec_python" -I "$qec_verify" check-native relay
fi
if ! "$qec_python" -I "$qec_verify" check-native chromobius; then
    [[ "$qec_mode" == online ]] || { printf '%s\n' 'Offline mode requires the approved Chromobius fork.' >&2; exit 1; }
    if [[ "$qec_staging" =~ [[:space:]] || "$CONDA_PREFIX" =~ [[:space:]] ]]; then
        printf '%s\n' 'The pinned Chromobius build requires build and environment paths without whitespace.' >&2
        exit 1
    fi
    qec_tools="$qec_staging/chromobius-tools"
    "$qec_python" -I -m pip install --target "$qec_tools" -r "$qec_repo/requirements/cluster-chromobius-build.txt"
    qec_embedded=$("$qec_python" -I "$qec_verify" prepare-chromobius-sources "$qec_staging/chromobius-deps")
    (
        cd -- "$qec_staging"
        export PYTHONPATH="$qec_tools" PATH="$qec_tools/bin:$PATH"
        cmake --version
        ninja --version
        "${CXX:-c++}" --version
        export CMAKE_BUILD_PARALLEL_LEVEL="$qec_jobs"
        export CMAKE_ARGS="-DPython_EXECUTABLE=$qec_python -DCMAKE_BUILD_TYPE=Release -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF -DCMAKE_DISABLE_FIND_PACKAGE_GTest=ON -DCMAKE_DISABLE_FIND_PACKAGE_pybind11=ON $qec_embedded"
        "$qec_python" -m pip install --no-build-isolation --force-reinstall --no-deps \
            -r "$qec_repo/requirements/code-family-extension.txt"
    )
    "$qec_python" -I "$qec_verify" check-native chromobius
fi

if "$qec_python" -I -m qec_decoder_sim.benchmark.deployment verify --checkout "$qec_repo"; then
    "$qec_python" -I -m pip check
    printf '%s\n' 'Reusing the verified cluster installation.'
    exit 0
fi
qec_source="$qec_staging/source"
qec_wheelhouse="$qec_staging/wheelhouse"
mkdir -p -- "$qec_source" "$qec_wheelhouse"
git -C "$qec_repo" archive HEAD -- pyproject.toml README.md src | tar -xf - -C "$qec_source"
"$qec_python" -I -m build --wheel --no-isolation --outdir "$qec_wheelhouse" "$qec_source"
qec_wheels=("$qec_wheelhouse"/qec_decoder_sim-*.whl)
[[ ${#qec_wheels[@]} == 1 && -f "${qec_wheels[0]}" ]] ||
    { printf '%s\n' 'Expected exactly one qec-decoder-sim project wheel.' >&2; exit 1; }
qec_wheel=${qec_wheels[0]}
sha256sum "$qec_wheel"
"$qec_python" -I -m pip install --no-index --no-deps --force-reinstall "$qec_wheel"
"$qec_python" -I -m pip check
(
    cd -- "$qec_staging"
    "$qec_python" -I -m qec_decoder_sim.benchmark.deployment record --checkout "$qec_repo" --wheel "$qec_wheel"
    "$qec_python" -I -m qec_decoder_sim.benchmark.deployment verify --checkout "$qec_repo"
)
