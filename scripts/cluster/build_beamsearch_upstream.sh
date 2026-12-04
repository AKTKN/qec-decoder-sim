#!/usr/bin/env bash
# Build an independent wheel from the public BeamSearch source and its generated C++.
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: bash build_beamsearch_upstream.sh PYTHON WHEEL_DIRECTORY [BEAMSEARCH_GIT_CHECKOUT]" >&2
    exit 2
fi

beam_python=$1
if [[ "$beam_python" == */* ]]; then
    beam_python=$(cd -- "$(dirname -- "$beam_python")" && pwd)/$(basename -- "$beam_python")
fi
"$beam_python" -I -B -c 'import sys; assert sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12), "CPython 3.12 is required"'
mkdir -p -- "$2"
beam_output=$(cd -- "$2" && pwd)
beam_stage=$(mktemp -d "${TMPDIR:-/tmp}/beamsearch-upstream.XXXXXXXX")
trap 'rm -rf -- "$beam_stage"' EXIT

beam_commit=5100dc0520672ed2c5b3801f02e62eeb88bd3613
beam_repository=https://github.com/ionq-publications/BeamSearchDecoder.git
if [[ $# == 3 ]]; then
    beam_repo=$3
else
    beam_repo="$beam_stage/git"
    git init -q "$beam_repo"
    git -C "$beam_repo" fetch --depth=1 --no-tags "$beam_repository" "$beam_commit"
fi

git -C "$beam_repo" archive "$beam_commit" > "$beam_stage/source.tar"
[[ "$(git get-tar-commit-id < "$beam_stage/source.tar")" == "$beam_commit" ]]
beam_epoch=$(git -C "$beam_repo" show -s --format=%ct "$beam_commit")
mkdir "$beam_stage/source"
tar -xf "$beam_stage/source.tar" -C "$beam_stage/source"
cd "$beam_stage/source/decoder"
cp ../LICENSE ../THIRDPARTY-LICENSES .
LC_ALL=C find beam_search_decoder src_cpp -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$beam_stage/source.sha256"
{
    printf 'Upstream repository %s\nUpstream revision %s\n' "$beam_repository" "$beam_commit"
    cat "$beam_stage/source.sha256"
} > beam_search_decoder/UPSTREAM-SOURCE.txt

cat > pyproject.toml <<'TOML'
[build-system]
build-backend = "setuptools.build_meta"
requires = ["setuptools==84.2.1", "wheel==0.48.0", "numpy==2.5.5"]

[project]
name = "beam-search-decoder"
version = "0.1.0+upstream.5100dc0"
description = "IonQ BeamSearch decoder with standalone package metadata"
requires-python = "==3.12.*"
dependencies = ["numpy>=2.0", "scipy>=1.10", "ldpc>=2.0"]
license = "CC-BY-NC-SA-4.0"
license-files = ["LICENSE", "THIRDPARTY-LICENSES"]

[project.urls]
Source = "https://github.com/ionq-publications/BeamSearchDecoder/tree/5100dc0520672ed2c5b3801f02e62eeb88bd3613"

[tool.setuptools]
packages = ["beam_search_decoder"]

[tool.setuptools.package-data]
beam_search_decoder = ["*.pyi", "UPSTREAM-SOURCE.txt"]
TOML

cat > setup.py <<'PY'
import sys

import numpy
from setuptools import Extension, setup

setup(ext_modules=[Extension(
    "beam_search_decoder._beam_search_decoder",
    sources=["beam_search_decoder/_beam_search_decoder.cpp"],
    include_dirs=[numpy.get_include(), "src_cpp"],
    extra_compile_args=["/Ox", "/std:c++20"] if sys.platform == "win32" else ["-std=c++2a", "-O3"],
    language="c++",
)])
PY

cat > MANIFEST.in <<'MANIFEST'
recursive-include beam_search_decoder *.cpp *.pxd *.pyx *.pyi UPSTREAM-SOURCE.txt
recursive-include src_cpp *.hpp
MANIFEST

export SOURCE_DATE_EPOCH="$beam_epoch"
"$beam_python" -I -B -m pip wheel --no-deps --no-cache-dir --wheel-dir "$beam_output" "$PWD"
sha256sum --check "$beam_stage/source.sha256"
