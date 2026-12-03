#!/usr/bin/env bash
#PBS -N qec_sim_local
#PBS -l select=1:ncpus=8
#PBS -l walltime=24:00:00
#PBS -o logs/qec_simulation_local.o
#PBS -e logs/qec_simulation_local.e

set -euo pipefail

# Set the experiment YAML relative to the repository root or use an absolute path.
export CONFIG_FILE='reproduction/surface_code/configs/pilot.yaml'
# Set CONDA_BASE here if the compute node cannot find conda on PATH.
# export CONDA_BASE='/path/to/conda'

exec bash "${PBS_O_WORKDIR:?Submit from the repository root}/scripts/cluster/cluster_run_simulation.sh"
