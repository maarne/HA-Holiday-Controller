"""Parse and resolve clock/solar holiday windows using HA's location helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .models import ActiveWindow, SolarTime

PRESETS = {"dark": ("sunset", "sunrise"), "dusk": ("sunset", "dusk")}
_SOLAR = re.compile(
    r"^(sunrise|sunset|dawn|dusk)(?:([+-])(\d+|\d{1,2}:\d{2}(?::\d{2})?))?$", re.I
)
# A compact hyphen separator remains valid, even if the start has a negative offset.
_BOUND = (
    r"(?:\d{1,2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?|"
    r"(?:sunrise|sunset|dawn|dusk)(?:[+-](?:\d{1,2}:\d{2}(?::\d{2})?|\d+))?)"
)
_PAIR = re.compile(rf"^({_BOUND})\s*-\s*({_BOUND})$", re.I)


def parse_endpoint(raw: Any) -> time | SolarTime:
    """Read a clock or solar token; bare solar offsets are minutes (max ±24 h)."""
    if not isinstance(raw, str):
        raise ValueError("Window endpoints must be clock times or solar tokens")
    text = raw.strip().lower()
    if match := _SOLAR.fullmatch(text):
        event, sign, amount = match.groups()
        offset = timedelta()
        if amount:
            if ":" in amount:
                parts = [int(v) for v in amount.split(":")]
                if any(v >= 60 for v in parts[1:]):
                    raise ValueError("Solar offset minutes/seconds must be below 60")
                offset = timedelta(
                    hours=parts[0],
                    minutes=parts[1],
                    seconds=parts[2] if len(parts) == 3 else 0,
                )
            else:
                # Bound the integer before constructing a timedelta.
                if len(amount) > 4 or int(amount) > 1440:
                    raise ValueError("Solar offsets must be within ±1440 minutes")
                offset = timedelta(minutes=int(amount))
            if offset > timedelta(days=1):
                raise ValueError("Solar offsets must be within ±1440 minutes")
            if sign == "-":
                offset = -offset
        return SolarTime(event=event, offset=offset)
    if value := dt_util.parse_time(text):
        return value
    raise ValueError(
        f"Invalid window endpoint {raw!r}; use HH:MM or sunset-30 / sunrise+15"
    )


def format_endpoint(value: time | SolarTime, *, compact: bool = False) -> str:
    """Canonical solar token or clock (compact clocks are for UI display)."""
    if isinstance(value, time):
        return value.strftime("%H:%M") if compact else value.isoformat()
    seconds = int(value.offset.total_seconds())
    if not seconds:
        return value.event
    sign = "+" if seconds > 0 else "-"
    seconds = abs(seconds)
    if seconds % 60 == 0:
        return f"{value.event}{sign}{seconds // 60}"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{value.event}{sign}{hours:02}:{minutes:02}:{seconds:02}"


def parse_window_bounds(raw: Any) -> tuple[time | SolarTime, time | SolarTime]:
    """Read a preset, a start/end mapping, or a pair separated by 'to'/'-'."""
    if isinstance(raw, Mapping):
        start, end = raw.get("start"), raw.get("end")
    elif isinstance(raw, str):
        text = raw.strip().lower()
        if text in PRESETS:
            start, end = PRESETS[text]
        elif " to " in text:
            parts = text.split(" to ")
            if len(parts) != 2:
                raise ValueError("active_hours expects exactly two endpoints")
            start, end = parts
        elif match := _PAIR.fullmatch(text):
            start, end = match.groups()
        else:
            raise ValueError(
                "active_hours expects HH:MM-HH:MM, 'sunset-30 to sunrise+15', "
                "or a start/end mapping"
            )
    else:
        raise ValueError("active_hours must be a string or start/end mapping")
    return parse_endpoint(start), parse_endpoint(end)


def has_solar(window: ActiveWindow) -> bool:
    """Whether resolving a window needs Home Assistant's configured location."""
    return isinstance(window.start, SolarTime) or isinstance(window.end, SolarTime)


def resolve_endpoint(
    hass: HomeAssistant | None, value: time | SolarTime, day: date
) -> datetime | None:
    """Resolve an endpoint in UTC; solar offsets are elapsed time, even at DST."""
    if isinstance(value, time):
        local = datetime.combine(day, value, tzinfo=dt_util.DEFAULT_TIME_ZONE)
        return dt_util.as_utc(local)
    if hass is None:
        return None
    # HA returns None when an event does not occur (polar day/night).
    event = get_astral_event_date(hass, value.event, day)
    return dt_util.as_utc(event) + value.offset if event is not None else None


def solar_intervals(
    hass: HomeAssistant | None, window: ActiveWindow, now: datetime
) -> list[tuple[datetime, datetime]]:
    """Nearby daily windows, with overnight ends resolved on their actual date.

    ±24-hour offsets can move either endpoint across midnight. Include nearby
    anchor days so a shifted window from yesterday/tomorrow is not lost. A
    missing required event closes that interval, never opening an all-day gate.
    """
    if window.start is None or window.end is None:
        return []
    today = dt_util.as_local(now).date()
    intervals = []
    for delta in range(-2, 3):
        anchor = today + timedelta(days=delta)
        start = resolve_endpoint(hass, window.start, anchor)
        if start is None:
            continue
        for end_delta in range(4):
            end = resolve_endpoint(hass, window.end, anchor + timedelta(days=end_delta))
            if end is None:
                break
            if end > start:
                intervals.append((start, end))
                break
    return intervals
