"""Data update coordinator for the Holiday Automation Controller."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calendar import find_active_holiday, is_within_window
from .const import DOMAIN, UPDATE_INTERVAL_SECONDS
from .parsers import parse_stored
from .store import HolidayStore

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

    async def _async_update_data(self) -> dict[str, Any]:
        """Return current state — parse the store and evaluate the calendar."""
        stored = await self.store.async_load()
        holidays, routines, errors = parse_stored(stored)
        for error in errors:
            _LOGGER.warning("Skipping invalid stored entry: %s", error)

        now = dt_util.now()
        occ = find_active_holiday(holidays, now)
        holiday = next(
            (h for h in holidays if occ is not None and h.id == occ.holiday_id), None
        )
        window = holiday.active_window if holiday else None
        in_window = bool(occ and occ.is_active and is_within_window(now, window))
        return {
            "stored": stored,
            "holidays": holidays,
            "routines": routines,
            "occurrence": occ,
            "active_holiday": occ.holiday_id if occ and occ.is_active else None,
            "active_window": window,
            "in_window": in_window,
        }
