"""Atomic replacement survives a failed commit without truncated user data."""

import json

import pytest
from homeassistant.util.file import AtomicWriter, WriteError

from custom_components.holiday_controller.audio import AudioCatalog
from custom_components.holiday_controller.coordinator import (
    HolidayControllerCoordinator,
)
from custom_components.holiday_controller.store import HolidayStore


@pytest.mark.parametrize("kind", ["definitions", "controls", "audio"])
async def test_atomic_stores_keep_old_json_on_failed_replace(
    hass, mock_config_entry, monkeypatch, kind
):
    definitions = HolidayStore(hass)
    coordinator = HolidayControllerCoordinator(hass, mock_config_entry, definitions)
    catalog = AudioCatalog(hass, 1024)
    store = {
        "definitions": definitions._store,
        "controls": coordinator._controls,
        "audio": catalog._store,
    }[kind]
    assert store._atomic_writes
    old = {"data": {"metadata": {"unknown": "preserved"}, "items": [1, 2, 3]}}
    await hass.async_add_executor_job(store._write_data, old)

    def fail_commit(*args):
        raise OSError("injected replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(AtomicWriter, "commit", fail_commit)
        with pytest.raises(WriteError):
            await hass.async_add_executor_job(
                store._write_data, {"data": {"items": [4]}}
            )

    def read():
        with open(store.path) as stream:
            return json.load(stream)

    assert await hass.async_add_executor_job(read) == old
    await coordinator.async_shutdown()
