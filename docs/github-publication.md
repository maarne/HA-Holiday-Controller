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

The branch publishing job updates GitHub **main only**. The separate `publish_release`
job publishes one protected stable tag and its GitHub Release after another manual
Run click. Neither job automatically upgrades HA or creates GitLab tags.

### Manual setup for the first release, v0.2.0

1. Create a GitHub fine-grained token limited to `maarne/HA-Holiday-Controller`,
   **Contents: Read and write**, with an expiration date. Store it in GitLab as
   `GH_TOKEN`, **Variable** type, **Masked**, **Protected**, scope **`github-release`**.
   Do not enter it as a manual-job override or put it in a repository URL.
2. Add two additional entries for the existing `GITHUB_DEPLOY_KEY` and
   `GITHUB_KNOWN_HOSTS`, **File**, **Visible**, **Protected**, scope **`github-release`**.
   Keep their original `github-publication` entries too. Preserve the private key's
   final newline. Scope matching is exact; the release job cannot use branch-only
   credentials. No secret is needed in a tracked file.
3. Under GitLab **Settings → Repository → Protected tags**, protect **`v*`** and
   restrict creation to your release operators (for example Maintainers).
4. Let the latest version-preparation commit's **main** pipeline pass, then manually
   run `publish_github`. Wait for the GitHub validation workflow to pass too. Do not
   advance main again before finishing this release: both branch tips must equal
   the release tag's tested commit when the release job runs.
5. On your local GitLab checkout, fetch and tag that **exact prepared commit**:

   ```bash
   git fetch origin
   git tag -a v0.2.0 <prepared-commit-sha> -m "Release v0.2.0"
   git push origin refs/tags/v0.2.0
   ```

   Alternatively use GitLab's New tag form, choosing the exact commit and a tag
   message. Creating the tag starts tests; it does not publish a GitHub release.
6. Open the **v0.2.0 tag pipeline**, wait for checks, then manually Run
   **`publish_release`**. The branch publishing job is absent from tag pipelines.
7. Confirm <https://github.com/maarne/HA-Holiday-Controller/releases/tag/v0.2.0>
   and the resulting GitHub validation workflow. GitHub supplies source archives;
   no custom ZIP asset is required for the normal HACS integration layout. Add the
   GitHub repository in HACS as a custom **Integration** repository if not already added.

### Release safeguards and retries

The job requires a protected `vMAJOR.MINOR.PATCH` push pipeline, matching manifest
version and dated changelog section. It checks the tested SHA against the source tag,
GitLab default-branch tip and approved GitHub main. It pushes only that tag, without
force, and refuses a GitHub tag pointing elsewhere. It creates a stable, non-draft
GitHub Release whose notes come from that version's changelog section. Existing
releases are never edited; unexpected draft/prerelease state requires manual review.

If the tag push succeeded but the API call failed, correct credentials and retry the
same job: it reuses the matching tag without moving it. A completed release retry is
a no-op while commit guards still pass. If branch tips have since moved, the job
fails closed; inspect the existing release instead of changing the tag to bypass it.
Branch publication and release share a resource group to avoid concurrent mirror
updates. Never force-update a published version; fix mistakes with a new version.

For future releases, update the manifest and dated changelog on main, approve branch
publication, then repeat with a new protected tag. Do not use `git push --tags`, which
could export the old v0.1.0 tag unintentionally. Release preparation alone never creates
tags, calls the release API, or auto-publishes anything.

## Troubleshooting

- **No job:** use a push pipeline on the protected default branch.
- **Missing File variables:** check their type, protection, environment scope and contents.
- **Permission denied (publickey):** check the GitHub deploy key and write permission.
- **Host-key failure:** verify/update the pinned GitHub keys; never disable checking.
- **Outdated pipeline:** publish from the latest successful default-branch pipeline.
- **Non-fast-forward:** inspect independent GitHub changes; do not solve this with a force push.
- **Blocked pipeline:** expected until an eligible user runs the manual job.
