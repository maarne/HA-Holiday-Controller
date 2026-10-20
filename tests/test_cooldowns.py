"""Routine cooldown parsing, admission, persistence and trigger/service parity."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DATA_ENGINE,
    DOMAIN,
)
from custom_components.holiday_controller.cooldowns import RoutineCooldowns
from custom_components.holiday_controller.parsers import (
    canonical_routine,
    parse_stored,
    routine_from_dict,
)
from custom_components.holiday_controller.runtime import async_execute_routine
from custom_components.holiday_controller.store import HolidayStore
from tests.conftest import install_light_recorder

ROUTINE = {
    "id": "scare",
    "cooldown": 60,
    "actions": [{"turn_on": {"entity_id": "light.qa"}}],
}


async def setup(hass, routines=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Controller",
        data={
            CONF_IMPORTED: {
                "routines": deepcopy(routines if routines is not None else [ROUTINE])
            }
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    engine = hass.data[DOMAIN][DATA_ENGINE]
    clock = [0.0]
    engine.cooldowns = RoutineCooldowns(lambda: clock[0])
    return entry, hass.data[DOMAIN][entry.entry_id], engine, clock


async def service(hass, name, data=None, response=False):
    return await hass.services.async_call(
        DOMAIN, name, data or {}, blocking=True, return_response=response
    )


@pytest.mark.parametrize("value", [0, 0.25, 60, 86400, "5"])
def test_valid_cooldown_round_trips(value):
    raw = {"id": "x", "cooldown": value}
    assert routine_from_dict(raw).cooldown == float(value)
    saved = canonical_routine(raw)
    assert saved["cooldown"] == float(value)
    assert canonical_routine(saved) == saved
    assert routine_from_dict({"id": "legacy"}).cooldown == 0


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        None,
        -1,
        86400.1,
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "forever",
        "",
        [],
        {},
    ],
)
def test_invalid_cooldown_rejected_and_import_is_skipped(value):
    raw = {"id": "bad", "cooldown": value}
    with pytest.raises(ValueError, match="cooldown"):
        canonical_routine(raw)
    _, routines, errors = parse_stored({"routines": [raw, {"id": "good"}]})
    assert [r.id for r in routines] == ["good"]
    assert "cooldown" in errors[0]


def test_tracker_zero_clock_case_insensitive_and_cleanup():
    now = [0.0]
    tracker = RoutineCooldowns(lambda: now[0])
    assert tracker.remaining("x", 60) == 0
    tracker.record(" X ")
    assert tracker.remaining("x", 60) == 60
    assert tracker.remaining("x", 0) == 0
    now[0] = 59.75
    assert tracker.remaining("X", 60) == 0.25
    now[0] = 60
    assert tracker.remaining("x", 60) == 0
    tracker.forget(" X ")
    assert tracker.remaining("x", 100) == 0
    tracker.record("x")
    tracker.clear()
    assert tracker.remaining("x", 100) == 0


async def test_manual_runs_skip_without_extending_and_resume_at_expiry(
    hass, light_calls
):
    _, _, _, clock = await setup(hass)
    install_light_recorder(hass, light_calls)
    await service(hass, "run_routine", {"routine_id": "scare"})
    await hass.async_block_till_done()
    clock[0] = 59.5
    await service(hass, "run_routine", {"routine_id": "SCARE"})
    await hass.async_block_till_done()
    assert len(light_calls) == 1
    listed = await service(hass, "list_routines", response=True)
    assert listed["routines"][0]["cooldown"] == 60
    assert listed["routines"][0]["cooldown_remaining"] == 0.5
    clock[0] = 60
    await service(hass, "run_routine", {"routine_id": "scare"})
    await hass.async_block_till_done()
    assert len(light_calls) == 2


async def test_simultaneous_invocations_only_admit_one(hass, light_calls):
    await setup(hass)
    install_light_recorder(hass, light_calls)
    jobs = await asyncio.gather(
        *(
            async_execute_routine(
                hass, "scare", source="trigger" if i % 2 else "service"
            )
            for i in range(20)
        )
    )
    await hass.async_block_till_done()
    assert sum(job is not None for job in jobs) == 1
    assert len(light_calls) == 1


async def test_failed_conditions_do_not_start_timer_and_bypass_still_honors_cooldown(
    hass, light_calls
):
    raw = dict(
        ROUTINE, condition=[{"light_level": {"entity": "sensor.lux", "below": 10}}]
    )
    _, _, engine, _ = await setup(hass, [raw])
    install_light_recorder(hass, light_calls)
    assert await async_execute_routine(hass, "scare") is None
    assert engine.cooldowns.remaining("scare", 60) == 0
    assert await async_execute_routine(hass, "scare", skip_conditions=True) is not None
    assert await async_execute_routine(hass, "scare", skip_conditions=True) is None
    await hass.async_block_till_done()
    assert len(light_calls) == 1


async def test_wall_clock_changes_do_not_affect_cooldown(hass, monkeypatch):
    await setup(hass)
    assert await async_execute_routine(hass, "scare") is not None
    original = dt_util.now()
    for days in (-365, 365):
        monkeypatch.setattr(
            dt_util, "now", lambda days=days: original + timedelta(days=days)
        )
        assert await async_execute_routine(hass, "scare", skip_conditions=True) is None
    await hass.async_block_till_done()


async def test_cooldowns_are_per_routine_and_disabled_by_default(hass, light_calls):
    await setup(
        hass,
        [
            ROUTINE,
            {"id": "other", "cooldown": 60, "actions": ROUTINE["actions"]},
            {"id": "legacy", "actions": ROUTINE["actions"]},
        ],
    )
    install_light_recorder(hass, light_calls)
    for routine_id in ("scare", "other", "legacy", "legacy"):
        assert await async_execute_routine(hass, routine_id) is not None
        await hass.async_block_till_done()
    assert len(light_calls) == 4


@pytest.mark.parametrize("policy", ["interrupt", "queue", "skip"])
async def test_cooldown_precedes_overlap_and_does_not_interrupt_active_job(
    hass, light_calls, policy
):
    raw = dict(ROUTINE, policy=policy, actions=ROUTINE["actions"] + [{"delay": 1}])
    _, _, engine, clock = await setup(hass, [raw])
    install_light_recorder(hass, light_calls)
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = gated
    first = await async_execute_routine(hass, "scare")
    try:
        await entered.wait()
        assert await async_execute_routine(hass, "scare") is None
        assert first.cancel_reason is None
        assert len(engine.sequences.jobs) == 1
        clock[0] = 60
        second = await async_execute_routine(hass, "scare")
        if policy == "skip":
            assert second is None
            assert engine.cooldowns.remaining("scare", 60) == 0
        else:
            assert second is not None
            assert engine.cooldowns.remaining("scare", 60) == 60
            assert (first.cancel_reason == "interrupted") is (policy == "interrupt")
    finally:
        release.set()
        await hass.async_block_till_done()


async def test_queue_admission_consumes_cooldown_without_delaying_accepted_jobs(
    hass, light_calls
):
    blocker = {"id": "blocker", "actions": ROUTINE["actions"] + [{"delay": 1}]}
    _, _, engine, _ = await setup(hass, [blocker, dict(ROUTINE, policy="queue")])
    install_light_recorder(hass, light_calls)
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = gated
    await async_execute_routine(hass, "blocker")
    try:
        await entered.wait()
        queued = await async_execute_routine(hass, "scare")
        assert queued is not None
        assert await async_execute_routine(hass, "scare") is None
        assert len(light_calls) == 1
        assert engine.cooldowns.remaining("scare", 60) == 60
    finally:
        release.set()
        await hass.async_block_till_done()
    assert queued.status == "done"
    assert len(light_calls) == 2


async def test_prepare_failure_does_not_consume_cooldown(hass):
    bad = dict(
        ROUTINE, actions=[{"fade": {"entity_id": "light.qa", "palette": "missing"}}]
    )
    _, coordinator, engine, _ = await setup(hass, [bad])
    with pytest.raises(ServiceValidationError, match="Unknown palette"):
        await async_execute_routine(hass, "scare")
    assert engine.cooldowns.remaining("scare", 60) == 0
    await coordinator.async_save_routine(ROUTINE)
    assert await async_execute_routine(hass, "scare") is not None
    await hass.async_block_till_done()


async def test_failed_job_and_stop_do_not_clear_timer(hass, monkeypatch):
    _, _, engine, _ = await setup(hass)
    monkeypatch.setattr(
        engine.sequences,
        "_async_run_step",
        AsyncMock(side_effect=RuntimeError("test failure")),
    )
    job = await async_execute_routine(hass, "scare")
    await job.task
    assert job.status == "failed"
    await service(hass, "stop")
    assert engine.cooldowns.remaining("scare", 60) == 60
    assert await async_execute_routine(hass, "scare") is None


async def test_stopping_a_running_job_keeps_cooldown(hass):
    raw = dict(ROUTINE, actions=[{"delay": 60}])
    _, _, engine, _ = await setup(hass, [raw])
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = gated
    job = await async_execute_routine(hass, "scare")
    try:
        await entered.wait()
        await service(hass, "stop")
        await job.task
        assert job.status == "cancelled"
        assert engine.cooldowns.remaining("scare", 60) == 60
        assert await async_execute_routine(hass, "scare") is None
    finally:
        release.set()


async def test_force_off_blocks_bypasses_and_does_not_reset_cooldown(hass, light_calls):
    _, coordinator, engine, _ = await setup(hass)
    install_light_recorder(hass, light_calls)
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    await coordinator.async_set_controls(mode="force_off")
    with pytest.raises(ServiceValidationError, match="forced off"):
        await async_execute_routine(hass, "scare", skip_conditions=True)
    await coordinator.async_set_controls(mode="auto")
    assert engine.cooldowns.remaining("scare", 60) == 60
    assert await async_execute_routine(hass, "scare", skip_conditions=True) is None
    await coordinator.async_save_holiday(
        {"id": "test", "name": "Test", "date": "10-31"}
    )
    await coordinator.async_set_controls(mode="force_on", holiday_id="test")
    assert await async_execute_routine(hass, "scare", skip_conditions=True) is None


async def test_edit_refresh_and_live_duration_changes_keep_last_admission(hass):
    _, coordinator, engine, clock = await setup(hass)
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    clock[0] = 30
    await coordinator.async_refresh()
    await coordinator.async_save_routine(dict(ROUTINE, name="Renamed"))
    assert engine.cooldowns.remaining("scare", 60) == 30
    assert await async_execute_routine(hass, "scare") is None
    await coordinator.async_save_routine(dict(ROUTINE, cooldown=20))
    assert await async_execute_routine(hass, "scare") is not None
    await hass.async_block_till_done()
    await coordinator.async_save_routine(dict(ROUTINE, cooldown=0))
    assert await async_execute_routine(hass, "scare") is not None
    await hass.async_block_till_done()
    await coordinator.async_save_routine(dict(ROUTINE, cooldown=120))
    assert engine.cooldowns.remaining("scare", 120) == 120
    assert await async_execute_routine(hass, "scare") is None


async def test_save_persists_config_reload_resets_runtime_and_delete_forgets(hass):
    entry, coordinator, engine, _ = await setup(hass)
    await service(hass, "save_routine", {"routine": dict(ROUTINE, cooldown=0.25)})
    assert (await HolidayStore(hass).async_load())["routines"][0]["cooldown"] == 0.25
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    assert engine.cooldowns.remaining("scare", 0.25) == 0.25
    await service(hass, "delete_routine", {"routine_id": "SCARE"})
    assert engine.cooldowns.remaining("scare", 0.25) == 0
    await service(hass, "save_routine", {"routine": ROUTINE})
    assert await async_execute_routine(hass, "scare") is not None
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert engine.cooldowns.remaining("scare", 60) == 0
    new_engine = hass.data[DOMAIN][DATA_ENGINE]
    assert new_engine is not engine
    assert new_engine.cooldowns.remaining("scare", 60) == 0
    assert await async_execute_routine(hass, "scare") is not None
    await hass.async_block_till_done()


async def test_failed_save_or_delete_does_not_reset_timer(hass, monkeypatch):
    _, coordinator, engine, _ = await setup(hass)
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    before = await HolidayStore(hass).async_load()
    with pytest.raises(ServiceValidationError, match="cooldown"):
        await service(hass, "save_routine", {"routine": dict(ROUTINE, cooldown=-1)})
    assert await HolidayStore(hass).async_load() == before
    monkeypatch.setattr(
        coordinator.store, "async_save", AsyncMock(side_effect=OSError("disk full"))
    )
    with pytest.raises(OSError, match="disk full"):
        await coordinator.async_delete_routine("scare")
    assert engine.cooldowns.remaining("scare", 60) == 60


async def test_native_triggers_and_services_share_the_same_timer(hass, light_calls):
    triggered = dict(
        ROUTINE, trigger=[{"platform": "event", "event_type": "cooldown_test"}]
    )
    _, _, _, clock = await setup(hass, [triggered])
    install_light_recorder(hass, light_calls)
    hass.bus.async_fire("cooldown_test")
    await hass.async_block_till_done()
    assert len(light_calls) == 1
    hass.bus.async_fire("cooldown_test")
    await service(hass, "run_routine", {"routine_id": "scare"})
    await hass.async_block_till_done()
    assert len(light_calls) == 1
    clock[0] = 60
    await service(hass, "run_routine", {"routine_id": "scare"})
    hass.bus.async_fire("cooldown_test")
    await hass.async_block_till_done()
    assert len(light_calls) == 2
