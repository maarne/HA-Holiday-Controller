"""Sequence runner tests: step order, cancellation, overlap policies."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.core import HomeAssistant

from custom_components.holiday_controller.actions.fades import (
    FadeEngine,
    spec_from_dict,
)
from custom_components.holiday_controller.actions.sequence import (
    SequenceRunner,
    steps_from_list,
)
from custom_components.holiday_controller.actions.sound import SoundPlayer
from tests.conftest import GatedSleep, instant_sleep


def _runner(hass: HomeAssistant, sleep=instant_sleep) -> SequenceRunner:
    """Build a runner with instant fade/sound internals."""
    fades = FadeEngine(hass, 0.2, sleep_fn=sleep)
    sound = SoundPlayer(hass)
    return SequenceRunner(hass, fades, sound, sleep_fn=sleep)


def test_steps_from_list_parses_readme_shape() -> None:
    """Single-key step dicts parse; delay takes a bare number."""
    steps = steps_from_list(
        [
            {"play_sound": {"entity_id": ["media_player.a"], "asset": "thunder"}},
            {"fade": {"entity_id": ["light.x"], "duration": 3}},
            {"delay": 8},
            {"turn_off": {"entity_id": ["light.y"], "transition": 2}},
        ]
    )
    assert [step.kind for step in steps] == [
        "play_sound",
        "fade",
        "delay",
        "turn_off",
    ]
    assert steps[2].params == {"value": 8}


def test_steps_from_list_rejects_unknown_kinds() -> None:
    """Unknown step kinds and malformed steps are rejected."""
    with pytest.raises(ValueError, match="Unknown step kind"):
        steps_from_list([{"teleport": {"target": "moon"}}])
    with pytest.raises(ValueError, match="single mapping"):
        steps_from_list([{"delay": 1, "fade": {}}])


async def test_sequence_runs_steps_in_order(
    hass: HomeAssistant, light_calls: list, media_calls: list
) -> None:
    """Steps execute in order: sound, fade, delay, turn_off."""
    runner = _runner(hass)
    steps = steps_from_list(
        [
            {"play_sound": {"entity_id": ["media_player.a"], "asset": "thunder"}},
            {
                "fade": {
                    "entity_id": ["light.x"],
                    "duration": 1.0,
                    "step_interval": 0.2,
                }
            },
            {"delay": 8},
            {"turn_off": {"entity_id": ["light.x"], "transition": 2}},
        ]
    )
    job = runner.start("porch_scare", steps)
    assert job is not None
    await job.task

    assert job.status == "done"
    assert media_calls[0]["service"] == "play_media"
    # The fade sends its frames before the trailing turn_off.
    assert light_calls[-1] == {
        "service": "turn_off",
        "entity_id": ["light.x"],
        "transition": 2,
    }
    assert runner.jobs == ()


async def test_cancel_mid_sequence_stops_remaining_steps(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Cancelling a sequence prevents later steps from running."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    steps = steps_from_list(
        [
            {"delay": 5},
            {"turn_on": {"entity_id": ["light.x"], "brightness": 100}},
        ]
    )
    job = runner.start("long_job", steps)
    await asyncio.sleep(0)  # now blocked in the delay

    assert runner.cancel(targets=["light.x"], reason="stop_service") == 1
    await asyncio.sleep(0)

    assert job.status == "cancelled"
    assert job.cancel_reason == "stop_service"
    assert light_calls == []  # the turn_on never ran

    sleep.release()
    await job.task


async def test_interrupt_policy_cancels_incumbent(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A new interrupting sequence cancels the running one on same targets."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    first = runner.start(
        "first",
        steps_from_list(
            [
                {"delay": 10},
                {"turn_on": {"entity_id": ["light.x"], "brightness": 50}},
            ]
        ),
    )
    await asyncio.sleep(0)

    second = runner.start(
        "second",
        steps_from_list([{"turn_on": {"entity_id": ["light.x"], "brightness": 200}}]),
        policy="interrupt",
    )
    await asyncio.sleep(0)

    assert first.status == "cancelled"
    assert first.cancel_reason == "interrupted"
    assert second.cancel_reason is None

    sleep.release()
    await asyncio.gather(first.task, second.task)
    assert second.status == "done"
    assert [call["brightness"] for call in light_calls] == [200]


async def test_skip_policy_declines_overlapping_start(
    hass: HomeAssistant, light_calls: list
) -> None:
    """skip returns None when an overlapping sequence is live."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    first = runner.start(
        "first",
        steps_from_list(
            [
                {"delay": 10},
                {"turn_on": {"entity_id": ["light.x"], "brightness": 5}},
            ]
        ),
    )
    await asyncio.sleep(0)

    second = runner.start(
        "second",
        steps_from_list([{"turn_on": {"entity_id": ["light.x"], "brightness": 1}}]),
        policy="skip",
    )

    assert second is None
    assert first.cancel_reason is None

    sleep.release()
    await first.task


async def test_queue_policy_waits_for_predecessor(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A queued sequence starts only after the incumbent finishes."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    first = runner.start(
        "first",
        steps_from_list(
            [
                {"delay": 2},
                {"turn_on": {"entity_id": ["light.x"], "brightness": 10}},
            ]
        ),
    )
    await asyncio.sleep(0)

    second = runner.start(
        "second",
        steps_from_list([{"turn_on": {"entity_id": ["light.x"], "brightness": 20}}]),
        policy="queue",
    )
    await asyncio.sleep(0)
    assert second.status == "pending"
    assert light_calls == []  # nothing ran yet

    sleep.release()
    await asyncio.gather(first.task, second.task)

    assert first.status == "done"
    assert second.status == "done"
    assert [call["brightness"] for call in light_calls] == [10, 20]


async def test_superseded_fade_aborts_parent_sequence(
    hass: HomeAssistant, light_calls: list
) -> None:
    """When another fade takes the lights, the old sequence stops."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    job = runner.start(
        "old_routine",
        steps_from_list(
            [
                {"fade": {"entity_id": ["light.x"], "duration": 10.0}},
                {"turn_on": {"entity_id": ["light.x"], "brightness": 99}},
            ]
        ),
    )
    await asyncio.sleep(0)  # sequence is now waiting on its fade

    # A newer fade (e.g. from a freshly triggered routine) supersedes it.
    takeover = runner.fades.start(
        spec_from_dict({"entity_id": ["light.x"], "duration": 10.0})
    )
    await asyncio.sleep(0)

    sleep.release()
    await asyncio.gather(job.task, takeover.task)

    assert job.status == "cancelled"
    assert job.cancel_reason == "superseded"
    assert all(call.get("brightness") != 99 for call in light_calls)


async def test_shutdown_cancels_sequences(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Shutdown cancels and awaits all sequence tasks."""
    sleep = GatedSleep()
    runner = _runner(hass, sleep=sleep)
    job = runner.start("long", steps_from_list([{"delay": 30}]))
    await asyncio.sleep(0)
    assert job is not None and not job.task.done()

    await runner.async_shutdown()

    assert job.task.done()
    assert job.status == "cancelled"
    assert job.cancel_reason == "shutdown"
    assert runner.jobs == ()


async def test_bad_step_fails_sequence_gracefully(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Invalid standalone steps fail preflight before preceding device effects."""
    runner = _runner(hass)
    with pytest.raises(ValueError, match="media_player"):
        runner.start(
            "bad",
            steps_from_list(
                [
                    {"fade": {"entity_id": ["light.x"], "duration": 1.0}},
                    {"play_sound": {"entity_id": [], "asset": "thunder"}},
                ]
            ),
        )
    assert not runner.jobs and not light_calls
