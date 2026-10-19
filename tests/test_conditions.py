"""Condition evaluator truth table (PLAN §6.1 gate: holiday × window × weekdays)."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest
from homeassistant.core import HomeAssistant

from custom_components.holiday_controller.calendar import HolidayOccurrence
from custom_components.holiday_controller.condition import (
    ConditionContext,
    condition_from_dict,
    conditions_from_list,
    evaluate,
)
from custom_components.holiday_controller.models import ActiveWindow, Holiday

FRIDAY = date(2026, 10, 23)
SATURDAY = date(2026, 10, 24)

WINDOW = ActiveWindow(start=time(17, 0), end=time(22, 0), weekdays=[4])  # Fri only


def _holiday(window: ActiveWindow | None = None) -> Holiday:
    return Holiday(id="halloween", name="Halloween", active_window=window)


def _occurrence(active: bool = True) -> HolidayOccurrence:
    return HolidayOccurrence(
        holiday_id="halloween",
        name="Halloween",
        start_date=FRIDAY,
        end_date=FRIDAY,
        is_active=active,
        days_until=0,
        days_since=0,
    )


def _ctx(
    hass: HomeAssistant,
    when: datetime,
    *,
    active: bool = True,
    window: ActiveWindow | None = None,
    occurrence: bool = True,
) -> ConditionContext:
    return ConditionContext(
        hass=hass,
        now=when,
        holidays=[_holiday(window)],
        occurrence=_occurrence(active) if occurrence else None,
    )


# ---------------------------------------------------------------------------
# Truth table: holiday × active window × weekdays
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("when", "active", "window", "expected"),
    [
        # date active, inside the holiday's window
        (datetime(2026, 10, 23, 18, 0), True, WINDOW, True),
        # inside the window but the date is not active
        (datetime(2026, 10, 23, 18, 0), False, WINDOW, False),
        # active date, outside the window hours
        (datetime(2026, 10, 23, 23, 0), True, WINDOW, False),
        # active date, inside hours but window weekday excludes Saturday
        (datetime(2026, 10, 24, 18, 0), True, WINDOW, False),
        # active date with no window configured: any time works
        (datetime(2026, 10, 23, 3, 0), True, None, True),
    ],
)
async def test_holiday_condition_truth_table(
    hass: HomeAssistant, when: datetime, active: bool, window, expected: bool
) -> None:
    """`holiday:` requires an active date and (when set) the holiday's window."""
    context = _ctx(hass, when, active=active, window=window)
    conditions = conditions_from_list([{"holiday": "Halloween"}])
    assert evaluate(conditions, context) is expected


async def test_holiday_any_and_id_matching(hass: HomeAssistant) -> None:
    """`holiday: true` matches any active holiday; ids match case-insensitively."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0))
    assert evaluate(conditions_from_list([{"holiday": True}]), context) is True
    assert evaluate(conditions_from_list([{"holiday": "halloween"}]), context) is True
    assert evaluate(conditions_from_list([{"holiday": "Christmas"}]), context) is False


async def test_holiday_without_occurrence(hass: HomeAssistant) -> None:
    """No active occurrence → false, and an inactive upcoming one too."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0), occurrence=False)
    assert evaluate(conditions_from_list([{"holiday": True}]), context) is False
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0), active=False)
    assert evaluate(conditions_from_list([{"holiday": True}]), context) is False


# ---------------------------------------------------------------------------
# time_window / weekdays
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (datetime(2026, 10, 23, 17, 0), True),  # start boundary (inclusive)
        (datetime(2026, 10, 23, 21, 59), True),
        (datetime(2026, 10, 23, 22, 0), True),  # end boundary (inclusive)
        (datetime(2026, 10, 23, 16, 59), False),
        (datetime(2026, 10, 23, 22, 1), False),
    ],
)
async def test_time_window_inclusive_bounds(
    hass: HomeAssistant, when: datetime, expected: bool
) -> None:
    """`time_window: 17:00-22:00` is inclusive on both ends."""
    conditions = conditions_from_list([{"time_window": "17:00-22:00"}])
    assert evaluate(conditions, _ctx(hass, when, window=None)) is expected


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (datetime(2026, 10, 31, 23, 30), True),
        (datetime(2026, 11, 1, 1, 0), True),  # wraps past midnight
        (datetime(2026, 10, 31, 12, 0), False),
        (datetime(2026, 11, 1, 3, 0), False),
    ],
)
async def test_time_window_overnight(
    hass: HomeAssistant, when: datetime, expected: bool
) -> None:
    """An end earlier than the start wraps past midnight."""
    conditions = conditions_from_list([{"time_window": "22:00-02:00"}])
    assert evaluate(conditions, _ctx(hass, when, window=None)) is expected


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (datetime(2026, 10, 23, 9, 0), True),  # Friday
        (datetime(2026, 10, 24, 9, 0), True),  # Saturday
        (datetime(2026, 10, 25, 9, 0), False),  # Sunday
    ],
)
async def test_weekdays_condition(
    hass: HomeAssistant, when: datetime, expected: bool
) -> None:
    """`weekdays: [fri, sat]` matches ISO weekday indexes."""
    conditions = conditions_from_list([{"weekdays": ["fri", "sat"]}])
    assert evaluate(conditions, _ctx(hass, when, window=None)) is expected


