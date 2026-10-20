"""Bounded, non-sensitive dashboard snapshots. No persistent activity history."""

from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .calendar import holiday_events


def overview_snapshot(coordinator, engine) -> dict[str, Any]:
    """Describe controls, real calendar dates and bounded latest routine activity."""
    data = coordinator.data or {}
    holidays = data.get("holidays", [])
    routines = {r.id: r for r in data.get("routines", [])}
    current = next((h for h in holidays if h.id == data.get("active_holiday")), None)
    now = dt_util.now()
    upcoming = next(
        (
            event
            for event in holiday_events(holidays, now, now + timedelta(days=732))
            if event.start > now.date()
        ),
        None,
    )
    activity = []
    for routine in routines.values():
        stats = engine.statistics.snapshot(routine.id)
        if timestamp := max(
            stats.get("last_run") or "", stats.get("last_finished") or ""
        ):
            activity.append(
                {
                    "routine_id": routine.id,
                    "name": routine.name,
                    "timestamp": timestamp,
                    "status": stats["last_status"],
                    "run_count": stats["run_count"],
                    "source": stats["last_source"],
                }
            )
    jobs = []
    for job in engine.sequences.jobs:
        if job.routine_run is not None:
            jobs.append(
                {
                    "routine_id": job.routine_run.routine_id,
                    "name": job.routine_run.name,
                    "status": job.status,
                    "run_id": job.routine_run.run_id,
                }
            )
    return {
        "updated_at": dt_util.utcnow().isoformat(),
        "available": coordinator.last_update_success,
        "override_mode": coordinator.override_mode,
        "forced_holiday_id": coordinator.forced_holiday_id,
        "master_volume": coordinator.master_volume,
        "in_window": data.get("in_window", False),
        "current_holiday": {"id": current.id, "name": current.name}
        if current
        else None,
        "next_event": {
            "name": upcoming.summary,
            "start": upcoming.start.isoformat(),
            "end": (upcoming.end - timedelta(days=1)).isoformat(),
            "days_until": (upcoming.start - now.date()).days,
        }
        if upcoming
        else None,
        "jobs": jobs[:50],
        "job_count": len(jobs),
        "activity": sorted(activity, key=lambda item: item["timestamp"], reverse=True)[
            :20
        ],
    }
