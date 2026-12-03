#!/usr/bin/env bash
set -euo pipefail

if (( $# == 0 )); then
    set -- "$(dirname -- "${BASH_SOURCE[0]}")/baseline_10k.yaml"
fi
exec python -m qec_decoder_sim.benchmark run "$@"
