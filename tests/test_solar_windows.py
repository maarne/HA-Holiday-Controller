"""Solar parsing, overnight/DST/polar semantics and live coordinator boundaries."""

from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller import windows
from custom_components.holiday_controller.calendar import is_within_window
from custom_components.holiday_controller.condition import (
    ConditionContext,
    conditions_from_list,
    evaluate,
)
from custom_components.holiday_controller.const import DOMAIN
from custom_components.holiday_controller.coordinator import (
    HolidayControllerCoordinator,
)
from custom_components.holiday_controller.models import SolarTime
from custom_components.holiday_controller.parsers import (
    canonical_holiday,
    holiday_from_dict,
    window_from_values,
)
from custom_components.holiday_controller.sensor import _format_window


def at(day=31, hour=18, minute=0, second=0):
    return datetime(
        2026, 10, day, hour, minute, second, tzinfo=dt_util.DEFAULT_TIME_ZONE
    )


@pytest.fixture
def solar(monkeypatch):
    def event(_hass, kind, day):
        hours = {"sunrise": 6, "sunset": 18, "dawn": 5, "dusk": 19}
        return dt_util.as_utc(
            datetime.combine(day, time(hours[kind]), tzinfo=dt_util.DEFAULT_TIME_ZONE)
        )

    monkeypatch.setattr(windows, "get_astral_event_date", event)
    return object()


@pytest.mark.parametrize(
    ("raw", "start", "end"),
    [
        (
            "sunset-30 to sunrise+15",
            SolarTime("sunset", timedelta(minutes=-30)),
            SolarTime("sunrise", timedelta(minutes=15)),
        ),
        (
            "sunset-30-sunrise+15",
            SolarTime("sunset", timedelta(minutes=-30)),
            SolarTime("sunrise", timedelta(minutes=15)),
        ),
        ("sunset-23:00", SolarTime("sunset"), time(23)),
        ("17:00-sunrise", time(17), SolarTime("sunrise")),
        (
            {"start": "sunset-00:30:15", "end": "23:00"},
            SolarTime("sunset", timedelta(minutes=-30, seconds=-15)),
            time(23),
        ),
        ("dark", SolarTime("sunset"), SolarTime("sunrise")),
        ("DUSK", SolarTime("sunset"), SolarTime("dusk")),
    ],
)
def test_parse_solar_pairs(raw, start, end):
    window = window_from_values(raw)
    assert (window.start, window.end) == (start, end)
    saved = canonical_holiday({"name": "Test", "date": "10-31", "active_hours": raw})
    assert holiday_from_dict(saved).active_window == window
    assert canonical_holiday(saved) == saved


@pytest.mark.parametrize(
    "raw",
    [
        "sunset+1441 to sunrise",
        "sunset-25:00 to sunrise",
        "sunset+00:99 to sunrise",
        "sunset+1.5 to sunrise",
        "moonrise to sunrise",
        "sunset to",
        "sunset to sunrise to dusk",
        {"start": "sunset"},
        {"start": 4, "end": "sunrise"},
        10,
    ],
)
def test_invalid_window_is_rejected_and_import_fails_closed(raw):
    with pytest.raises(ValueError):
        canonical_holiday({"name": "Test", "date": "10-31", "active_hours": raw})
    imported = holiday_from_dict({"name": "Test", "date": "10-31", "active_hours": raw})
    assert imported.active_window.invalid
    assert not is_within_window(at(), imported.active_window)
    assert _format_window(imported.active_window) == "invalid (closed)"


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ((17, 29, 0), False),
        ((17, 30, 0), True),
        ((23, 0, 0), True),
        ((0, 0, 0), True),
        ((6, 15, 0), True),
        ((6, 15, 1), False),
        ((12, 0, 0), False),
    ],
)
def test_overnight_offsets_and_inclusive_bounds(solar, now, expected):
    window = window_from_values("sunset-30 to sunrise+15")
    assert (
        is_within_window(at(hour=now[0], minute=now[1], second=now[2]), window, solar)
        is expected
    )


