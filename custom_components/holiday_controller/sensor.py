"""Home Assistant sensors for Holiday Automation Controller."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .condition import WEEKDAY_NAMES
from .const import DATA_ENGINE, DOMAIN, SIGNAL_ROUTINES_UPDATED
from .coordinator import HolidayControllerCoordinator
from .models import ActiveWindow
from .windows import format_endpoint, has_solar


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

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_ROUTINES_UPDATED, self._routines_changed
            )
        )

    @callback
    def _routines_changed(self) -> None:
        self.async_write_ha_state()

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
            "override_mode": data.get("override_mode", "auto"),
            "forced_holiday_id": data.get("forced_holiday_id"),
            "master_volume": data.get("master_volume", 1.0),
            "holidays": [
                {"id": h.id, "name": h.name}
                for h in data.get("holidays", [])
                if h.enabled
            ],
        }
        engine = self.hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
        jobs = engine.sequences.jobs if engine else ()
        attrs["routines"] = [
            {
                "id": r.id,
                "name": r.name,
                "busy": any(j.key == f"routine:{r.id}" for j in jobs),
            }
            for r in data.get("routines", [])
        ]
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
    if window.invalid:
        return "invalid (closed)"
    if window.weekdays:
        parts.append(",".join(WEEKDAY_NAMES[day] for day in window.weekdays))
    if window.start is not None and window.end is not None:
        separator = " to " if has_solar(window) else "-"
        parts.append(
            f"{format_endpoint(window.start, compact=True)}{separator}"
            f"{format_endpoint(window.end, compact=True)}"
        )
    return " ".join(parts)
