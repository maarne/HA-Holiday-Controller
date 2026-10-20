"""The Holiday Automation Controller integration."""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .actions import ActionEngine
from .audio import AudioCatalog
from .audio_services import async_setup_audio_services
from .const import (
    CARD_MODULE_URL,
    CONF_AUDIO_MAX_SIZE_MB,
    CONF_DEFAULT_MEDIA_PLAYERS,
    CONF_FADE_STEP_INTERVAL,
    CONF_IMPORTED,
    DATA_AUDIO,
    DATA_COORDINATOR,
    DATA_ENGINE,
    DATA_ENTITY_MANAGERS,
    DATA_TRIGGERS,
    DEFAULT_AUDIO_MAX_SIZE_MB,
    DEFAULT_FADE_STEP_INTERVAL,
    DOMAIN,
    PANEL_MODULE_URL,
    PANEL_URL_PATH,
)
from .coordinator import HolidayControllerCoordinator
from .media_source import AudioFileView
from .palette_services import async_setup_palette_services
from .parsers import stored_routine_id
from .services import async_setup_actions
from .store import HolidayStore
from .triggers import TriggerEngine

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
    async_setup_audio_services(hass)
    async_setup_palette_services(hass)
    hass.http.register_view(AudioFileView(hass))
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                CARD_MODULE_URL,
                str(Path(__file__).parent / "panel" / "holiday-card.js"),
                cache_headers=False,
            ),
            StaticPathConfig(
                PANEL_MODULE_URL,
                str(Path(__file__).parent / "panel" / "holiday-panel.js"),
                cache_headers=False,
            ),
        ]
    )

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
    await coordinator.async_load_controls()

    await coordinator.async_config_entry_first_refresh()

    default_interval = float(
        entry.options.get(CONF_FADE_STEP_INTERVAL, DEFAULT_FADE_STEP_INTERVAL)
    )
    engine = ActionEngine(hass, default_interval=default_interval)
    await engine.statistics.async_load()
    engine.statistics.retain(
        {
            routine_id
            for item in (coordinator.data.get("stored") or {}).get("routines") or []
            if (routine_id := stored_routine_id(item))
        }
    )
    engine.sound.master_volume = coordinator.master_volume
    engine.sound.enabled = coordinator.override_mode != "force_off"
    engine.sound.default_players = list(
        entry.options.get(CONF_DEFAULT_MEDIA_PLAYERS, [])
    )

    audio = AudioCatalog(
        hass,
        int(entry.options.get(CONF_AUDIO_MAX_SIZE_MB, DEFAULT_AUDIO_MAX_SIZE_MB))
        * 1024
        * 1024,
    )
    await audio.async_load()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    hass.data[DOMAIN][DATA_COORDINATOR] = coordinator
    hass.data[DOMAIN][DATA_ENGINE] = engine
    hass.data[DOMAIN][DATA_AUDIO] = audio
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await _async_register_panel(hass)

    # Forward platform setup (sensor)
    await hass.config_entries.async_forward_entry_setups(
        entry, ["sensor", "select", "number", "binary_sensor", "calendar"]
    )

    # Calendar triggers need their entity to exist before listeners attach.
    triggers = TriggerEngine(hass)
    hass.data[DOMAIN][DATA_TRIGGERS] = triggers
    await triggers.async_apply(coordinator.data.get("routines", []))

    @callback
    def _apply_triggers() -> None:
        hass.async_create_task(
            triggers.async_apply((coordinator.data or {}).get("routines", []))
        )

    entry.async_on_unload(coordinator.async_add_listener(_apply_triggers))

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> bool:
    """Unload a config entry."""
    data = hass.data.get(DOMAIN, {})

    # Detach triggers first so nothing new starts while we tear down.
    triggers: TriggerEngine | None = data.pop(DATA_TRIGGERS, None)
    if triggers is not None:
        await triggers.async_shutdown()

    for manager in data.pop(DATA_ENTITY_MANAGERS, []):
        await manager.async_shutdown()

    # Cancel any running fades/sequences before tearing down.
    engine: ActionEngine | None = data.pop(DATA_ENGINE, None)
    if engine is not None:
        await engine.async_shutdown()

    data.pop(DATA_COORDINATOR, None)
    audio: AudioCatalog | None = data.pop(DATA_AUDIO, None)
    if audio is not None:
        await audio.async_shutdown()
    coordinator: HolidayControllerCoordinator | None = data.pop(entry.entry_id, None)
    if coordinator is not None:
        await coordinator.async_shutdown()

    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, ["sensor", "select", "number", "binary_sensor", "calendar"]
    )
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if frontend.async_panel_exists(hass, PANEL_URL_PATH):
            frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)

    return unload_ok


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Register the holiday/routine editor in the sidebar (admin only, once)."""
    if frontend.async_panel_exists(hass, PANEL_URL_PATH):
        return
    # Cache-bust the module so an integration update is picked up without a
    # hard refresh (static paths are matched by path, so the query is ignored).
    integration = await async_get_integration(hass, DOMAIN)
    module_url = f"{PANEL_MODULE_URL}?v={integration.version}"
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name="holiday-panel",
        sidebar_title="Holiday Controller",
        sidebar_icon="mdi:calendar-star",
        module_url=module_url,
        config={"domain": DOMAIN},
        require_admin=True,
    )


async def _async_update_listener(
    hass: HomeAssistant, entry: HolidayControllerConfigEntry
) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
