#!/bin/sh
set -eu

if [ "$#" -eq 0 ]; then
    printf '%s\n' 'Usage: package_doctor.sh PYTHON [--source PACKAGE] [PACKAGE ...]' >&2
    exit 2
fi

python=$1
shift
exec "$python" -I -B "$(dirname "$0")/package_doctor.py" "$@"
