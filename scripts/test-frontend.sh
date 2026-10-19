#!/usr/bin/env bash
# Dependency-free Node smoke tests; no npm install or bundler needed.
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD":/src -w /src node:24-alpine \
  node --test tests/frontend/holiday-card.test.cjs
