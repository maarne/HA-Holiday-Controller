"""Phase 5 overrides, native entities, busy notifications and volume controls."""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DATA_COORDINATOR,
    DATA_ENGINE,
    DOMAIN,
)
from tests.conftest import GatedSleep, install_light_recorder, install_media_recorder

SENSOR = "sensor.holiday_automation_controller_current_holiday"
SEED = {
    "holidays": [
        {"id": "today", "name": "Today", "date": "10-19", "palette": ["#abcdef"]},
        {
            "id": "halloween",
            "name": "Halloween",
            "date": "10-31",
            "active_hours": "17:00-22:00",
            "palette": "spooky",
        },
        {"id": "disabled", "name": "Disabled", "date": "10-19", "enabled": False},
    ],
    "palettes": [{"id": "spooky", "colors": ["orange", "purple"]}],
    "routines": [
        {
            "id": "show",
            "name": "Porch Show",
            "condition": [{"holiday": "Halloween"}],
            "actions": [
                {"turn_on": {"entity_id": "light.porch"}},
                {"delay": 100},
            ],
        },
        {
            "id": "sound",
            "actions": [{"play_sound": {"asset": "https://example.com/a.mp3"}}],
        },
        {
            "id": "lux",
            "condition": [
                {"holiday": "Halloween"},
                {"light_level": {"entity": "sensor.lux", "below": 10}},
            ],
            "actions": [{"turn_on": {"entity_id": "light.porch"}}],
        },
    ],
}


