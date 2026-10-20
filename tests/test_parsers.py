"""Tests for parsers: date rules, windows, holidays, routines, and the store."""

from __future__ import annotations

from datetime import time

import pytest

from custom_components.holiday_controller.models import DateRule
from custom_components.holiday_controller.parsers import (
    date_rule_from_value,
    holiday_from_dict,
    parse_stored,
    routine_from_dict,
    slug,
    window_from_values,
)

# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------


def test_date_rule_fixed_string() -> None:
    assert date_rule_from_value("10-31") == DateRule(type="fixed", month=10, day=31)
    assert date_rule_from_value("1-5") == DateRule(type="fixed", month=1, day=5)


def test_date_rule_nth_weekday_string() -> None:
    rule = date_rule_from_value("11 fourth-thu")
    assert rule.type == "nth_weekday"
    assert (rule.month, rule.nth, rule.weekday) == (11, 4, 3)
    assert date_rule_from_value("10 first-fri").nth == 1


def test_date_rule_mapping_passthrough() -> None:
    rule = date_rule_from_value(
        {"type": "span", "from_month": 12, "from_day": 25, "to_month": 1, "to_day": 1}
    )
    assert rule.type == "span"
    assert (
        rule.from_month,
        rule.from_day,
        rule.to_month,
        rule.to_day,
    ) == (12, 25, 1, 1)

    weekday_rule = date_rule_from_value(
        {"type": "nth_weekday", "nth": 2, "weekday": "sun"}
    )
    assert weekday_rule.weekday == 6


@pytest.mark.parametrize(
    "value",
    [
        "October 31",
        "10/31",
        "sunset",
        "12-25 to 01-01",  # spans must use the mapping form for now
        {"type": "lunar", "month": 1},
        {"type": "fixed"},  # missing month/day
        {"type": "nth_weekday", "nth": 2},  # missing weekday
        {"type": "span", "from_month": 1, "from_day": 2},  # missing to_*
        {"type": "relative"},  # missing month/day
        42,
    ],
)
def test_bad_date_rules_raise(value) -> None:
    with pytest.raises(ValueError):
        date_rule_from_value(value)


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------


def test_window_from_active_hours_string() -> None:
    win = window_from_values("17:00-22:00", ["fri", "sat"])
    assert win is not None
    assert (win.start, win.end) == (time(17, 0), time(22, 0))
    assert win.weekdays == [4, 5]


def test_window_weekdays_only() -> None:
    win = window_from_values(None, ["mon"])
    assert win is not None
    assert win.start is None and win.end is None
    assert win.weekdays == [0]


def test_window_none_when_unconfigured() -> None:
    assert window_from_values(None, None) is None


def test_window_sun_token_is_supported() -> None:
    from custom_components.holiday_controller.models import SolarTime

    window = window_from_values("sunset-23:00")
    assert window.start == SolarTime("sunset")
    assert window.end == time(23)


def test_window_bad_string_raises() -> None:
    with pytest.raises(ValueError, match="active_hours"):
        window_from_values("17:00")


def test_window_mapping_form() -> None:
    win = window_from_values({"start": "17:00", "end": "22:00"})
    assert win is not None
    assert win.start.hour == 17


# ---------------------------------------------------------------------------
# Holidays
# ---------------------------------------------------------------------------


def test_holiday_from_readme_shape() -> None:
    holiday = holiday_from_dict(
        {
            "name": "Halloween",
            "date": "10-31",
            "active_hours": "17:00-22:00",
            "scene": "scene.halloween_vibes",
        }
    )
    assert holiday.id == "halloween"  # slugified from the name
    assert holiday.name == "Halloween"
    assert holiday.enabled is True
    assert holiday.date_rule is not None
    assert holiday.active_window is not None
    assert holiday.scene == "scene.halloween_vibes"


def test_holiday_explicit_id_and_disabled() -> None:
    holiday = holiday_from_dict(
        {"id": "xmas", "name": "Christmas", "date": "12-25", "enabled": False}
    )
    assert holiday.id == "xmas"
    assert holiday.enabled is False


