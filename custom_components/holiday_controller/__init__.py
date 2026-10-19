"""The Holiday Automation Controller integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .actions import ActionEngine
from .const import (
    CONF_FADE_STEP_INTERVAL,
    CONF_IMPORTED,
    DATA_COORDINATOR,
    DATA_ENGINE,
    DEFAULT_FADE_STEP_INTERVAL,
    DOMAIN,
)
from .coordinator import HolidayControllerCoordinator
from .services import async_setup_actions
from .store import HolidayStore

_LOGGER = logging.getLogger(__name__)

type HolidayControllerConfigEntry = ConfigEntry[HolidayControllerCoordinator]

# YAML schema — supports the `holiday_controller:` block from the README.
# The raw config is imported into a config entry (UI is the primary config path)
# and then seeds the persistent store on first setup.
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional(DOMAIN): vol.Schema(
            {
                vol.Optional("holidays", default=list): list,
                vol.Optional("routines", default=list): list,
                vol.Optional("palettes", default=list): list,
            },
            extra=vol.ALLOW_EXTRA,
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up from YAML configuration by importing it into a config entry."""
    # Services are registered even without an entry (calls then raise
    # "not loaded"), so the domain is always usable from Developer Tools.
    async_setup_actions(hass)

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
    async_setup_actions(hass)

    store = HolidayStore(hass)
    # Seed the store once from YAML-imported config. The store is the source
    # of truth afterwards (UI edits and future features write to it).
    imported = entry.data.get(CONF_IMPORTED)
    if imported and not await store.async_load():
        _LOGGER.info("Seeding persistent storage from imported YAML configuration")
        await store.async_save(dict(imported))

    coordinator = HolidayControllerCoordinator(hass, entry, store)

    await coordinator.async_config_entry_first_refresh()

    default_interval = float(
        entry.options.get(CONF_FADE_STEP_INTERVAL, DEFAULT_FADE_STEP_INTERVAL)
    )
    engine = ActionEngine(hass, default_interval=default_interval)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    hass.data[DOMAIN][DATA_COORDINATOR] = coordinator
    hass.data[DOMAIN][DATA_ENGINE] = engine
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Forward platform setup (sensor)
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> bool:
    """Unload a config entry."""
    data = hass.data.get(DOMAIN, {})

    # Cancel any running fades/sequences before tearing down.
    engine: ActionEngine | None = data.pop(DATA_ENGINE, None)
    if engine is not None:
        await engine.async_shutdown()

    data.pop(DATA_COORDINATOR, None)
    coordinator: HolidayControllerCoordinator | None = data.pop(entry.entry_id, None)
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