@pytest.fixture
async def dashboard(hass, tmp_path, freezer, light_calls, media_calls):
    hass.config.config_dir = str(tmp_path)
    # Freeze the entire clock: patching only local now() can schedule boundaries
    # in the real past once October 19 has elapsed, repeatedly firing timers.
    freezer.move_to(datetime(2026, 10, 19, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: SEED},
        options={"default_media_players": ["media_player.porch"]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    install_light_recorder(hass, light_calls)
    install_media_recorder(hass, media_calls)
    return entry


async def call(hass, name, **data):
    await hass.services.async_call(DOMAIN, name, data, blocking=True)


async def test_force_on_off_auto_and_busy(hass, dashboard, light_calls):
    engine = hass.data[DOMAIN][DATA_ENGINE]
    gate = GatedSleep()
    engine.sequences.sleep = gate
    assert hass.states.get(SENSOR).state == "Today"
    await call(hass, "run_routine", routine_id="show")  # blocked by the holiday
    assert not engine.sequences.jobs
    await call(hass, "set_override", mode="force_on", holiday_id="halloween")
    state = hass.states.get(SENSOR)
    assert state.state == "Halloween"
    assert state.attributes["active"] and state.attributes["in_window"]
    await call(hass, "run_routine", routine_id="show")
    await asyncio.sleep(0)
    jobs = engine.sequences.jobs
    assert len(jobs) == 1
    busy = next(
        s
        for s in hass.states.async_all("binary_sensor")
        if s.attributes.get("routine_id") == "show"
    )
    assert busy.state == "on"
    assert next(
        r for r in hass.states.get(SENSOR).attributes["routines"] if r["id"] == "show"
    )["busy"]
    await call(hass, "set_override", mode="force_off")
    await hass.async_block_till_done()
    assert jobs[0].cancel_reason == "force_off"
    assert hass.states.get(busy.entity_id).state == "off"
    assert hass.states.get(SENSOR).state == "none"
    assert any(c["service"] == "turn_off" for c in light_calls)
    for service, data in (
        ("run_routine", {"routine_id": "show", "skip_conditions": True}),
        ("fade", {"entity_id": "light.porch"}),
        ("play_sound", {"asset": "boo"}),
    ):
        with pytest.raises(ServiceValidationError, match="forced off"):
            await call(hass, service, **data)
    await call(hass, "set_override", mode="auto")
    assert hass.states.get(SENSOR).state == "Today"
    gate.release()


async def test_force_on_keeps_other_conditions(hass, dashboard, light_calls):
    await call(hass, "set_override", mode="force_on", holiday_id="halloween")
    await call(hass, "run_routine", routine_id="lux")
    await hass.async_block_till_done()
    assert not light_calls  # lux missing: force-on does not bypass this safety gate


async def test_native_controls_and_persistence(hass, dashboard):
    mode = "select.holiday_automation_controller_override"
    volume = "number.holiday_automation_controller_master_volume"
    assert hass.states.get(mode).state == "auto"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": mode, "option": "force_on"},
        blocking=True,
    )
    assert hass.states.get(SENSOR).state == "Today"  # chooses the current holiday
    await hass.services.async_call(
        "number", "set_value", {"entity_id": volume, "value": 35}, blocking=True
    )
    assert float(hass.states.get(volume).state) == 35
    assert await hass.config_entries.async_reload(dashboard.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    assert coordinator.override_mode == "force_on"
    assert coordinator.master_volume == 0.35
    assert hass.data[DOMAIN][DATA_ENGINE].sound.master_volume == 0.35
    await call(hass, "set_override", mode="force_off")
    assert await hass.config_entries.async_reload(dashboard.entry_id)
    with pytest.raises(ServiceValidationError, match="forced off"):
        await call(hass, "run_routine", routine_id="show", skip_conditions=True)


async def test_control_validation_and_save_failure(hass, dashboard):
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    for kwargs in (
        {"mode": "bad"},
        {"mode": "force_on", "holiday_id": "missing"},
        {"mode": "force_on", "holiday_id": "disabled"},
        {"master_volume": float("nan")},
        {"master_volume": 1.1},
    ):
        with pytest.raises(ValueError):
            await coordinator.async_set_controls(**kwargs)
    with (
        patch.object(
            coordinator._controls, "async_save", new=AsyncMock(side_effect=OSError)
        ),
        pytest.raises(OSError),
    ):
        await coordinator.async_set_controls(mode="force_off")
    assert coordinator.override_mode == "auto"
    assert hass.data[DOMAIN][DATA_ENGINE].sound.enabled


async def test_empty_holidays_and_bad_stored_controls(hass, dashboard):
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    with patch.object(
        coordinator._controls,
        "async_load",
        new=AsyncMock(return_value={"mode": "bad", "master_volume": 7}),
    ):
        await coordinator.async_load_controls()
    assert coordinator.override_mode == "auto"
    assert coordinator.master_volume == 1
    coordinator.async_set_updated_data({"stored": {"holidays": []}, "holidays": []})
    with pytest.raises(ValueError, match="Choose"):
        await coordinator.async_set_controls(mode="force_on")


async def test_master_volume_scales_without_compounding(hass, dashboard, media_calls):
    await call(hass, "set_master_volume", volume_level=0.5)
    await call(hass, "play_sound", asset="https://example.com/a.mp3", volume=0.8)
    assert media_calls[0]["volume_level"] == 0.4
    assert media_calls[0]["entity_id"] == ["media_player.porch"]
    media_calls.clear()
    await call(hass, "set_master_volume", volume_level=0.25)
    assert media_calls[0]["volume_level"] == 0.2
    media_calls.clear()
    await call(hass, "set_master_volume", volume_level=0.5)
    assert media_calls[0]["volume_level"] == 0.4
    await call(hass, "set_override", mode="force_off")
    assert any(c["service"] == "media_stop" for c in media_calls)


async def test_default_players_in_routine(hass, dashboard, media_calls):
    await call(hass, "run_routine", routine_id="sound")
    await hass.async_block_till_done()
    assert media_calls[-1]["entity_id"] == ["media_player.porch"]


async def test_force_off_during_direct_play_start(hass, dashboard):
    engine = hass.data[DOMAIN][DATA_ENGINE]
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow_play(_call):
        entered.set()
        await release.wait()

    hass.services.async_register("media_player", "play_media", slow_play)
    playing = asyncio.create_task(call(hass, "play_sound", asset="boo"))
    await entered.wait()
    await call(hass, "set_override", mode="force_off")
    release.set()
    with pytest.raises(HomeAssistantError, match="forced off"):
        await playing
    assert not engine.sound._managed_volumes


async def test_frontend_asset_served(hass, dashboard, hass_client_no_auth):
    client = await hass_client_no_auth()
    result = await client.get("/holiday_controller/holiday-card.js")
    assert result.status == 200
    assert 'customElements.define("holiday-card"' in await result.text()


async def test_control_cancellation_finishes_safety_effects(hass, dashboard):
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    entered, release = asyncio.Event(), asyncio.Event()
    original = coordinator._controls.async_save

    async def slow_save(data):
        entered.set()
        await release.wait()
        await original(data)

    with patch.object(coordinator._controls, "async_save", new=slow_save):
        task = asyncio.create_task(coordinator.async_set_controls(mode="force_off"))
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert coordinator.override_mode == "force_off"
    assert not hass.data[DOMAIN][DATA_ENGINE].sound.enabled


async def test_control_rejects_late_changes_after_unload(hass, dashboard):
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    assert await hass.config_entries.async_unload(dashboard.entry_id)
    with pytest.raises(ValueError, match="unloading"):
        await coordinator.async_set_controls(mode="auto")


async def test_fade_uses_holiday_palette_and_unknown_palette_fails(hass, dashboard):
    engine = hass.data[DOMAIN][DATA_ENGINE]
    gate = GatedSleep()
    engine.fades.sleep = gate
    await call(hass, "fade", entity_id="light.porch", duration=10)
    job = engine.fades.jobs[0]
    assert job.spec.colors == ["#abcdef"]
    with pytest.raises(ServiceValidationError, match="Unknown palette"):
        await call(hass, "fade", entity_id="light.other", palette="missing")
    await call(hass, "stop")
    gate.release()
    await hass.async_block_till_done()


async def test_native_select_error_and_service_validation(hass, dashboard):
    coordinator = hass.data[DOMAIN][DATA_COORDINATOR]
    coordinator.async_set_updated_data({"stored": {}, "holidays": []})
    with pytest.raises(ServiceValidationError, match="Choose"):
        await call(hass, "set_override", mode="force_on")
    with pytest.raises(ServiceValidationError, match="Choose"):
        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": "select.holiday_automation_controller_override",
                "option": "force_on",
            },
            blocking=True,
        )


