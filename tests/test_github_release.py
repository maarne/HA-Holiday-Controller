"""Release guards and idempotency with fake git/API only; never publish tags."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40


@pytest.fixture
def harness(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "github_release", ROOT / "scripts/release-github.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = tmp_path / "custom_components/holiday_controller/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"version": "0.2.0"}))
    (tmp_path / "CHANGELOG.md").write_text(
        "## [0.2.0] - 2026-10-31\n\nRelease notes.\n\n## [0.1.0]\nOld notes.\n"
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setenv("GIT_SSH_COMMAND", "")
    for name in ("key", "hosts"):
        (tmp_path / name).write_text("fake-test-data\n")
    env = {
        "CI_PIPELINE_SOURCE": "push",
        "CI_COMMIT_REF_PROTECTED": "true",
        "CI_COMMIT_TAG": "v0.2.0",
        "CI_COMMIT_SHA": SHA,
        "CI_DEFAULT_BRANCH": "main",
        "GH_TOKEN": "fake-test-token",
        "GITHUB_DEPLOY_KEY": str(tmp_path / "key"),
        "GITHUB_KNOWN_HOSTS": str(tmp_path / "hosts"),
    }
    state = {
        "main": SHA,
        "source": SHA,
        "tag": None,
        "existing": None,
        "fail_post": False,
    }
    calls = []

    def git(*args):
        calls.append(("git", args))
        if args[0] == "rev-parse":
            return state["source"]
        if args[0] == "ls-remote":
            return f"{state['main']} refs/heads/main\n" + (
                f"{state['tag']} refs/tags/v0.2.0\n" if state["tag"] else ""
            )
        if args[0] == "push":
            state["tag"] = SHA
        return ""

    def api(method, path, token, payload=None):
        calls.append((method, payload))
        if method == "GET":
            return state["existing"]
        if state["fail_post"]:
            raise module.ReleaseError("injected API failure")
        state["existing"] = {"tag_name": "v0.2.0", "draft": False, "prerelease": False}
        return state["existing"]

    monkeypatch.setattr(module, "git", git)
    monkeypatch.setattr(module, "api", api)
    return module, env, state, calls


def test_release_pipeline_is_manual_protected_tag_only():
    job = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())["publish_release"]
    assert job["stage"] == "release" and "needs" not in job
    assert job["rules"][0]["when"] == "manual"
    assert "$CI_COMMIT_TAG =~" in job["rules"][0]["if"]
    assert '$CI_COMMIT_REF_PROTECTED == "true"' in job["rules"][0]["if"]
    assert job["rules"][-1] == {"when": "never"}
    assert job["environment"]["name"] == "github-release"
    assert job["resource_group"] == "github-publication"
    assert job["allow_failure"] is False


def test_release_publishes_exact_tag_and_version_notes_then_is_noop_on_retry(harness):
    module, env, state, calls = harness
    module.release(env)
    pushes = [args for kind, args in calls if kind == "git" and args[0] == "push"]
    assert pushes == [("push", module.REMOTE, "refs/tags/v0.2.0:refs/tags/v0.2.0")]
    payload = next(payload for kind, payload in calls if kind == "POST")
    assert payload["target_commitish"] == SHA and payload["tag_name"] == "v0.2.0"
    assert payload["body"] == "Release notes." and payload["draft"] is False
    module.release(env)
    assert len([1 for kind, _ in calls if kind == "POST"]) == 1


def test_partial_tag_success_can_retry_release_creation_without_moving_tag(harness):
    module, env, state, calls = harness
    state["fail_post"] = True
    with pytest.raises(module.ReleaseError):
        module.release(env)
    assert state["tag"] == SHA
    state["fail_post"] = False
    module.release(env)
    assert len([1 for kind, args in calls if kind == "git" and args[0] == "push"]) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"CI_COMMIT_TAG": "v0.1.0"},
        {"CI_COMMIT_TAG": "v0.2.0-rc1"},
        {"CI_COMMIT_REF_PROTECTED": "false"},
        {"CI_PIPELINE_SOURCE": "web"},
        {"GH_TOKEN": ""},
    ],
)
def test_bad_release_inputs_never_touch_git_or_api(harness, change):
    module, env, state, calls = harness
    with pytest.raises(module.ReleaseError):
        module.release({**env, **change})
    assert not calls


@pytest.mark.parametrize(
    "change",
    [
        {"main": "b" * 40},
        {"source": "b" * 40},
        {"tag": "b" * 40},
        {"tag": SHA, "existing": {"tag_name": "v0.2.0", "draft": True}},
    ],
)
def test_wrong_commit_conflicting_tag_or_draft_is_never_overwritten(harness, change):
    module, env, state, calls = harness
    state.update(change)
    with pytest.raises(module.ReleaseError):
        module.release(env)
    assert not [1 for kind, args in calls if kind == "git" and args[0] == "push"]
    assert not [1 for kind, _ in calls if kind == "POST"]
