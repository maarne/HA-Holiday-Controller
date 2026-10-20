"""Holiday manager: strict writes, admin services and immediate calendar updates."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, time
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import CONF_IMPORTED, DOMAIN
from custom_components.holiday_controller.parsers import (
    canonical_holiday,
    holiday_from_dict,
    stored_holiday_id,
)
from custom_components.holiday_controller.store import HolidayStore

SEED = {
    "holidays": [
        {"name": "Halloween", "date": "10-31", "palette": "spooky"},
        {"id": "xmas", "name": "Christmas", "date": "12-25"},
    ],
    "palettes": [{"id": "spooky", "colors": ["orange", "purple"]}],
    "routines": [{"id": "scare", "condition": [{"holiday": "halloween"}]}],
}


async def setup(hass: HomeAssistant, seed=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: deepcopy(SEED if seed is None else seed)},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]


async def call(hass: HomeAssistant, service, data=None):
    return await hass.services.async_call(
        DOMAIN, service, data or {}, blocking=True, return_response=True
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"id": " Custom "}, "Custom"),
        ({"name": "A holiday!"}, "a_holiday"),
        ({"name": " "}, None),
        (None, None),
        ("oops", None),
    ],
)
def test_stored_id(value, expected):
    assert stored_holiday_id(value) == expected


@pytest.mark.parametrize(
    "rule",
    [
        "10-31",
        "11 fourth-thu",
        {"type": "nth_weekday", "nth": 2, "weekday": 0},
        {"type": "span", "from_month": 12, "from_day": 24, "to_month": 1, "to_day": 2},
        {
            "type": "relative",
            "month": 12,
            "day": 25,
            "offset_days": -3,
            "name_template": "Test",
        },
    ],
)
def test_canonical_date_round_trip(rule):
    raw = {"name": "Test", "date": rule}
    canonical = canonical_holiday(raw)
    assert canonical["id"] == "test"
    assert canonical["enabled"] is True
    original = holiday_from_dict(raw).date_rule
    parsed = holiday_from_dict(canonical).date_rule
    # An omitted nth-weekday month means January in the existing calendar.
    if original.type == "nth_weekday" and original.month is None:
        original.month = 1
    assert parsed == original
    assert canonical_holiday(canonical) == canonical


def test_canonical_preserves_seconds_colors_and_unknown_metadata():
    raw = {
        "id": "test",
        "name": " Test ",
        "date": "10-31",
        "enabled": False,
        "active_window": {"start": "17:00:12", "end": "02:30:01"},
        "weekdays": [6, "Friday", "fri"],
        "palette": ["orange", "#800080"],
        "scene": "scene.porch",
        "metadata": {"owner": "test"},
        "tags": ["porch"],
    }
    before = deepcopy(raw)
    saved = canonical_holiday(raw)
    assert raw == before
    assert saved["active_hours"] == "17:00:12-02:30:01"
    assert "active_window" not in saved
    assert saved["weekdays"] == ["fri", "sun"]
    assert saved["palette"] == raw["palette"]
    assert saved["scene"] == raw["scene"]
    assert saved["metadata"] == raw["metadata"]
    assert saved["tags"] == raw["tags"]
    assert saved["name"] == "Test"
    assert saved["enabled"] is False
    assert canonical_holiday({"name": "Test", "date": "10-31", "weekdays": ["mon"]})[
        "weekdays"
    ] == ["mon"]


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {"name": "X"},
        {"name": "!!!", "date": "10-31"},
        {"name": "X", "date": "13-01"},
        {"name": "X", "date": "02-30"},
        {"name": "X", "date": "00-01"},
        {
            "name": "X",
            "date": {"type": "nth_weekday", "month": 11, "nth": 6, "weekday": "thu"},
        },
        {"name": "X", "date": {"month": 1.5, "day": 1}},
        {
            "name": "X",
            "date": {
                "type": "span",
                "from_month": 2,
                "from_day": 29,
                "to_month": 3,
                "to_day": 1,
            },
        },
        {
            "name": "X",
            "date": {
                "type": "relative",
                "month": 1,
                "day": 1,
                "offset_days": 999999999,
            },
        },
        {"name": "X", "date": "10-31", "active_hours": "sunset+1441 to 23:00"},
        {"name": "X", "date": "10-31", "active_window": {"start": "17:00"}},
        {"name": "X", "date": "10-31", "weekdays": []},
        {"name": "X", "date": "10-31", "weekdays": ["noday"]},
        {"name": "X", "date": "10-31", "enabled": "yes"},
        {"name": "X", "date": "10-31", "palette": ["not-a-color"]},
    ],
)
def test_canonical_rejects_unsafe_definitions(raw):
    with pytest.raises(ValueError):
        canonical_holiday(raw)


async def test_list_and_save_preserve_order_other_data_and_persist(hass):
    entry, coordinator = await setup(hass)
    listed = await call(hass, "list_holidays")
    assert [h["id"] for h in listed["holidays"]] == ["halloween", "xmas"]
    assert all(h["valid"] for h in listed["holidays"])
    assert listed["palettes"][0]["id"] == "spooky"
    saved = await call(
        hass,
        "save_holiday",
        {"holiday": {"name": "Halloween", "date": "10-30", "enabled": False}},
    )
    assert saved["holiday"]["date"]["day"] == 30
    stored = await HolidayStore(hass).async_load()
    assert [h["id"] for h in stored["holidays"]] == ["halloween", "xmas"]
    assert stored["routines"] == SEED["routines"]
    assert stored["palettes"] == SEED["palettes"]
    assert coordinator.data["holidays"][0].enabled is False
    assert await hass.config_entries.async_reload(entry.entry_id)
    listed = await call(hass, "list_holidays")
    assert listed["holidays"][0]["enabled"] is False


async def test_ui_only_entry_can_create_calendar(hass):
    await setup(hass, {})
    result = await call(
        hass, "save_holiday", {"holiday": {"name": "First holiday", "date": "10-31"}}
    )
    assert result["holiday"]["id"] == "first_holiday"
    assert len((await call(hass, "list_holidays"))["holidays"]) == 1


async def test_list_exposes_invalid_imports_for_repair(hass):
    await setup(
        hass,
        {
            "holidays": [
                {"id": "broken", "name": "Broken", "date": "oops"},
                {"name": "No date"},
                "not a mapping",
            ]
        },
    )
    result = await call(hass, "list_holidays")
    assert all(not item["valid"] for item in result["holidays"])
    assert result["holidays"][0]["definition"]["date"] == "oops"
    await call(
        hass,
        "save_holiday",
        {"holiday": {"id": "broken", "name": "Fixed", "date": "10-31"}},
    )
    assert (await call(hass, "list_holidays"))["holidays"][0]["valid"] is True


async def test_save_invalid_never_changes_store(hass):
    await setup(hass)
    before = await HolidayStore(hass).async_load()
    with pytest.raises(ServiceValidationError, match="Invalid holiday"):
        await call(hass, "save_holiday", {"holiday": {"name": "X", "date": "13-01"}})
    assert await HolidayStore(hass).async_load() == before


async def test_live_calendar_boundaries_and_forced_selection(hass, monkeypatch):
    monkeypatch.setattr(
        dt_util,
        "now",
        lambda: datetime(2026, 10, 31, 18, tzinfo=dt_util.DEFAULT_TIME_ZONE),
    )
    _, coordinator = await setup(hass)
    await call(
        hass,
        "save_holiday",
        {
            "holiday": {
                "name": "Halloween",
                "date": "10-31",
                "active_hours": "17:00-22:00",
            }
        },
    )
    assert coordinator.data["in_window"] is True
    assert coordinator._next_boundary(coordinator.data).hour == 22
    await call(
        hass,
        "save_holiday",
        {
            "holiday": {
                "name": "Halloween",
                "date": "10-31",
                "active_hours": "19:00-23:00",
            }
        },
    )
    assert coordinator.data["in_window"] is False
    assert coordinator.data["active_window"].start == time(19)
    assert coordinator._next_boundary(coordinator.data).hour == 19
    await hass.services.async_call(
        DOMAIN,
        "set_override",
        {"mode": "force_on", "holiday_id": "halloween"},
        blocking=True,
    )
    await call(hass, "delete_holiday", {"holiday_id": "halloween"})
    assert coordinator.data["occurrence"] is None
    assert coordinator.data["in_window"] is False
    assert coordinator.override_mode == "force_on"
    assert coordinator.forced_holiday_id == "halloween"


async def test_delete_preserves_routines_and_reports_missing(hass):
    await setup(hass)
    assert await call(hass, "delete_holiday", {"holiday_id": "HALLOWEEN"}) == {
        "deleted": "HALLOWEEN"
    }
    stored = await HolidayStore(hass).async_load()
    assert len(stored["holidays"]) == 1
    assert stored["routines"] == SEED["routines"]
    with pytest.raises(ServiceValidationError, match="Unknown holiday"):
        await call(hass, "delete_holiday", {"holiday_id": "halloween"})


async def test_blank_id_cannot_delete_malformed_imports(hass):
    await setup(hass, {"holidays": ["not a mapping", {"name": ""}]})
    before = await HolidayStore(hass).async_load()
    with pytest.raises(ServiceValidationError, match="non-empty"):
        await call(hass, "delete_holiday", {"holiday_id": " "})
    assert await HolidayStore(hass).async_load() == before


async def test_concurrent_holiday_and_routine_writes_do_not_lose_data(hass):
    await setup(hass)
    await asyncio.gather(
        call(hass, "save_holiday", {"holiday": {"name": "Summer", "date": "06-01"}}),
        call(hass, "save_routine", {"routine": {"id": "summer_routine"}}),
    )
    stored = await HolidayStore(hass).async_load()
    assert len(stored["holidays"]) == 3
    assert len(stored["routines"]) == 2


async def test_failed_write_does_not_publish(hass, monkeypatch):
    _, coordinator = await setup(hass)
    previous = coordinator.data
    monkeypatch.setattr(
        coordinator.store, "async_save", AsyncMock(side_effect=OSError("disk full"))
    )
    with pytest.raises(OSError, match="disk full"):
        await coordinator.async_save_holiday({"name": "X", "date": "01-01"})
    assert coordinator.data is previous


async def test_cancellation_joins_write_before_releasing_lock(hass, monkeypatch):
    _, coordinator = await setup(hass)
    started, release = asyncio.Event(), asyncio.Event()
    original_save = coordinator.store.async_save

    async def slow_save(data):
        started.set()
        await release.wait()
        await original_save(data)

    monkeypatch.setattr(coordinator.store, "async_save", slow_save)
    task = asyncio.create_task(
        coordinator.async_save_holiday({"name": "X", "date": "01-01"})
    )
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    assert coordinator._store_lock.locked()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not coordinator._store_lock.locked()
    assert any(h.id == "x" for h in coordinator.data["holidays"])
    assert any(
        stored_holiday_id(h) == "x"
        for h in (await HolidayStore(hass).async_load())["holidays"]
    )


async def test_case_insensitive_updates_keep_reference_identity(hass):
    _, coordinator = await setup(hass)
    saved = await call(
        hass,
        "save_holiday",
        {"holiday": {"id": "HALLOWEEN", "name": "New name", "date": "10-31"}},
    )
    assert saved["holiday"]["id"] == "halloween"
    assert [h.id for h in coordinator.data["holidays"]] == ["halloween", "xmas"]


async def test_unloading_rejects_writes(hass):
    entry, coordinator = await setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ValueError, match="unloading"):
        await coordinator.async_save_holiday({"name": "X", "date": "01-01"})
    with pytest.raises(ValueError, match="unloading"):
        await coordinator.async_delete_holiday("x")


async def test_holiday_services_are_admin_only(hass, hass_admin_user):
    await setup(hass)
    user = await hass.auth.async_create_user("Non-admin")
    for service, data in (
        ("list_holidays", {}),
        ("preview_holiday", {"holiday": {"name": "X", "date": "10-31"}}),
        ("save_holiday", {"holiday": {"name": "X", "date": "10-31"}}),
        ("delete_holiday", {"holiday_id": "halloween"}),
    ):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, service, data, blocking=True, context=Context(user_id=user.id)
            )


@pytest.mark.parametrize(
    ("definition", "start", "end", "days"),
    [
        ({"date": "10-31"}, "2026-10-31", "2026-10-31", 11),
        ({"date": "11 fourth-thu"}, "2026-11-26", "2026-11-26", 37),
        (
            {
                "date": {
                    "type": "span",
                    "from_month": 12,
                    "from_day": 24,
                    "to_month": 1,
                    "to_day": 2,
                }
            },
            "2026-12-24",
            "2027-01-02",
            65,
        ),
        (
            {"date": {"type": "relative", "month": 1, "day": 1, "offset_days": -3}},
            "2026-12-29",
            "2026-12-29",
            70,
        ),
        ({"date": "02-29", "enabled": False}, "2027-02-28", "2027-02-28", 131),
    ],
)
async def test_preview_dates_share_calendar_rules_without_mutation(
    hass, freezer, definition, start, end, days
):
    freezer.move_to(datetime(2026, 10, 20, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE))
    _, coordinator = await setup(hass)
    previous = coordinator.data
    stored = deepcopy(await coordinator.store.async_load())
    definition = {"name": "Unsaved", **definition}
    before = deepcopy(definition)
    result = (await call(hass, "preview_holiday", {"holiday": definition}))["preview"]
    assert result["start"] == start
    assert result["end"] == end
    assert result["days_until"] == days
    assert result["enabled"] == definition.get("enabled", True)
    assert not result["date_active"]
    assert result["today"] == "2026-10-20"
    assert result["timezone"] == str(dt_util.DEFAULT_TIME_ZONE)
    assert coordinator.data is previous
    assert await coordinator.store.async_load() == stored
    assert definition == before


async def test_preview_active_cross_year_span_ignores_override(hass, freezer):
    freezer.move_to(datetime(2027, 1, 1, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE))
    await setup(hass)
    await hass.services.async_call(
        DOMAIN, "set_override", {"mode": "force_off"}, blocking=True
    )
    result = (
        await call(
            hass,
            "preview_holiday",
            {
                "holiday": {
                    "name": "Season",
                    "date": {
                        "type": "span",
                        "from_month": 12,
                        "from_day": 24,
                        "to_month": 1,
                        "to_day": 2,
                    },
                    "active_hours": "17:00-22:00",
                }
            },
        )
    )["preview"]
    assert result["date_active"]
    assert result["days_until"] == 0
    assert result["start"] == "2026-12-24"
    assert not result["window_open"]


@pytest.mark.parametrize(
    "raw",
    [
        {"name": "Bad", "date": "02-30"},
        {"name": "Bad", "date": "10-31", "active_hours": "sunset+1441 to sunrise"},
        {"name": "Bad", "date": "10-31", "weekdays": ["oops"]},
        [],
        None,
    ],
)
async def test_preview_rejects_invalid_drafts(hass, raw):
    await setup(hass)
    with pytest.raises((ServiceValidationError, vol.Invalid)):
        await call(hass, "preview_holiday", {"holiday": raw})
