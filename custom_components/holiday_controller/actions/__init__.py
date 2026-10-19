"""Action engine: fades, sound, and sequences."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant

from ..const import DEFAULT_FADE_STEP_INTERVAL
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

    async def async_shutdown(self) -> None:
        """Cancel all running work and wait for the tasks to finish."""
        await self.sequences.async_shutdown()
        await self.sound.async_shutdown()
        await self.fades.async_shutdown()
