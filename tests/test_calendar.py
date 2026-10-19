"""Tests for the holiday calendar."""

from __future__ import annotations

from datetime import date, datetime, time

from custom_components.holiday_controller.calendar import (
    DateRule,
    Holiday,
    evaluate_date_rule,
    find_active_holiday,
    is_within_window,
)
from custom_components.holiday_controller.models import ActiveWindow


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


def test_fixed_date_clamps_to_month_length() -> None:
    """Feb 29 in a non-leap year clamps to Feb 28."""
    rule = DateRule(type="fixed", month=2, day=29)
    assert evaluate_date_rule(rule, 2026) == date(2026, 2, 28)
    assert evaluate_date_rule(rule, 2028) == date(2028, 2, 29)  # leap year


def test_nth_weekday_rule() -> None:
    """nth_weekday resolves the correct occurrence (0=Monday)."""
    # 5th Friday of May 2026: May 1 is a Friday → 5th is May 29.
    rule = DateRule(type="nth_weekday", month=5, nth=5, weekday=4)
    assert evaluate_date_rule(rule, 2026) == date(2026, 5, 29)

    # 1st Monday of June 2026: June 1 is a Monday.
    rule = DateRule(type="nth_weekday", month=6, nth=1, weekday=0)
    assert evaluate_date_rule(rule, 2026) == date(2026, 6, 1)


def test_nth_weekday_clamps_when_overflowing() -> None:
    """An nth beyond the month's last occurrence clamps to month end."""
    # 5th Saturday of Nov 2026: Saturdays are 1, 8, 15, 22, 29 → fine,
    # so use a month where the 5th overflows: Feb 2026 Saturdays are
    # 7, 14, 21, 28 → the 5th overflows to Feb 28.
    rule = DateRule(type="nth_weekday", month=2, nth=5, weekday=5)
    assert evaluate_date_rule(rule, 2026) == date(2026, 2, 28)


def test_span_rule() -> None:
    """Span rules return an (start, end) tuple."""
    rule = DateRule(type="span", from_month=10, from_day=1, to_month=12, to_day=31)
    assert evaluate_date_rule(rule, 2026) == (date(2026, 10, 1), date(2026, 12, 31))


def test_relative_rule() -> None:
    """Relative rules offset from a fixed base date."""
    # 3 days after Christmas → Dec 28.
    rule = DateRule(type="relative", month=12, day=25, offset_days=3)
    assert evaluate_date_rule(rule, 2026) == date(2026, 12, 28)

    # Negative offsets work too.
    rule = DateRule(type="relative", month=1, day=1, offset_days=-1)
    assert evaluate_date_rule(rule, 2026) == date(2025, 12, 31)


def test_span_is_active_during_range() -> None:
    """A span holiday is active anywhere within its range."""
    h = Holiday(
        id="xmas_season",
        name="Christmas Season",
        date_rule=DateRule(
            type="span", from_month=12, from_day=24, to_month=12, to_day=26
        ),
    )
    occ = find_active_holiday([h], ref=datetime(2026, 12, 25, 9, 0))
    assert occ is not None
    assert occ.is_active is True
    assert occ.start_date == date(2026, 12, 24)
    assert occ.end_date == date(2026, 12, 26)
    assert occ.days_until == 1  # one day until the span ends


def test_disabled_holiday_is_ignored() -> None:
    """Disabled holidays never become candidates."""
    h = Holiday(
        id="xmas",
        name="Christmas",
        date_rule=DateRule(type="fixed", month=12, day=25),
        enabled=False,
    )
    assert find_active_holiday([h], ref=datetime(2026, 12, 25, 12, 0)) is None


def test_empty_holiday_list_returns_none() -> None:
    """No holidays → no occurrence."""
    assert find_active_holiday([], ref=datetime(2026, 1, 1)) is None


def test_nearest_upcoming_wins() -> None:
    """With multiple future holidays, the soonest is returned."""
    holidays = [
        Holiday(
            id="xmas",
            name="Christmas",
            date_rule=DateRule(type="fixed", month=12, day=25),
        ),
        Holiday(
            id="halloween",
            name="Halloween",
            date_rule=DateRule(type="fixed", month=10, day=31),
        ),
    ]
    occ = find_active_holiday(holidays, ref=datetime(2026, 10, 19, 12, 0))
    assert occ is not None
    assert occ.name == "Halloween"


def test_upcoming_rolls_to_next_year() -> None:
    """A holiday already past this year is found in the next year."""
    h = Holiday(
        id="xmas",
        name="Christmas",
        date_rule=DateRule(type="fixed", month=12, day=25),
    )
    occ = find_active_holiday([h], ref=datetime(2026, 12, 26, 12, 0))
    assert occ is not None
    assert occ.is_active is False
    assert occ.start_date == date(2027, 12, 25)


def test_window_weekday_filter() -> None:
    """A weekday-restricted window blocks other days."""
    win = ActiveWindow(weekdays=[4])  # Fridays only (0=Mon)
    friday = datetime(2026, 10, 23, 18, 0)  # a Friday
    saturday = datetime(2026, 10, 24, 18, 0)
    assert is_within_window(friday, win) is True
    assert is_within_window(saturday, win) is False


def test_window_time_range() -> None:
    """A time window gates the hour of day."""
    win = ActiveWindow(start=time(17, 0), end=time(22, 0))
    assert is_within_window(datetime(2026, 10, 31, 18, 0), win) is True
    assert is_within_window(datetime(2026, 10, 31, 23, 0), win) is False


def test_window_overnight_range() -> None:
    """An overnight window (start > end) wraps midnight."""
    win = ActiveWindow(start=time(22, 0), end=time(2, 0))
    assert is_within_window(datetime(2026, 10, 31, 23, 30), win) is True
    assert is_within_window(datetime(2026, 11, 1, 1, 0), win) is True
    assert is_within_window(datetime(2026, 10, 31, 12, 0), win) is False


def test_cross_year_span_ends_in_next_year() -> None:
    """A span whose end is before its start crosses into the new year."""
    h = Holiday(
        id="xmas_ny",
        name="Christmas & New Year",
        date_rule=DateRule(
            type="span", from_month=12, from_day=25, to_month=1, to_day=1
        ),
    )
    occ = find_active_holiday([h], ref=datetime(2026, 12, 30, 12, 0))
    assert occ is not None
    assert occ.is_active is True
    assert occ.start_date == date(2026, 12, 25)
    assert occ.end_date == date(2027, 1, 1)


def test_cross_year_span_active_on_new_years_day() -> None:
    """January 1st still belongs to the previous year's span."""
    h = Holiday(
        id="xmas_ny",
        name="Christmas & New Year",
        date_rule=DateRule(
            type="span", from_month=12, from_day=25, to_month=1, to_day=1
        ),
    )
    occ = find_active_holiday([h], ref=datetime(2027, 1, 1, 9, 0))
    assert occ is not None
    assert occ.is_active is True
    assert occ.start_date == date(2026, 12, 25)
    assert occ.end_date == date(2027, 1, 1)

    # January 2nd is outside again; the next occurrence starts in December.
    occ = find_active_holiday([h], ref=datetime(2027, 1, 2, 9, 0))
    assert occ is not None
    assert occ.is_active is False
    assert occ.start_date == date(2027, 12, 25)
