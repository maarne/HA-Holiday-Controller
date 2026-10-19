"""Native three-way holiday override selector."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, OVERRIDE_MODES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([OverrideSelect(hass.data[DOMAIN][entry.entry_id], entry)])


class OverrideSelect(CoordinatorEntity, SelectEntity):
    """Auto / force-on / force-off, persisted by the coordinator."""

    _attr_has_entity_name = True
    _attr_name = "Override"
    _attr_icon = "mdi:calendar-edit"
    _attr_options = list(OVERRIDE_MODES)

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_override"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Holiday Automation Controller"
        )

    @property
    def current_option(self) -> str:
        return self.coordinator.override_mode

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.async_set_controls(mode=option)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