def test_holiday_sun_window_is_preserved() -> None:
    """Solar windows must not silently become unrestricted holidays."""
    holiday = holiday_from_dict(
        {"name": "Christmas", "date": "12-25", "active_hours": "sunset-23:00"}
    )
    assert holiday.active_window is not None
    assert holiday.date_rule is not None


@pytest.mark.parametrize(
    "raw",
    [
        {"date": "10-31"},  # no name
        {"name": "   ", "date": "10-31"},
        {"name": "X", "date": "whenever"},  # bad date
        {"name": "X", "enabled": "yes"},  # not a bool
        {"name": "X", "scene": 42},  # not a string
        "halloween",  # not a mapping
    ],
)
def test_bad_holidays_raise(raw) -> None:
    with pytest.raises(ValueError):
        holiday_from_dict(raw)


# ---------------------------------------------------------------------------
# Routines
# ---------------------------------------------------------------------------


def test_routine_full_shape() -> None:
    routine = routine_from_dict(
        {
            "id": "porch_scare",
            "name": "Porch Scare",
            "trigger": [{"platform": "state"}],
            "condition": [{"holiday": "Halloween"}, {"time_window": "17:00-22:00"}],
            "actions": [
                {"play_sound": {"asset": "thunder", "entity_id": "media_player.den"}},
                {"delay": 1},
                {"turn_off": {"entity_id": "light.porch"}},
            ],
            "policy": "queue",
        }
    )
    assert routine.id == "porch_scare"
    assert len(routine.conditions) == 2
    assert [step.kind for step in routine.steps] == ["play_sound", "delay", "turn_off"]
    assert routine.policy == "queue"
    assert routine.trigger == [{"platform": "state"}]


def test_routine_id_derived_from_name() -> None:
    routine = routine_from_dict({"name": "Porch Scare", "actions": [{"delay": 1}]})
    assert routine.id == "porch_scare"
    assert routine.name == "Porch Scare"
    assert routine.policy == "interrupt"


def test_routine_missing_id_raises() -> None:
    with pytest.raises(ValueError, match="id"):
        routine_from_dict({"actions": [{"delay": 1}]})


def test_routine_bad_policy_raises() -> None:
    with pytest.raises(ValueError, match="policy"):
        routine_from_dict({"id": "x", "policy": "yolo", "actions": [{"delay": 1}]})


def test_routine_bad_action_raises() -> None:
    with pytest.raises(ValueError, match="step kind|single mapping"):
        routine_from_dict({"id": "x", "actions": [{"explode": {}}]})


def test_routine_bad_condition_raises() -> None:
    with pytest.raises(ValueError):
        routine_from_dict(
            {"id": "x", "condition": [{"unknown": 1}], "actions": [{"delay": 1}]}
        )


def test_routine_actions_must_be_list() -> None:
    with pytest.raises(ValueError, match="must be a list"):
        routine_from_dict({"id": "x", "actions": {"delay": 1}})


# ---------------------------------------------------------------------------
# Whole store
# ---------------------------------------------------------------------------


def test_parse_stored_collects_errors() -> None:
    """Bad entries are skipped with readable errors; good ones survive."""
    holidays, routines, errors = parse_stored(
        {
            "holidays": [
                {"name": "Halloween", "date": "10-31"},
                {"date": "10-31"},  # no name
                {"name": "Halloween", "date": "11-01"},  # duplicate id
            ],
            "routines": [
                {"id": "ok", "actions": [{"delay": 1}]},
                {"actions": [{"delay": 1}]},  # no id/name
            ],
        }
    )
    assert [h.id for h in holidays] == ["halloween"]
    assert [r.id for r in routines] == ["ok"]
    assert len(errors) == 3
    assert any("holidays[1]" in e for e in errors)
    assert any("duplicate holiday id" in e for e in errors)
    assert any("routines[1]" in e for e in errors)


def test_parse_stored_empty() -> None:
    holidays, routines, errors = parse_stored({})
    assert holidays == [] and routines == [] and errors == []


def test_slug() -> None:
    assert slug("Porch Scare") == "porch_scare"
    assert slug("  Trick-or-Treat! ") == "trick_or_treat"
