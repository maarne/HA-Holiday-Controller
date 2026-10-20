"""Desired behavior for the high-priority review regressions."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.service import entity_service_call

from custom_components.holiday_controller.actions import ActionEngine
from custom_components.holiday_controller.actions.fades import spec_from_dict
from custom_components.holiday_controller.actions.sequence import steps_from_list
from custom_components.holiday_controller.const import DATA_ENGINE, DOMAIN
from tests.test_holiday_editor import call, setup


async def test_read_only_user_cannot_proxy_devices_or_controls(
    hass, hass_read_only_user
):
    _, coordinator = await setup(hass, {})
    controlled = []

    class ReviewEntity(Entity):
        _attr_available = True

        async def async_turn_on(self, **kwargs):
            controlled.append(self._context.user_id)

    entity = ReviewEntity()
    entity.hass, entity.entity_id = hass, "light.review"
    hass.states.async_set(entity.entity_id, "off")

    async def native_handler(service_call):
        await entity_service_call(
            hass, {entity.entity_id: entity}, "async_turn_on", service_call
        )

    hass.services.async_register("light", "turn_on", native_handler)
    context = Context(user_id=hass_read_only_user.id)
    for service, data in [
        ("run_sequence", {"steps": [{"turn_on": {"entity_id": entity.entity_id}}]}),
        ("fade", {"entity_id": entity.entity_id}),
        ("set_override", {"mode": "force_off"}),
        ("set_master_volume", {"volume_level": 0.5}),
    ]:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, service, data, blocking=True, context=context
            )
    assert not controlled
    assert not hass.data[DOMAIN][DATA_ENGINE].sequences.jobs
    assert coordinator.override_mode == "auto" and coordinator.master_volume == 1


async def test_authorized_child_calls_keep_user_context(hass, hass_admin_user):
    await setup(hass, {})
    received = []

    async def record(service_call):
        received.append(service_call.context.user_id)

    hass.services.async_register("light", "turn_on", record)
    await hass.services.async_call(
        DOMAIN,
        "run_sequence",
        {"steps": [{"turn_on": {"entity_id": "light.review"}}]},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    await hass.async_block_till_done()
    assert received == [hass_admin_user.id]


@pytest.mark.parametrize("kind", ["fade", "play_sound"])
@pytest.mark.parametrize(
    "reason", ["stop_service", "force_off", "interrupted", "shutdown"]
)
async def test_final_child_cancellation_is_not_success(
    hass, light_calls, media_calls, kind, reason
):
    engine = ActionEngine(hass)
    entered = asyncio.Event()
    if kind == "fade":

        async def wait(_seconds):
            entered.set()
            await asyncio.Event().wait()

        engine.fades.sleep = wait
        raw = {"fade": {"entity_id": "light.review", "duration": 3}}
    else:

        async def wait(*args):
            entered.set()
            await asyncio.Event().wait()

        engine.sound._async_wait_for_state = wait
        raw = {
            "play_sound": {
                "entity_id": "media_player.review",
                "asset": "sample",
                "await": True,
            }
        }
    run = engine.statistics.new_run("review", "Review", "service")
    job = engine.sequences.start("review", steps_from_list([raw]), routine_run=run)
    await asyncio.wait_for(entered.wait(), 2)
    engine.sequences.cancel(reason=reason)
    await job.task
    assert job.status == "cancelled" and job.cancel_reason == reason
    assert job.completed_steps == 0
    assert engine.statistics.snapshot("review")["completed_count"] == 0
    assert engine.statistics.snapshot("review")["cancelled_count"] == 1
    await engine.async_shutdown()


@pytest.mark.parametrize(
    "bad",
    [
        {"delay": "bad"},
        {"fade": {"entity_id": "light.x", "duration": 1e12}},
        {"turn_off": {"entity_id": "media_player.wrong"}},
        {"play_sound": {"asset": "boo", "stop_others": "false"}},
    ],
)
async def test_invalid_actions_fail_before_save_or_any_execution(hass, bad):
    await setup(hass, {})
    with pytest.raises(ServiceValidationError):
        await call(hass, "save_routine", {"routine": {"id": "bad", "actions": [bad]}})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "run_sequence",
            {"steps": [{"turn_off": {"entity_id": "light.x"}}, bad]},
            blocking=True,
        )
    engine = hass.data[DOMAIN][DATA_ENGINE]
    assert not engine.sequences.jobs and not engine.managed_lights


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 1e12])
def test_nonfinite_or_oversized_fade_rejected(value):
    with pytest.raises(ValueError):
        spec_from_dict({"entity_id": "light.x", "duration": value})


async def test_bad_imports_are_isolated_and_raw_entries_survive_reload(hass):
    seed = {
        "holidays": [
            {"name": "Bad month", "date": "13-01"},
            {"name": "Bad color", "date": "10-31", "palette": [[None, 0, 0]]},
            {"name": "Good", "date": "10-31"},
            {"name": "Closed", "date": "10-31", "active_hours": "bad"},
        ]
    }
    entry, coordinator = await setup(hass, seed)
    assert [h.name for h in coordinator.data["holidays"]] == ["Good", "Closed"]
    assert coordinator.data["holidays"][1].active_window.invalid
    assert coordinator.data["stored"]["holidays"] == seed["holidays"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len((await call(hass, "list_holidays"))["holidays"]) == 4


async def test_denied_conflict_or_stop_others_has_no_partial_effect(hass, monkeypatch):
    await setup(hass, {})
    engine = hass.data[DOMAIN][DATA_ENGINE]
    context = Context(user_id="limited")
    user = SimpleNamespace(
        is_admin=False,
        permissions=SimpleNamespace(
            check_entity=lambda entity, policy: entity.endswith(".allowed")
        ),
    )
    monkeypatch.setattr(hass.auth, "async_get_user", AsyncMock(return_value=user))
    entered = asyncio.Event()

    async def wait(_seconds):
        entered.set()
        await asyncio.Event().wait()

    engine.sequences.sleep = wait
    job = engine.sequences.start(
        "victim",
        steps_from_list(
            [
                {"delay": 60},
                {"turn_off": {"entity_id": ["light.allowed", "light.denied"]}},
            ]
        ),
    )
    await entered.wait()
    try:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "fade",
                {"entity_id": "light.allowed"},
                blocking=True,
                context=context,
            )
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, "stop", {}, blocking=True, context=context
            )
        assert job.cancel_reason is None and not job.task.cancelling()
        hass.states.async_set("media_player.denied", "playing")
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "play_sound",
                {
                    "entity_id": "media_player.allowed",
                    "asset": "sample",
                    "stop_others": True,
                },
                blocking=True,
                context=context,
            )
        engine.sound.default_players = ["media_player.denied"]
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "play_sound",
                {"asset": "sample"},
                blocking=True,
                context=context,
            )
        assert not engine.managed_lights and not engine.sound.managed_players
    finally:
        engine.sequences.cancel()
        await job.task


async def test_invalid_imported_routine_fails_before_statistics_and_cooldown(hass):
    from custom_components.holiday_controller.runtime import async_execute_routine

    await setup(
        hass,
        {
            "routines": [
                {"id": "bad", "cooldown": 60, "actions": [{"delay": "invalid"}]}
            ]
        },
    )
    engine = hass.data[DOMAIN][DATA_ENGINE]
    with pytest.raises(ServiceValidationError):
        await async_execute_routine(hass, "bad")
    assert engine.statistics.snapshot("bad")["run_count"] == 0
    assert engine.cooldowns.remaining("bad", 60) == 0
    assert not engine.sequences.jobs


def test_sequence_budget_rejects_before_frame_allocation():
    from custom_components.holiday_controller.validation import validate_steps

    with pytest.raises(ValueError, match="256"):
        steps_from_list([{"delay": 0}] * 257)
    with pytest.raises(ValueError, match="frame budget"):
        validate_steps(
            steps_from_list(
                [
                    {
                        "fade": {
                            "entity_id": "light.x",
                            "duration": 3600,
                            "step_interval": 0.05,
                        }
                    }
                ]
                * 2
            )
        )
