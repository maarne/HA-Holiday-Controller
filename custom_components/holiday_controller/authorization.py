"""Preflight authorization and caller context for public device actions."""

from contextvars import ContextVar

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import Context
from homeassistant.exceptions import Unauthorized, UnknownUser

ACTION_CONTEXT: ContextVar[Context | None] = ContextVar(
    "holiday_action_context", default=None
)


async def async_authorizer(hass, context):
    """Resolve the user once; returned checks run without yielding before admission."""
    user = None
    if context and context.user_id:
        user = await hass.auth.async_get_user(context.user_id)
        if user is None:
            raise UnknownUser(context=context)

    def check(targets):
        if user is not None and not user.is_admin:
            for entity_id in targets:
                if not user.permissions.check_entity(entity_id, POLICY_CONTROL):
                    raise Unauthorized(context=context, entity_id=entity_id)

    return check


def affected_targets(engine, targets, *, interrupt=False):
    """Include entire jobs that would be cancelled, not just their intersection."""
    targets = set(targets)
    if interrupt:
        for job in engine.sequences.jobs:
            if job.targets & targets:
                targets.update(job.targets)
        for job in engine.fades.jobs:
            if set(job.spec.targets) & targets:
                targets.update(job.spec.targets)
    return targets


def step_targets(hass, steps):
    """Canonical action targets, including explicit stop-other-player effects."""
    targets = set()
    for step in steps:
        targets.update(step.params.get("entity_id", []))
        if step.kind == "play_sound" and step.params.get("stop_others"):
            targets.update(
                state.entity_id for state in hass.states.async_all("media_player")
            )
    return targets
