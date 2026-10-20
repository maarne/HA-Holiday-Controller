"""Playback, alias and fade endpoint regressions from R5/R9/R10."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from custom_components.holiday_controller.actions import ActionEngine
from custom_components.holiday_controller.actions.fades import spec_from_dict
from custom_components.holiday_controller.actions.sequence import steps_from_list
from custom_components.holiday_controller.actions.sound import SoundPlayer


async def test_multi_player_start_and_end_require_all_known_players(hass, media_calls):
    player = SoundPlayer(hass)
    stop_waiting = asyncio.Event()
    original = player._async_wait_for_state

    async def wait(job, states, timeout):
        if not states:
            stop_waiting.set()
        return await original(job, states, timeout)

    player._async_wait_for_state = wait
    ids = ["media_player.a", "media_player.b", "media_player.c"]
    for entity in ids:
        hass.states.async_set(entity, "idle")
    task = asyncio.create_task(player.async_play(ids, "sample", await_playback=True))
    await asyncio.sleep(0)
    hass.states.async_set(ids[0], "playing")
    await asyncio.sleep(0)
    assert not player._matches(ids, ("playing", "buffering"))
    for entity in ids[1:]:
        hass.states.async_set(entity, "playing")
    await asyncio.wait_for(stop_waiting.wait(), 2)
    hass.states.async_set(ids[0], "idle")
    await asyncio.sleep(0)
    assert not task.done()
    hass.states.async_set(ids[1], "unavailable")
    hass.states.async_set(ids[2], "idle")
    assert not player._matches(ids, ())
    hass.states.async_set(ids[1], "idle")
    assert (await asyncio.wait_for(task, 2)).finished
    assert not player.jobs


@pytest.mark.parametrize(
    "results, message",
    [([False], "start timed out"), ([True, False], "completion timed out")],
)
async def test_playback_timeout_fails_sequence_without_followup(
    hass, media_calls, light_calls, results, message
):
    engine = ActionEngine(hass)
    engine.sound._async_wait_for_state = AsyncMock(side_effect=results)
    run = engine.statistics.new_run("sound", "Sound", "service")
    job = engine.sequences.start(
        "sound",
        steps_from_list(
            [
                {
                    "play_sound": {
                        "entity_id": "media_player.a",
                        "asset": "sample",
                        "await": True,
                    }
                },
                {"turn_on": {"entity_id": "light.a"}},
            ]
        ),
        routine_run=run,
    )
    await job.task
    assert job.status == "failed" and message in job.error
    assert job.completed_steps == 0 and not light_calls
    assert engine.statistics.snapshot("sound")["failed_count"] == 1
    assert not engine.sound.jobs
    await engine.async_shutdown()


@pytest.mark.parametrize("alias", ["players", "targets", "entity_id"])
async def test_standalone_sound_stop_aliases_match_collected_targets(
    hass, media_calls, alias
):
    engine = ActionEngine(hass)
    job = engine.sequences.start(
        "stop", steps_from_list([{"stop_sound": {alias: ["media_player.a"]}}])
    )
    await job.task
    assert job.targets == {"media_player.a"}
    assert media_calls[-1]["entity_id"] == ["media_player.a"]
    await engine.async_shutdown()


@pytest.mark.parametrize("mode", ["fade_in", "fade_out", "cycle"])
async def test_fade_waits_exact_duration_plus_hold_and_forwards_transition(
    hass, light_calls, mode
):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    engine = ActionEngine(hass, sleep_fn=sleep)
    job = engine.fades.start(
        spec_from_dict(
            {
                "entity_id": "light.a",
                "mode": mode,
                "duration": 1,
                "hold": 0.5,
                "step_interval": 0.25,
                "transition": 0.1,
            }
        )
    )
    await job.task
    assert sum(waits) == pytest.approx(1.5)
    assert job.frames[-1].interval == 0
    assert all(call["transition"] == 0.1 for call in light_calls)
    await engine.async_shutdown()
