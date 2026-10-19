"""Service registrations for Holiday Automation Controller (Phase 2)."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .actions import ActionEngine
from .actions.fades import spec_from_dict as fade_spec_from_dict
from .actions.sound import spec_from_dict as sound_spec_from_dict
from .const import (
    DATA_ENGINE,
    DOMAIN,
    MAX_FADE_STEP_INTERVAL,
    MIN_FADE_STEP_INTERVAL,
    SERVICE_FADE,
    SERVICE_PLAY_SOUND,
    SERVICE_SET_VOLUME,
    SERVICE_STOP,
    SERVICE_STOP_SOUND,
)
from .models import FADE_CURVES, FADE_MODE_ALIASES, FADE_MODES

_LOGGER = logging.getLogger(__name__)

FADE_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_ids,
        vol.Optional("mode", default="fade_in"): vol.In(
            [*FADE_MODES, *FADE_MODE_ALIASES]
        ),
        vol.Optional("duration", default=3.0): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=3600)
        ),
        vol.Optional("curve"): vol.In(FADE_CURVES),
        vol.Optional("exponent", default=3.0): vol.All(
            vol.Coerce(float), vol.Range(min=1.0, max=10.0)
        ),
        vol.Optional("colors"): vol.Any(cv.string, [vol.Any(cv.string, [cv.byte])]),
        vol.Optional("from_brightness"): cv.byte,
        vol.Optional("to_brightness"): cv.byte,
        vol.Optional("step_interval"): vol.All(
            vol.Coerce(float),
            vol.Range(min=MIN_FADE_STEP_INTERVAL, max=MAX_FADE_STEP_INTERVAL),
        ),
        vol.Optional("transition", default=0.0): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=300)
        ),
        vol.Optional("hold", default=0.0): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=3600)
        ),
        vol.Optional("cycles", default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=100)
        ),
        vol.Optional("pulse_period", default=1.0): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=60)
        ),
        vol.Optional("rate_acceleration", default=1.0): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=1.0)
        ),
    }
)

PLAY_SOUND_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_ids,
        vol.Required("asset"): cv.string,
        vol.Optional("volume"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1)),
        vol.Optional("stop_others", default=False): cv.boolean,
        vol.Optional("await", default=False): cv.boolean,
        vol.Optional("content_type", default="music"): cv.string,
    }
)

STOP_SOUND_SCHEMA = vol.Schema({vol.Required("entity_id"): cv.entity_ids})

SET_VOLUME_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_ids,
        vol.Required("volume_level"): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=1)
        ),
    }
)

STOP_SCHEMA = vol.Schema(
    {vol.Optional("entity_id"): cv.entity_ids}, extra=vol.ALLOW_EXTRA
)


def _engine(hass: HomeAssistant) -> ActionEngine:
    """Return the action engine, or raise when the entry is not loaded."""
    engine = hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
    if engine is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return engine


async def _async_handle_fade(call: ServiceCall) -> None:
    """Handle the fade service call."""
    engine = _engine(call.hass)
    try:
        spec = fade_spec_from_dict(dict(call.data))
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    engine.fades.start(spec)


async def _async_handle_play_sound(call: ServiceCall) -> None:
    """Handle the play_sound service call."""
    engine = _engine(call.hass)
    try:
        spec = sound_spec_from_dict(dict(call.data))
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    await engine.sound.async_play(
        spec.players,
        spec.asset,
        volume=spec.volume,
        stop_others=spec.stop_others,
        await_playback=spec.await_playback,
        content_type=spec.content_type,
    )


async def _async_handle_stop_sound(call: ServiceCall) -> None:
    """Handle the stop_sound service call."""
    engine = _engine(call.hass)
    await engine.sound.async_stop(list(call.data["entity_id"]))


async def _async_handle_set_volume(call: ServiceCall) -> None:
    """Handle the set_volume service call."""
    engine = _engine(call.hass)
    await engine.sound.async_set_volume(
        list(call.data["entity_id"]), float(call.data["volume_level"])
    )


async def _async_handle_stop(call: ServiceCall) -> None:
    """Handle the stop service call (cancel fades and sequences)."""
    engine = _engine(call.hass)
    targets: list[str] | None = call.data.get("entity_id")
    sequences = engine.sequences.cancel(targets=targets, reason="stop_service")
    fades = engine.fades.cancel(targets=targets, reason="stop_service")
    _LOGGER.debug("stop service: cancelled %d sequences, %d fades", sequences, fades)


@callback
def async_setup_actions(hass: HomeAssistant) -> None:
    """Register Phase 2 services (idempotent)."""
    if hass.services.has_service(DOMAIN, SERVICE_FADE):
        return
    hass.services.async_register(
        DOMAIN, SERVICE_FADE, _async_handle_fade, schema=FADE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAY_SOUND,
        _async_handle_play_sound,
        schema=PLAY_SOUND_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_SOUND,
        _async_handle_stop_sound,
        schema=STOP_SOUND_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_VOLUME, _async_handle_set_volume, schema=SET_VOLUME_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_STOP, _async_handle_stop, schema=STOP_SCHEMA
    )
