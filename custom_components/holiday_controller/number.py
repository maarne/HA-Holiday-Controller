"""Native persistent master-volume number entity."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MasterVolumeNumber(hass.data[DOMAIN][entry.entry_id], entry)])


class MasterVolumeNumber(CoordinatorEntity, NumberEntity):
    """Scale controller sound volumes without changing audio-asset defaults."""

    _attr_has_entity_name = True
    _attr_name = "Master volume"
    _attr_icon = "mdi:volume-high"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "%"
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_master_volume"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Holiday Automation Controller"
        )

    @property
    def native_value(self) -> float:
        return self.coordinator.master_volume * 100

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_controls(master_volume=value / 100)
