"""Publishing gate/refspec tests use fake git: never contact or update GitHub."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/publish-github.sh"


def test_pipeline_publication_requires_manual_protected_push_after_tests():
    config = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
    job = config["publish_github"]
    assert config["stages"] == ["lint", "test", "publish", "release"]
    assert job["stage"] == "publish" and "needs" not in job
    assert job["allow_failure"] is False and job["interruptible"] is False
    assert job["rules"][0]["when"] == "manual"
    rule = job["rules"][0]["if"]
    assert '$CI_PIPELINE_SOURCE == "push"' in rule
    assert "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH" in rule
    assert '$CI_COMMIT_REF_PROTECTED == "true"' in rule
    assert job["rules"][1] == {"when": "never"}
    assert job["environment"]["name"] == "github-publication"
    assert job["resource_group"] == "github-publication"
    assert job["variables"]["GIT_DEPTH"] == "0"


def run_publish(tmp_path, changes=None, *, empty_key=False):
    git = tmp_path / "git"
    git.write_text("""#!/bin/sh
printf '%s\\n' "$*" >> "$TEST_LOG"
case "$1" in
  fetch) exit 0 ;;
  rev-parse) printf '%s\\n' "$TEST_TIP" ;;
  push) printf '%s\\n' "$GIT_SSH_COMMAND" > "$TEST_SSH" ;;
  *) exit 42 ;;
esac
""")
    git.chmod(0o755)
    key = tmp_path / "private key"
    key.write_text("" if empty_key else "fake-test-only-key\n")
    hosts = tmp_path / "known hosts"
    hosts.write_text("github.com test-only-host-key\n")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "CI_COMMIT_SHA": "a" * 40,
        "CI_DEFAULT_BRANCH": "main",
        "CI_COMMIT_BRANCH": "main",
        "CI_PIPELINE_SOURCE": "push",
        "CI_COMMIT_REF_PROTECTED": "true",
        "GITHUB_DEPLOY_KEY": str(key),
        "GITHUB_KNOWN_HOSTS": str(hosts),
        "TEST_LOG": str(tmp_path / "calls"),
        "TEST_SSH": str(tmp_path / "ssh"),
        "TEST_TIP": "a" * 40,
        **(changes or {}),
    }
    result = subprocess.run(
        ["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=10
    )
    calls = Path(env["TEST_LOG"])
    return result, calls.read_text() if calls.exists() else "", env


def test_publication_pushes_only_exact_commit_with_pinned_ssh(tmp_path):
    result, calls, env = run_publish(tmp_path)
    assert result.returncode == 0, result.stderr
    assert calls.splitlines() == [
        "fetch --no-tags origin main",
        "rev-parse FETCH_HEAD",
        "push git@github.com:maarne/HA-Holiday-Controller.git "
        f"{'a' * 40}:refs/heads/main",
    ]
    ssh = Path(env["TEST_SSH"]).read_text()
    assert "StrictHostKeyChecking=yes" in ssh and "BatchMode=yes" in ssh
    assert "IdentitiesOnly=yes" in ssh and "UserKnownHostsFile=" in ssh
    assert Path(env["GITHUB_DEPLOY_KEY"]).stat().st_mode & 0o777 == 0o600
    assert "fake-test-only-key" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "change",
    [
        {"CI_PIPELINE_SOURCE": "merge_request_event"},
        {"CI_PIPELINE_SOURCE": "schedule"},
        {"CI_COMMIT_BRANCH": "feature"},
        {"CI_COMMIT_REF_PROTECTED": "false"},
    ],
)
def test_non_publishable_context_never_calls_git(tmp_path, change):
    result, calls, _ = run_publish(tmp_path, change)
    assert result.returncode != 0 and calls == ""


def test_obsolete_pipeline_is_rejected_without_push(tmp_path):
    result, calls, _ = run_publish(tmp_path, {"TEST_TIP": "b" * 40})
    assert result.returncode != 0 and "outdated" in result.stderr
    assert "push " not in calls


def test_empty_secret_file_is_rejected_without_network(tmp_path):
    result, calls, _ = run_publish(tmp_path, empty_key=True)
    assert result.returncode != 0 and calls == ""