# ---------------------------------------------------------------------------
# light_level
# ---------------------------------------------------------------------------


async def test_light_level_thresholds(hass: HomeAssistant) -> None:
    """Numeric comparisons against a sensor state."""
    hass.states.async_set("sensor.porch_lux", "20")
    below = conditions_from_list(
        [{"light_level": {"entity": "sensor.porch_lux", "below": 25}}]
    )
    above = conditions_from_list(
        [{"light_level": {"entity": "sensor.porch_lux", "above": 25}}]
    )
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0), window=None)
    assert evaluate(below, context) is True
    assert evaluate(above, context) is False

    hass.states.async_set("sensor.porch_lux", "30")
    assert evaluate(below, context) is False
    assert evaluate(above, context) is True


@pytest.mark.parametrize("value", ["unknown", "unavailable", "not-a-number"])
async def test_light_level_unusable_states_fail_closed(
    hass: HomeAssistant, value: str
) -> None:
    """Missing/non-numeric states never open the gate (safe default)."""
    hass.states.async_set("sensor.porch_lux", value)
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0), window=None)
    conditions = conditions_from_list(
        [{"light_level": {"entity": "sensor.porch_lux", "below": 25}}]
    )
    assert evaluate(conditions, context) is False


async def test_light_level_missing_entity(hass: HomeAssistant) -> None:
    """An entity that does not exist fails closed."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0), window=None)
    conditions = conditions_from_list(
        [{"light_level": {"entity": "sensor.does_not_exist", "below": 25}}]
    )
    assert evaluate(conditions, context) is False


# ---------------------------------------------------------------------------
# and / or / not composition
# ---------------------------------------------------------------------------


async def test_groups_compose(hass: HomeAssistant) -> None:
    """and/or/not groups compose around the atomic conditions."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0))  # active, in window, Friday
    holiday = {"holiday": "Halloween"}
    wrong_day = {"weekdays": ["mon"]}

    assert evaluate(conditions_from_list([holiday]), context) is True
    assert (
        evaluate(conditions_from_list([{"and": [holiday, wrong_day]}]), context)
        is False
    )
    assert (
        evaluate(conditions_from_list([{"or": [wrong_day, holiday]}]), context) is True
    )
    assert evaluate(conditions_from_list([{"not": holiday}]), context) is False
    assert evaluate(conditions_from_list([{"not": wrong_day}]), context) is True
    # `not` with a list = NOT(AND ...)
    assert (
        evaluate(conditions_from_list([{"not": [holiday, wrong_day]}]), context) is True
    )
    assert (
        evaluate(
            conditions_from_list([{"not": [holiday, {"weekdays": ["fri"]}]}]),
            context,
        )
        is False
    )


async def test_list_is_implicit_and(hass: HomeAssistant) -> None:
    """A condition list passes only when every entry passes."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0))
    assert evaluate(
        conditions_from_list(
            [
                {"holiday": "Halloween"},
                {"time_window": "17:00-22:00"},
                {"weekdays": ["fri"]},
            ]
        ),
        context,
    )
    assert not evaluate(
        conditions_from_list(
            [{"holiday": "Halloween"}, {"time_window": "00:00-01:00"}]
        ),
        context,
    )


async def test_empty_conditions_are_true(hass: HomeAssistant) -> None:
    """No conditions (or none configured) always runs."""
    context = _ctx(hass, datetime(2026, 10, 23, 18, 0))
    assert evaluate(conditions_from_list(None), context) is True
    assert evaluate([], context) is True


# ---------------------------------------------------------------------------
# Parsing errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        {"nope": True},  # unknown kind
        {"holiday": "x", "weekdays": ["fri"]},  # two keys in one mapping
        "holiday: Halloween",  # not a mapping
        {"holiday": False},  # false needs not
        {"holiday": 123},  # wrong type
        {"time_window": "17:00"},  # missing end
        {"time_window": "sunset-22:00"},  # sun token unsupported
        {"time_window": {"start": "17:00"}},  # missing end key
        {"weekdays": []},  # empty
        {"weekdays": ["blursday"]},  # unknown day
        {"light_level": {"entity": "sensor.x"}},  # no threshold
        {"light_level": {"entity": "sensor.x", "below": 1, "above": 2}},  # both
        {"light_level": {"below": 5}},  # no entity
        {"light_level": {"entity": "sensor.x", "below": "warm"}},  # not a number
        {"and": []},  # empty group
        {"or": {"holiday": "x"}},  # group needs a list
        {"not": {"holiday": "x", "weekdays": ["fri"]}},  # inner not single-key
    ],
)
def test_bad_conditions_raise(raw) -> None:
    """Invalid conditions fail at parse time with a clear message."""
    with pytest.raises(ValueError):
        condition_from_dict(raw)


def test_condition_list_must_be_a_list() -> None:
    """`condition:` must be a list."""
    with pytest.raises(ValueError, match="must be a list"):
        conditions_from_list({"holiday": "x"})


def test_unknown_condition_error_lists_kinds() -> None:
    """The error message names the supported kinds."""
    with pytest.raises(ValueError, match="holiday"):
        condition_from_dict({"nope": True})
