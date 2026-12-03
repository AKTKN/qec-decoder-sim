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
args=(run "$config" --revision "$revision")
if [[ -n "${QEC_CPUS:-}" ]]; then
    args+=(--cpus "$QEC_CPUS")
fi
exec python -I -m qec_decoder_sim.benchmark "${args[@]}"
