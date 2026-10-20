"""Safe execution snapshots: step identity/progress, never action arguments."""

from __future__ import annotations

import json
from hashlib import sha256
from time import monotonic
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .actions.sequence import SequenceJob, SequenceStep


def action_revision(steps: list[SequenceStep]) -> str:
    """Opaque identity of the admitted definition, before palette/player expansion."""
    raw = [{step.kind: step.params} for step in steps]
    return sha256(json.dumps(raw, sort_keys=True, default=str).encode()).hexdigest()


def job_snapshot(job: SequenceJob) -> dict[str, Any]:
    """Snapshot real counters and monotonic elapsed time, not an estimated ETA."""
    run = job.routine_run
    return {
        "routine_id": run.routine_id if run else None,
        "name": run.name if run else None,
        "run_id": run.run_id if run else None,
        "status": job.status,
        "queued": job.queued,
        "action_revision": job.action_revision,
        "step_index": job.step_index,
        "step_kind": job.steps[job.step_index].kind
        if job.step_index is not None
        else None,
        "total_steps": len(job.steps),
        "completed_steps": job.completed_steps,
        "step_elapsed": max(0.0, monotonic() - job.step_started)
        if job.step_started is not None
        else 0.0,
    }
