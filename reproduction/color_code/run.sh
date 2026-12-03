#!/usr/bin/env bash
set -euo pipefail
family_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ $# == 0 ]]; then
    set -- "$family_dir/configs/pilot.yaml"
fi
exec bash "$family_dir/../common/run.sh" "$@"
