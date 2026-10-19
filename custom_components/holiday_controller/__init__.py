"""The Holiday Automation Controller integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import HolidayControllerCoordinator
from .store import HolidayStore

_LOGGER = logging.getLogger(__name__)

type HolidayControllerConfigEntry = ConfigEntry[HolidayControllerCoordinator]

# YAML schema — supports the `holiday_controller:` block from the README.
# The raw config is imported into a config entry (UI is the primary config path).
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional(DOMAIN): vol.Schema(
            {vol.Optional("holidays", default=list): list},
            extra=vol.ALLOW_EXTRA,
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up from YAML configuration by importing it into a config entry."""
    conf = config.get(DOMAIN)
    if conf is None:
        return True

    if not hass.config_entries.async_entries(DOMAIN):
        _LOGGER.info("Importing YAML configuration into a config entry")
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data=conf,
            )
        )
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> bool:
    """Set up Holiday Automation Controller from a config entry."""
    store = HolidayStore(hass)
    coordinator = HolidayControllerCoordinator(hass, entry, store)

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Forward platform setup (sensor)
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> bool:
    """Unload a config entry."""
    coordinator: HolidayControllerCoordinator | None = hass.data.get(DOMAIN, {}).pop(
        entry.entry_id, None
    )
    if coordinator is not None:
        await coordinator.async_shutdown()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, ["sensor"])
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)

    return unload_ok


async def _async_update_listener(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
