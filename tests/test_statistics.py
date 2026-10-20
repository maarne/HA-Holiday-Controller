"""Persistent routine statistics, lifecycle correlation and live native entities."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

from homeassistant.core import Context, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DATA_ENGINE,
    DOMAIN,
    EVENT_ROUTINE_FAILED,
    EVENT_ROUTINE_FINISHED,
    EVENT_ROUTINE_STARTED,
)
from custom_components.holiday_controller.runtime import async_execute_routine
from custom_components.holiday_controller.statistics import RoutineStatistics

ROUTINE = {"id": "scare", "name": "Scare", "actions": [{"delay": 0}]}


async def setup(hass, routines=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={
            CONF_IMPORTED: {
                "routines": routines if routines is not None else [dict(ROUTINE)]
            }
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    events = []

    @callback
    def capture(event):
        events.append(event)

    for kind in (EVENT_ROUTINE_STARTED, EVENT_ROUTINE_FINISHED, EVENT_ROUTINE_FAILED):
        hass.bus.async_listen(kind, capture)
    return entry, hass.data[DOMAIN][DATA_ENGINE], events


def sensor(hass, kind, routine_id="scare"):
    return next(
        state
        for state in hass.states.async_all("sensor")
        if state.attributes.get("routine_id") == routine_id
        and state.entity_id.endswith(kind)
    )


async def test_success_lifecycle_context_sensors_and_api(hass):
    _, engine, events = await setup(hass)
    context = Context()
    assert sensor(hass, "run_count").state == "0"
    assert sensor(hass, "last_run").state == "unknown"
    await hass.services.async_call(
        DOMAIN, "run_routine", {"routine_id": "SCARE"}, blocking=True, context=context
    )
    await hass.async_block_till_done()
    assert [event.event_type for event in events] == [
        EVENT_ROUTINE_STARTED,
        EVENT_ROUTINE_FINISHED,
    ]
    start, finish = (event.data for event in events)
    assert start["run_id"] == finish["run_id"]
    assert start["source"] == "service"
    assert start["status"] == "running" and finish["status"] == "done"
    assert start["started_at"] == finish["started_at"]
    assert finish["finished_at"] is not None
    assert finish["duration_seconds"] >= 0
    assert all(event.context.id == context.id for event in events)
    assert sensor(hass, "run_count").state == "1"
    assert dt_util.parse_datetime(
        sensor(hass, "last_run").state
    ) == dt_util.parse_datetime(start["started_at"]).replace(microsecond=0)
    stats = engine.statistics.snapshot("SCARE")
    assert stats["run_count"] == stats["completed_count"] == 1
    assert stats["last_status"] == "done"
    result = await hass.services.async_call(
        DOMAIN, "list_routines", {}, blocking=True, return_response=True
    )
    assert result["routines"][0]["statistics"] == stats


async def test_failure_has_correlated_terminal_events_without_sensitive_arguments(hass):
    secret = "secret-audio-url-token"
    raw = dict(
        ROUTINE, actions=[{"turn_on": {"entity_id": "light.qa", "color": "red"}}]
    )
    _, engine, events = await setup(hass, [raw])

    # Invalid colors now fail preflight; a real device failure still exercises
    # terminal-event correlation and redaction after execution has started.
    async def fail_device(_call):
        raise ValueError(secret)

    hass.services.async_register("light", "turn_on", fail_device)
    job = await async_execute_routine(hass, "scare")
    await job.task
    await hass.async_block_till_done()
    assert [event.event_type for event in events] == [
        EVENT_ROUTINE_STARTED,
        EVENT_ROUTINE_FAILED,
        EVENT_ROUTINE_FINISHED,
    ]
    assert events[1].data == events[2].data
    assert events[1].data["error_type"] == "ValueError"
    assert secret not in json.dumps([dict(event.data) for event in events])
    assert engine.statistics.snapshot("scare")["failed_count"] == 1
    assert sensor(hass, "run_count").state == "1"


async def test_cancellation_before_task_entry_has_terminal_event_but_no_run(hass):
    _, engine, events = await setup(hass)
    job = await async_execute_routine(hass, "scare")
    job.task.cancel()
    await asyncio.gather(job.task, return_exceptions=True)
    await hass.async_block_till_done()
    assert [event.event_type for event in events] == [EVENT_ROUTINE_FINISHED]
    assert events[0].data["status"] == "cancelled"
    assert events[0].data["started_at"] is None
    assert events[0].data["duration_seconds"] == 0
    assert engine.statistics.snapshot("scare")["run_count"] == 0
    assert engine.statistics.snapshot("scare")["cancelled_count"] == 1
    assert engine.sequences.jobs == ()


async def test_cancel_queued_job_does_not_start_or_cancel_predecessor(hass):
    first = {
        "id": "first",
        "actions": [{"turn_on": {"entity_id": "light.qa"}}, {"delay": 60}],
    }
    second = dict(
        ROUTINE, policy="queue", actions=[{"turn_off": {"entity_id": "light.qa"}}]
    )
    _, engine, events = await setup(hass, [first, second])
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = gated
    # A recording service avoids calling a real light.
    hass.services.async_register("light", "turn_on", AsyncMock())
    predecessor = await async_execute_routine(hass, "first")
    try:
        await entered.wait()
        queued = await async_execute_routine(hass, "scare")
        await asyncio.sleep(0)
        queued.task.cancel()
        await asyncio.gather(queued.task, return_exceptions=True)
        assert not predecessor.task.done()
        assert predecessor.cancel_reason is None
        assert engine.statistics.snapshot("scare")["run_count"] == 0
        assert engine.statistics.snapshot("scare")["cancelled_count"] == 1
    finally:
        release.set()
        await hass.async_block_till_done()
    assert predecessor.status == "done"
    own_events = [event for event in events if event.data["routine_id"] == "scare"]
    assert len(own_events) == 1 and own_events[0].event_type == EVENT_ROUTINE_FINISHED


async def test_skipped_requests_and_ad_hoc_sequences_do_not_count(hass):
    _, engine, events = await setup(hass, [dict(ROUTINE, cooldown=60)])
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    assert await async_execute_routine(hass, "scare") is None
    await hass.services.async_call(
        DOMAIN,
        "run_sequence",
        {"key": "routine:scare", "steps": [{"delay": 0}]},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert len(events) == 2
    assert engine.statistics.snapshot("scare")["run_count"] == 1


async def test_state_persists_on_reload_and_deleted_entities_are_removed(hass):
    entry, engine, _ = await setup(hass)
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    before = engine.statistics.snapshot("scare")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    engine = hass.data[DOMAIN][DATA_ENGINE]
    assert engine.statistics.snapshot("scare") == before
    assert sensor(hass, "run_count").state == "1"
    await hass.services.async_call(
        DOMAIN, "delete_routine", {"routine_id": "scare"}, blocking=True
    )
    await hass.async_block_till_done()
    assert not [
        state
        for state in hass.states.async_all()
        if state.attributes.get("routine_id") == "scare"
    ]
    registry = er.async_get(hass)
    assert not [
        entity
        for entity in registry.entities.values()
        if entity.config_entry_id == entry.entry_id
        and "_routine_scare_" in entity.unique_id
    ]
    assert engine.statistics.snapshot("scare")["run_count"] == 0


async def test_live_creation_rename_and_statistics_after_save(hass):
    _, engine, _ = await setup(hass, [])
    await hass.services.async_call(
        DOMAIN, "save_routine", {"routine": ROUTINE}, blocking=True
    )
    await hass.async_block_till_done()
    assert sensor(hass, "run_count").state == "0"
    assert [
        state
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("routine_id") == "scare"
    ]
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN,
        "save_routine",
        {"routine": dict(ROUTINE, name="Renamed")},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert (
        sensor(hass, "run_count")
        .attributes["friendly_name"]
        .endswith("Renamed run count")
    )
    assert engine.statistics.snapshot("scare")["run_count"] == 1


async def test_native_trigger_source_is_recorded(hass):
    raw = dict(
        ROUTINE, trigger=[{"platform": "event", "event_type": "statistics_test"}]
    )
    _, engine, events = await setup(hass, [raw])
    hass.bus.async_fire("statistics_test")
    await hass.async_block_till_done()
    assert len(events) == 2
    assert events[0].data["source"] == "trigger"
    assert engine.statistics.snapshot("scare")["last_source"] == "trigger"


async def test_loader_sanitizes_bad_fields_and_interrupted_process(hass, monkeypatch):
    tracker = RoutineStatistics(hass)
    monkeypatch.setattr(
        tracker._store,
        "async_load",
        AsyncMock(
            return_value={
                "routines": {
                    "X": {
                        "run_count": 5,
                        "completed_count": True,
                        "cancelled_count": -1,
                        "failed_count": "bad",
                        "last_run": "invalid",
                        "last_finished": "2026-10-20T00:00:00+00:00",
                        "last_status": "running",
                        "last_source": 5,
                    },
                    "": {},
                    "broken": [],
                }
            }
        ),
    )
    await tracker.async_load()
    stats = tracker.snapshot("x")
    assert stats["run_count"] == 5
    assert (
        stats["completed_count"]
        == stats["cancelled_count"]
        == stats["failed_count"]
        == 0
    )
    assert stats["last_run"] is None
    assert stats["last_status"] == "interrupted"
    assert stats["last_finished"] is not None
    tracker.retain(set())
    assert tracker.snapshot("x")["run_count"] == 0
    await tracker.async_shutdown()


async def test_queued_run_counts_only_when_execution_starts(hass):
    first = {
        "id": "first",
        "actions": [{"turn_on": {"entity_id": "light.qa"}}, {"delay": 60}],
    }
    second = dict(
        ROUTINE, policy="queue", actions=[{"turn_off": {"entity_id": "light.qa"}}]
    )
    _, engine, events = await setup(hass, [first, second])
    hass.services.async_register("light", "turn_on", AsyncMock())
    hass.services.async_register("light", "turn_off", AsyncMock())
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await release.wait()

    engine.sequences.sleep = gated
    await async_execute_routine(hass, "first")
    try:
        await entered.wait()
        queued = await async_execute_routine(hass, "scare")
        assert engine.statistics.snapshot("scare")["run_count"] == 0
        assert engine.statistics.snapshot("scare")["last_run"] is None
    finally:
        release.set()
        await hass.async_block_till_done()
    assert queued.status == "done"
    assert engine.statistics.snapshot("scare")["run_count"] == 1
    assert [(event.data["routine_id"], event.event_type) for event in events] == [
        ("first", EVENT_ROUTINE_STARTED),
        ("first", EVENT_ROUTINE_FINISHED),
        ("scare", EVENT_ROUTINE_STARTED),
        ("scare", EVENT_ROUTINE_FINISHED),
    ]


async def test_shutdown_cancellation_is_flushed_before_reload(hass):
    entry, engine, events = await setup(hass, [dict(ROUTINE, actions=[{"delay": 60}])])
    entered = asyncio.Event()

    async def gated(_seconds):
        entered.set()
        await asyncio.Event().wait()

    engine.sequences.sleep = gated
    await async_execute_routine(hass, "scare")
    await entered.wait()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert events[-1].data["reason"] == "shutdown"
    assert events[-1].data["status"] == "cancelled"
    tracker = RoutineStatistics(hass)
    await tracker.async_load()
    assert tracker.snapshot("scare")["run_count"] == 1
    assert tracker.snapshot("scare")["cancelled_count"] == 1
    await tracker.async_shutdown()


async def test_old_run_cannot_resurrect_deleted_or_recreated_statistics(hass):
    _, engine, events = await setup(hass, [dict(ROUTINE, actions=[{"delay": 60}])])
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(seconds):
        if seconds:
            entered.set()
            await release.wait()

    engine.sequences.sleep = gated

    async def settle_entities():
        # Do not await all HA tasks: the original job is intentionally blocked.
        for manager in hass.data[DOMAIN]["routine_entity_managers"]:
            await manager.async_sync()

    old = await async_execute_routine(hass, "scare")
    try:
        await entered.wait()
        await hass.services.async_call(
            DOMAIN, "delete_routine", {"routine_id": "scare"}, blocking=True
        )
        await settle_entities()
        await hass.services.async_call(
            DOMAIN, "save_routine", {"routine": ROUTINE}, blocking=True
        )
        await settle_entities()
        new = await async_execute_routine(hass, "scare")
        await new.task
        before = engine.statistics.snapshot("scare")
    finally:
        release.set()
        await hass.async_block_till_done()
    assert old.status == "done"
    assert engine.statistics.snapshot("scare") == before
    assert before["run_count"] == before["completed_count"] == 1
    assert before["last_finished_run_id"] == new.routine_run.run_id
    assert (
        len([event for event in events if event.event_type == EVENT_ROUTINE_FINISHED])
        == 2
    )


async def test_batched_saves_have_fixed_window_and_lifecycle_is_idempotent(
    hass, monkeypatch
):
    tracker = RoutineStatistics(hass)
    schedule, save = Mock(), AsyncMock()
    monkeypatch.setattr(tracker._store, "async_delay_save", schedule)
    monkeypatch.setattr(tracker._store, "async_save", save)
    for _ in range(2):
        run = tracker.new_run("scare", "Scare", "service")
        run.started()
        run.started()
        run.finished("done")
        run.finished("done")
    assert schedule.call_count == 1
    assert tracker._delayed_payload()["routines"]["scare"]["run_count"] == 2
    run = tracker.new_run("scare", "Scare", "service")
    run.started()
    run.finished("done")
    assert schedule.call_count == 2
    await tracker.async_shutdown()
    await tracker.async_shutdown()
    assert save.await_count == 1
    assert save.call_args.args[0]["routines"]["scare"]["completed_count"] == 3


async def test_deleting_routine_removes_disabled_entity_registry_entries(hass):
    entry, _, _ = await setup(hass)
    entity_id = sensor(hass, "run_count").entity_id
    registry = er.async_get(hass)
    registry.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN, "delete_routine", {"routine_id": "scare"}, blocking=True
    )
    await hass.async_block_till_done()
    assert registry.async_get(entity_id) is None


async def test_lifecycle_trigger_cannot_reenter_before_cooldown_is_recorded(hass):
    raw = dict(
        ROUTINE,
        cooldown=60,
        trigger=[
            {
                "platform": "event",
                "event_type": EVENT_ROUTINE_STARTED,
                "event_data": {"routine_id": "scare"},
            }
        ],
    )
    _, engine, events = await setup(hass, [raw])
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    assert engine.statistics.snapshot("scare")["run_count"] == 1
    assert len(events) == 2


async def test_condition_failures_do_not_emit_execution_events(hass):
    raw = dict(ROUTINE, condition=[{"holiday": "not_configured"}])
    _, engine, events = await setup(hass, [raw])
    assert await async_execute_routine(hass, "scare") is None
    await hass.async_block_till_done()
    assert events == []
    assert engine.statistics.snapshot("scare")["run_count"] == 0


async def test_routine_id_case_edits_keep_entity_identity_and_totals_after_reload(hass):
    entry, _, _ = await setup(hass)
    await async_execute_routine(hass, "scare")
    await hass.async_block_till_done()
    original_id = sensor(hass, "run_count").entity_id
    await hass.services.async_call(
        DOMAIN, "save_routine", {"routine": dict(ROUTINE, id="SCARE")}, blocking=True
    )
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(original_id)
    assert state.state == "1"
    # Matching is case-insensitive, but a save must retain stored spelling.
    assert state.attributes["routine_id"] == "scare"
