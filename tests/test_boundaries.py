"""Phase 6: precise window-boundary refresh scheduling."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HassJob, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.coordinator import (
    HolidayControllerCoordinator,
)
from custom_components.holiday_controller.models import ActiveWindow

OCCURRENCE = object()
WINDOW = ActiveWindow(start=time(17, 0), end=time(22, 0))


def _local(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """Wall-clock time in the coordinator's configured local zone."""
    return datetime(year, month, day, hour, minute, tzinfo=dt_util.DEFAULT_TIME_ZONE)


def _at(now: datetime, hour: int, days: int = 0) -> datetime:
    """Same-day (or +N days) wall-clock time, in the local zone of ``now``."""
    return dt_util.start_of_local_day(now) + timedelta(days=days, hours=hour)


def _boundary(monkeypatch, now: datetime, window, occurrence=OCCURRENCE) -> datetime:
    monkeypatch.setattr(dt_util, "now", lambda: now)
    return HolidayControllerCoordinator._next_boundary(
        {"occurrence": occurrence, "active_window": window}
    )


def test_boundary_uses_window_end_when_inside(monkeypatch) -> None:
    now = _local(2026, 10, 24, 18)
    assert _boundary(monkeypatch, now, WINDOW) == _at(now, 22)


def test_boundary_uses_window_start_when_before(monkeypatch) -> None:
    now = _local(2026, 10, 24, 9)
    assert _boundary(monkeypatch, now, WINDOW) == _at(now, 17)


def test_boundary_falls_back_to_midnight(monkeypatch) -> None:
    # No active occurrence → only the date rollover matters.
    now = _local(2026, 10, 24, 12)
    assert _boundary(monkeypatch, now, None, occurrence=None) == _at(now, 0, days=1)


def test_boundary_without_window_rolls_to_midnight(monkeypatch) -> None:
    now = _local(2026, 10, 24, 18)
    assert _boundary(monkeypatch, now, None) == _at(now, 0, days=1)


def test_boundary_handles_overnight_windows(monkeypatch) -> None:
    overnight = ActiveWindow(start=time(20, 0), end=time(2, 0))
    # Just past midnight, still inside the overnight window: the next change is
    # the window end, not the following midnight.
    now = _local(2026, 10, 25, 0, 30)
    assert _boundary(monkeypatch, now, overnight) == _at(now, 2)


def test_boundary_after_window_is_midnight(monkeypatch) -> None:
    now = _local(2026, 10, 24, 23)
    assert _boundary(monkeypatch, now, WINDOW) == _at(now, 0, days=1)


@pytest.mark.parametrize("aware", [True, False])
def test_boundary_accepts_naive_and_aware_clock(monkeypatch, aware: bool) -> None:
    # A naive clock is read in the configured local zone, like everywhere else.
    now = _local(2026, 10, 24, 18)
    if not aware:
        now = now.replace(tzinfo=None)
    assert _boundary(monkeypatch, now, WINDOW) == _at(now, 22)


async def test_coordinator_schedules_and_clears_boundary_refresh(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(
        domain="holiday_controller",
        title="Holiday Automation Controller",
        data={},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    coordinator = hass.data["holiday_controller"][entry.entry_id]
    assert coordinator._boundary_unsub is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert coordinator._boundary_unsub is None


async def test_boundary_uses_ha_event_loop_callback_and_shutdown_is_idempotent(
    hass: HomeAssistant, monkeypatch
) -> None:
    from custom_components.holiday_controller import coordinator as module

    scheduled = []

    def track(_hass, action, when):
        scheduled.append((action, when))
        return lambda: None

    monkeypatch.setattr(module, "async_track_point_in_utc_time", track)
    entry = MockConfigEntry(
        domain="holiday_controller", title="Holiday Controller", data={}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = hass.data["holiday_controller"][entry.entry_id]
    refresh = AsyncMock()
    monkeypatch.setattr(coordinator, "async_refresh", refresh)
    action, when = scheduled[-1]
    # Dispatch exactly as HA's event helper does, rather than calling the
    # closure directly (which would hide a missing @callback annotation).
    hass.async_run_hass_job(HassJob(action), when)
    await hass.async_block_till_done()
    refresh.assert_awaited_once()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await coordinator.async_shutdown()
    assert coordinator._config_unsub is None
