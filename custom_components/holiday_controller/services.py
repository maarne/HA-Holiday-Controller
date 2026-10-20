"""Service registrations for Holiday Automation Controller."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from functools import wraps
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.trigger import async_validate_trigger_config

from .actions.fades import spec_from_dict as fade_spec_from_dict
from .actions.sequence import OVERLAP_POLICIES, steps_from_list
from .actions.sound import spec_from_dict as sound_spec_from_dict
from .audio_services import get_catalog
from .authorization import (
    ACTION_CONTEXT,
    affected_targets,
    async_authorizer,
    step_targets,
)
from .const import (
    DATA_COORDINATOR,
    DOMAIN,
    MAX_FADE_STEP_INTERVAL,
    MIN_FADE_STEP_INTERVAL,
    OVERRIDE_MODES,
    SERVICE_DELETE_HOLIDAY,
    SERVICE_DELETE_ROUTINE,
    SERVICE_FADE,
    SERVICE_LIST_HOLIDAYS,
    SERVICE_LIST_ROUTINES,
    SERVICE_PLAY_SOUND,
    SERVICE_RUN_ROUTINE,
    SERVICE_RUN_SEQUENCE,
    SERVICE_SAVE_HOLIDAY,
    SERVICE_SAVE_ROUTINE,
    SERVICE_SET_VOLUME,
    SERVICE_STOP,
    SERVICE_STOP_SOUND,
)
from .models import FADE_CURVES, FADE_MODE_ALIASES, FADE_MODES
from .overview import overview_snapshot
from .palettes import fade_with_palette, prepare_steps
from .parsers import (
    canonical_holiday,
    canonical_routine,
    stored_holiday_id,
    stored_routine_id,
)
from .preview import holiday_preview
from .progress import action_revision, job_snapshot
from .runtime import async_execute_routine, ensure_enabled, get_coordinator, get_engine
from .triggers import normalize_triggers
from .validation import finite, targets, validate_steps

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

RUN_SEQUENCE_SCHEMA = vol.Schema(
    {
        vol.Required("steps"): list,
        vol.Optional("policy", default="interrupt"): vol.In(OVERLAP_POLICIES),
        vol.Optional("key"): cv.string,
    }
)

SAVE_ROUTINE_SCHEMA = vol.Schema(
    {
        vol.Required("routine"): dict,
        vol.Optional("create_only", default=False): cv.boolean,
    }
)

DELETE_ROUTINE_SCHEMA = vol.Schema({vol.Required("routine_id"): cv.string})

SAVE_HOLIDAY_SCHEMA = vol.Schema({vol.Required("holiday"): dict})

DELETE_HOLIDAY_SCHEMA = vol.Schema({vol.Required("holiday_id"): cv.string})


def secure_action(handler):
    """Authorize the complete effect set before any mutation or interruption."""

    @wraps(handler)
    async def secured(call):
        engine = get_engine(call.hass)
        check = await async_authorizer(call.hass, call.context)
        service = call.service
        try:
            if service in ("fade", "play_sound", "run_sequence"):
                data = get_coordinator(call.hass).data or {}
                raw = (
                    call.data["steps"]
                    if service == "run_sequence"
                    else [{service: dict(call.data)}]
                )
                steps = validate_steps(
                    prepare_steps(
                        steps_from_list(raw), data, engine.sound.default_players
                    ),
                    resolved=True,
                    default_interval=engine.fades.default_interval,
                )
                check(
                    affected_targets(
                        engine,
                        step_targets(call.hass, steps),
                        interrupt=service == "fade"
                        or call.data.get("policy", "interrupt") == "interrupt",
                    )
                )
            elif service in ("stop", "stop_sound", "set_volume"):
                requested = call.data.get("entity_id")
                if service != "stop":
                    targets(requested, "media_player")
                if service == "set_volume":
                    finite(call.data["volume_level"], "Volume", 0, 1)
                touched = set(requested or [])
                if service == "stop":
                    for job in engine.sequences.jobs:
                        if requested is None or job.targets & touched:
                            touched.update(job.targets)
                    for job in engine.fades.jobs:
                        if requested is None or set(job.spec.targets) & touched:
                            touched.update(job.spec.targets)
                check(touched)
            else:
                coordinator = get_coordinator(call.hass)
                domain = "select" if service == "set_override" else "number"
                records = er.async_entries_for_config_entry(
                    er.async_get(call.hass), coordinator.config_entry.entry_id
                )
                controlled = {r.entity_id for r in records if r.domain == domain}
                controlled.update(engine.sound.managed_players)
                if call.data.get("mode") == "force_off":
                    controlled.update(engine.managed_lights)
                    for job in engine.sequences.jobs:
                        controlled.update(job.targets)
                    for job in engine.fades.jobs:
                        controlled.update(job.spec.targets)
                check(controlled)
        except (TypeError, ValueError, OverflowError) as err:
            raise ServiceValidationError(str(err)) from err
        token = ACTION_CONTEXT.set(call.context)
        try:
            return await handler(call)
        finally:
            ACTION_CONTEXT.reset(token)

    return secured


@secure_action
async def _async_handle_fade(call: ServiceCall) -> None:
    """Handle the fade service call."""
    engine = get_engine(call.hass)
    ensure_enabled(engine)
    try:
        coordinator = call.hass.data.get(DOMAIN, {}).get(DATA_COORDINATOR)
        spec = fade_spec_from_dict(
            fade_with_palette(dict(call.data), coordinator.data if coordinator else {})
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    engine.managed_lights.update(spec.targets)
    engine.fades.start(spec)


@secure_action
async def _async_handle_play_sound(call: ServiceCall) -> None:
    """Handle the play_sound service call."""
    engine = get_engine(call.hass)
    ensure_enabled(engine)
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


@secure_action
async def _async_handle_stop_sound(call: ServiceCall) -> None:
    """Handle the stop_sound service call."""
    engine = get_engine(call.hass)
    await engine.sound.async_stop(list(call.data["entity_id"]))


@secure_action
async def _async_handle_set_volume(call: ServiceCall) -> None:
    """Handle the set_volume service call."""
    engine = get_engine(call.hass)
    await engine.sound.async_set_volume(
        list(call.data["entity_id"]), float(call.data["volume_level"])
    )


@secure_action
async def _async_handle_stop(call: ServiceCall) -> None:
    """Handle the stop service call (cancel fades and sequences)."""
    engine = get_engine(call.hass)
    targets: list[str] | None = call.data.get("entity_id")
    sequences = engine.sequences.cancel(targets=targets, reason="stop_service")
    fades = engine.fades.cancel(targets=targets, reason="stop_service")
    _LOGGER.debug("stop service: cancelled %d sequences, %d fades", sequences, fades)


async def _async_handle_run_routine(call: ServiceCall) -> None:
    """Run a stored routine, evaluating its conditions first."""
    await async_execute_routine(
        call.hass,
        str(call.data["routine_id"]),
        skip_conditions=bool(call.data.get("skip_conditions", False)),
        source="service",
        context=call.context,
    )


@secure_action
async def _async_handle_run_sequence(call: ServiceCall) -> None:
    """Run an ad-hoc sequence of action steps (no stored routine)."""
    engine = get_engine(call.hass)
    ensure_enabled(engine)
    coordinator = get_coordinator(call.hass)
    data = coordinator.data or {}
    try:
        steps = steps_from_list(list(call.data["steps"]))
        prepared = validate_steps(
            prepare_steps(steps, data, engine.sound.default_players),
            resolved=True,
            default_interval=engine.fades.default_interval,
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    job = engine.sequences.start(
        str(call.data.get("key") or "sequence"), prepared, policy=call.data["policy"]
    )
    if job is not None:
        engine.managed_lights.update(t for t in job.targets if t.startswith("light."))


async def _async_handle_request_routine(call: ServiceCall) -> dict[str, Any]:
    """UI admission feedback; existing void run_routine behavior stays unchanged."""
    result: dict[str, Any] = {"routine_id": call.data["routine_id"]}
    await async_execute_routine(
        call.hass, call.data["routine_id"], context=call.context, admission=result
    )
    return result


async def _async_handle_list_routines(call: ServiceCall) -> dict[str, Any]:
    """Return stored routines (raw + parsed state) and editor reference data."""
    coordinator = get_coordinator(call.hass)
    engine = get_engine(call.hass)
    data = coordinator.data or {}
    parsed = {routine.id: routine for routine in data.get("routines", [])}
    live_jobs = engine.sequences.jobs
    running = {job.key for job in live_jobs if job.status in ("pending", "running")}
    by_routine = {}
    for job in live_jobs:
        if job.routine_run is not None:
            by_routine.setdefault(job.routine_run.routine_id.lower(), []).append(job)
    routines = []
    for item in (data.get("stored") or {}).get("routines") or []:
        routine_id = stored_routine_id(item)
        routine = parsed.get(routine_id) if routine_id else None
        jobs = by_routine.get(routine_id.lower(), []) if routine_id else []
        name = routine.name if routine else None
        if name is None and isinstance(item, Mapping):
            name = item.get("name")
        routines.append(
            {
                "id": routine_id or "",
                "name": name or routine_id or "",
                "valid": routine is not None,
                "busy": bool(routine)
                and (bool(jobs) or f"routine:{routine.id}" in running),
                "action_revision": action_revision(routine.steps) if routine else None,
                "jobs": [job_snapshot(job) for job in jobs[:50]],
                "job_count": len(jobs),
                "cooldown": routine.cooldown if routine else 0.0,
                "cooldown_remaining": engine.cooldowns.remaining(
                    routine.id, routine.cooldown
                )
                if routine
                else 0.0,
                "definition": dict(item) if isinstance(item, Mapping) else item,
                "statistics": engine.statistics.snapshot(routine_id)
                if routine_id
                else {},
            }
        )
    return {
        "routines": routines,
        "overview": overview_snapshot(coordinator, engine),
        "audio_max_bytes": get_catalog(call.hass).max_bytes,
        "holidays": [
            {"id": holiday.id, "name": holiday.name, "enabled": holiday.enabled}
            for holiday in data.get("holidays", [])
        ],
        "palettes": [
            {"id": palette.id, "name": palette.name, "colors": list(palette.colors)}
            for palette in data.get("palettes", [])
        ],
        "audio": [
            {
                "id": asset.id,
                "name": asset.name,
                "default_volume": asset.default_volume,
                "tags": list(asset.tags),
                "duration_s": asset.duration_s,
                "size_bytes": asset.size_bytes,
                "content_type": asset.content_type,
            }
            for asset in get_catalog(call.hass).assets
        ],
        "policies": list(OVERLAP_POLICIES),
    }


async def _async_handle_save_routine(call: ServiceCall) -> dict[str, Any]:
    """Validate and persist a routine definition from the visual editor."""
    coordinator = get_coordinator(call.hass)
    raw = call.data["routine"]
    if not isinstance(raw, Mapping):
        raise ServiceValidationError("'routine' must be a mapping")
    try:
        canonical = canonical_routine(raw)
        triggers = normalize_triggers(canonical["trigger"])
        if triggers:
            await async_validate_trigger_config(call.hass, triggers)
    except Exception as err:  # noqa: BLE001 - surface any validation failure
        raise ServiceValidationError(f"Invalid routine: {err}") from err
    try:
        saved = await coordinator.async_save_routine(
            canonical, create_only=call.data["create_only"]
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    return {"routine": saved}


async def _async_handle_delete_routine(call: ServiceCall) -> dict[str, Any]:
    """Delete a stored routine by id."""
    coordinator = get_coordinator(call.hass)
    routine_id = str(call.data["routine_id"])
    if not await coordinator.async_delete_routine(routine_id):
        raise ServiceValidationError(f"Unknown routine {routine_id!r}")
    return {"deleted": routine_id}


async def _async_handle_list_holidays(call: ServiceCall) -> dict[str, Any]:
    """Return stored holidays (raw + parsed state) and palettes for the editor."""
    coordinator = get_coordinator(call.hass)
    data = coordinator.data or {}
    parsed = {holiday.id: holiday for holiday in data.get("holidays", [])}
    holidays = []
    for item in (data.get("stored") or {}).get("holidays") or []:
        holiday_id = stored_holiday_id(item)
        holiday = parsed.get(holiday_id) if holiday_id else None
        valid = holiday is not None
        if valid:
            try:
                canonical_holiday(item)
            except TypeError, ValueError, OverflowError:
                valid = False
        name = holiday.name if holiday else None
        if name is None and isinstance(item, Mapping):
            name = item.get("name")
        if holiday is not None:
            enabled = holiday.enabled
        elif isinstance(item, Mapping):
            enabled = item.get("enabled", True) is not False
        else:
            enabled = True
        holidays.append(
            {
                "id": holiday_id or "",
                "name": name or holiday_id or "",
                "enabled": bool(enabled),
                "valid": valid,
                "definition": dict(item) if isinstance(item, Mapping) else item,
            }
        )
    return {
        "holidays": holidays,
        "palettes": [
            {"id": palette.id, "name": palette.name, "colors": list(palette.colors)}
            for palette in data.get("palettes", [])
        ],
    }


async def _async_handle_save_holiday(call: ServiceCall) -> dict[str, Any]:
    """Validate and persist a holiday definition from the visual editor."""
    coordinator = get_coordinator(call.hass)
    raw = call.data["holiday"]
    if not isinstance(raw, Mapping):
        raise ServiceValidationError("'holiday' must be a mapping")
    try:
        canonical = canonical_holiday(raw)
    except (TypeError, ValueError) as err:
        raise ServiceValidationError(f"Invalid holiday: {err}") from err
    saved = await coordinator.async_save_holiday(canonical)
    return {"holiday": saved}


async def _async_handle_preview_holiday(call: ServiceCall) -> dict[str, Any]:
    """Preview a validated draft without saving it or changing controller state."""
    try:
        return {"preview": holiday_preview(call.hass, call.data["holiday"])}
    except (TypeError, ValueError, OverflowError) as err:
        raise ServiceValidationError(f"Invalid holiday: {err}") from err


async def _async_handle_delete_holiday(call: ServiceCall) -> dict[str, Any]:
    """Delete a stored holiday by id."""
    coordinator = get_coordinator(call.hass)
    holiday_id = str(call.data["holiday_id"])
    try:
        deleted = await coordinator.async_delete_holiday(holiday_id)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    if not deleted:
        raise ServiceValidationError(f"Unknown holiday {holiday_id!r}")
    return {"deleted": holiday_id}


@secure_action
async def _async_handle_controls(call: ServiceCall) -> None:
    try:
        if call.service == "set_override":
            await get_coordinator(call.hass).async_set_controls(**dict(call.data))
        else:
            await get_coordinator(call.hass).async_set_controls(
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
    hass.services.async_register(
        DOMAIN,
        SERVICE_RUN_SEQUENCE,
        _async_handle_run_sequence,
        schema=RUN_SEQUENCE_SCHEMA,
    )
    # Routine editing is administrator-only (mirrors the audio admin actions).
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_LIST_ROUTINES,
        _async_handle_list_routines,
        schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_SAVE_ROUTINE,
        _async_handle_save_routine,
        schema=SAVE_ROUTINE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_DELETE_ROUTINE,
        _async_handle_delete_routine,
        schema=DELETE_ROUTINE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    # Holiday editing mirrors the routine trio (administrator only).
    async_register_admin_service(
        hass,
        DOMAIN,
        "request_routine",
        _async_handle_request_routine,
        schema=vol.Schema({vol.Required("routine_id"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "preview_holiday",
        _async_handle_preview_holiday,
        schema=SAVE_HOLIDAY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_LIST_HOLIDAYS,
        _async_handle_list_holidays,
        schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_SAVE_HOLIDAY,
        _async_handle_save_holiday,
        schema=SAVE_HOLIDAY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_DELETE_HOLIDAY,
        _async_handle_delete_holiday,
        schema=DELETE_HOLIDAY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
