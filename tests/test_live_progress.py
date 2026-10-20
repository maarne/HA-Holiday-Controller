"""Real step progress, admission feedback and atomic template/new-draft creation."""

import asyncio
import json

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized

from custom_components.holiday_controller.const import DATA_ENGINE, DOMAIN
from tests.test_holiday_editor import call, setup


async def test_progress_tracks_real_steps_and_saved_snapshots_without_eta(hass):
    _, coordinator = await setup(
        hass, {"routines": [{"id": "demo", "actions": [{"delay": 5}, {"delay": 2}]}]}
    )
    engine = hass.data[DOMAIN][DATA_ENGINE]
    entered = asyncio.Queue()
    release = [asyncio.Event(), asyncio.Event()]
    index = 0

    async def gated_sleep(seconds):
        nonlocal index
        current = index
        index += 1
        await entered.put(seconds)
        await release[current].wait()

    engine.sequences.sleep = gated_sleep
    accepted = await call(hass, "request_routine", {"routine_id": "DEMO"})
    try:
        assert accepted["accepted"] and accepted["status"] == "accepted"
        assert await entered.get() == 5
        routine = (await call(hass, "list_routines"))["routines"][0]
        assert routine["job_count"] == 1
        first = routine["jobs"][0]
        assert first["run_id"] == accepted["run_id"]
        assert first["step_index"] == 0 and first["completed_steps"] == 0
        assert first["step_kind"] == "delay" and first["total_steps"] == 2
        assert first["step_elapsed"] >= 0
        assert first["action_revision"] == routine["action_revision"]
        await coordinator.async_save_routine({"id": "demo", "actions": [{"delay": 99}]})
        changed = (await call(hass, "list_routines"))["routines"][0]
        assert changed["action_revision"] != changed["jobs"][0]["action_revision"]
        release[0].set()
        assert await entered.get() == 2
        job = (await call(hass, "list_routines"))["routines"][0]["jobs"][0]
        assert job["step_index"] == 1 and job["completed_steps"] == 1
    finally:
        for gate in release:
            gate.set()
        await hass.async_block_till_done()
    assert engine.statistics.snapshot("demo")["completed_count"] == 1
    assert not (await call(hass, "list_routines"))["routines"][0]["jobs"]


async def test_admission_skips_conditions_cooldown_and_force_off_without_new_counts(
    hass,
):
    await setup(
        hass,
        {
            "routines": [
                {
                    "id": "gated",
                    "condition": [{"holiday": "missing"}],
                    "actions": [{"delay": 0}],
                },
                {"id": "limited", "cooldown": 60, "actions": [{"delay": 0}]},
            ]
        },
    )
    result = await call(hass, "request_routine", {"routine_id": "gated"})
    assert not result["accepted"] and result["reason"] == "conditions"
    accepted = await call(hass, "request_routine", {"routine_id": "limited"})
    assert accepted["accepted"]
    await hass.async_block_till_done()
    first = await call(hass, "request_routine", {"routine_id": "limited"})
    second = await call(hass, "request_routine", {"routine_id": "limited"})
    assert first["reason"] == second["reason"] == "cooldown"
    assert second["cooldown_remaining"] <= first["cooldown_remaining"]
    engine = hass.data[DOMAIN][DATA_ENGINE]
    assert engine.statistics.snapshot("limited")["run_count"] == 1
    await hass.services.async_call(
        DOMAIN, "set_override", {"mode": "force_off"}, blocking=True
    )
    result = await call(hass, "request_routine", {"routine_id": "gated"})
    assert not result["accepted"] and result["reason"] == "force_off"
    # Existing run_routine remains void and still raises while forced off.
    with pytest.raises(ServiceValidationError, match="forced off"):
        await hass.services.async_call(
            DOMAIN, "run_routine", {"routine_id": "gated"}, blocking=True
        )


