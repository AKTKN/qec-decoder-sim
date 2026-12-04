#!/bin/bash
#PBS -N fetch_circuits
#PBS -l select=1:ncpus=1
#PBS -l walltime=00:10:00
#PBS -o logs/fetch_circuits.o
#PBS -e logs/fetch_circuits.e

set -euo pipefail

cd "${PBS_O_WORKDIR}"

source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate qec-decoder-sim

python -m reproduction.common.references fetch --role circuit

python -m reproduction.common.references verify --role circuit