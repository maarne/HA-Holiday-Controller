"""Read-only holiday previews using the same rules as the HA calendar."""

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .calendar import holiday_events, is_within_window
from .parsers import canonical_holiday, holiday_from_dict


def holiday_preview(hass: HomeAssistant, raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a draft and describe its next date without storing or activating it."""
    holiday = holiday_from_dict(canonical_holiday(raw))
    enabled = holiday.enabled
    # Disabled drafts still deserve a date preview; never change stored state.
    holiday.enabled = True
    now = dt_util.now()
    events = holiday_events([holiday], now, now + timedelta(days=1100))
    event = events[0] if events else None
    today = now.date()
    start = event.start if event else None
    end = event.end - timedelta(days=1) if event else None
    return {
        "enabled": enabled,
        "today": today.isoformat(),
        "timezone": str(dt_util.DEFAULT_TIME_ZONE),
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "date_active": bool(start and start <= today <= end),
        "days_until": max(0, (start - today).days) if start else None,
        "window_open": is_within_window(now, holiday.active_window, hass),
    }
