"""All-day calendar expansion, native HA queries/triggers and live calendar edits."""

from datetime import date, datetime

import pytest
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.holiday_controller.calendar import holiday_events
from custom_components.holiday_controller.const import CONF_IMPORTED, DOMAIN
from custom_components.holiday_controller.models import DateRule, Holiday
from custom_components.holiday_controller.parsers import holiday_from_dict

CALENDAR = "calendar.holiday_automation_controller"


def local(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=dt_util.DEFAULT_TIME_ZONE)


@pytest.mark.parametrize(
    "definition,start,end,expected_start,expected_end",
    [
        (
            {"name": "Halloween", "date": "10-31"},
            (2026, 10, 1),
            (2026, 11, 1),
            date(2026, 10, 31),
            date(2026, 11, 1),
        ),
        (
            {"name": "Thanksgiving", "date": "11 fourth-thu"},
            (2026, 11, 1),
            (2026, 12, 1),
            date(2026, 11, 26),
            date(2026, 11, 27),
        ),
        (
            {
                "name": "Season",
                "date": {
                    "type": "span",
                    "from_month": 12,
                    "from_day": 24,
                    "to_month": 1,
                    "to_day": 2,
                },
            },
            (2027, 1, 1),
            (2027, 1, 2),
            date(2026, 12, 24),
            date(2027, 1, 3),
        ),
        (
            {"name": "Leap day", "date": "02-29"},
            (2027, 2, 1),
            (2027, 3, 1),
            date(2027, 2, 28),
            date(2027, 3, 1),
        ),
        (
            {
                "name": "Relative",
                "date": {"type": "relative", "month": 1, "day": 1, "offset_days": -366},
            },
            (2024, 12, 31),
            (2025, 1, 1),
            date(2024, 12, 31),
            date(2025, 1, 1),
        ),
    ],
)
def test_expands_all_rule_types_and_cross_year_offsets(
    definition, start, end, expected_start, expected_end
):
    events = holiday_events([holiday_from_dict(definition)], local(*start), local(*end))
    assert len(events) == 1
    assert events[0].all_day
    assert events[0].start == expected_start
    assert events[0].end == expected_end
    assert events[0].uid.endswith(expected_start.isoformat())


def test_half_open_bounds_disabled_and_missing_dates():
    holidays = [
        holiday_from_dict({"name": "Halloween", "date": "10-31"}),
        holiday_from_dict({"name": "Disabled", "date": "10-31", "enabled": False}),
        holiday_from_dict({"name": "Undated"}),
    ]
    assert not holiday_events(holidays, local(2026, 10, 30), local(2026, 10, 31))
    assert not holiday_events(holidays, local(2026, 11, 1), local(2026, 11, 2))
    assert (
        len(holiday_events(holidays, local(2026, 10, 31, 12), local(2026, 11, 1))) == 1
    )
    assert not holiday_events(holidays, local(2026, 10, 31), local(2026, 10, 31))


def test_overlaps_sorted_and_invalid_legacy_rules_are_isolated():
    holidays = [
        holiday_from_dict({"name": "B", "date": "10-31"}),
        holiday_from_dict({"name": "A", "date": "10-31"}),
        # The import parser now rejects this; retain coverage of defensive
        # calendar handling for an invalid model supplied by an internal caller.
        Holiday(
            id="broken",
            name="Broken",
            date_rule=DateRule(type="fixed", month=13, day=1),
        ),
    ]
    events = holiday_events(holidays, local(2026, 10, 1), local(2026, 11, 1))
    assert [event.summary for event in events] == ["A", "B"]
    assert len({event.uid for event in events}) == 2


async def setup(hass, holidays):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={CONF_IMPORTED: {"holidays": holidays}},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def query(hass, start, end):
    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": CALENDAR, "start_date_time": start, "end_date_time": end},
        blocking=True,
        return_response=True,
    )
    return result[CALENDAR]["events"]


async def test_calendar_service_and_live_edits_ignore_runtime_gates(hass, freezer):
    freezer.move_to(local(2026, 10, 31, 12))
    entry = await setup(
        hass,
        [
            {
                "name": "Halloween",
                "date": "10-31",
                "active_hours": "sunset-30 to sunrise+15",
                "weekdays": ["mon"],
            }
        ],
    )
    assert hass.states.get(CALENDAR).state == "on"
    assert hass.states.get(CALENDAR).attributes["all_day"] is True
    result = await query(hass, local(2026, 10, 31), local(2026, 11, 1))
    assert result[0]["summary"] == "Halloween"
    assert result[0]["start"] == "2026-10-31"
    assert result[0]["end"] == "2026-11-01"
    await hass.services.async_call(
        DOMAIN, "set_override", {"mode": "force_off"}, blocking=True
    )
    assert hass.states.get(CALENDAR).state == "on"
    await hass.services.async_call(
        DOMAIN,
        "save_holiday",
        {"holiday": {"name": "Halloween", "date": "10-31", "enabled": False}},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(CALENDAR).state == "off"
    assert not await query(hass, local(2026, 10, 31), local(2026, 11, 1))
    await hass.services.async_call(
        DOMAIN,
        "save_holiday",
        {"holiday": {"name": "New holiday", "date": "10-31"}},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(CALENDAR).attributes["message"] == "New holiday"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get(CALENDAR).state == "unavailable"


async def test_native_ha_calendar_trigger_fires_at_local_midnight(hass, freezer):
    freezer.move_to(local(2026, 10, 30, 23, 55))
    await setup(hass, [{"name": "Halloween", "date": "10-31"}])
    calls = []

    async def capture(call):
        calls.append(call)

    hass.services.async_register("test", "calendar_hit", capture)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Holiday calendar start",
                    "triggers": [
                        {
                            "trigger": "calendar.event_started",
                            "target": {"entity_id": CALENDAR},
                        }
                    ],
                    "actions": [{"action": "test.calendar_hit"}],
                }
            ]
        },
    )
    await hass.async_block_till_done()
    freezer.move_to(local(2026, 10, 31, 0, 0))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert len(calls) == 1
    await hass.services.async_call(
        "automation",
        "turn_off",
        {"entity_id": "automation.holiday_calendar_start"},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_calendar_all_day_dates_are_timezone_and_dst_correct(hass, freezer):
    freezer.move_to(local(2026, 11, 1, 12))
    await setup(hass, [{"name": "DST day", "date": "11-01"}])
    result = await query(hass, local(2026, 11, 1), local(2026, 11, 2))
    assert result[0]["start"] == "2026-11-01"
    assert result[0]["end"] == "2026-11-02"


async def test_routine_can_attach_to_own_calendar_during_initial_setup(hass, freezer):
    freezer.move_to(local(2026, 10, 30, 23, 55))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Controller",
        data={
            CONF_IMPORTED: {
                "holidays": [{"name": "Halloween", "date": "10-31"}],
                "routines": [
                    {
                        "id": "calendar_run",
                        "trigger": [
                            {
                                "platform": "calendar.event_started",
                                "target": {"entity_id": CALENDAR},
                            }
                        ],
                        "actions": [{"delay": 0}],
                    }
                ],
            }
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(local(2026, 10, 31))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    engine = hass.data[DOMAIN]["engine"]
    assert engine.statistics.snapshot("calendar_run")["run_count"] == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
