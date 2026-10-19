"""Repository-local HACS checks, run inside the official HACS action image.

The published HACS validation action (https://github.com/hacs/action) talks to the
GitHub API, so it cannot validate this GitLab-hosted repository on its own. This
helper re-uses the action's *own* schema objects for everything that can be checked
from the repository contents alone:

* ``hacs.json`` against ``HACS_MANIFEST_JSON_SCHEMA``
* each ``custom_components/<domain>/manifest.json`` against
  ``INTEGRATION_MANIFEST_JSON_SCHEMA``
* a local brand asset (``brand/icon.png``) for the HACS "brands" check
* an information file (README/info) for the HACS "information" check

The GitHub-API-backed checks (topics, description, license, archived, brands CDN)
still belong to the official action; run it on a GitHub mirror in CI.

Invoke through ``scripts/hacs.sh`` or, in CI, with

    python3 "$CI_PROJECT_DIR/scripts/hacs_validate.py" "$CI_PROJECT_DIR"
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HACS_ROOT = "/hacs"
REPO = Path(sys.argv[1] if len(sys.argv) > 1 else "/repo")


def _hacs_schemas() -> tuple[Any, Any, Any]:
    """Import the HACS validators lazily so the import path can be fixed first."""
    if HACS_ROOT not in sys.path:
        sys.path.insert(0, HACS_ROOT)

    from custom_components.hacs.utils.validate import (
        HACS_MANIFEST_JSON_SCHEMA,
        INTEGRATION_MANIFEST_JSON_SCHEMA,
    )
    from voluptuous.humanize import humanize_error

    return humanize_error, HACS_MANIFEST_JSON_SCHEMA, INTEGRATION_MANIFEST_JSON_SCHEMA


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def main() -> int:
    """Run the repository-local HACS checks. Returns a process exit code."""
    humanize_error, hacs_schema, manifest_schema = _hacs_schemas()
    errors: list[str] = []

    def check(ok: bool, message: str) -> None:
        print(f"  {'ok  ' if ok else 'FAIL'}  {message}")
        if not ok:
            errors.append(message)

    hacs_json = REPO / "hacs.json"
    if not hacs_json.exists():
        check(False, "hacs.json is missing")
    else:
        raw_hacs = _read_json(hacs_json)
        try:
            hacs_schema(raw_hacs)
        except Exception as err:  # noqa: BLE001 - surface the schema error verbatim
            check(False, f"hacs.json is invalid: {humanize_error(raw_hacs, err)}")
        else:
            check(True, "hacs.json is valid")

    manifests = sorted((REPO / "custom_components").glob("*/manifest.json"))
    check(bool(manifests), "custom_components/<domain>/manifest.json exists")

    for manifest_path in manifests:
        domain = manifest_path.parent.name
        label = f"custom_components/{domain}"
        try:
            manifest = _read_json(manifest_path)
        except Exception as err:  # noqa: BLE001 - report the parse error verbatim
            check(False, f"{label}/manifest.json could not be read: {err}")
            continue
        try:
            manifest_schema(manifest)
        except Exception as err:  # noqa: BLE001 - surface the schema error verbatim
            problem = humanize_error(manifest, err)
            check(False, f"{label}/manifest.json is invalid: {problem}")
            continue

        check(True, f"{label}/manifest.json is valid")
        check(
            manifest.get("domain") == domain,
            f"{label}/manifest.json domain matches ({domain!r})",
        )
        check(
            (manifest_path.parent / "brand" / "icon.png").is_file(),
            f"{label}/brand/icon.png provides local brand assets",
        )

    check(
        any((REPO / name).is_file() for name in ("README.md", "readme.md", "info.md")),
        "repository has an information file (README.md / info.md)",
    )

    print()
    if errors:
        print(f"HACS validation failed with {len(errors)} error(s).")
        return 1
    print("HACS validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