async def test_queued_progress_overlap_feedback_and_cancel_reason(hass, light_calls):
    entry, _ = await setup(
        hass,
        {
            "routines": [
                {
                    "id": "first",
                    "actions": [{"delay": 60}, {"turn_off": {"entity_id": "light.qa"}}],
                },
                {
                    "id": "queued",
                    "policy": "queue",
                    "actions": [{"turn_off": {"entity_id": "light.qa"}}],
                },
                {
                    "id": "skipped",
                    "policy": "skip",
                    "actions": [{"turn_off": {"entity_id": "light.qa"}}],
                },
            ]
        },
    )
    engine = hass.data[DOMAIN][DATA_ENGINE]
    entered, release = asyncio.Event(), asyncio.Event()

    async def delay(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = delay
    await call(hass, "request_routine", {"routine_id": "first"})
    try:
        await entered.wait()
        queued = await call(hass, "request_routine", {"routine_id": "queued"})
        skipped = await call(hass, "request_routine", {"routine_id": "skipped"})
        assert queued["accepted"] and queued["status"] == "queued"
        assert not skipped["accepted"] and skipped["reason"] == "overlap"
        routines = {r["id"]: r for r in (await call(hass, "list_routines"))["routines"]}
        job = routines["queued"]["jobs"][0]
        assert job["queued"] and job["status"] == "pending"
        assert job["step_index"] is None and job["completed_steps"] == 0
        assert job["step_elapsed"] == 0
        tasks = [job.task for job in engine.sequences.jobs]
        engine.sequences.cancel(reason="stop_service")
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        release.set()
        await hass.async_block_till_done()
    assert engine.statistics.snapshot("queued")["run_count"] == 0
    assert engine.statistics.snapshot("queued")["last_reason"] == "stop_service", (
        engine.statistics.snapshot("queued")
    )
    assert not light_calls
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        hass.data[DOMAIN][DATA_ENGINE].statistics.snapshot("queued")["last_reason"]
        == "stop_service"
    )


async def test_progress_does_not_expose_action_arguments(hass):
    secret = "https://example.com/private.mp3?token=super-secret"
    await setup(
        hass,
        {
            "routines": [
                {
                    "id": "sound",
                    "actions": [
                        {
                            "play_sound": {
                                "entity_id": "media_player.qa",
                                "asset": secret,
                            }
                        }
                    ],
                }
            ]
        },
    )
    engine = hass.data[DOMAIN][DATA_ENGINE]
    entered, release = asyncio.Event(), asyncio.Event()

    async def play(*args, **kwargs):
        entered.set()
        await release.wait()

    engine.sound.async_play = play
    await call(hass, "request_routine", {"routine_id": "sound"})
    try:
        await entered.wait()
        response = await call(hass, "list_routines")
        assert secret not in json.dumps(response["overview"])
        assert secret not in json.dumps(response["routines"][0]["jobs"])
        assert response["routines"][0]["jobs"][0]["step_kind"] == "play_sound"
    finally:
        release.set()
        await hass.async_block_till_done()


async def test_request_routine_admin_unknown_id_and_create_only_atomicity(
    hass, hass_admin_user
):
    _, coordinator = await setup(hass, {})
    user = await hass.auth.async_create_user("Non-admin")
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "request_routine",
            {"routine_id": "x"},
            context=Context(user_id=user.id),
            blocking=True,
        )
    with pytest.raises(ServiceValidationError, match="Unknown routine"):
        await call(hass, "request_routine", {"routine_id": "missing"})
    results = await asyncio.gather(
        *[
            coordinator.async_save_routine(
                {"id": "template", "name": name}, create_only=True
            )
            for name in ("First", "Second")
        ],
        return_exceptions=True,
    )
    assert sum(isinstance(result, ValueError) for result in results) == 1
    before = coordinator.data["stored"]["routines"]
    with pytest.raises(ServiceValidationError, match="already exists"):
        await call(
            hass,
            "save_routine",
            {"routine": {"id": "TEMPLATE", "name": "Overwrite"}, "create_only": True},
        )
    assert coordinator.data["stored"]["routines"] == before
    # Backwards-compatible replacement stays available to explicit API callers.
    await call(hass, "save_routine", {"routine": {"id": "template", "name": "Updated"}})
    assert coordinator.data["routines"][0].name == "Updated"