def test_tomorrow_sunrise_is_resolved_not_today_plus_24h(monkeypatch, solar):
    def event(_hass, kind, day):
        hour = 18 if kind == "sunset" else (6 if day.day == 30 else 7)
        return dt_util.as_utc(
            datetime.combine(day, time(hour), tzinfo=dt_util.DEFAULT_TIME_ZONE)
        )

    monkeypatch.setattr(windows, "get_astral_event_date", event)
    assert is_within_window(at(hour=6, minute=30), window_from_values("dark"), solar)


def test_weekdays_use_current_local_day_and_polar_events_fail_closed(
    solar, monkeypatch
):
    # Friday evening allowed, Saturday morning excluded even though Friday's
    # overnight solar interval has not ended. Matches clock-window semantics.
    window = window_from_values("dark", ["fri"])
    assert is_within_window(at(day=30, hour=23), window, solar)
    assert not is_within_window(at(hour=1), window, solar)
    monkeypatch.setattr(windows, "get_astral_event_date", lambda *args: None)
    assert not is_within_window(at(hour=23), window_from_values("dark"), solar)
    assert not is_within_window(at(hour=23), window_from_values("dark"))


def test_offsets_cross_midnight_and_are_elapsed_time_at_dst(solar, monkeypatch):
    window = window_from_values("sunset+480 to sunrise+240")
    assert is_within_window(at(hour=3), window, solar)
    assert not is_within_window(at(hour=12), window, solar)
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("America/New_York"))
    try:
        # Spring-forward event at 01:30 EST + 120 minutes = 04:30 EDT.
        monkeypatch.setattr(
            windows,
            "get_astral_event_date",
            lambda *args: datetime(2026, 3, 8, 6, 30, tzinfo=UTC),
        )
        resolved = windows.resolve_endpoint(
            solar, SolarTime("sunrise", timedelta(hours=2)), date(2026, 3, 8)
        )
        assert resolved == datetime(2026, 3, 8, 8, 30, tzinfo=UTC)
        assert dt_util.as_local(resolved).hour == 4
    finally:
        dt_util.set_default_time_zone(previous)


@pytest.mark.parametrize(
    "zone,latitude,longitude",
    [("Pacific/Honolulu", 21.3, -157.8), ("Pacific/Auckland", -36.8, 174.8)],
)
async def test_real_astronomy_uses_the_requested_local_date(
    hass, zone, latitude, longitude
):
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo(zone))
    try:
        hass.config.latitude = latitude
        hass.config.longitude = longitude
        hass.config.time_zone = zone
        day = date(2026, 10, 31)
        for event in ("sunrise", "sunset", "dusk"):
            result = windows.resolve_endpoint(hass, SolarTime(event), day)
            assert dt_util.as_local(result).date() == day
    finally:
        dt_util.set_default_time_zone(previous)


async def test_real_polar_day_is_closed(hass):
    hass.config.latitude = 89.0
    hass.config.longitude = 0.0
    assert not is_within_window(
        datetime(2026, 6, 21, 23, tzinfo=UTC), window_from_values("dark"), hass
    )


def test_fall_back_offset_is_elapsed_time(solar, monkeypatch):
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("America/New_York"))
    try:
        # First 01:30 (EDT) + two hours is 02:30 EST, not 03:30.
        monkeypatch.setattr(
            windows,
            "get_astral_event_date",
            lambda *args: datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
        )
        result = windows.resolve_endpoint(
            solar, SolarTime("sunrise", timedelta(hours=2)), date(2026, 11, 1)
        )
        assert result == datetime(2026, 11, 1, 7, 30, tzinfo=UTC)
        assert dt_util.as_local(result).hour == 2
    finally:
        dt_util.set_default_time_zone(previous)


def test_overnight_mixed_clock_end_across_dst(solar, monkeypatch):
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("America/New_York"))
    try:
        monkeypatch.setattr(
            windows,
            "get_astral_event_date",
            lambda _h, _e, day: dt_util.as_utc(
                datetime.combine(day, time(18), tzinfo=dt_util.DEFAULT_TIME_ZONE)
            ),
        )
        window = window_from_values({"start": "sunset", "end": "02:00"})
        # Both occurrences of 01:30 are before Sunday's 02:00 EST end.
        for fold in (0, 1):
            now = datetime(
                2026, 11, 1, 1, 30, tzinfo=dt_util.DEFAULT_TIME_ZONE, fold=fold
            )
            assert is_within_window(now, window, solar)
        assert not is_within_window(
            datetime(2026, 11, 1, 2, 1, tzinfo=dt_util.DEFAULT_TIME_ZONE), window, solar
        )
    finally:
        dt_util.set_default_time_zone(previous)


