#!/usr/bin/env bash
set -euo pipefail

example_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if (( $# > 0 )); then
    config=$1
    shift
else
    config="$example_dir/small.yaml"
fi
exec python -m qec_decoder_sim.benchmark run "$config" "$@"
