"""Data update coordinator for the Holiday Automation Controller."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .calendar import find_active_holiday
from .const import DOMAIN, UPDATE_INTERVAL_SECONDS
from .models import Holiday
from .store import HolidayStore

_LOGGER = logging.getLogger(__name__)


class HolidayControllerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Keeps holiday/window state consistent across the integration.

    Phase 0: loads persistent storage.
    Phase 1: evaluates the holiday calendar each refresh (60 s + boundary events).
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
        """Return current state — evaluate calendar."""
        stored = await self.store.async_load()
        holidays: list[Holiday] = []
        for h in stored.get("holidays", []):
            holidays.append(
                Holiday(id=h["id"], name=h["name"], enabled=h.get("enabled", True))
            )
        occ = find_active_holiday(holidays)
        return {
            "stored": stored,
            "holidays": holidays,
            "occurrence": occ,
            "active_holiday": occ.holiday_id if occ and occ.is_active else None,
        }