def test_solar_boundary_schedules_close_immediately_after_inclusive_end(
    solar, monkeypatch
):
    window = window_from_values("sunset-30 to sunrise+15")
    data = {"occurrence": object(), "active_window": window}
    monkeypatch.setattr(dt_util, "now", lambda: at(hour=17))
    assert HolidayControllerCoordinator._next_boundary(data, solar) == at(
        hour=17, minute=30
    )
    monkeypatch.setattr(dt_util, "now", lambda: at(hour=6, minute=15))
    assert HolidayControllerCoordinator._next_boundary(data, solar) == at(
        hour=6, minute=15
    ) + timedelta(microseconds=1)
    monkeypatch.setattr(windows, "get_astral_event_date", lambda *args: None)
    assert HolidayControllerCoordinator._next_boundary(
        data, solar
    ) == dt_util.start_of_local_day(at()) + timedelta(days=1)


async def test_solar_services_conditions_location_refresh_and_reload(
    hass, monkeypatch, solar
):
    monkeypatch.setattr(dt_util, "now", lambda: at(hour=17))
    entry = MockConfigEntry(domain=DOMAIN, title="Holiday Controller", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.services.async_call(
        DOMAIN,
        "save_holiday",
        {
            "holiday": {
                "name": "Test",
                "date": "10-31",
                "active_hours": "sunset-30 to sunrise+15",
            }
        },
        blocking=True,
        return_response=True,
    )
    assert result["holiday"]["active_hours"] == {
        "start": "sunset-30",
        "end": "sunrise+15",
    }
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert not coordinator.data["in_window"]
    monkeypatch.setattr(dt_util, "now", lambda: at(hour=18))
    await coordinator.async_refresh()
    assert coordinator.data["in_window"]
    # Precise solar timers use async_refresh directly, not the request debouncer.
    from custom_components.holiday_controller import coordinator as coordinator_module

    timers = []

    def track(_hass, action, when):
        timers.append((action, when))
        return lambda: None

    monkeypatch.setattr(coordinator_module, "async_track_point_in_utc_time", track)
    coordinator._schedule_boundary_refresh(coordinator.data)
    callback, when = timers[-1]
    monkeypatch.setattr(dt_util, "now", lambda: when)
    callback(when)
    await hass.async_block_till_done()
    # The first boundary may be midnight; evaluate an explicit sunrise closure.
    monkeypatch.setattr(
        dt_util, "now", lambda: at(hour=6, minute=15) + timedelta(microseconds=1)
    )
    await coordinator.async_refresh()
    assert not coordinator.data["in_window"]
    monkeypatch.setattr(dt_util, "now", lambda: at(hour=18))
    await coordinator.async_refresh()
    context = ConditionContext(
        hass=hass,
        now=at(hour=18),
        holidays=coordinator.data["holidays"],
        occurrence=coordinator.data["occurrence"],
    )
    assert evaluate(conditions_from_list([{"holiday": "test"}]), context)
    assert (
        _format_window(coordinator.data["active_window"]) == "sunset-30 to sunrise+15"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data["in_window"]
    refresh = AsyncMock()
    monkeypatch.setattr(coordinator, "async_request_refresh", refresh)
    hass.bus.async_fire(EVENT_CORE_CONFIG_UPDATE, {"latitude": 51.0})
    await hass.async_block_till_done()
    refresh.assert_awaited_once()
    assert await hass.config_entries.async_unload(entry.entry_id)
    refresh.reset_mock()
    hass.bus.async_fire(EVENT_CORE_CONFIG_UPDATE, {"latitude": 52.0})
    await hass.async_block_till_done()
    refresh.assert_not_called()
