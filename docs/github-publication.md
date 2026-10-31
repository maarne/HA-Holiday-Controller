# Approved GitLab → GitHub publication

GitLab is the source of truth. The `publish_github` job publishes an approved,
tested commit to <https://github.com/maarne/HA-Holiday-Controller> for distribution.
It does **not** install/update an existing Home Assistant instance.

## One-time setup (GitLab Free, self-managed)

1. Protect the GitLab default branch (currently `main`). Restrict **Allowed to merge**
   to the people who should be able to run the manual publishing job. Protect pipeline
   configuration changes too: trusted pipeline code can access deployment credentials.
2. In GitHub's repository settings, add the dedicated public SSH key as a **deploy
   key**, with write access. Never commit its private key.
3. In GitLab **Settings → CI/CD → Variables**, configure these **File** variables,
   **Protected**, **Visible**, environment scope **`github-publication`**:
   - `GITHUB_DEPLOY_KEY`: complete private key, including its trailing newline.
   - `GITHUB_KNOWN_HOSTS`: verified `github.com` SSH host-key entries, with newline.
   GitLab masking rejects multiline SSH keys; Visible does not mean publicly published,
   but printing the key would expose it in job logs. Never enable debug tracing or
   print/cat the private key. GitHub publishes host keys at <https://api.github.com/meta>;
   verify them over a trusted channel, not an unchecked runtime `ssh-keyscan`.
4. Ensure a GitLab runner can run the existing Docker-image jobs and reach GitHub on
   SSH port 22. GitHub branch rules must allow the deploy key to update `main`.
5. Start with an empty GitHub repository or one sharing this GitLab history. Do not
   initialize unrelated commits or independently edit the distribution mirror.

## Approval workflow

Push to protected GitLab `main` → lint/hassfest/local HACS → Python/frontend tests →
pipeline **blocked** at `publish_github`. Review that exact pipeline/commit, then click
**Run** on its publishing job. GitLab records the job operator and published commit.
All earlier stages must pass: the job deliberately has no `needs` bypass.

The job uses `allow_failure: false`, so skipping it does not mark publication successful.
It appears only on protected default-branch **push** pipelines, never merge-request,
tag, schedule or web-created pipelines. If the branch is not protected, it is absent.
On Free, the Run click is the human gate: it is **not** a separate reviewer approval,
two-person rule, protected environment or Premium deployment-approval mechanism.

Jobs serialize using a resource group. The script checks that the pipeline commit
is still the GitLab default-branch tip before pushing and refuses obsolete pipelines.
The push is an ordinary explicit `SHA:refs/heads/main` push: no force, mirror, tag or
deletion options. A concurrent source update after the check can require a subsequent
approved publication; a divergent GitHub branch fails rather than being overwritten.

Publishing transfers Git history, so review the history before making GitHub public.
The existing `.github/workflows/validate.yml` runs GitHub HACS/hassfest validation on
the resulting push; that downstream result is separate from the GitLab publishing job.

## Releases and Home Assistant updates

This job updates GitHub **main only**. It does not publish old tags, bump the manifest,
create GitHub releases, or automatically upgrade HA. Versioned HACS releases need a
separately authorized release/tag workflow with matching manifest versions.

## Troubleshooting

- **No job:** use a push pipeline on the protected default branch.
- **Missing File variables:** check their type, protection, environment scope and contents.
- **Permission denied (publickey):** check the GitHub deploy key and write permission.
- **Host-key failure:** verify/update the pinned GitHub keys; never disable checking.
- **Outdated pipeline:** publish from the latest successful default-branch pipeline.
- **Non-fast-forward:** inspect independent GitHub changes; do not solve this with a force push.
- **Blocked pipeline:** expected until an eligible user runs the manual job.
