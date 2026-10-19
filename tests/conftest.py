"""Shared fixtures for Holiday Automation Controller tests."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.holiday_controller.const import DOMAIN


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations for every test."""
    yield


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a mock config entry for the integration."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Holiday Automation Controller",
        data={},
    )


@pytest.fixture
def light_calls(hass) -> list[dict[str, Any]]:
    """Record light service calls instead of touching real lights."""
    calls: list[dict[str, Any]] = []
    install_light_recorder(hass, calls)
    return calls


@pytest.fixture
def media_calls(hass) -> list[dict[str, Any]]:
    """Record media_player service calls instead of touching real players."""
    calls: list[dict[str, Any]] = []
    install_media_recorder(hass, calls)
    return calls


def install_light_recorder(hass, calls: list[dict[str, Any]]) -> None:
    """Register recording handlers for the light services.

    Re-install after setting up the entry: the integration's dependencies
    (light, media_player) replace these with the real handlers.
    """

    async def _handle(call) -> None:
        calls.append({"service": call.service, **dict(call.data)})

    hass.services.async_register("light", "turn_on", _handle)
    hass.services.async_register("light", "turn_off", _handle)


def install_media_recorder(hass, calls: list[dict[str, Any]]) -> None:
    """Register recording handlers for the media_player services.

    Re-install after setting up the entry (see install_light_recorder).
    """

    async def _handle(call) -> None:
        calls.append({"service": call.service, **dict(call.data)})

    for service in ("play_media", "media_stop", "volume_set"):
        hass.services.async_register("media_player", service, _handle)


class GatedSleep:
    """Async sleep that blocks until released, recording requested intervals."""

    def __init__(self) -> None:
        """Initialize with a closed gate."""
        self.gate = asyncio.Event()
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        """Record the interval and block until the gate opens."""
        self.calls.append(seconds)
        await self.gate.wait()

    def release(self) -> None:
        """Open the gate, letting all waiters through."""
        self.gate.set()


async def instant_sleep(_seconds: float) -> None:
    """Sleep that returns immediately (fades/sequences complete instantly)."""
    return None
