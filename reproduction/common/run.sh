#!/usr/bin/env bash
set -euo pipefail
qec_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
if [[ $# != 1 ]]; then
    printf '%s\n' 'Usage: bash reproduction/common/run.sh CONFIG' >&2
    exit 2
fi
export PYTHONNOUSERSITE=1
unset PYTHONPATH
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 RAYON_NUM_THREADS=1
revision=$(python -I -m qec_decoder_sim.benchmark.deployment verify --checkout "$qec_root")
args=(run "$1" --revision "$revision")
if [[ -n "${QEC_CPUS:-}" ]]; then
    args+=(--cpus "$QEC_CPUS")
fi
exec python -I -m qec_decoder_sim.benchmark "${args[@]}"
