"""Entry-scoped, monotonic cooldowns shared by every routine execution source."""

from __future__ import annotations

from collections.abc import Callable
from time import monotonic


class RoutineCooldowns:
    """Track accepted invocations, independent of parsed routine definitions.

    No timers or disk writes: changing the wall clock cannot bypass a cooldown.
    Current configuration is applied to the last accepted invocation, so editing
    a routine or refreshing its coordinator does not accidentally reset it.
    """

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        """Initialize an empty tracker for this loaded integration entry."""
        self._clock = clock or monotonic
        self._accepted: dict[str, float] = {}

    def remaining(self, routine_id: str, duration: float) -> float:
        """Return seconds remaining under the routine's current configuration."""
        last = self._accepted.get(routine_id.strip().lower())
        if last is None or duration == 0:
            return 0.0
        return max(0.0, last + duration - self._clock())

    def record(self, routine_id: str) -> None:
        """Record an accepted invocation, including when cooldown is disabled."""
        self._accepted[routine_id.strip().lower()] = self._clock()

    def forget(self, routine_id: str) -> None:
        """A successfully deleted routine must not leave a stale rate limit."""
        self._accepted.pop(routine_id.strip().lower(), None)

    def clear(self) -> None:
        """Forget runtime-only state on entry unload/reload."""
        self._accepted.clear()
