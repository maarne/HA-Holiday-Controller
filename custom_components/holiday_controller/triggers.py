"""Integration-owned trigger listeners (no separate HA automations required).

Routines may declare HA-native ``trigger`` configs (state, time, time_pattern,
sun, event, numeric_state, homeassistant, webhook, …). The integration
subscribes them itself through Home Assistant's generic trigger helper, so a
routine fires straight from the stored definition and no automation has to be
created for it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

from homeassistant.const import CONF_PLATFORM
from homeassistant.core import CALLBACK_TYPE, Context, HomeAssistant
from homeassistant.helpers.trigger import (
    async_initialize_triggers,
    async_validate_trigger_config,
)

from .const import DOMAIN
from .models import Routine
from .runtime import async_execute_routine

_LOGGER = logging.getLogger(__name__)


def normalize_triggers(raw: Any) -> list[dict[str, Any]]:
    """Return trigger configs guaranteed to be mappings that name a platform.

    Only the shape the generic trigger helper requires is enforced here; the
    per-platform schema is checked later by ``async_validate_trigger_config``.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"routine 'trigger' must be a list, got {type(raw).__name__}")
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"trigger[{index}] must be a mapping")
        platform = item.get(CONF_PLATFORM)
        if not isinstance(platform, str) or not platform.strip():
            raise ValueError(f"trigger[{index}] needs a 'platform'")
        normalized.append(dict(item))
    return normalized


def trigger_signature(triggers: Any) -> str:
    """Stable fingerprint of a routine's raw triggers (change detection)."""
    return json.dumps(triggers, sort_keys=True, default=str)


class TriggerEngine:
    """Subscribes Home Assistant's trigger platforms to stored routines."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the engine."""
        self.hass = hass
        self._subscriptions: dict[str, tuple[str, CALLBACK_TYPE | None]] = {}
        self._lock = asyncio.Lock()
        self._closing = False

    async def async_apply(self, routines: list[Routine]) -> None:
        """(Re)subscribe triggers, doing nothing when nothing changed.

        Called after every coordinator publish. The signature check keeps the
        60-second refresh tick from churning subscriptions when only the
        calendar moved.
        """
        desired = {}
        for routine in routines:
            if routine.trigger:
                desired.setdefault(routine.id.lower(), routine)
        async with self._lock:
            if self._closing:
                return
            for key, (signature, remove) in list(self._subscriptions.items()):
                if key not in desired or signature != trigger_signature(
                    desired[key].trigger
                ):
                    if remove is not None:
                        remove()
                    del self._subscriptions[key]
            for key, routine in desired.items():
                if key not in self._subscriptions:
                    remove = await self._async_attach(routine)
                    self._subscriptions[key] = (
                        trigger_signature(routine.trigger),
                        remove,
                    )

    @property
    def _removers(self) -> list[CALLBACK_TYPE]:
        return [
            remove for _, remove in self._subscriptions.values() if remove is not None
        ]

    async def _async_attach(self, routine: Routine) -> CALLBACK_TYPE | None:
        """Validate and attach one routine's triggers; never raises."""
        try:
            config = normalize_triggers(routine.trigger)
            if not config:
                return
            validated = await async_validate_trigger_config(self.hass, config)
        except Exception as err:  # noqa: BLE001 - a bad trigger must not break setup
            _LOGGER.warning(
                "Routine %r has invalid triggers and will not auto-run: %s",
                routine.id,
                err,
            )
            return
        try:
            remove = await async_initialize_triggers(
                self.hass,
                validated,
                self._action_for(routine.id),
                DOMAIN,
                f"routine {routine.id}",
                _LOGGER.log,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Failed to attach triggers for routine %r", routine.id)
            return
        if remove is not None:
            _LOGGER.debug(
                "Attached %d trigger(s) for routine %r", len(validated), routine.id
            )
        return remove

    def _action_for(self, routine_id: str):  # noqa: ANN202 - small closure factory
        async def _action(
            run_variables: dict[str, Any], context: Context | None = None
        ) -> None:
            await self._async_fire(routine_id, run_variables, context)

        return _action

    async def _async_fire(
        self,
        routine_id: str,
        run_variables: dict[str, Any],
        context: Context | None = None,
    ) -> None:
        """Run a routine in response to a trigger, logging refusals."""
        _LOGGER.debug("Trigger fired for routine %r: %s", routine_id, run_variables)
        try:
            await async_execute_routine(
                self.hass, routine_id, source="trigger", context=context
            )
        except Exception:  # noqa: BLE001 - a refusal must not crash the trigger
            _LOGGER.warning(
                "Routine %r was triggered but could not run", routine_id, exc_info=True
            )

    def _remove_all(self) -> None:
        for remove in self._removers:
            remove()
        self._subscriptions.clear()

    async def async_shutdown(self) -> None:
        """Detach every trigger before the integration unloads."""
        self._closing = True
        async with self._lock:
            self._remove_all()
