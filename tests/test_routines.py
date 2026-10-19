"""Store seeding, coordinator parsing, and the run_routine service (Phase 3)."""

from __future__ import annotations

from datetime import datetime

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DATA_ENGINE,
    DOMAIN,
    SERVICE_RUN_ROUTINE,
)
from tests.conftest import GatedSleep, install_light_recorder, instant_sleep

LIGHT_ACTIONS = [
    {"turn_on": {"entity_id": "light.porch"}},
    {"delay": 0.1},
    {"fade": {"entity_id": "light.porch", "duration": 0.4, "step_interval": 0.2}},
    {"turn_off": {"entity_id": "light.porch"}},
]

SEED = {
    "holidays": [
        {
            "name": "Halloween",
            "date": "10-31",
            "active_hours": "17:00-22:00",
        }
    ],
    "routines": [
        {"id": "porch_scare", "actions": LIGHT_ACTIONS},
        {
            "id": "gated",
            "condition": [{"holiday": "Halloween"}],
            "actions": [{"turn_on": {"entity_id": "light.porch"}}],
        },
        {
            "id": "lux_gated",
            "condition": [{"light_level": {"entity": "sensor.porch_lux", "below": 25}}],
            "actions": [{"turn_on": {"entity_id": "light.porch"}}],
        },
        {
            "id": "skip_busy",
            "policy": "skip",
            "actions": [
                {
                    "fade": {
                        "entity_id": "light.porch",
                        "duration": 5,
                        "step_interval": 0.2,
                    }
                }
            ],
        },
    ],
}


def _entry() -> MockConfigEntry:
    """Config entry carrying imported YAML config (the Phase 3 seeding path)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: SEED},
    )


async def _setup(entry: MockConfigEntry, hass: HomeAssistant) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def _call_routine(hass: HomeAssistant, routine_id: str, **data) -> None:
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RUN_ROUTINE,
        {"routine_id": routine_id, **data},
        blocking=True,
    )


# ---------------------------------------------------------------------------
# Store seeding + coordinator parsing
# ---------------------------------------------------------------------------


async def test_imported_config_seeds_store_and_coordinator(
    hass: HomeAssistant,
) -> None:
    """YAML import lands in the store once; coordinator parses real models."""
    from custom_components.holiday_controller.store import HolidayStore

    entry = _entry()
    await _setup(entry, hass)

    # Store now holds the imported config (source of truth from here on).
    stored = await HolidayStore(hass).async_load()
    assert stored["holidays"][0]["name"] == "Halloween"
    assert len(stored["routines"]) == 4

    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data
    assert [h.id for h in data["holidays"]] == ["halloween"]
    assert data["holidays"][0].date_rule is not None  # date rule was parsed
    assert data["holidays"][0].active_window is not None
    assert [r.id for r in data["routines"]] == [
        "porch_scare",
        "gated",
        "lux_gated",
        "skip_busy",
    ]
    # Parsed conditions/steps, not raw dicts.
    assert data["routines"][1].conditions[0].kind == "holiday"
    assert data["routines"][0].steps[0].kind == "turn_on"


async def test_setup_without_import_leaves_store_empty(hass: HomeAssistant) -> None:
    """A UI-only entry (no imported config) does not write anything."""
    from custom_components.holiday_controller.store import HolidayStore

    entry = MockConfigEntry(
        domain=DOMAIN, title="Holiday Automation Controller", data={}
    )
    await _setup(entry, hass)
    assert await HolidayStore(hass).async_load() == {}


# ---------------------------------------------------------------------------
# run_routine happy path + gating
# ---------------------------------------------------------------------------


async def test_run_routine_executes_actions(hass: HomeAssistant, light_calls) -> None:
    """The routine's steps run through the action engine."""
    entry = _entry()
    await _setup(entry, hass)
    # Dependency setup replaced the recorder; put it back.
    install_light_recorder(hass, light_calls)
    engine = hass.data[DOMAIN][DATA_ENGINE]
    engine.fades.sleep = instant_sleep
    engine.sequences.sleep = instant_sleep

    await _call_routine(hass, "porch_scare")
    await hass.async_block_till_done()

    services = [call["service"] for call in light_calls]
    # turn_on, then the fade frames (light.turn_on with brightness), then off.
    assert services.count("turn_on") >= 2
    assert "turn_off" in services
    assert services.index("turn_on") < services.index("turn_off")


