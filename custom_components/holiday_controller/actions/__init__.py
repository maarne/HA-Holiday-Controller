"""Action engine: fades, sound, and sequences."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant

from ..authorization import ACTION_CONTEXT
from ..const import DEFAULT_FADE_STEP_INTERVAL
from ..cooldowns import RoutineCooldowns
from ..statistics import RoutineStatistics
from .fades import FadeEngine
from .sequence import SequenceRunner
from .sound import SoundPlayer

SleepFn = Callable[[float], Any]


class ActionEngine:
    """Facade over the fade engine, sound player, and sequence runner."""

    def __init__(
        self,
        hass: HomeAssistant,
        default_interval: float = DEFAULT_FADE_STEP_INTERVAL,
        sleep_fn: SleepFn | None = None,
    ) -> None:
        """Initialize the engine."""
        self.hass = hass
        self.fades = FadeEngine(hass, default_interval, sleep_fn=sleep_fn)
        self.sound = SoundPlayer(hass)
        self.sequences = SequenceRunner(hass, self.fades, self.sound, sleep_fn=sleep_fn)
        self.managed_lights: set[str] = set()
        self.cooldowns = RoutineCooldowns()
        self.statistics = RoutineStatistics(hass)

    async def async_force_off(self) -> None:
        """Cancel/settle controller work, then turn off its lights and players."""
        tasks = [j.task for j in (*self.sequences.jobs, *self.fades.jobs) if j.task]
        self.sequences.cancel(reason="force_off")
        self.fades.cancel(reason="force_off")
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.sound.async_shutdown()
        try:
            await self.sound.async_stop_managed()
        finally:
            if self.managed_lights:
                await self.hass.services.async_call(
                    "light",
                    "turn_off",
                    {"entity_id": sorted(self.managed_lights)},
                    blocking=True,
                    context=ACTION_CONTEXT.get(),
                )
                self.managed_lights.clear()

    async def async_shutdown(self) -> None:
        """Cancel all running work and wait for the tasks to finish."""
        self.sound.enabled = False
        await self.sequences.async_shutdown()
        await self.sound.async_shutdown()
        try:
            # Reload must not leave playback orphaned from its ownership/volume
            # baselines. Options changes already cancel in-flight light jobs.
            await self.sound.async_stop_managed()
        finally:
            self.cooldowns.clear()
            try:
                await self.fades.async_shutdown()
            finally:
                await self.statistics.async_shutdown()
