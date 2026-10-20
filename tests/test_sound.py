"""Sound playback tests: URI resolution, player control, wait logic."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.holiday_controller.actions.sound import (
    SoundPlayer,
    resolve_uri,
    spec_from_dict,
)


def test_resolve_uri_asset_id() -> None:
    """An asset id resolves to the integration's media source."""
    assert resolve_uri("thunder") == ("media-source://holiday_controller/audio/thunder")


def test_resolve_uri_passes_full_uris_through() -> None:
    """Full URIs are used as-is."""
    assert resolve_uri("http://nas/scary.mp3") == "http://nas/scary.mp3"
    assert resolve_uri("media-source://other/audio/x") == (
        "media-source://other/audio/x"
    )


async def test_play_sets_volume_then_plays(
    hass: HomeAssistant, media_calls: list
) -> None:
    """play_sound sets volume before play_media on all players."""
    player = SoundPlayer(hass)
    await player.async_play(["media_player.a", "media_player.b"], "thunder", volume=0.8)

    assert [call["service"] for call in media_calls] == ["volume_set", "play_media"]
    assert media_calls[0]["volume_level"] == 0.8
    assert media_calls[1]["media_content_id"] == (
        "media-source://holiday_controller/audio/thunder"
    )
    assert media_calls[1]["entity_id"] == ["media_player.a", "media_player.b"]


async def test_play_without_volume_skips_volume_set(
    hass: HomeAssistant, media_calls: list
) -> None:
    """No volume → straight to play_media."""
    player = SoundPlayer(hass)
    await player.async_play(["media_player.a"], "thunder")
    assert [call["service"] for call in media_calls] == ["play_media"]


async def test_stop_others_stops_non_target_players(
    hass: HomeAssistant, media_calls: list
) -> None:
    """stop_others stops every media player except the targets."""
    hass.states.async_set("media_player.a", "idle")
    hass.states.async_set("media_player.b", "playing")
    hass.states.async_set("media_player.c", "idle")

    player = SoundPlayer(hass)
    await player.async_play(["media_player.a"], "thunder", stop_others=True)

    stops = [call for call in media_calls if call["service"] == "media_stop"]
    assert len(stops) == 1
    assert set(stops[0]["entity_id"]) == {"media_player.b", "media_player.c"}


async def test_play_requires_players_and_asset(hass: HomeAssistant) -> None:
    """Missing players raises."""
    player = SoundPlayer(hass)
    with pytest.raises(ValueError, match="players"):
        await player.async_play([], "thunder")


async def test_await_playback_returns_when_idle(
    hass: HomeAssistant, media_calls: list
) -> None:
    """await=true returns once the player reports it stopped playing."""
    hass.states.async_set("media_player.a", "playing")
    player = SoundPlayer(hass, start_grace=1.0, stop_timeout=1.0)

    task = asyncio.create_task(
        player.async_play(["media_player.a"], "thunder", await_playback=True)
    )
    await asyncio.sleep(0)  # let the watcher start and see "playing"
    hass.states.async_set("media_player.a", "idle")
    job = await asyncio.wait_for(task, timeout=2)

    assert job.finished is True
    assert player.jobs == ()


async def test_await_playback_times_out_when_never_starts(
    hass: HomeAssistant, media_calls: list
) -> None:
    """If playback never starts, await=true gives up after the grace period."""
    hass.states.async_set("media_player.a", "idle")
    player = SoundPlayer(hass, start_grace=0.05, stop_timeout=0.05)

    with pytest.raises(HomeAssistantError, match="start timed out"):
        await player.async_play(["media_player.a"], "thunder", await_playback=True)
    assert player.jobs == ()


async def test_stop_and_set_volume_services(
    hass: HomeAssistant, media_calls: list
) -> None:
    """stop_sound and set_volume map to the right player services."""
    player = SoundPlayer(hass)
    await player.async_stop(["media_player.a"])
    await player.async_set_volume(["media_player.a"], 0.3)

    assert [call["service"] for call in media_calls] == [
        "media_stop",
        "volume_set",
    ]
    assert media_calls[1]["volume_level"] == 0.3


async def test_shutdown_cancels_waits(hass: HomeAssistant, media_calls: list) -> None:
    """Shutdown cancels an in-flight await-playback without hanging."""
    hass.states.async_set("media_player.a", "playing")
    player = SoundPlayer(hass, start_grace=5.0, stop_timeout=5.0)

    task = asyncio.create_task(
        player.async_play(["media_player.a"], "thunder", await_playback=True)
    )
    await asyncio.sleep(0)
    await player.async_shutdown()

    job = await asyncio.wait_for(task, timeout=2)
    assert job.finished is False
    assert player.jobs == ()


def test_spec_from_dict_parses_service_data() -> None:
    """Service data maps onto the SoundSpec."""
    spec = spec_from_dict(
        {
            "entity_id": ["media_player.a"],
            "asset": "thunder",
            "volume": 0.7,
            "stop_others": True,
            "await": True,
        }
    )
    assert spec.players == ["media_player.a"]
    assert spec.asset == "thunder"
    assert spec.volume == 0.7
    assert spec.stop_others is True
    assert spec.await_playback is True


def test_spec_from_dict_rejects_bad_input() -> None:
    """Missing players/asset and out-of-range volume are rejected."""
    with pytest.raises(ValueError, match="players"):
        spec_from_dict({"asset": "thunder"})
    with pytest.raises(ValueError, match="asset"):
        spec_from_dict({"entity_id": ["media_player.a"]})
    with pytest.raises(ValueError, match="Volume"):
        spec_from_dict({"entity_id": ["media_player.a"], "asset": "x", "volume": 1.5})
