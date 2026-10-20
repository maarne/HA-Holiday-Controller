"""Bounded persistent routine totals and correlated execution lifecycle events."""

from __future__ import annotations

from datetime import datetime
from time import monotonic
from typing import Any
from uuid import uuid4

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    EVENT_ROUTINE_FAILED,
    EVENT_ROUTINE_FINISHED,
    EVENT_ROUTINE_STARTED,
    SIGNAL_STATISTICS_UPDATED,
)

COUNTERS = ("run_count", "completed_count", "cancelled_count", "failed_count")
TIMESTAMPS = ("last_run", "last_finished")
TEXT_FIELDS = (
    "last_source",
    "last_run_id",
    "last_finished_run_id",
    "last_error_type",
    "last_reason",
)
STATUSES = ("running", "done", "cancelled", "failed", "interrupted")


def empty_statistics() -> dict[str, Any]:
    """Fresh, JSON-serializable defaults; never share mutable state across IDs."""
    return {
        **dict.fromkeys(COUNTERS, 0),
        **dict.fromkeys((*TIMESTAMPS, *TEXT_FIELDS, "last_status")),
    }


class RoutineStatistics:
    """Store aggregate data only, with fixed-window batching and shutdown flush."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize an entry-owned tracker, separate from imported definitions."""
        self.hass = hass
        self._store = Store[dict[str, Any]](
            hass, 1, f"{DOMAIN}_statistics", private=True, atomic_writes=True
        )
        self._statistics: dict[str, dict[str, Any]] = {}
        self._save_scheduled = False
        self._closing = False

    async def async_load(self) -> None:
        """Load valid fields independently; corrupt statistics cannot break setup."""
        stored = await self._store.async_load() or {}
        raw_items = stored.get("routines", {}) if isinstance(stored, dict) else {}
        if not isinstance(raw_items, dict):
            return
        for key, raw in raw_items.items():
            if not isinstance(key, str) or not key.strip() or not isinstance(raw, dict):
                continue
            stats = empty_statistics()
            for field in COUNTERS:
                value = raw.get(field)
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and 0 <= value < 2**63
                ):
                    stats[field] = value
            for field in TIMESTAMPS:
                value = raw.get(field)
                try:
                    parsed = (
                        dt_util.parse_datetime(value)
                        if isinstance(value, str)
                        else None
                    )
                except ValueError, OverflowError:
                    parsed = None
                if parsed is not None and parsed.tzinfo is not None:
                    stats[field] = dt_util.as_utc(parsed).isoformat()
            for field in TEXT_FIELDS:
                value = raw.get(field)
                if isinstance(value, str) and len(value) <= 128:
                    stats[field] = value
            status = raw.get("last_status")
            if status in STATUSES:
                # Never pretend a job from a previous process is still running.
                stats["last_status"] = "interrupted" if status == "running" else status
            self._statistics[key.strip().lower()] = stats

    def snapshot(self, routine_id: str) -> dict[str, Any]:
        """Return a copy safe for public API responses and entity attributes."""
        return dict(
            self._statistics.get(routine_id.strip().lower(), empty_statistics())
        )

    def new_run(
        self, routine_id: str, name: str, source: str, context: Context | None = None
    ) -> RoutineRun:
        """Create an observer; acceptance alone does not increase run count."""
        key = routine_id.strip().lower()
        stats = self._statistics.setdefault(key, empty_statistics())
        return RoutineRun(self, key, stats, routine_id, name, source, context)

    def forget(self, routine_id: str) -> None:
        """Forget a deleted definition; old in-flight runs cannot resurrect it."""
        if self._statistics.pop(routine_id.strip().lower(), None) is not None:
            self._changed(routine_id.strip().lower())

    def retain(self, routine_ids: set[str]) -> None:
        """Prune orphaned data after a deleted definition or interrupted save."""
        wanted = {key.strip().lower() for key in routine_ids}
        for key in set(self._statistics) - wanted:
            self.forget(key)

    def _payload(self) -> dict[str, Any]:
        return {
            "routines": {key: dict(value) for key, value in self._statistics.items()}
        }

    def _delayed_payload(self) -> dict[str, Any]:
        self._save_scheduled = False
        return self._payload()

    def _changed(self, key: str) -> None:
        async_dispatcher_send(self.hass, SIGNAL_STATISTICS_UPDATED, key)
        if not self._closing and not self._save_scheduled:
            # Do not postpone this write on every event: a busy routine must
            # still be persisted periodically, not only once activity stops.
            self._save_scheduled = True
            self._store.async_delay_save(self._delayed_payload, 5)

    async def async_shutdown(self) -> None:
        """Join a final save after sequences have published terminal outcomes."""
        if self._closing:
            return
        self._closing = True
        self._save_scheduled = False
        await self._store.async_save(self._payload())


