#!/bin/sh
# Build the environments the tools need, inside this scripts/ folder.
# Versions are pinned to the ones verified on 2026-12-21; fflate's
# version matters because z payloads must match the site byte-for-byte.
set -eu
cd "$(dirname "$0")"

if [ ! -x .venv-romaji/bin/python ]; then
    python3 -m venv .venv-romaji
    mkdir -p .tmp .pip-cache
    TMPDIR="$PWD/.tmp" PIP_CACHE_DIR="$PWD/.pip-cache" \
        .venv-romaji/bin/pip install \
        "cutlet==0.5.2" "fugashi==1.5.2" "unidic-lite==1.0.8"
    rm -rf .tmp .pip-cache
fi

if [ ! -d node-deps/node_modules/fflate ]; then
    npm install --no-save --prefix ./node-deps "fflate@0.8.4"
fi

python3 selftest.py