async def test_run_routine_conditions_block(
    hass: HomeAssistant, light_calls, monkeypatch
) -> None:
    """Failing conditions → silent no-op; skip_conditions overrides."""
    frozen = datetime(2026, 10, 31, 18, 0)  # Halloween, inside 17:00-22:00
    monkeypatch.setattr(dt_util, "now", lambda: frozen)

    entry = _entry()
    await _setup(entry, hass)
    # Dependency setup replaced the recorder; put it back.
    install_light_recorder(hass, light_calls)

    # 1) Conditions met (active Halloween) → runs.
    await _call_routine(hass, "gated")
    await hass.async_block_till_done()
    assert [c for c in light_calls if c["service"] == "turn_on"]

    # 2) Move past the holiday's window → blocked, no extra calls.
    frozen = datetime(2026, 10, 31, 23, 30)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_refresh()
    before = len(light_calls)
    await _call_routine(hass, "gated")
    await hass.async_block_till_done()
    assert len(light_calls) == before

    # 3) skip_conditions=True runs it anyway.
    await _call_routine(hass, "gated", skip_conditions=True)
    await hass.async_block_till_done()
    assert len(light_calls) > before


async def test_run_routine_light_level_gating(hass: HomeAssistant, light_calls) -> None:
    """light_level conditions read live sensor state."""
    entry = _entry()
    await _setup(entry, hass)
    # Dependency setup replaced the recorder; put it back.
    install_light_recorder(hass, light_calls)

    hass.states.async_set("sensor.porch_lux", "10")
    await _call_routine(hass, "lux_gated")
    await hass.async_block_till_done()
    assert [c for c in light_calls if c["service"] == "turn_on"]

    hass.states.async_set("sensor.porch_lux", "80")
    before = len(light_calls)
    await _call_routine(hass, "lux_gated")
    await hass.async_block_till_done()
    assert len(light_calls) == before

    # Unavailable sensor fails closed.
    hass.states.async_set("sensor.porch_lux", STATE_UNAVAILABLE)
    await _call_routine(hass, "lux_gated")
    await hass.async_block_till_done()
    assert len(light_calls) == before


async def test_run_routine_unknown_id_raises(hass: HomeAssistant) -> None:
    """An unknown routine id is a validation error, not a silent success."""
    entry = _entry()
    await _setup(entry, hass)
    with pytest.raises(ServiceValidationError, match="Unknown routine"):
        await _call_routine(hass, "nope")


async def test_run_routine_without_entry_raises(hass: HomeAssistant) -> None:
    """Services are unavailable until the entry is loaded."""
    assert await async_setup_component(hass, DOMAIN, {})
    with pytest.raises(HomeAssistantError, match="not loaded"):
        await _call_routine(hass, "porch_scare")


async def test_run_routine_case_insensitive_id(
    hass: HomeAssistant, light_calls
) -> None:
    """routine_id matching ignores case (dashboards are hand-typed)."""
    entry = _entry()
    await _setup(entry, hass)
    # Dependency setup replaced the recorder; put it back.
    install_light_recorder(hass, light_calls)
    engine = hass.data[DOMAIN][DATA_ENGINE]
    engine.fades.sleep = instant_sleep
    engine.sequences.sleep = instant_sleep

    await _call_routine(hass, "Porch_Scare")
    await hass.async_block_till_done()
    assert [c for c in light_calls if c["service"] == "turn_on"]


# ---------------------------------------------------------------------------
# Policy propagation
# ---------------------------------------------------------------------------


async def test_run_routine_skip_policy_skips_when_busy(
    hass: HomeAssistant, light_calls
) -> None:
    """policy: skip refuses a second start while the first still runs."""
    entry = _entry()
    await _setup(entry, hass)
    # Dependency setup replaced the recorder; put it back.
    install_light_recorder(hass, light_calls)
    engine = hass.data[DOMAIN][DATA_ENGINE]
    gate = GatedSleep()
    engine.fades.sleep = gate

    # The service returns as soon as the sequence task is created, so avoid
    # async_block_till_done here: it would wait for the gated fade forever.
    await _call_routine(hass, "skip_busy")
    assert len(engine.sequences.jobs) == 1  # blocked mid-fade

    await _call_routine(hass, "skip_busy")  # policy skip → refused
    assert len(engine.sequences.jobs) == 1

    gate.release()
    await hass.async_block_till_done()
    assert engine.sequences.jobs == ()
