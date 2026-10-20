"""Shared routine execution used by the service API and the trigger engine.

Keeping this in one place means a routine started by a stored trigger, by the
``run_routine`` action, or by the visual editor's "Test" button all take the
exact same path: find the routine, evaluate its conditions, snapshot palettes
and default players, then hand the steps to the sequence runner.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .actions import ActionEngine
from .authorization import (
    ACTION_CONTEXT,
    affected_targets,
    async_authorizer,
    step_targets,
)
from .condition import ConditionContext, evaluate
from .const import DATA_COORDINATOR, DATA_ENGINE, DOMAIN
from .models import Routine
from .palettes import prepare_steps
from .progress import action_revision
from .validation import validate_steps

if TYPE_CHECKING:
    from .actions.sequence import SequenceJob
    from .coordinator import HolidayControllerCoordinator

_LOGGER = logging.getLogger(__name__)


def get_engine(hass: HomeAssistant) -> ActionEngine:
    """Return the action engine, or raise when the entry is not loaded."""
    engine = hass.data.get(DOMAIN, {}).get(DATA_ENGINE)
    if engine is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return engine


def get_coordinator(hass: HomeAssistant) -> HolidayControllerCoordinator:
    """Return the coordinator, or raise when the entry is not loaded."""
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_COORDINATOR)
    if coordinator is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return coordinator


def ensure_enabled(engine: ActionEngine) -> None:
    """Refuse new work while the controller is forced off."""
    if not engine.sound.enabled:
        raise ServiceValidationError(
            "Controller is forced off; select Auto or Force on first"
        )


def find_routine(
    coordinator: HolidayControllerCoordinator, routine_id: str
) -> Routine | None:
    """Find a stored routine by id, case-insensitively."""
    wanted = routine_id.strip().lower()
    routines = (coordinator.data or {}).get("routines", [])
    return next((r for r in routines if r.id.lower() == wanted), None)


async def async_execute_routine(
    hass: HomeAssistant,
    routine_id: str,
    *,
    skip_conditions: bool = False,
    source: str = "service",
    context: Context | None = None,
    admission: dict[str, Any] | None = None,
) -> SequenceJob | None:
    """Run a stored routine after evaluating its conditions.

    Returns the started job, or ``None`` when conditions/cooldown/overlap skip it.
    Raises ``ServiceValidationError`` for an unknown
    id or invalid step parameters, and when the controller is forced off.
    An optional admission report also describes skips, including Force off,
    without changing the legacy callers' return/exception contract.
    """
    engine = get_engine(hass)
    if admission is not None and not engine.sound.enabled:
        admission.update(accepted=False, status="skipped", reason="force_off")
        return None
    ensure_enabled(engine)
    coordinator = get_coordinator(hass)
    data = coordinator.data or {}

    routine = find_routine(coordinator, routine_id)
    if routine is None:
        known = ", ".join(r.id for r in data.get("routines", [])) or "none configured"
        raise ServiceValidationError(f"Unknown routine {routine_id!r} ({known})")

    if not skip_conditions:
        condition_context = ConditionContext(
            hass=hass,
            now=dt_util.now(),
            holidays=data.get("holidays", []),
            occurrence=data.get("occurrence"),
            force_holiday=data.get("override_mode") == "force_on",
        )
        if not evaluate(routine.conditions, condition_context):
            _LOGGER.debug(
                "Routine %r (%s) skipped: conditions not met", routine.id, source
            )
            if admission is not None:
                admission.update(accepted=False, status="skipped", reason="conditions")
            return None

    check = await async_authorizer(hass, context)
    ensure_enabled(engine)
    try:
        steps = validate_steps(
            prepare_steps(routine.steps, data, engine.sound.default_players),
            resolved=True,
            default_interval=engine.fades.default_interval,
        )
    except (TypeError, ValueError, OverflowError) as err:
        raise ServiceValidationError(str(err)) from err
    check(
        affected_targets(
            engine, step_targets(hass, steps), interrupt=routine.policy == "interrupt"
        )
    )
    remaining = engine.cooldowns.remaining(routine.id, routine.cooldown)
    if remaining > 0:
        _LOGGER.debug(
            "Routine %r (%s) skipped: cooldown has %.3f seconds remaining",
            routine.id,
            source,
            remaining,
        )
        if admission is not None:
            admission.update(
                accepted=False,
                status="skipped",
                reason="cooldown",
                cooldown_remaining=remaining,
            )
        return None

    run = engine.statistics.new_run(routine.id, routine.name, source, context)
    token = ACTION_CONTEXT.set(context)
    try:
        job = engine.sequences.start(
            f"routine:{routine.id}",
            steps,
            policy=routine.policy,
            routine_run=run,
            action_revision=action_revision(routine.steps),
        )
    finally:
        ACTION_CONTEXT.reset(token)
    if job is not None:
        # No await separates the check, admission and record: simultaneous HA
        # trigger/service callbacks cannot both pass the same cooldown gate.
        engine.cooldowns.record(routine.id)
        engine.managed_lights.update(t for t in job.targets if t.startswith("light."))
        if admission is not None:
            admission.update(
                accepted=True,
                status="queued" if job.queued else "accepted",
                run_id=run.run_id,
            )
    else:
        if admission is not None:
            admission.update(accepted=False, status="skipped", reason="overlap")
        _LOGGER.info(
            "Routine %r (%s) skipped: busy and policy is %r",
            routine.id,
            source,
            routine.policy,
        )
    return job