async def test_external_uri_scaled_and_stopped_players_not_rescaled(
    hass, dashboard, media_calls
):
    await call(hass, "set_master_volume", volume_level=0.4)
    await call(hass, "play_sound", asset="https://example.com/a.wav")
    assert media_calls[0]["volume_level"] == 0.4
    await call(hass, "stop_sound", entity_id="media_player.porch")
    media_calls.clear()
    await call(hass, "set_master_volume", volume_level=1)
    assert media_calls == []


async def test_external_baseline_not_compounded_on_replay(hass, dashboard, media_calls):
    hass.states.async_set("media_player.porch", "idle", {"volume_level": 0.6})
    await call(hass, "set_master_volume", volume_level=0.5)
    await call(hass, "play_sound", asset="https://example.com/a.mp3")
    assert media_calls[0]["volume_level"] == pytest.approx(0.3)
    hass.states.async_set("media_player.porch", "playing", {"volume_level": 0.3})
    media_calls.clear()
    await call(hass, "play_sound", asset="https://example.com/b.mp3")
    assert media_calls[0]["volume_level"] == pytest.approx(0.3)


async def test_force_off_while_volume_call_is_pending(hass, dashboard, media_calls):
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow_volume(_call):
        entered.set()
        await release.wait()

    hass.services.async_register("media_player", "volume_set", slow_volume)
    task = asyncio.create_task(call(hass, "play_sound", asset="boo", volume=0.4))
    await entered.wait()
    await call(hass, "set_override", mode="force_off")
    release.set()
    with pytest.raises(HomeAssistantError, match="forced off"):
        await task
    assert not any(c["service"] == "play_media" for c in media_calls)
    with pytest.raises(HomeAssistantError, match="forced off"):
        await hass.data[DOMAIN][DATA_ENGINE].sound.async_play(
            ["media_player.porch"], "boo"
        )


async def test_reload_stops_managed_audio_before_forgetting_ownership(
    hass, dashboard, media_calls
):
    await call(hass, "play_sound", asset="https://example.com/a.wav", volume=0.4)
    assert await hass.config_entries.async_reload(dashboard.entry_id)
    assert any(c["service"] == "media_stop" for c in media_calls)


async def test_reload_disables_old_inflight_sound_player(hass, dashboard):
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow_volume(_call):
        entered.set()
        await release.wait()

    hass.services.async_register("media_player", "volume_set", slow_volume)
    task = asyncio.create_task(call(hass, "play_sound", asset="boo", volume=0.4))
    await entered.wait()
    assert await hass.config_entries.async_reload(dashboard.entry_id)
    release.set()
    with pytest.raises(HomeAssistantError, match="forced off"):
        await task
