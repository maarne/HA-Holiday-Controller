"""Persistent storage helpers backed by Home Assistant's .storage."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION


async def async_finish_transaction[T](operation: Coroutine[Any, Any, T]) -> T:
    """Join a file/control transaction before propagating caller cancellation.

    Executor writes cannot be cancelled. Releasing a lock mid-commit can race a
    reload or leave persisted overrides different from the running safety gate.
    """
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                continue
        if not task.cancelled():
            task.exception()
        raise


class HolidayStore:
    """Loads and saves integration data (holidays, routines, audio)."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the store."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, atomic_writes=True
        )

    async def async_load(self) -> dict[str, Any]:
        """Load stored data, or an empty dict on first run."""
        data = await self._store.async_load()
        return data or {}

    async def async_save(self, data: dict[str, Any]) -> None:
        """Persist data atomically."""
        await self._store.async_save(data)
