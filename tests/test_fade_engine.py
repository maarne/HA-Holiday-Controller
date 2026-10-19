"""Fade engine behavior: running jobs, supersede, external-change guard."""

from __future__ import annotations

import asyncio

from homeassistant.core import HomeAssistant

from custom_components.holiday_controller.actions.fades import (
    FadeEngine,
    spec_from_dict,
)
from tests.conftest import GatedSleep, instant_sleep


async def test_fade_sends_planned_frames(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A completed fade sends one service call per planned frame."""
    engine = FadeEngine(hass, 0.2, sleep_fn=instant_sleep)
    job = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 1.0, "step_interval": 0.2}
        )
    )
    await job.task

    assert job.cancel_reason is None
    assert job.frames_sent == 6  # 1s @ 0.2s → 5 steps + 1
    # First frame is brightness 0 → turn_off; the rest ramp up.
    assert light_calls[0]["service"] == "turn_off"
    assert [call["brightness"] for call in light_calls[1:]] == [
        51,
        102,
        153,
        204,
        255,
    ]
    assert engine.jobs == ()


async def test_new_fade_supersedes_old_one(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Starting a fade on the same target cancels the running one."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    first = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 10.0, "step_interval": 0.2}
        )
    )
    await asyncio.sleep(0)  # let the first fade send its first frame
    assert first.frames_sent == 1

    second = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 1.0, "step_interval": 0.2}
        )
    )
    await asyncio.sleep(0)

    assert first.cancel_reason == "superseded"
    assert engine.jobs == (second,)

    sleep.release()
    await asyncio.gather(first.task, second.task)
    assert second.cancel_reason is None


async def test_disjoint_targets_do_not_supersede(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Fades on different lights run concurrently."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    first = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 5.0, "step_interval": 0.2}
        )
    )
    second = engine.start(
        spec_from_dict(
            {"entity_id": ["light.y"], "duration": 1.0, "step_interval": 0.2}
        )
    )
    await asyncio.sleep(0)

    assert first.cancel_reason is None
    assert second.cancel_reason is None
    assert any(job is first for job in engine.jobs)
    assert any(job is second for job in engine.jobs)

    sleep.release()
    await asyncio.gather(first.task, second.task)


async def test_external_off_aborts_fade(hass: HomeAssistant, light_calls: list) -> None:
    """Someone turning the light off mid-fade aborts the fade."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    hass.states.async_set("light.x", "on", {"brightness": 100})
    # Start above zero so the first frame is a live brightness command;
    # fade_in's frame 0 at brightness 0 would be a turn_off of our own.
    job = engine.start(
        spec_from_dict(
            {
                "entity_id": ["light.x"],
                "mode": "fade_in",
                "from_brightness": 50,
                "duration": 5.0,
                "step_interval": 0.2,
            }
        )
    )
    await asyncio.sleep(0)
    assert job.frames_sent == 1

    hass.states.async_set("light.x", "off")
    await asyncio.sleep(0)

    assert job.cancel_reason == "external_state_change"
    sleep.release()
    await job.task
    assert job.frames_sent < len(job.frames)


async def test_external_brightness_jump_aborts_fade(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A brightness change far from what we commanded aborts the fade."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    hass.states.async_set("light.x", "on", {"brightness": 50})
    job = engine.start(
        spec_from_dict(
            {
                "entity_id": ["light.x"],
                "mode": "fade_in",
                "from_brightness": 50,
                "to_brightness": 100,
                "duration": 5.0,
                "step_interval": 0.2,
            }
        )
    )
    await asyncio.sleep(0)
    assert job.frames_sent == 1  # commanded ~50

    hass.states.async_set("light.x", "on", {"brightness": 250})
    await asyncio.sleep(0)

    assert job.cancel_reason == "external_state_change"
    sleep.release()
    await job.task


async def test_small_brightness_deviation_is_tolerated(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Bulbs quantize brightness; small deviations must not abort."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    hass.states.async_set("light.x", "on", {"brightness": 50})
    job = engine.start(
        spec_from_dict(
            {
                "entity_id": ["light.x"],
                "mode": "fade_in",
                "from_brightness": 50,
                "to_brightness": 150,
                "duration": 5.0,
                "step_interval": 0.2,
            }
        )
    )
    await asyncio.sleep(0)

    hass.states.async_set("light.x", "on", {"brightness": 55})  # within tolerance
    await asyncio.sleep(0)

    assert job.cancel_reason is None
    sleep.release()
    await job.task
    assert job.cancel_reason is None


async def test_state_echo_of_older_frame_does_not_abort(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A lagged echo of an earlier frame is not treated as external."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    hass.states.async_set("light.x", "on", {"brightness": 0})
    job = engine.start(
        spec_from_dict(
            {
                "entity_id": ["light.x"],
                "mode": "fade_in",
                "from_brightness": 0,
                "to_brightness": 255,
                "duration": 5.0,
                "step_interval": 0.2,
            }
        )
    )
    await asyncio.sleep(0)  # frame 0: brightness 0
    await asyncio.sleep(0)  # frame 1: brightness ~13

    # The echo of frame 0 (brightness 0) arrives after frame 1 was commanded.
    hass.states.async_set("light.x", "on", {"brightness": 0})
    await asyncio.sleep(0)

    assert job.cancel_reason is None
    sleep.release()
    await job.task


async def test_shutdown_cancels_running_fades(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Shutdown cancels and awaits all jobs (no lingering tasks)."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    job = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 10.0, "step_interval": 0.2}
        )
    )
    await asyncio.sleep(0)
    assert not job.task.done()

    await engine.async_shutdown()

    assert job.task.done()
    assert job.cancel_reason == "shutdown"
    assert engine.jobs == ()


async def test_explicit_cancel_with_targets(
    hass: HomeAssistant, light_calls: list
) -> None:
    """Cancelling by target only affects matching fades."""
    sleep = GatedSleep()
    engine = FadeEngine(hass, 0.2, sleep_fn=sleep)
    x_job = engine.start(spec_from_dict({"entity_id": ["light.x"], "duration": 5.0}))
    y_job = engine.start(spec_from_dict({"entity_id": ["light.y"], "duration": 5.0}))
    await asyncio.sleep(0)

    assert engine.cancel(targets=["light.x"], reason="stop_service") == 1
    await asyncio.sleep(0)
    assert x_job.cancel_reason == "stop_service"
    assert y_job.cancel_reason is None

    sleep.release()
    await asyncio.gather(x_job.task, y_job.task)


async def test_state_echo_during_send_is_not_external(
    hass: HomeAssistant, light_calls: list
) -> None:
    """A light that echoes state *during* the call does not trip the guard.

    Regression: real lights (e.g. the dev demo lights) update their state
    while the service call is still awaited. The command history must be
    updated before the call, otherwise our own frame looks external and the
    fade aborts after two frames.
    """

    async def _echoing_handler(call) -> None:
        # Mimic a real light: state updates synchronously inside the call.
        hass.states.async_set(
            "light.x",
            "on",
            {"brightness": call.data.get("brightness", 255)},
        )

    hass.services.async_register("light", "turn_on", _echoing_handler)
    hass.states.async_set("light.x", "on", {"brightness": 180})

    engine = FadeEngine(hass, 0.2, sleep_fn=instant_sleep)
    job = engine.start(
        spec_from_dict(
            {"entity_id": ["light.x"], "duration": 1.0, "step_interval": 0.2}
        )
    )
    await job.task

    assert job.cancel_reason is None
    assert job.frames_sent == 6
