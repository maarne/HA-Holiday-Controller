#!/usr/bin/env python3
"""Release only an approved, tested tag. Never move refs or overwrite releases."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "maarne/HA-Holiday-Controller"
REMOTE = f"git@github.com:{REPO}.git"


class ReleaseError(Exception):
    """Operator-facing error without credentials or API response bodies."""


def git(*args):
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def api(method, path, token, payload=None):
    request = Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "holiday-controller-release",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as err:
        if method == "GET" and err.code == 404:
            return None
        raise ReleaseError(
            f"GitHub API returned HTTP {err.code}; "
            "check GH_TOKEN and repository permissions"
        ) from None
    except URLError:
        raise ReleaseError("Unable to reach the GitHub release API") from None


def release(env=None):
    env = os.environ if env is None else env
    tag = env.get("CI_COMMIT_TAG", "")
    if (
        env.get("CI_PIPELINE_SOURCE") != "push"
        or env.get("CI_COMMIT_REF_PROTECTED") != "true"
        or not re.fullmatch(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", tag)
    ):
        raise ReleaseError(
            "Only protected stable-version tag push pipelines can release"
        )
    sha, branch = env.get("CI_COMMIT_SHA", ""), env.get("CI_DEFAULT_BRANCH", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or not branch:
        raise ReleaseError("Missing or invalid pipeline commit/default branch")
    token = env.get("GH_TOKEN", "")
    if not token:
        raise ReleaseError("Configure protected GH_TOKEN scoped to github-release")
    for key in ("GITHUB_DEPLOY_KEY", "GITHUB_KNOWN_HOSTS"):
        if (
            not env.get(key)
            or not Path(env[key]).is_file()
            or not Path(env[key]).stat().st_size
        ):
            raise ReleaseError(
                f"Configure nonempty protected File variable {key} "
                "scoped to github-release"
            )
    version = json.loads(
        (ROOT / "custom_components/holiday_controller/manifest.json").read_text()
    )["version"]
    if tag != f"v{version}":
        raise ReleaseError("Release tag must exactly match manifest version")
    changelog = (ROOT / "CHANGELOG.md").read_text()
    section = re.search(
        rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\s*\n(.*?)(?=^## |\Z)",
        changelog,
        re.M | re.S,
    )
    if not section or not section[1].strip():
        raise ReleaseError(
            "A dated changelog section is required for the release version"
        )

    # Quote File-variable paths as SSH command arguments, never key contents.
    import shlex

    Path(env["GITHUB_DEPLOY_KEY"]).chmod(0o600)
    os.environ["GIT_SSH_COMMAND"] = " ".join(
        shlex.quote(part)
        for part in [
            "ssh",
            "-F",
            "/dev/null",
            "-i",
            env["GITHUB_DEPLOY_KEY"],
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            f"UserKnownHostsFile={env['GITHUB_KNOWN_HOSTS']}",
            "-o",
            "GlobalKnownHostsFile=/dev/null",
            "-o",
            "StrictHostKeyChecking=yes",
        ]
    )
    git("fetch", "--no-tags", "origin", branch)
    if git("rev-parse", "FETCH_HEAD") != sha:
        raise ReleaseError("Tag is not the current GitLab default-branch tip")
    git("fetch", "--no-tags", "origin", f"refs/tags/{tag}:refs/tags/{tag}")
    if git("rev-parse", f"{tag}^{{commit}}") != sha:
        raise ReleaseError("Source tag does not match the tested pipeline commit")
    refs = {}
    for line in git(
        "ls-remote",
        REMOTE,
        "refs/heads/main",
        f"refs/tags/{tag}",
        f"refs/tags/{tag}^{{}}",
    ).splitlines():
        value, ref = line.split()
        refs[ref] = value
    if refs.get("refs/heads/main") != sha:
        raise ReleaseError(
            "Publish this exact commit to GitHub main using publish_github first"
        )
    tag_ref = f"refs/tags/{tag}"
    if tag_ref in refs and refs.get(f"{tag_ref}^{{}}", refs[tag_ref]) != sha:
        raise ReleaseError(
            "GitHub tag already points elsewhere; refusing to overwrite it"
        )
    existing = api("GET", f"releases/tags/{tag}", token)
    if existing is not None:
        if (
            tag_ref not in refs
            or existing.get("tag_name") != tag
            or existing.get("draft")
            or existing.get("prerelease")
        ):
            raise ReleaseError("Existing release needs manual review; no changes made")
        print(f"Release {tag} already exists; no changes made.")
        return
    if tag_ref not in refs:
        git("push", REMOTE, f"refs/tags/{tag}:refs/tags/{tag}")
    # Explicit target is defensive even if a ref is deleted between API calls.
    api(
        "POST",
        "releases",
        token,
        {
            "tag_name": tag,
            "target_commitish": sha,
            "name": tag,
            "body": section[1].strip(),
            "draft": False,
            "prerelease": False,
            "make_latest": "true",
        },
    )
    print(f"Published https://github.com/{REPO}/releases/tag/{tag}")


if __name__ == "__main__":
    try:
        release()
    except (
        ReleaseError,
        subprocess.CalledProcessError,
        OSError,
        ValueError,
        KeyError,
    ) as error:
        # subprocess output is deliberately not echoed; never log credential data.
        message = (
            str(error)
            if isinstance(error, ReleaseError)
            else "Release failed; check repository access, credentials "
            "and release inputs"
        )
        print(message, file=sys.stderr)
        sys.exit(1)
