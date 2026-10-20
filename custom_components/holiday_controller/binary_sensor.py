"""Event-driven per-routine busy state (pending and running jobs)."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DATA_ENGINE, DOMAIN, SIGNAL_ROUTINES_UPDATED
from .routine_entities import RoutineEntity, async_setup_routine_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await async_setup_routine_entities(
        hass, entry, lambda routine: [RoutineBusySensor(coordinator, entry, routine)]
    )


class RoutineBusySensor(RoutineEntity, BinarySensorEntity):
    """A routine is busy while any of its jobs is pending/running."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, entry, routine) -> None:
        super().__init__(coordinator, entry, routine, "busy", "busy")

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
                j.key.lower() == f"routine:{self.routine_id}".lower()
                for j in engine.sequences.jobs
            )
        )

    @property
    def extra_state_attributes(self) -> dict:
        return {"routine_id": self.routine_id}
