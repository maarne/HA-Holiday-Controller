"""Event-driven per-routine busy state (pending and running jobs)."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DATA_ENGINE, DOMAIN, SIGNAL_ROUTINES_UPDATED


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            RoutineBusySensor(coordinator, entry, routine)
            for routine in coordinator.data["routines"]
        ]
    )


class RoutineBusySensor(CoordinatorEntity, BinarySensorEntity):
    """A routine is busy while any of its jobs is pending/running."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, entry, routine) -> None:
        super().__init__(coordinator)
        self.routine_id = routine.id
        self._attr_name = f"{routine.name} busy"
        self._attr_unique_id = f"{entry.entry_id}_routine_{routine.id}_busy"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Holiday Automation Controller"
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_ROUTINES_UPDATED, self._changed)
        )

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        engine = self.hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
        return bool(
            engine
            and any(
                j.key == f"routine:{self.routine_id}" for j in engine.sequences.jobs
            )
        )

    @property
    def extra_state_attributes(self) -> dict:
        return {"routine_id": self.routine_id}
