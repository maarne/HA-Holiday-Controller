"""Phase 6: routine management services backing the visual editor."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import (
    CONF_IMPORTED,
    DOMAIN,
    SERVICE_DELETE_ROUTINE,
    SERVICE_LIST_ROUTINES,
    SERVICE_RUN_SEQUENCE,
    SERVICE_SAVE_ROUTINE,
)
from custom_components.holiday_controller.parsers import (
    canonical_routine,
    stored_routine_id,
)
from custom_components.holiday_controller.store import HolidayStore
from tests.conftest import install_light_recorder

SEED = {
    "holidays": [
        {"id": "halloween", "name": "Halloween", "date": "10-31", "palette": "spooky"}
    ],
    "palettes": [{"id": "spooky", "colors": ["#ff6600", "#33cc33"]}],
    "routines": [
        {
            "id": "porch_scare",
            "name": "Porch scare",
            "actions": [{"turn_on": {"entity_id": "light.porch"}}],
        }
    ],
}


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: SEED},
    )


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def _call(hass: HomeAssistant, service: str, data: dict | None = None):
    return await hass.services.async_call(
        DOMAIN, service, data or {}, blocking=True, return_response=True
    )


async def _call_void(hass: HomeAssistant, service: str, data: dict | None = None):
    await hass.services.async_call(DOMAIN, service, data or {}, blocking=True)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_stored_routine_id_prefers_explicit_id() -> None:
    assert stored_routine_id({"id": "Porch Scare"}) == "Porch Scare"
    assert stored_routine_id({"name": "Porch Scare"}) == "porch_scare"
    assert stored_routine_id({"name": "   "}) is None
    assert stored_routine_id("not a mapping") is None


def test_canonical_routine_normalizes_aliases() -> None:
    canonical = canonical_routine(
        {
            "name": "Porch Scare",
            "triggers": [
                {"platform": "state", "entity_id": "binary_sensor.porch", "to": "on"}
            ],
            "conditions": [{"holiday": "Halloween"}],
            "steps": [{"turn_on": {"entity_id": "light.porch"}}],
        }
    )
    assert canonical == {
        "id": "porch_scare",
        "name": "Porch Scare",
        "trigger": [
            {"platform": "state", "entity_id": "binary_sensor.porch", "to": "on"}
        ],
        "condition": [{"holiday": "Halloween"}],
        "actions": [{"turn_on": {"entity_id": "light.porch"}}],
        "policy": "interrupt",
        "cooldown": 0.0,
    }


def test_canonical_routine_defaults_to_empty_lists() -> None:
    canonical = canonical_routine({"id": "empty"})
    assert canonical["trigger"] == []
    assert canonical["condition"] == []
    assert canonical["actions"] == []
    assert canonical["policy"] == "interrupt"
    assert canonical["cooldown"] == 0.0


def test_canonical_routine_rejects_invalid_input() -> None:
    with pytest.raises(ValueError):
        canonical_routine({"id": "bad", "actions": "not a list"})
    with pytest.raises(ValueError):
        canonical_routine({"id": "bad", "policy": "nope"})


# ---------------------------------------------------------------------------
# list_routines
# ---------------------------------------------------------------------------


async def test_list_routines_returns_editor_reference_data(
    hass: HomeAssistant,
) -> None:
    await _setup(hass)
    result = await _call(hass, SERVICE_LIST_ROUTINES)

    routines = result["routines"]
    assert [r["id"] for r in routines] == ["porch_scare"]
    assert routines[0]["name"] == "Porch scare"
    assert routines[0]["valid"] is True
    assert routines[0]["busy"] is False
    assert routines[0]["definition"]["id"] == "porch_scare"
    assert [h["id"] for h in result["holidays"]] == ["halloween"]
    assert [p["id"] for p in result["palettes"]] == ["spooky"]
    assert result["audio"] == []
    assert set(result["policies"]) == {"queue", "interrupt", "skip"}


async def test_list_routines_flags_invalid_definitions(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: {"routines": [{"id": "broken", "policy": "nope"}]}},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await _call(hass, SERVICE_LIST_ROUTINES)
    listed = result["routines"][0]
    assert listed["id"] == "broken"
    assert listed["valid"] is False
    assert listed["definition"] == {"id": "broken", "policy": "nope"}


# ---------------------------------------------------------------------------
# save_routine
# ---------------------------------------------------------------------------


async def test_save_routine_creates_and_persists(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    routine = {
        "id": "ghost",
        "name": "Ghost",
        "trigger": [],
        "condition": [],
        "actions": [{"play_sound": {"asset": "boo"}}],
        "policy": "skip",
    }
    result = await _call(hass, SERVICE_SAVE_ROUTINE, {"routine": routine})
    assert result["routine"]["id"] == "ghost"
    assert result["routine"]["policy"] == "skip"

    stored = await HolidayStore(hass).async_load()
    assert {r["id"] for r in stored["routines"]} == {"porch_scare", "ghost"}
    data = hass.data[DOMAIN][entry.entry_id].data
    assert {r.id for r in data["routines"]} == {"porch_scare", "ghost"}


async def test_save_routine_replaces_by_id(hass: HomeAssistant) -> None:
    await _setup(hass)
    await _call(
        hass,
        SERVICE_SAVE_ROUTINE,
        {"routine": {"id": "porch_scare", "name": "Renamed", "actions": []}},
    )
    stored = await HolidayStore(hass).async_load()
    assert len(stored["routines"]) == 1
    assert stored["routines"][0]["name"] == "Renamed"


async def test_save_routine_normalizes_alias_keys(hass: HomeAssistant) -> None:
    await _setup(hass)
    result = await _call(
        hass,
        SERVICE_SAVE_ROUTINE,
        {
            "routine": {
                "name": "Trick or Treat",
                "triggers": [{"platform": "time", "at": "17:00:00"}],
                "conditions": [{"holiday": "Halloween"}],
                "steps": [{"turn_on": {"entity_id": "light.porch"}}],
            }
        },
    )
    saved = result["routine"]
    assert saved["id"] == "trick_or_treat"
    assert saved["trigger"] == [{"platform": "time", "at": "17:00:00"}]
    assert saved["condition"] == [{"holiday": "Halloween"}]
    assert saved["actions"] == [{"turn_on": {"entity_id": "light.porch"}}]


async def test_save_routine_rejects_invalid_definition(hass: HomeAssistant) -> None:
    await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await _call(
            hass,
            SERVICE_SAVE_ROUTINE,
            {"routine": {"id": "bad", "actions": "not a list"}},
        )
    bad_trigger = {
        "routine": {"id": "bad", "trigger": [{"platform": "nope"}], "actions": []}
    }
    with pytest.raises(ServiceValidationError):
        await _call(hass, SERVICE_SAVE_ROUTINE, bad_trigger)


# ---------------------------------------------------------------------------
# delete_routine
# ---------------------------------------------------------------------------


async def test_delete_routine_removes_and_reports_unknown(
    hass: HomeAssistant,
) -> None:
    await _setup(hass)
    result = await _call(hass, SERVICE_DELETE_ROUTINE, {"routine_id": "porch_scare"})
    assert result["deleted"] == "porch_scare"
    assert (await HolidayStore(hass).async_load())["routines"] == []

    with pytest.raises(ServiceValidationError):
        await _call(hass, SERVICE_DELETE_ROUTINE, {"routine_id": "porch_scare"})


# ---------------------------------------------------------------------------
# run_sequence
# ---------------------------------------------------------------------------


async def test_run_sequence_executes_steps(hass: HomeAssistant, light_calls) -> None:
    await _setup(hass)
    install_light_recorder(hass, light_calls)
    await _call_void(
        hass,
        SERVICE_RUN_SEQUENCE,
        {"steps": [{"turn_on": {"entity_id": "light.porch"}}]},
    )
    await hass.async_block_till_done()
    assert [call["service"] for call in light_calls] == ["turn_on"]


async def test_run_sequence_rejects_bad_steps(hass: HomeAssistant) -> None:
    await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await _call_void(hass, SERVICE_RUN_SEQUENCE, {"steps": [{"nope": {}}]})


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


async def test_management_services_are_admin_only(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await _setup(hass)
    user = await hass.auth.async_create_user("Non-admin")
    assert not user.is_admin
    for service, data in (
        (SERVICE_LIST_ROUTINES, {}),
        (SERVICE_SAVE_ROUTINE, {"routine": {"id": "x", "actions": []}}),
        (SERVICE_DELETE_ROUTINE, {"routine_id": "x"}),
    ):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, service, data, blocking=True, context=Context(user_id=user.id)
            )
