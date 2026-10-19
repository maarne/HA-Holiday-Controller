#!/usr/bin/env bash
# Run the test suite in a container (HA 2026.10 needs Python >= 3.14.2).
# Usage: scripts/test.sh [extra pytest args]
set -euo pipefail
cd "$(dirname "$0")/.."

CACHE_VOLUME="${PIP_CACHE_VOLUME:-holiday-pip-cache}"
docker volume create "$CACHE_VOLUME" >/dev/null 2>&1 || true

docker run --rm \
  -v "$PWD":/src \
  -w /src \
  -v "$CACHE_VOLUME":/root/.cache/pip \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e COVERAGE_FILE=/tmp/.coverage \
  -e "PYTEST_ADDOPTS=-o cache_dir=/tmp/pytest-cache" \
  python:3.14-slim \
  sh -c '
    set -e
    pip install --quiet -r requirements_test.txt
    exec python -m pytest tests -vv \
      --cov=custom_components.holiday_controller \
      --cov-report=term-missing \
      --cov-fail-under=90 \
      "$@"
  ' -- "$@"
