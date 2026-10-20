"""Data update coordinator for the Holiday Automation Controller."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar import HolidayOccurrence, find_active_holiday, is_within_window
from .const import DATA_ENGINE, DOMAIN, OVERRIDE_MODES, UPDATE_INTERVAL_SECONDS
from .palettes import canonical_palette, palettes_from_list
from .parsers import (
    canonical_holiday,
    canonical_routine,
    parse_stored,
    stored_holiday_id,
    stored_routine_id,
)
from .store import HolidayStore, async_finish_transaction
from .windows import has_solar, solar_intervals

_LOGGER = logging.getLogger(__name__)


class HolidayControllerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Keeps holiday/window state consistent across the integration.

    Phase 0: loads persistent storage.
    Phase 1: evaluates the holiday calendar each refresh (60 s + boundary events).
    Phase 3: parses stored holidays and routines into models and exposes the
    active holiday's window state.
    """

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, store: HolidayStore
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} ({entry.title})",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )
        self.store = store
        self.override_mode = "auto"
        self.forced_holiday_id: str | None = None
        self.master_volume = 1.0
        self._controls: Store[dict[str, Any]] = Store(
            hass, 1, "holiday_controller_controls", atomic_writes=True
        )
        self._control_lock = asyncio.Lock()
        self._store_lock = asyncio.Lock()
        self._closing = False
        self._boundary_unsub: CALLBACK_TYPE | None = None
        self._config_unsub: CALLBACK_TYPE | None = hass.bus.async_listen(
            EVENT_CORE_CONFIG_UPDATE, self._config_changed
        )

    @callback
    def _config_changed(self, _event: Event) -> None:
        """Recalculate solar windows promptly when HA's location/zone changes."""
        if not self._closing:
            self.hass.async_create_task(self.async_request_refresh())

    async def async_shutdown(self) -> None:
        """Join controls before the next entry can reload their persisted state."""
        self._closing = True
        if self._config_unsub is not None:
            self._config_unsub()
            self._config_unsub = None
        self._cancel_boundary_refresh()
        async with self._control_lock:
            pass
        async with self._store_lock:
            pass
        await super().async_shutdown()

    async def async_load_controls(self) -> None:
        """Restore controls independently of imported holiday/routine data."""
        stored = await self._controls.async_load() or {}
        mode, volume = stored.get("mode", "auto"), stored.get("master_volume", 1.0)
        self.override_mode = mode if mode in OVERRIDE_MODES else "auto"
        selected = stored.get("holiday_id")
        self.forced_holiday_id = selected if isinstance(selected, str) else None
        self.master_volume = (
            float(volume)
            if isinstance(volume, (int, float)) and 0 <= volume <= 1
            else 1.0
        )

    async def async_set_controls(
        self,
        *,
        mode: str | None = None,
        holiday_id: str | None = None,
        master_volume: float | None = None,
    ) -> None:
        """Persist controls, publish immediately, then apply safety effects."""
        await async_finish_transaction(
            self._async_set_controls(mode, holiday_id, master_volume)
        )

    async def _async_set_controls(
        self,
        mode: str | None,
        holiday_id: str | None,
        master_volume: float | None,
    ) -> None:
        async with self._control_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            mode = mode if mode is not None else self.override_mode
            if mode not in OVERRIDE_MODES:
                raise ValueError("Unknown override mode")
            if master_volume is not None and (
                not math.isfinite(master_volume) or not 0 <= master_volume <= 1
            ):
                raise ValueError("Master volume must be between 0 and 1")
            holidays = [h for h in (self.data or {}).get("holidays", []) if h.enabled]
            selected = holiday_id if holiday_id is not None else self.forced_holiday_id
            if mode == "force_on" and selected is None and holidays:
                selected = (self.data or {}).get("active_holiday") or holidays[0].id
            if (mode == "force_on" or holiday_id is not None) and not any(
                h.id == selected for h in holidays
            ):
                raise ValueError("Choose an enabled holiday to force on")
            volume = self.master_volume if master_volume is None else master_volume
            await self._controls.async_save(
                {
                    "mode": mode,
                    "holiday_id": selected,
                    "master_volume": volume,
                }
            )
            self.override_mode, self.forced_holiday_id = mode, selected
            self.master_volume = volume
            data = self._evaluate((self.data or {}).get("stored", {}))
            self._schedule_boundary_refresh(data)
            self.async_set_updated_data(data)
            engine = self.hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
            if engine is not None:
                engine.sound.master_volume = volume
                engine.sound.enabled = mode != "force_off"
                if mode == "force_off":
                    await engine.async_force_off()
                elif master_volume is not None:
                    await engine.sound.async_apply_master_volume()

    async def _async_update_data(self) -> dict[str, Any]:
        """Return current state — parse the store and evaluate the calendar."""
        async with self._store_lock:
            stored = await self.store.async_load()
            data = self._evaluate(stored)
            self._schedule_boundary_refresh(data)
            return data

    # ------------------------------------------------------------------
    # Routine editing (Phase 6 visual editor backend)
    # ------------------------------------------------------------------

    async def async_save_routine(
        self, raw: Mapping[str, Any], *, create_only: bool = False
    ) -> dict[str, Any]:
        """Persist one routine (replacing any same-id one) and republish."""
        return await async_finish_transaction(
            self._async_save_routine(dict(raw), create_only)
        )

    async def _async_save_routine(
        self, raw: Mapping[str, Any], create_only: bool = False
    ) -> dict[str, Any]:
        async with self._store_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            canonical = canonical_routine(raw)
            stored = dict(await self.store.async_load() or {})
            if create_only and any(
                (stored_routine_id(item) or "").lower() == canonical["id"].lower()
                for item in stored.get("routines") or []
            ):
                raise ValueError(
                    "Routine ID already exists; choose a new ID "
                    "or edit the existing routine"
                )
            canonical["id"] = next(
                (
                    stored_routine_id(item)
                    for item in stored.get("routines") or []
                    if (stored_routine_id(item) or "").lower()
                    == canonical["id"].lower()
                ),
                canonical["id"],
            )
            routines = [
                item
                for item in stored.get("routines") or []
                if (stored_routine_id(item) or "").lower() != canonical["id"].lower()
            ]
            routines.append(canonical)
            stored["routines"] = routines
            await self.store.async_save(stored)
            self.async_set_updated_data(self._evaluate(stored))
            return canonical

    async def async_delete_routine(self, routine_id: str) -> bool:
        """Delete a routine by id; returns False when it was not present."""
        return await async_finish_transaction(self._async_delete_routine(routine_id))

    async def _async_delete_routine(self, routine_id: str) -> bool:
        async with self._store_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            wanted = routine_id.strip().lower()
            stored = dict(await self.store.async_load() or {})
            routines = list(stored.get("routines") or [])
            kept = [
                item
                for item in routines
                if (stored_routine_id(item) or "").lower() != wanted
            ]
            if len(kept) == len(routines):
                return False
            stored["routines"] = kept
            await self.store.async_save(stored)
            if engine := self.hass.data.get(DOMAIN, {}).get(DATA_ENGINE):
                engine.cooldowns.forget(routine_id)
                engine.statistics.forget(routine_id)
            self.async_set_updated_data(self._evaluate(stored))
            return True

    # ------------------------------------------------------------------
    # Holiday editing (visual editor calendar side)
    # ------------------------------------------------------------------

    async def async_save_holiday(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        """Persist one holiday (replacing any same-id one) and republish."""
        return await async_finish_transaction(self._async_save_holiday(dict(raw)))

    async def _async_save_holiday(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        async with self._store_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            canonical = canonical_holiday(raw)
            stored = dict(await self.store.async_load() or {})
            holidays = []
            replaced = False
            for item in stored.get("holidays") or []:
                if (stored_holiday_id(item) or "").lower() == canonical["id"].lower():
                    if not replaced:
                        # IDs are references (including the force-on selection),
                        # so a case-insensitive match must retain stored spelling.
                        canonical["id"] = stored_holiday_id(item)
                        holidays.append(canonical)
                        replaced = True
                else:
                    holidays.append(item)
            if not replaced:
                holidays.append(canonical)
            stored["holidays"] = holidays
            await self.store.async_save(stored)
            data = self._evaluate(stored)
            self._schedule_boundary_refresh(data)
            self.async_set_updated_data(data)
            return canonical

    async def async_delete_holiday(self, holiday_id: str) -> bool:
        """Delete a holiday by id; returns False when it was not present."""
        return await async_finish_transaction(self._async_delete_holiday(holiday_id))

    async def _async_delete_holiday(self, holiday_id: str) -> bool:
        async with self._store_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            wanted = holiday_id.strip().lower()
            if not wanted:
                raise ValueError("holiday_id must be a non-empty string")
            stored = dict(await self.store.async_load() or {})
            holidays = list(stored.get("holidays") or [])
            kept = [
                item
                for item in holidays
                if (stored_holiday_id(item) or "").lower() != wanted
            ]
            if len(kept) == len(holidays):
                return False
            stored["holidays"] = kept
            await self.store.async_save(stored)
            # Preserve the override selection. A deleted/disabled forced holiday
            # evaluates inactive; never silently force a different holiday on.
            data = self._evaluate(stored)
            self._schedule_boundary_refresh(data)
            self.async_set_updated_data(data)
            return True

    # ------------------------------------------------------------------
    # Palette management uses the same transaction lock as holiday/routine edits.
    # IDs intentionally remain case-sensitive, matching runtime palette resolution.
    async def async_save_palette(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        """Persist a validated palette; at most one explicit default after a save."""
        return await async_finish_transaction(
            self._async_edit_palette(canonical_palette(raw))
        )

    async def async_delete_palette(self, palette_id: str) -> bool:
        """Remove a palette without rewriting references or in-flight fades."""
        if not palette_id.strip():
            raise ValueError("Palette ID must not be empty")
        return await async_finish_transaction(
            self._async_edit_palette(None, palette_id)
        )

    async def _async_edit_palette(
        self, saved: dict[str, Any] | None, delete_id: str | None = None
    ) -> Any:
        async with self._store_lock:
            if self._closing:
                raise ValueError("Controller is unloading")
            stored = dict(await self.store.async_load() or {})
            entries = []
            found = False
            for raw in stored.get("palettes") or []:
                if isinstance(raw, Mapping) and raw.get("id") == (
                    saved["id"] if saved else delete_id
                ):
                    if saved is not None and not found:
                        entries.append(saved)
                    found = True
                else:
                    if saved and saved["default"] and isinstance(raw, Mapping):
                        raw = {**raw, "default": False}
                    entries.append(raw)
            if saved is None and not found:
                return False
            if saved is not None and not found:
                entries.append(saved)
            stored["palettes"] = entries
            await self.store.async_save(stored)
            self.async_set_updated_data(self._evaluate(stored))
            return saved if saved is not None else True

    # Precise window-boundary refresh (Phase 6)
    # ------------------------------------------------------------------

    def _schedule_boundary_refresh(self, data: dict[str, Any]) -> None:
        """Wake the coordinator exactly at the next window/date boundary."""
        self._cancel_boundary_refresh()
        if self._closing:
            return

        @callback
        def _tick(_now: datetime) -> None:
            self._boundary_unsub = None
            if self._closing:
                return
            # Known boundaries must not be delayed by the request debouncer.
            self.hass.async_create_task(self.async_refresh())

        when = self._next_boundary(data, self.hass)
        if when is not None:
            self._boundary_unsub = async_track_point_in_utc_time(self.hass, _tick, when)

    def _cancel_boundary_refresh(self) -> None:
        if self._boundary_unsub is not None:
            self._boundary_unsub()
            self._boundary_unsub = None

    @staticmethod
    def _next_boundary(
        data: dict[str, Any], hass: HomeAssistant | None = None
    ) -> datetime | None:
        """Earliest future time the window state can change (local clock).

        Always includes the next local midnight (holiday date rollover) and the
        active holiday's window start/end for today and tomorrow.
        """
        now = dt_util.now()
        now_utc = dt_util.as_utc(now)
        candidates: list[datetime] = [
            dt_util.start_of_local_day(now) + timedelta(days=1)
        ]
        window = data.get("active_window")
        if data.get("occurrence") is not None and window is not None:
            if has_solar(window):
                for start, end in solar_intervals(hass, window, now):
                    # Inclusive end: close immediately after it, rather than
                    # leaving the gate open until the 60s poll.
                    candidates.extend(
                        value
                        for value in (start, end + timedelta(microseconds=1))
                        if value > now_utc
                    )
                return min(candidates, key=dt_util.as_utc)
            start_of_day = dt_util.start_of_local_day(now)
            for offset in (0, 1):
                day = start_of_day + timedelta(days=offset)
                for value in (window.start, window.end):
                    if value is None:
                        continue
                    candidate = day + timedelta(
                        hours=value.hour,
                        minutes=value.minute,
                        seconds=value.second,
                        microseconds=value.microsecond,
                    )
                    if dt_util.as_utc(candidate) > now_utc:
                        candidates.append(candidate)
                    if (
                        value == window.end
                        and dt_util.as_utc(candidate + timedelta(microseconds=1))
                        > now_utc
                    ):
                        candidates.append(candidate + timedelta(microseconds=1))
        return min(candidates, key=dt_util.as_utc)

    @callback
    def _evaluate(self, stored: dict[str, Any]) -> dict[str, Any]:
        """Compute the effective holiday without re-reading disk on a control change."""
        stored = dict(stored) if isinstance(stored, Mapping) else {}
        # Keep malformed raw entries editable; invalid collection shapes are not
        # iterable definitions and must not break downstream consumers.
        for key in ("holidays", "routines", "palettes"):
            if key in stored and not isinstance(stored[key], list):
                _LOGGER.warning("Invalid stored %s collection; expected a list", key)
                stored[key] = []
        holidays, routines, errors = parse_stored(stored)
        palettes, palette_errors = palettes_from_list(stored.get("palettes", []))
        errors.extend(palette_errors)
        for error in errors:
            _LOGGER.warning("Skipping invalid stored entry: %s", error)

        now = dt_util.now()
        occ = find_active_holiday(holidays, now)
        if self.override_mode == "force_off":
            occ = None
        elif self.override_mode == "force_on":
            forced = next(
                (h for h in holidays if h.id == self.forced_holiday_id and h.enabled),
                None,
            )
            occ = (
                HolidayOccurrence(
                    holiday_id=forced.id,
                    name=forced.name,
                    start_date=now.date(),
                    end_date=now.date(),
                    is_active=True,
                    days_until=0,
                    days_since=0,
                )
                if forced
                else None
            )
        holiday = next(
            (h for h in holidays if occ is not None and h.id == occ.holiday_id), None
        )
        window = holiday.active_window if holiday else None
        in_window = bool(
            occ
            and occ.is_active
            and (
                self.override_mode == "force_on"
                or is_within_window(now, window, self.hass)
            )
        )
        return {
            "stored": stored,
            "holidays": holidays,
            "routines": routines,
            "occurrence": occ,
            "active_holiday": occ.holiday_id if occ and occ.is_active else None,
            "active_window": window,
            "in_window": in_window,
            "override_mode": self.override_mode,
            "forced_holiday_id": self.forced_holiday_id,
            "master_volume": self.master_volume,
            "palettes": palettes,
        }
