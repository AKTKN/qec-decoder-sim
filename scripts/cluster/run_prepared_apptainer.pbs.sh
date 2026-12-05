#!/usr/bin/env bash
#PBS -N qec-prepared
#PBS -l select=1:ncpus=2:mem=4gb
#PBS -l walltime=00:20:00
#PBS -o logs/qec-prepared.o
#PBS -e logs/qec-prepared.e

set -euo pipefail
cd "${PBS_O_WORKDIR:?Submit this script with qsub}"
ulimit -s unlimited
QEC_EXEC=${QEC_EXEC:-$HOME/containers/qec-decoder/bin/qec-exec}
: "${LOCK_FILE:?Set LOCK_FILE to the prepared campaign lock}"
: "${RUNTIME_FILE:?Set RUNTIME_FILE to the local runtime YAML}"
"$QEC_EXEC" --check-pbs "${QEC_CPUS:-2}" "${QEC_MEMORY_GIB:-4}"
if [[ ${PREFLIGHT_ONLY:-0} == 1 ]]; then
    exec "$QEC_EXEC" qec-benchmark preflight --lock "$LOCK_FILE" --runtime "$RUNTIME_FILE"
fi
exec "$QEC_EXEC" qec-benchmark run --lock "$LOCK_FILE" --runtime "$RUNTIME_FILE"
