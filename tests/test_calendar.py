"""Tests for the holiday calendar."""

from __future__ import annotations

from datetime import date, datetime

from custom_components.holiday_controller.calendar import (
    DateRule,
    Holiday,
    find_active_holiday,
)


def test_fixed_date() -> None:
    """Fixed date is evaluated correctly."""
    h = Holiday(
        id="halloween",
        name="Halloween",
        date_rule=DateRule(type="fixed", month=10, day=31),
    )
    occ = find_active_holiday([h], ref=datetime(2026, 10, 31, 12, 0))
    assert occ is not None
    assert occ.is_active is True
    assert occ.name == "Halloween"


def test_upcoming_before_date() -> None:
    """Returns upcoming before the date."""
    h = Holiday(
        id="xmas",
        name="Christmas",
        date_rule=DateRule(type="fixed", month=12, day=25),
    )
    occ = find_active_holiday([h], ref=datetime(2026, 10, 19, 12, 0))
    assert occ is not None
    assert occ.is_active is False
    assert occ.days_until == (date(2026, 12, 25) - date(2026, 10, 19)).days
