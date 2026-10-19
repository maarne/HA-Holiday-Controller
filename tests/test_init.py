"""Tests for setup, unload, and options."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.holiday_controller.const import (
    CONF_FADE_STEP_INTERVAL,
    DATA_ENGINE,
    DOMAIN,
)
from tests.conftest import GatedSleep


async def test_setup_and_unload(hass: HomeAssistant, mock_config_entry) -> None:
    """The entry sets up, exposes coordinator data, and unloads cleanly."""
    mock_config_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
    assert coordinator.data["active_holiday"] is None

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert mock_config_entry.entry_id not in hass.data[DOMAIN]


async def test_options_flow(hass: HomeAssistant, mock_config_entry) -> None:
    """The options flow saves the fade step interval."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_FADE_STEP_INTERVAL: 0.3},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_FADE_STEP_INTERVAL] == 0.3


async def test_options_change_updates_engine_default_interval(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """Changing the step interval option reloads the entry with the new value."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    engine = hass.data[DOMAIN][DATA_ENGINE]
    assert engine.fades.default_interval == pytest.approx(0.2)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_FADE_STEP_INTERVAL: 0.5}
    )
    await hass.async_block_till_done()

    engine = hass.data[DOMAIN][DATA_ENGINE]
    assert engine.fades.default_interval == pytest.approx(0.5)


async def test_unload_mid_fade_cancels_tasks(
    hass: HomeAssistant, mock_config_entry, light_calls
) -> None:
    """Unloading while a fade runs cancels it and leaves no lingering tasks."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    engine = hass.data[DOMAIN][DATA_ENGINE]
    sleep = GatedSleep()
    engine.fades.sleep = sleep

    await hass.services.async_call(
        DOMAIN,
        "fade",
        {"entity_id": "light.porch", "duration": 30.0, "step_interval": 0.2},
        blocking=True,
    )
    jobs = engine.fades.jobs
    assert len(jobs) == 1

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert jobs[0].cancel_reason == "shutdown"
    assert jobs[0].task.done()
    # The gate never opened: the fade did not keep running past the unload.
    assert jobs[0].frames_sent < len(jobs[0].frames)
