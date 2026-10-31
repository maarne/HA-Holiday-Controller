#!/bin/sh
# Publish exactly one tested commit after GitLab's manual approval gate.
# Never echo credentials, disable SSH verification, force-push, or mirror refs.
set -eu

: "${CI_COMMIT_SHA:?This script requires a GitLab pipeline commit}"
: "${CI_DEFAULT_BRANCH:?Missing GitLab default branch}"
: "${GITHUB_DEPLOY_KEY:?Configure a protected File variable}"
: "${GITHUB_KNOWN_HOSTS:?Configure a protected File variable}"

if [ "${CI_PIPELINE_SOURCE:-}" != push ] ||
   [ "${CI_COMMIT_BRANCH:-}" != "$CI_DEFAULT_BRANCH" ] ||
   [ "${CI_COMMIT_REF_PROTECTED:-}" != true ]; then
  echo "Publishing is restricted to protected default-branch push pipelines." >&2
  exit 1
fi
if [ ! -s "$GITHUB_DEPLOY_KEY" ] || [ ! -s "$GITHUB_KNOWN_HOSTS" ]; then
  echo "GitHub credentials/known-hosts File variables are missing or empty." >&2
  exit 1
fi

# An older pipeline must not publish after a newer commit reaches GitLab.
git fetch --no-tags origin "$CI_DEFAULT_BRANCH"
if [ "$(git rev-parse FETCH_HEAD)" != "$CI_COMMIT_SHA" ]; then
  echo "This pipeline is outdated. Run publishing from the latest default-branch pipeline." >&2
  exit 1
fi

chmod 600 "$GITHUB_DEPLOY_KEY"
export GIT_SSH_COMMAND="ssh -F /dev/null -i \"$GITHUB_DEPLOY_KEY\" -o IdentitiesOnly=yes -o BatchMode=yes -o UserKnownHostsFile=\"$GITHUB_KNOWN_HOSTS\" -o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=yes"

# Use an explicit refspec: no local branch assumptions, tags or ref deletions.
# GitHub rejects divergent history rather than overwriting independent changes.
git push git@github.com:maarne/HA-Holiday-Controller.git "$CI_COMMIT_SHA:refs/heads/main"
