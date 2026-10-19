"""Data update coordinator for the Holiday Automation Controller."""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar import HolidayOccurrence, find_active_holiday, is_within_window
from .const import DATA_ENGINE, DOMAIN, OVERRIDE_MODES, UPDATE_INTERVAL_SECONDS
from .palettes import palettes_from_list
from .parsers import parse_stored
from .store import HolidayStore, async_finish_transaction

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
            hass, 1, "holiday_controller_controls"
        )
        self._control_lock = asyncio.Lock()
        self._closing = False

    async def async_shutdown(self) -> None:
        """Join controls before the next entry can reload their persisted state."""
        self._closing = True
        async with self._control_lock:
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
            self.async_set_updated_data(
                self._evaluate((self.data or {}).get("stored", {}))
            )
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
        stored = await self.store.async_load()
        return self._evaluate(stored)

    def _evaluate(self, stored: dict[str, Any]) -> dict[str, Any]:
        """Compute the effective holiday without re-reading disk on a control change."""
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
            and (self.override_mode == "force_on" or is_within_window(now, window))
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
