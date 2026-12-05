#!/usr/bin/env bash
#PBS -N qec-sim-test
#PBS -l select=1:ncpus=8:mem=8gb:host=CPUcluster040
#PBS -o logs/qec-sim-test.o
#PBS -e logs/qec-sim-test.e

set -euo pipefail
cd "${PBS_O_WORKDIR:?Submit from the repository root}"
# This legacy pilot uses eight CPUs including the coordinator.
if [[ -z ${CONFIG_FILE:-} && -z ${RESUME_CONFIG:-} ]]; then
    export CONFIG_FILE=reproduction/surface_code/configs/pilot.yaml
fi
exec bash "$PWD/scripts/cluster/cluster_run_apptainer.sh"
