"""Stable identity, preserved trigger timers, and shared date expansion."""

from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.holiday_controller.calendar import (
    evaluate_date_rule,
    find_active_holiday,
    holiday_events,
)
from custom_components.holiday_controller.const import (
    DATA_ENGINE,
    DOMAIN,
)
from custom_components.holiday_controller.parsers import (
    holiday_from_dict,
    parse_stored,
    routine_from_dict,
)
from custom_components.holiday_controller.triggers import TriggerEngine
from tests.test_holiday_editor import call, setup


@pytest.mark.parametrize(
    "month, day, offset, today",
    [
        (12, 31, 1, (2026, 1, 1)),
        (1, 1, -366, (2026, 12, 31)),
        (1, 1, 366, (2026, 1, 2)),
    ],
)
def test_relative_anchors_agree_with_calendar(month, day, offset, today):
    now = datetime(*today, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    holiday = holiday_from_dict(
        {
            "name": "Relative",
            "date": {
                "type": "relative",
                "month": month,
                "day": day,
                "offset_days": offset,
            },
        }
    )
    events = holiday_events([holiday], now, now + timedelta(days=1))
    active = find_active_holiday([holiday], now)
    assert active.is_active and active.start_date == now.date()
    assert events[0].start == active.start_date


def test_missing_fifth_never_fires_on_other_weekday_and_can_find_distant_occurrence():
    holiday = holiday_from_dict(
        {
            "name": "Fifth Monday",
            "date": {"type": "nth_weekday", "month": 2, "nth": 5, "weekday": "mon"},
        }
    )
    assert evaluate_date_rule(holiday.date_rule, 2026) is None
    now = datetime(2026, 2, 28, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    assert not holiday_events([holiday], now, now + timedelta(days=1))
    upcoming = find_active_holiday([holiday], now)
    assert not upcoming.is_active
    assert upcoming.start_date == date(2044, 2, 29)
    assert upcoming.start_date.weekday() == 0


def test_case_only_duplicates_first_definition_wins():
    holidays, routines, errors = parse_stored(
        {
            "holidays": [
                {"id": "X", "name": "First", "date": "10-31"},
                {"id": "x", "name": "Second", "date": "12-25"},
            ],
            "routines": [
                {"id": "SCARE", "name": "First"},
                {"id": "scare", "name": "Second"},
            ],
        }
    )
    assert [h.name for h in holidays] == ["First"]
    assert [r.name for r in routines] == ["First"]
    assert len(errors) == 2


async def test_case_only_save_preserves_original_id_spelling(hass):
    await setup(hass, {"routines": [{"id": "SCARE", "actions": []}]})
    result = await call(
        hass, "save_routine", {"routine": {"id": "scare", "name": "Renamed"}}
    )
    assert result["routine"]["id"] == "SCARE"
    assert len((await call(hass, "list_routines"))["routines"]) == 1


async def test_trigger_diff_only_replaces_changed_identity(hass):
    engine = TriggerEngine(hass)
    removers = []

    async def attach(routine):
        remove = Mock()
        removers.append(remove)
        return remove

    engine._async_attach = AsyncMock(side_effect=attach)
    first = routine_from_dict(
        {"id": "ONE", "trigger": [{"platform": "event", "event_type": "one"}]}
    )
    second = routine_from_dict(
        {"id": "two", "trigger": [{"platform": "event", "event_type": "two"}]}
    )
    await engine.async_apply([first])
    await engine.async_apply([first, second])
    assert not removers[0].called
    first.id = "one"
    await engine.async_apply([first])
    assert not removers[0].called and removers[1].call_count == 1
    first.trigger = [{"platform": "event", "event_type": "changed"}]
    await engine.async_apply([first])
    assert removers[0].call_count == 1
    await engine.async_shutdown()
    assert removers[2].call_count == 1


async def test_unrelated_trigger_edit_preserves_pending_for_deadline(hass, freezer):
    first = {
        "id": "first",
        "trigger": [
            {
                "platform": "state",
                "entity_id": "binary_sensor.motion",
                "to": "on",
                "for": {"seconds": 60},
            }
        ],
        "actions": [],
    }
    await setup(hass, {"routines": [first]})
    start = dt_util.utcnow()
    hass.states.async_set("binary_sensor.motion", "off")
    hass.states.async_set("binary_sensor.motion", "on")
    await hass.async_block_till_done()
    freezer.tick(30)
    await call(
        hass,
        "save_routine",
        {
            "routine": {
                "id": "other",
                "trigger": [{"platform": "event", "event_type": "other"}],
            }
        },
    )
    await hass.async_block_till_done()
    freezer.tick(31)
    async_fire_time_changed(hass, start + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][DATA_ENGINE].statistics.snapshot("first")["run_count"] == 1