class RoutineRun:
    """One admitted run, with stable identity even across definition edits/deletion."""

    def __init__(
        self,
        tracker: RoutineStatistics,
        key: str,
        stats: dict[str, Any],
        routine_id: str,
        name: str,
        source: str,
        context: Context | None,
    ) -> None:
        """Snapshot non-sensitive identity, not action arguments or audio URLs."""
        self.tracker = tracker
        self.key = key
        self.stats = stats
        self.routine_id, self.name, self.source = routine_id, name, source
        self.context = context or Context()
        self.run_id = uuid4().hex
        self.accepted_at = dt_util.utcnow()
        self.started_at: datetime | None = None
        self._started_monotonic: float | None = None
        self._finished = False
        self._duration: float | None = None

    def _is_current(self) -> bool:
        return self.tracker._statistics.get(self.key) is self.stats

    def _event(
        self,
        event_type: str,
        status: str,
        *,
        finished_at: datetime | None = None,
        reason: str | None = None,
        error_type: str | None = None,
    ) -> None:
        data = {
            "routine_id": self.routine_id,
            "routine_name": self.name,
            "run_id": self.run_id,
            "source": self.source,
            "status": status,
            "accepted_at": self.accepted_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": finished_at.isoformat() if finished_at else None,
            "duration_seconds": self._duration if self._duration is not None else 0.0,
            "reason": reason,
            "error_type": error_type,
        }
        self.tracker.hass.bus.async_fire(event_type, data, context=self.context)

    def started(self) -> None:
        """Count actual execution, not a pending queue admission."""
        if self.started_at is not None or self._finished:
            return
        self.started_at = dt_util.utcnow()
        self._started_monotonic = monotonic()
        if self._is_current():
            self.stats["run_count"] += 1
            self.stats.update(
                last_run=self.started_at.isoformat(),
                last_run_id=self.run_id,
                last_source=self.source,
                last_status="running",
                last_error_type=None,
                last_reason=None,
            )
            self.tracker._changed(self.key)
        self._event(EVENT_ROUTINE_STARTED, "running")

    def finished(
        self, status: str, reason: str | None = None, error_type: str | None = None
    ) -> None:
        """Emit one terminal outcome, including cancellation before task entry."""
        if self._finished:
            return
        self._finished = True
        self._duration = (
            max(0.0, monotonic() - self._started_monotonic)
            if self._started_monotonic is not None
            else 0.0
        )
        finished_at = dt_util.utcnow()
        if self._is_current():
            counter = {
                "done": "completed_count",
                "cancelled": "cancelled_count",
                "failed": "failed_count",
            }[status]
            self.stats[counter] += 1
            self.stats.update(
                last_finished=finished_at.isoformat(),
                last_finished_run_id=self.run_id,
                last_status=status,
                last_error_type=error_type,
                last_reason=reason,
            )
            self.tracker._changed(self.key)
        if status == "failed":
            self._event(
                EVENT_ROUTINE_FAILED,
                status,
                finished_at=finished_at,
                reason=reason,
                error_type=error_type,
            )
        self._event(
            EVENT_ROUTINE_FINISHED,
            status,
            finished_at=finished_at,
            reason=reason,
            error_type=error_type,
        )
