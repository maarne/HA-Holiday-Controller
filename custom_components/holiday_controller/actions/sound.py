"""Sound playback: resolve assets, control media players, wait for playback."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from ..const import DOMAIN, SOUND_START_GRACE, SOUND_STOP_TIMEOUT

_LOGGER = logging.getLogger(__name__)

MEDIA_SOURCE_PREFIX = f"media-source://{DOMAIN}/audio/"
PLAYING_STATES = ("playing", "buffering")


def resolve_uri(value: str) -> str:
    """Resolve an asset id to a playable URI; pass full URIs through."""
    if "://" in value:
        return value
    return f"{MEDIA_SOURCE_PREFIX}{value}"


@dataclass(slots=True)
class SoundJob:
    """Handle for an awaited sound playback."""

    players: list[str]
    uri: str
    task: asyncio.Task | None = None
    cancel_reason: str | None = None
    finished: bool = False


class SoundPlayer:
    """Plays sounds on media players and tracks their state."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        start_grace: float = SOUND_START_GRACE,
        stop_timeout: float = SOUND_STOP_TIMEOUT,
    ) -> None:
        """Initialize the player."""
        self.hass = hass
        self.start_grace = start_grace
        self.stop_timeout = stop_timeout
        self._jobs: list[SoundJob] = []

    @property
    def jobs(self) -> tuple[SoundJob, ...]:
        """Active sound jobs."""
        return tuple(job for job in self._jobs if job.cancel_reason is None)

    async def async_play(
        self,
        players: list[str],
        asset: str,
        *,
        volume: float | None = None,
        stop_others: bool = False,
        await_playback: bool = False,
        content_type: str = "music",
    ) -> SoundJob:
        """Play a sound. Blocks only when await_playback is set."""
        if not players:
            raise ValueError("No media players provided")
        uri = resolve_uri(asset)

        if stop_others:
            await self._async_stop_others(players)

        if volume is not None:
            await self.hass.services.async_call(
                "media_player",
                "volume_set",
                {"entity_id": players, "volume_level": volume},
                blocking=True,
            )

        await self.hass.services.async_call(
            "media_player",
            "play_media",
            {
                "entity_id": players,
                "media_content_id": uri,
                "media_content_type": content_type,
            },
            blocking=True,
        )

        job = SoundJob(players=players, uri=uri)
        if await_playback:
            self._jobs.append(job)
            job.task = self.hass.async_create_task(self._async_watch(job))
            await job.task
        return job

    async def async_stop(self, players: list[str]) -> None:
        """Stop playback on the given players."""
        await self.hass.services.async_call(
            "media_player",
            "media_stop",
            {"entity_id": players},
            blocking=True,
        )

    async def async_set_volume(self, players: list[str], volume: float) -> None:
        """Set the volume on the given players."""
        await self.hass.services.async_call(
            "media_player",
            "volume_set",
            {"entity_id": players, "volume_level": volume},
            blocking=True,
        )

    async def async_shutdown(self) -> None:
        """Cancel awaited playback waits."""
        for job in list(self._jobs):
            self._cancel(job, "shutdown")
        tasks = [job.task for job in self._jobs if job.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._jobs.clear()

    def _cancel(self, job: SoundJob, reason: str) -> None:
        if job.cancel_reason is None:
            job.cancel_reason = reason
        if job.task is not None and not job.task.done():
            job.task.cancel()

    async def _async_stop_others(self, targets: list[str]) -> None:
        """Stop every media player not in the target list."""
        others = [
            state.entity_id
            for state in self.hass.states.async_all("media_player")
            if state.entity_id not in targets
        ]
        if others:
            _LOGGER.debug("Stopping other media players: %s", others)
            await self.async_stop(others)

    async def _async_watch(self, job: SoundJob) -> None:
        """Wait until playback starts (grace), then until it ends (timeout)."""
        try:
            started = await self._async_wait_for_state(
                job, PLAYING_STATES, self.start_grace
            )
            if not started:
                _LOGGER.warning(
                    "Playback did not start on %s within grace", job.players
                )
                return
            await self._async_wait_for_state(job, (), self.stop_timeout)
            job.finished = True
            _LOGGER.debug("Playback finished on %s", job.players)
        except asyncio.CancelledError:
            job.cancel_reason = job.cancel_reason or "cancelled"
            _LOGGER.debug("Playback wait cancelled on %s", job.players)
        finally:
            if job in self._jobs:
                self._jobs.remove(job)

    async def _async_wait_for_state(
        self, job: SoundJob, states: tuple[str, ...], timeout: float
    ) -> bool:
        """Wait until any player is (or is no longer) in one of states.

        With empty `states`, wait until no player is playing anymore.
        Returns False on timeout.
        """
        if self._matches(job.players, states):
            return True
        event = asyncio.Event()

        @callback
        def _listener(_event: Any) -> None:
            if self._matches(job.players, states):
                event.set()

        unsub = async_track_state_change_event(self.hass, job.players, _listener)
        try:
            try:
                await asyncio.wait_for(event.wait(), timeout)
            except TimeoutError:
                return False
            return True
        finally:
            unsub()

    def _matches(self, players: list[str], states: tuple[str, ...]) -> bool:
        """True if any player is in one of states (empty states = none playing)."""
        for entity_id in players:
            state = self.hass.states.get(entity_id)
            current = state.state if state is not None else "unknown"
            if states:
                if current in states:
                    return True
            elif current not in PLAYING_STATES and current != "unknown":
                return True
        return False


@dataclass(slots=True)
class SoundSpec:
    """A fully-resolved sound request (used by the sequence runner)."""

    players: list[str]
    asset: str
    volume: float | None = None
    stop_others: bool = False
    await_playback: bool = False
    content_type: str = "music"


def spec_from_dict(data: dict[str, Any]) -> SoundSpec:
    """Build and validate a SoundSpec from service/step data."""
    players = data.get("entity_id") or data.get("players") or []
    if isinstance(players, str):
        players = [players]
    asset = data.get("asset") or data.get("sound")
    if not players:
        raise ValueError("No media players provided")
    if not asset:
        raise ValueError("No sound asset provided")
    volume = data.get("volume")
    if volume is not None and not 0.0 <= float(volume) <= 1.0:
        raise ValueError(f"Volume must be between 0 and 1, got {volume}")
    return SoundSpec(
        players=list(players),
        asset=str(asset),
        volume=float(volume) if volume is not None else None,
        stop_others=bool(data.get("stop_others", False)),
        await_playback=bool(data.get("await", data.get("await_playback", False))),
        content_type=str(data.get("content_type", "music")),
    )
