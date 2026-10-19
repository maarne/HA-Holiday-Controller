#!/usr/bin/env bash
# Lint and format check (ruff) in a container — no local Python needed.
set -euo pipefail
cd "$(dirname "$0")/.."

CACHE_VOLUME="${PIP_CACHE_VOLUME:-holiday-pip-cache}"
docker volume create "$CACHE_VOLUME" >/dev/null 2>&1 || true

docker run --rm \
  -v "$PWD":/src \
  -w /src \
  -v "$CACHE_VOLUME":/root/.cache/pip \
  -e RUFF_CACHE_DIR=/tmp/ruff-cache \
  python:3.14-slim \
  sh -c '
    set -e
    pip install --quiet -r requirements_test.txt
    ruff check --fix .
    ruff check .
    ruff format .
    ruff format --check .
  '
