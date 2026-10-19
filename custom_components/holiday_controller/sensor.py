"""Home Assistant sensors for Holiday Automation Controller."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .condition import WEEKDAY_NAMES
from .const import DOMAIN
from .coordinator import HolidayControllerCoordinator
from .models import ActiveWindow


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors."""
    coordinator: HolidayControllerCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [CurrentHolidaySensor(coordinator, entry)]
    async_add_entities(entities)


class CurrentHolidaySensor(
    CoordinatorEntity[HolidayControllerCoordinator], SensorEntity
):
    """Sensor reporting the current (or upcoming) holiday."""

    _attr_has_entity_name = True
    _attr_name = "Current Holiday"
    _attr_icon = "mdi:calendar-star"

    def __init__(
        self,
        coordinator: HolidayControllerCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_current_holiday"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Holiday Automation Controller",
        )

    @property
    def native_value(self) -> str | None:
        data = self.coordinator.data or {}
        occ = data.get("occurrence")
        if occ is None:
            return "none"
        if occ.is_active:
            return occ.name
        return f"upcoming:{occ.name}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        occ = data.get("occurrence")
        attrs: dict[str, Any] = {
            "domain": DOMAIN,
            "holidays_count": len(data.get("holidays", [])),
            "active": occ.is_active if occ else False,
            "in_window": bool(data.get("in_window", False)),
        }
        window = data.get("active_window")
        if window is not None:
            attrs["active_window"] = _format_window(window)
        if occ:
            attrs["holiday_id"] = occ.holiday_id
            attrs["name"] = occ.name
            attrs["start_date"] = occ.start_date.isoformat()
            if occ.end_date:
                attrs["end_date"] = occ.end_date.isoformat()
            if occ.days_until is not None:
                attrs["days_until"] = occ.days_until
            if occ.days_since is not None:
                attrs["days_since"] = occ.days_since
        return attrs


def _format_window(window: ActiveWindow) -> str:
    """Render a holiday window for the UI, e.g. 'fri,sat 17:00-22:00'."""
    parts: list[str] = []
    if window.weekdays:
        parts.append(",".join(WEEKDAY_NAMES[day] for day in window.weekdays))
    if window.start is not None and window.end is not None:
        parts.append(f"{window.start:%H:%M}-{window.end:%H:%M}")
    return " ".join(parts)
