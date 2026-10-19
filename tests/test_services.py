"""Service-level tests: registration and end-to-end fade/sound calls."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from custom_components.holiday_controller.const import (
    DATA_ENGINE,
    DOMAIN,
    SERVICE_FADE,
    SERVICE_PLAY_SOUND,
    SERVICE_SET_VOLUME,
    SERVICE_STOP,
    SERVICE_STOP_SOUND,
)
from tests.conftest import (
    GatedSleep,
    install_light_recorder,
    install_media_recorder,
    instant_sleep,
)


async def _setup_entry(hass: HomeAssistant, mock_config_entry) -> None:
    """Set up the integration from a mock config entry."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED


async def test_services_registered_after_setup(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """All Phase 2 services exist once the entry is set up."""
    await _setup_entry(hass, mock_config_entry)
    for service in (
        SERVICE_FADE,
        SERVICE_PLAY_SOUND,
        SERVICE_STOP_SOUND,
        SERVICE_SET_VOLUME,
        SERVICE_STOP,
    ):
        assert hass.services.has_service(DOMAIN, service)


async def test_engine_stored_and_unloaded(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """The action engine is created on setup and removed on unload."""
    await _setup_entry(hass, mock_config_entry)
    assert DATA_ENGINE in hass.data[DOMAIN]

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert DATA_ENGINE not in hass.data[DOMAIN]


async def test_fade_service_runs_engine(
    hass: HomeAssistant, mock_config_entry, light_calls: list
) -> None:
    """Calling holiday_controller.fade ramps a demo light via the engine."""
    await _setup_entry(hass, mock_config_entry)
    # The entry's dependency setup replaced the recorder with the real
    # light services — put our recorder back in front.
    install_light_recorder(hass, light_calls)
    engine = hass.data[DOMAIN][DATA_ENGINE]
    # Keep the test instant: no real sleeps between frames.
    engine.fades.sleep = instant_sleep

    await hass.services.async_call(
        DOMAIN,
        SERVICE_FADE,
        {
            "entity_id": "light.porch",
            "duration": 1.0,
            "step_interval": 0.2,
        },
        blocking=True,
    )
    await hass.async_block_till_done()  # let the background fade task finish

    # Flood-regression gate at the service level: ~6 calls, not hundreds.
    assert 5 <= len(light_calls) <= 7
    ramp = [call.get("brightness") for call in light_calls if "brightness" in call]
    assert ramp == sorted(ramp)


async def test_fade_service_rejects_bad_color(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """Invalid fade input raises a validation error, not a crash."""
    await _setup_entry(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_FADE,
            {"entity_id": "light.porch", "colors": ["notacolor"]},
            blocking=True,
        )


async def test_play_sound_service(
    hass: HomeAssistant, mock_config_entry, media_calls: list
) -> None:
    """play_sound reaches media_player.play_media with a resolved URI."""
    await _setup_entry(hass, mock_config_entry)
    # Dependency setup replaced the recorder; put it back.
    install_media_recorder(hass, media_calls)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_PLAY_SOUND,
        {"entity_id": "media_player.den", "asset": "thunder", "volume": 0.5},
        blocking=True,
    )

    plays = [call for call in media_calls if call["service"] == "play_media"]
    assert len(plays) == 1
    assert plays[0]["media_content_id"] == (
        "media-source://holiday_controller/audio/thunder"
    )


async def test_stop_service_cancels_running_fade(
    hass: HomeAssistant, mock_config_entry, light_calls: list
) -> None:
    """holiday_controller.stop aborts a running fade."""
    await _setup_entry(hass, mock_config_entry)
    engine = hass.data[DOMAIN][DATA_ENGINE]
    sleep = GatedSleep()
    engine.fades.sleep = sleep

    await hass.services.async_call(
        DOMAIN,
        SERVICE_FADE,
        {"entity_id": "light.porch", "duration": 10.0, "step_interval": 0.2},
        blocking=True,
    )
    jobs = engine.fades.jobs
    assert len(jobs) == 1

    await hass.services.async_call(DOMAIN, SERVICE_STOP, {}, blocking=True)
    await hass.async_block_till_done()

    assert jobs[0].cancel_reason == "stop_service"
    sleep.release()
    await jobs[0].task


async def test_service_without_entry_raises(hass: HomeAssistant) -> None:
    """Calling a service before the entry is loaded fails cleanly."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    with pytest.raises(HomeAssistantError, match="not loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_FADE,
            {"entity_id": "light.porch"},
            blocking=True,
        )
