#!/usr/bin/env bash
# Run hassfest (Home Assistant integration validator) against this repository.
# Same invocation as the official home-assistant/actions hassfest action.
set -euo pipefail
cd "$(dirname "$0")/.."

docker run --rm -v "$PWD":/github/workspace ghcr.io/home-assistant/hassfest:latest
