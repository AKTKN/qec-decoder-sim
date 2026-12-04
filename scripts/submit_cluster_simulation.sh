#!/usr/bin/env bash
#PBS -N qec-sim-test
#PBS -l select=1:ncpus=96:host=CPUcluster040
#PBS -o logs/qec-sim-test.o
#PBS -e logs/qec-sim-test.e

cd "$PBS_O_WORKDIR"
set -euo pipefail

ulimit -s unlimited

# Activate environment if needed
CONDA_ENV="qec-decoder-sim"
source activate ${CONDA_ENV}


# Set the experiment YAML relative to the repository root or use an absolute path.
export CONFIG_FILE='reproduction/surface_code/configs/pilot.yaml'
# Set CONDA_BASE here if the compute node cannot find conda on PATH.
# export CONDA_BASE='/path/to/conda'

exec bash "${PBS_O_WORKDIR:?Submit from the repository root}/scripts/cluster/cluster_run_simulation.sh"
