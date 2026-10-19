"""Phase 6: integration-owned routine triggers (no separate automations)."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DATA_TRIGGERS,
    DOMAIN,
    SERVICE_SAVE_ROUTINE,
)
from custom_components.holiday_controller.triggers import (
    normalize_triggers,
    trigger_signature,
)
from tests.conftest import install_light_recorder

MOTION_ROUTINE = {
    "id": "porch_motion",
    "name": "Porch motion",
    "trigger": [{"platform": "state", "entity_id": "binary_sensor.porch", "to": "on"}],
    "actions": [{"turn_on": {"entity_id": "light.porch"}}],
}


def _entry(routines: list[dict]) -> MockConfigEntry:
    """Config entry carrying imported YAML config (the Phase 3 seeding path)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: {"holidays": [], "routines": routines, "palettes": []}},
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return hass.data[DOMAIN][DATA_TRIGGERS]


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_normalize_triggers_enforces_shape() -> None:
    assert normalize_triggers(None) == []
    assert normalize_triggers([{"platform": "state", "to": "on"}]) == [
        {"platform": "state", "to": "on"}
    ]
    bad_inputs = (
        {"platform": "state"},
        ["state"],
        [{"entity_id": "x"}],
        [{"platform": ""}],
    )
    for bad in bad_inputs:
        with pytest.raises(ValueError):
            normalize_triggers(bad)


def test_trigger_signature_is_key_order_insensitive() -> None:
    first = [{"platform": "state", "to": "on"}, {"platform": "time", "at": "17:00"}]
    second = [{"to": "on", "platform": "state"}, {"at": "17:00", "platform": "time"}]
    assert trigger_signature(first) == trigger_signature(second)
    assert trigger_signature(first) != trigger_signature(
        [{"platform": "time", "at": "18:00"}]
    )


# ---------------------------------------------------------------------------
# Live trigger subscriptions
# ---------------------------------------------------------------------------


async def test_state_trigger_runs_routine(hass: HomeAssistant, light_calls) -> None:
    """A stored trigger fires without any automation entry existing."""
    entry = _entry([MOTION_ROUTINE])
    await _setup(hass, entry)
    install_light_recorder(hass, light_calls)

    hass.states.async_set("binary_sensor.porch", "off")
    await hass.async_block_till_done()
    assert light_calls == []

    hass.states.async_set("binary_sensor.porch", "on")
    await hass.async_block_till_done()
    assert [call["service"] for call in light_calls] == ["turn_on"]


async def test_trigger_only_fires_on_the_matching_transition(
    hass: HomeAssistant, light_calls
) -> None:
    entry = _entry([MOTION_ROUTINE])
    await _setup(hass, entry)
    install_light_recorder(hass, light_calls)

    hass.states.async_set("binary_sensor.porch", "on")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.porch", "off")
    await hass.async_block_till_done()
    assert [call["service"] for call in light_calls] == ["turn_on"]


async def test_triggered_routines_still_evaluate_conditions(
    hass: HomeAssistant, light_calls
) -> None:
    """Triggers do not bypass the condition gate."""
    routine = dict(MOTION_ROUTINE, condition=[{"holiday": "Halloween"}])
    entry = _entry([routine])
    await _setup(hass, entry)
    install_light_recorder(hass, light_calls)

    hass.states.async_set("binary_sensor.porch", "on")
    await hass.async_block_till_done()
    assert light_calls == []


async def test_force_off_blocks_triggered_routines(
    hass: HomeAssistant, light_calls
) -> None:
    entry = _entry([MOTION_ROUTINE])
    await _setup(hass, entry)
    install_light_recorder(hass, light_calls)

    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_set_controls(mode="force_off")

    hass.states.async_set("binary_sensor.porch", "on")
    await hass.async_block_till_done()
    assert light_calls == []


async def test_invalid_trigger_is_skipped_without_breaking_setup(
    hass: HomeAssistant,
) -> None:
    routine = dict(MOTION_ROUTINE, trigger=[{"platform": "not_a_platform"}])
    entry = _entry([routine])
    triggers = await _setup(hass, entry)

    assert triggers._removers == []
    # The routine survives in the coordinator so the editor can fix it.
    data = hass.data[DOMAIN][entry.entry_id].data
    assert [r.id for r in data["routines"]] == ["porch_motion"]


async def test_reapplying_unchanged_routines_does_not_churn(
    hass: HomeAssistant,
) -> None:
    entry = _entry([MOTION_ROUTINE])
    triggers = await _setup(hass, entry)
    assert len(triggers._removers) == 1

    routines = hass.data[DOMAIN][entry.entry_id].data["routines"]
    await triggers.async_apply(routines)
    await triggers.async_apply(routines)
    assert len(triggers._removers) == 1


async def test_unload_detaches_triggers(hass: HomeAssistant) -> None:
    entry = _entry([MOTION_ROUTINE])
    triggers = await _setup(hass, entry)
    assert len(triggers._removers) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert triggers._removers == []
    assert triggers._closing is True


async def test_saving_a_routine_attaches_its_trigger_live(
    hass: HomeAssistant, light_calls
) -> None:
    """save_routine updates subscriptions without an integration reload."""
    entry = _entry([])
    await _setup(hass, entry)
    install_light_recorder(hass, light_calls)

    await hass.services.async_call(
        DOMAIN, SERVICE_SAVE_ROUTINE, {"routine": MOTION_ROUTINE}, blocking=True
    )
    await hass.async_block_till_done()

    triggers = hass.data[DOMAIN][DATA_TRIGGERS]
    assert len(triggers._removers) == 1
    hass.states.async_set("binary_sensor.porch", "on")
    await hass.async_block_till_done()
    assert [call["service"] for call in light_calls] == ["turn_on"]
