"""Tests for the config flow (UI and YAML import)."""

from __future__ import annotations

from homeassistant.config_entries import (
    SOURCE_IMPORT,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.holiday_controller.const import CONF_IMPORTED, DOMAIN


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    """A user can set up the integration from the UI."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Holiday Automation Controller"
    assert result["data"] == {}

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].state is ConfigEntryState.LOADED


async def test_user_flow_aborts_when_already_configured(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """Only a single instance is allowed."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_yaml_import_creates_entry(hass: HomeAssistant) -> None:
    """A `holiday_controller:` YAML block is imported into a config entry."""
    yaml_config = {
        DOMAIN: {"holidays": [{"name": "Halloween", "date": "10-31"}]},
    }
    assert await async_setup_component(hass, DOMAIN, yaml_config)
    await hass.async_block_till_done()

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].data[CONF_IMPORTED]["holidays"][0]["name"] == "Halloween"
    assert entries[0].state is ConfigEntryState.LOADED


async def test_yaml_import_aborts_when_already_configured(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """YAML import does not create a second entry."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={"holidays": []},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
