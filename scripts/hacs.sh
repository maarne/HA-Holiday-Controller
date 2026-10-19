#!/usr/bin/env bash
# Repository-local HACS validation, using the official HACS action image's code.
#
# The HACS action itself (ghcr.io/hacs/action) validates over the GitHub API and so
# cannot run against a GitLab remote. This runs the parts that only need the
# repository contents: the hacs.json and manifest.json schemas, local brand assets
# and the required information file. Run the official action on a GitHub mirror for
# the API-backed checks (topics, description, license, archived, brands CDN).
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${HACS_ACTION_IMAGE:-ghcr.io/hacs/action:main}"

docker run --rm \
  -v "$PWD":/repo:ro \
  --entrypoint python3 \
  "$IMAGE" /repo/scripts/hacs_validate.py /repo
