#!/usr/bin/env bash
#PBS -N qec_benchmark
#PBS -l select=1:ncpus=96
#PBS -l walltime=24:00:00
#PBS -o logs/qec_simulation.o
#PBS -e logs/qec_simulation.e

set -euo pipefail
: "${PBS_JOBID:?Submit this script with qsub}"
cd -- "${PBS_O_WORKDIR:?Submit from the repository root}"
ulimit -s unlimited || { printf '%s\n' 'PBS job could not set an unlimited stack' >&2; exit 1; }

if [[ -n "${RESUME_CONFIG:-}" && -n "${CONFIG_FILE:-}" && "$RESUME_CONFIG" != "$CONFIG_FILE" ]]; then
    printf '%s\n' 'Conflicting CONFIG_FILE and RESUME_CONFIG.' >&2
    exit 1
fi
config=${RESUME_CONFIG:-${CONFIG_FILE:-}}
: "${config:?Set CONFIG_FILE or RESUME_CONFIG to an explicit YAML}"
[[ -f "$config" ]] || { printf 'Missing config %s\n' "$config" >&2; exit 1; }
if [[ "$config" == -* ]]; then
    config="./$config"
fi

overrides=()
append_selector() {
    local name=$1 flag=$2 raw=$3 member
    local -a members
    if [[ -z "$raw" || "$raw" == :* || "$raw" == *: || "$raw" == *::* ||
        "$raw" == *$'\n'* || "$raw" == *$'\r'* ]]; then
        printf '%s must contain one value or a colon-delimited list of nonempty values.\n' "$name" >&2
        exit 1
    fi
    IFS=: read -r -a members <<< "$raw"
    for member in "${members[@]}"; do
        overrides+=("$flag=$member")
    done
}
if [[ -n "${QEC_CPUS:-}" ]]; then
    overrides+=("--cpus=$QEC_CPUS")
fi
if [[ -v QEC_DISTANCE ]]; then
    append_selector QEC_DISTANCE --distance "$QEC_DISTANCE"
fi
if [[ -v QEC_P ]]; then
    append_selector QEC_P --p "$QEC_P"
fi
if [[ -v QEC_MAX_SHOTS ]]; then
    overrides+=("--max-shots=$QEC_MAX_SHOTS")
fi
if [[ -v QEC_MAX_ERRORS ]]; then
    overrides+=("--max-errors=$QEC_MAX_ERRORS")
fi
if [[ -v QEC_TARGET_RELATIVE_CI_HALF_WIDTH ]]; then
    overrides+=("--target-relative-ci-half-width=$QEC_TARGET_RELATIVE_CI_HALF_WIDTH")
fi
if [[ -v QEC_MEMORY_LIMIT ]]; then
    overrides+=("--memory-limit=$QEC_MEMORY_LIMIT")
fi
if [[ -v QEC_LOG_LEVEL ]]; then
    overrides+=("--log-level=$QEC_LOG_LEVEL")
fi

if [[ -n "${CONDA_BASE:-}" ]]; then
    qec_conda_base=$CONDA_BASE
elif command -v conda >/dev/null 2>&1; then
    qec_conda_base=$(conda info --base)
else
    printf '%s\n' 'Load the site Conda module or supply CONDA_BASE' >&2
    exit 1
fi
source "$qec_conda_base/etc/profile.d/conda.sh"
conda activate "${QEC_CONDA_ENV:-qec-decoder-sim}"
export PYTHONNOUSERSITE=1
unset PYTHONPATH
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 RAYON_NUM_THREADS=1

revision=$(python -I -m qec_decoder_sim.benchmark.deployment verify --checkout "$PWD" --log-identity)
printf 'PBS job=%s host=%s revision=%s config=%s\n' "$PBS_JOBID" "$(hostname)" "$revision" "$config"
args=(run "$config" --revision "$revision" "${overrides[@]}")
exec python -I -m qec_decoder_sim.benchmark "${args[@]}"
