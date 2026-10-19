"""Tests for the current-holiday sensor."""

from __future__ import annotations

from datetime import date, time

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.holiday_controller.calendar import HolidayOccurrence
from custom_components.holiday_controller.const import DOMAIN
from custom_components.holiday_controller.models import ActiveWindow


async def _setup(hass: HomeAssistant, mock_config_entry) -> None:
    """Set up the integration from a mock config entry."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED


async def test_sensor_shows_none_without_holidays(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """With no stored holidays the sensor reads 'none'."""
    await _setup(hass, mock_config_entry)
    state = hass.states.get("sensor.holiday_automation_controller_current_holiday")
    assert state is not None
    assert state.state == "none"
    assert state.attributes["active"] is False
    assert state.attributes["holidays_count"] == 0


async def test_sensor_shows_active_holiday(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """An active occurrence surfaces as the holiday name with attributes."""
    await _setup(hass, mock_config_entry)
    coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
    coordinator.async_set_updated_data(
        {
            "stored": {},
            "holidays": [],
            "occurrence": HolidayOccurrence(
                holiday_id="halloween",
                name="Halloween",
                start_date=date(2026, 10, 31),
                end_date=date(2026, 10, 31),
                is_active=True,
                days_until=0,
                days_since=0,
            ),
            "active_holiday": "halloween",
        }
    )

    state = hass.states.get("sensor.holiday_automation_controller_current_holiday")
    assert state is not None
    assert state.state == "Halloween"
    assert state.attributes["active"] is True
    assert state.attributes["holiday_id"] == "halloween"
    assert state.attributes["start_date"] == "2026-10-31"
    assert state.attributes["end_date"] == "2026-10-31"
    assert state.attributes["days_until"] == 0
    assert state.attributes["days_since"] == 0


async def test_sensor_prefixes_upcoming(hass: HomeAssistant, mock_config_entry) -> None:
    """An upcoming (inactive) occurrence is prefixed with 'upcoming:'."""
    await _setup(hass, mock_config_entry)
    coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
    coordinator.async_set_updated_data(
        {
            "stored": {},
            "holidays": [],
            "occurrence": HolidayOccurrence(
                holiday_id="xmas",
                name="Christmas",
                start_date=date(2026, 12, 25),
                is_active=False,
                days_until=67,
            ),
            "active_holiday": None,
        }
    )

    state = hass.states.get("sensor.holiday_automation_controller_current_holiday")
    assert state is not None
    assert state.state == "upcoming:Christmas"
    assert state.attributes["active"] is False
    assert state.attributes["days_until"] == 67
    assert "end_date" not in state.attributes
    assert "days_since" not in state.attributes


async def test_sensor_window_attributes(hass: HomeAssistant, mock_config_entry) -> None:
    """The sensor exposes the holiday's window and whether it is open now."""
    await _setup(hass, mock_config_entry)
    coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
    coordinator.async_set_updated_data(
        {
            "stored": {},
            "holidays": [],
            "occurrence": HolidayOccurrence(
                holiday_id="halloween",
                name="Halloween",
                start_date=date(2026, 10, 31),
                end_date=date(2026, 10, 31),
                is_active=True,
                days_until=0,
                days_since=0,
            ),
            "active_holiday": "halloween",
            "active_window": ActiveWindow(
                start=time(17, 0), end=time(22, 0), weekdays=[4, 5]
            ),
            "in_window": True,
        }
    )

    state = hass.states.get("sensor.holiday_automation_controller_current_holiday")
    assert state is not None
    assert state.attributes["in_window"] is True
    assert state.attributes["active_window"] == "fri,sat 17:00-22:00"


async def test_sensor_without_window(hass: HomeAssistant, mock_config_entry) -> None:
    """No configured window → no active_window attribute, in_window stays false."""
    await _setup(hass, mock_config_entry)
    coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
    coordinator.async_set_updated_data(
        {
            "stored": {},
            "holidays": [],
            "occurrence": HolidayOccurrence(
                holiday_id="halloween",
                name="Halloween",
                start_date=date(2026, 10, 31),
                is_active=True,
                days_until=0,
                days_since=0,
            ),
            "active_holiday": "halloween",
            "active_window": None,
            "in_window": False,
        }
    )

    state = hass.states.get("sensor.holiday_automation_controller_current_holiday")
    assert state is not None
    assert state.attributes["in_window"] is False
    assert "active_window" not in state.attributes
