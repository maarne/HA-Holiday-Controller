"""Service registrations for Holiday Automation Controller."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .actions import ActionEngine
from .actions.fades import spec_from_dict as fade_spec_from_dict
from .actions.sound import spec_from_dict as sound_spec_from_dict
from .condition import ConditionContext, evaluate
from .const import (
    DATA_COORDINATOR,
    DATA_ENGINE,
    DOMAIN,
    MAX_FADE_STEP_INTERVAL,
    MIN_FADE_STEP_INTERVAL,
    OVERRIDE_MODES,
    SERVICE_FADE,
    SERVICE_PLAY_SOUND,
    SERVICE_RUN_ROUTINE,
    SERVICE_SET_VOLUME,
    SERVICE_STOP,
    SERVICE_STOP_SOUND,
)
from .coordinator import HolidayControllerCoordinator
from .models import FADE_CURVES, FADE_MODE_ALIASES, FADE_MODES
from .palettes import fade_with_palette, prepare_steps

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
        vol.Optional("palette"): cv.string,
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
        vol.Optional("entity_id"): cv.entity_ids,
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

RUN_ROUTINE_SCHEMA = vol.Schema(
    {
        vol.Required("routine_id"): cv.string,
        vol.Optional("skip_conditions", default=False): cv.boolean,
    }
)


def _engine(hass: HomeAssistant) -> ActionEngine:
    """Return the action engine, or raise when the entry is not loaded."""
    engine = hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
    if engine is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return engine


def _coordinator(hass: HomeAssistant) -> HolidayControllerCoordinator:
    """Return the coordinator, or raise when the entry is not loaded."""
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_COORDINATOR)
    if coordinator is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return coordinator


async def _async_handle_fade(call: ServiceCall) -> None:
    """Handle the fade service call."""
    engine = _engine(call.hass)
    _ensure_enabled(engine)
    try:
        coordinator = call.hass.data.get(DOMAIN, {}).get(DATA_COORDINATOR)
        spec = fade_spec_from_dict(
            fade_with_palette(dict(call.data), coordinator.data if coordinator else {})
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    engine.managed_lights.update(spec.targets)
    engine.fades.start(spec)


async def _async_handle_play_sound(call: ServiceCall) -> None:
    """Handle the play_sound service call."""
    engine = _engine(call.hass)
    _ensure_enabled(engine)
    try:
        data = dict(call.data)
        data.setdefault("entity_id", engine.sound.default_players)
        spec = sound_spec_from_dict(data)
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


async def _async_handle_run_routine(call: ServiceCall) -> None:
    """Run a stored routine, evaluating its conditions first."""
    engine = _engine(call.hass)
    _ensure_enabled(engine)
    coordinator = _coordinator(call.hass)
    data = coordinator.data or {}

    routine_id = str(call.data["routine_id"]).strip()
    routines = data.get("routines", [])
    routine = next((r for r in routines if r.id.lower() == routine_id.lower()), None)
    if routine is None:
        known = ", ".join(r.id for r in routines) or "none configured"
        raise ServiceValidationError(f"Unknown routine {routine_id!r} ({known})")

    if not call.data.get("skip_conditions", False):
        context = ConditionContext(
            hass=call.hass,
            now=dt_util.now(),
            holidays=data.get("holidays", []),
            occurrence=data.get("occurrence"),
            force_holiday=data.get("override_mode") == "force_on",
        )
        if not evaluate(routine.conditions, context):
            _LOGGER.debug("Routine %r skipped: conditions not met", routine.id)
            return

    try:
        steps = prepare_steps(routine.steps, data, engine.sound.default_players)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    job = engine.sequences.start(f"routine:{routine.id}", steps, policy=routine.policy)
    if job is not None:
        engine.managed_lights.update(t for t in job.targets if t.startswith("light."))
    if job is None:
        _LOGGER.info(
            "Routine %r skipped: busy and policy is %r", routine.id, routine.policy
        )


def _ensure_enabled(engine: ActionEngine) -> None:
    if not engine.sound.enabled:
        raise ServiceValidationError(
            "Controller is forced off; select Auto or Force on first"
        )


async def _async_handle_controls(call: ServiceCall) -> None:
    try:
        if call.service == "set_override":
            await _coordinator(call.hass).async_set_controls(**dict(call.data))
        else:
            await _coordinator(call.hass).async_set_controls(
                master_volume=call.data["volume_level"]
            )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err


@callback
def async_setup_actions(hass: HomeAssistant) -> None:
    """Register the integration services (idempotent)."""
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
    hass.services.async_register(
        DOMAIN,
        SERVICE_RUN_ROUTINE,
        _async_handle_run_routine,
        schema=RUN_ROUTINE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        "set_override",
        _async_handle_controls,
        schema=vol.Schema(
            {
                vol.Required("mode"): vol.In(OVERRIDE_MODES),
                vol.Optional("holiday_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "set_master_volume",
        _async_handle_controls,
        schema=vol.Schema(
            {
                vol.Required("volume_level"): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=1)
                ),
            }
        ),
    )
