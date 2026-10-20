"""Fade engine: curves, frame planning, and running fade jobs."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from ..const import (
    DEFAULT_FADE_STEP_INTERVAL,
    EXTERNAL_BRIGHTNESS_TOLERANCE,
    MAX_FADE_STEP_INTERVAL,
    MAX_PULSE_FRAMES,
    MIN_FADE_STEP_INTERVAL,
    PULSE_INTERVAL_FLOOR,
    WARN_FADE_STEP_INTERVAL,
)
from ..models import FADE_CURVES, FADE_MODE_ALIASES, FADE_MODES, FadeSpec
from ..validation import MAX_FRAMES, finite
from .lights import (
    RGBColor,
    async_turn_off,
    async_turn_on,
    interpolate_brightness,
    interpolate_colors,
    parse_color,
)

_LOGGER = logging.getLogger(__name__)

SleepFn = Callable[[float], Any]


def curve_position(progress: float, curve: str, exponent: float = 3.0) -> float:
    """Map linear progress (0..1) through a named easing curve."""
    t = min(max(progress, 0.0), 1.0)
    if curve == "linear":
        return t
    if curve == "ease_in":
        return t * t
    if curve == "ease_out":
        return 1.0 - (1.0 - t) ** 2
    if curve == "ease_in_out":
        return t * t * (3.0 - 2.0 * t)
    if curve == "accelerate":
        return t**exponent
    if curve == "decelerate":
        return 1.0 - (1.0 - t) ** exponent
    raise ValueError(f"Unknown curve: {curve!r}")


@dataclass(slots=True)
class FadeFrame:
    """One command to send to the lights."""

    brightness: int
    rgb_color: RGBColor | None = None
    interval: float = 0.0  # seconds to wait after sending this frame
    turn_off: bool = False


def plan_frames(spec: FadeSpec, default_interval: float) -> list[FadeFrame]:
    """Plan the frames for a fade. Pure function — no I/O.

    Frame math: steps = floor(duration / interval), frames = steps + 1.
    A 3s fade at 0.2s therefore sends 16 commands, not hundreds.
    """
    interval = spec.step_interval or default_interval
    if interval < MIN_FADE_STEP_INTERVAL:
        _LOGGER.warning(
            "Fade step interval %ss below hard floor %ss; clamping",
            interval,
            MIN_FADE_STEP_INTERVAL,
        )
        interval = MIN_FADE_STEP_INTERVAL
    elif interval < WARN_FADE_STEP_INTERVAL:
        _LOGGER.warning(
            "Fade step interval %ss may flood wireless bulbs; consider >=%ss",
            interval,
            WARN_FADE_STEP_INTERVAL,
        )

    stops = [parse_color(color) for color in spec.colors] if spec.colors else []

    if spec.mode == "pulse":
        return _plan_pulse(spec, stops, interval)

    steps = max(1, math.floor(spec.duration / interval + 1e-9))
    if steps + 1 > MAX_FRAMES:
        raise ValueError("Fade exceeds frame budget")
    step_interval = spec.duration / steps

    frames: list[FadeFrame] = []
    for i in range(steps + 1):
        t = i / steps
        if spec.mode == "cycle":
            brightness = spec.to_brightness if spec.to_brightness is not None else 255
            color = (
                interpolate_colors(stops, (t * spec.cycles) % 1.0) if stops else None
            )
        else:
            eased = curve_position(t, spec.curve, spec.exponent)
            start, end = _brightness_range(spec)
            brightness = interpolate_brightness(start, end, eased)
            color = interpolate_colors(stops, eased) if stops else None
        frames.append(
            FadeFrame(
                brightness=brightness,
                rgb_color=color,
                interval=step_interval if i < steps else 0.0,
                turn_off=brightness == 0,
            )
        )
    return frames


def _brightness_range(spec: FadeSpec) -> tuple[int, int]:
    """From/to brightness for fade_in/fade_out."""
    if spec.mode == "fade_out":
        start = spec.from_brightness if spec.from_brightness is not None else 255
        end = spec.to_brightness if spec.to_brightness is not None else 0
        return start, end
    start = spec.from_brightness if spec.from_brightness is not None else 0
    end = spec.to_brightness if spec.to_brightness is not None else 255
    return start, end


def _plan_pulse(
    spec: FadeSpec, stops: list[RGBColor], interval: float
) -> list[FadeFrame]:
    """Alternate on/off frames; the period shrinks by rate_acceleration each cycle."""
    on_brightness = spec.to_brightness if spec.to_brightness is not None else 255
    color = stops[0] if stops else None
    period = spec.pulse_period
    frames: list[FadeFrame] = []
    elapsed = 0.0
    on = True
    while len(frames) < MAX_PULSE_FRAMES:
        half = max(period / 2.0, MIN_FADE_STEP_INTERVAL)
        if on:
            frames.append(
                FadeFrame(
                    brightness=on_brightness,
                    rgb_color=color,
                    interval=half,
                    turn_off=on_brightness == 0,
                )
            )
        else:
            frames.append(FadeFrame(brightness=0, interval=half, turn_off=True))
        elapsed += half
        if elapsed >= spec.duration:
            break
        if not on:
            period = max(period * spec.rate_acceleration, PULSE_INTERVAL_FLOOR)
        on = not on
    if len(frames) >= MAX_PULSE_FRAMES:
        _LOGGER.warning(
            "Pulse fade capped at %s frames (duration %ss)",
            MAX_PULSE_FRAMES,
            spec.duration,
        )
    return frames


def spec_from_dict(data: dict[str, Any]) -> FadeSpec:
    """Build and validate a FadeSpec from service/step data."""
    data = dict(data)
    for key, default, low, high in (
        ("duration", 3, 0.1, 3600),
        ("exponent", 3, 1, 10),
        ("transition", 0, 0, 300),
        ("hold", 0, 0, 3600),
        ("cycles", 1, 1, 100),
        ("pulse_period", 1, 0.1, 60),
        ("rate_acceleration", 1, 0.1, 1),
    ):
        data[key] = finite(
            data.get(key, default), key, low, high, integer=key == "cycles"
        )
    for key in ("from_brightness", "to_brightness"):
        if data.get(key) is not None:
            data[key] = finite(data[key], key, 0, 255, integer=True)
    if data.get("step_interval") is not None:
        data["step_interval"] = finite(
            data["step_interval"], "step_interval", 0.001, MAX_FADE_STEP_INTERVAL
        )
    targets = data.get("entity_id") or data.get("targets") or []
    if isinstance(targets, str):
        targets = [targets]
    if not targets:
        raise ValueError("No target entities provided")

    mode = data.get("mode", "fade_in")
    curve = data.get("curve")
    if mode in FADE_MODE_ALIASES:
        mode, alias_curve = FADE_MODE_ALIASES[mode]
        curve = curve or alias_curve
    curve = curve or "linear"

    colors = data.get("colors") or []
    if isinstance(colors, str):
        colors = [part.strip() for part in colors.split(",")]
    if not isinstance(colors, list) or len(colors) > 64:
        raise ValueError("Use at most 64 fade colors")

    spec = FadeSpec(
        targets=list(targets),
        mode=mode,
        duration=float(data.get("duration", 3.0)),
        curve=curve,
        exponent=float(data.get("exponent", 3.0)),
        colors=list(colors),
        from_brightness=data.get("from_brightness"),
        to_brightness=data.get("to_brightness"),
        step_interval=data.get("step_interval"),
        transition=float(data.get("transition", 0.0) or 0.0),
        hold=float(data.get("hold", 0.0) or 0.0),
        cycles=int(data.get("cycles", 1)),
        pulse_period=float(data.get("pulse_period", 1.0)),
        rate_acceleration=float(data.get("rate_acceleration", 1.0)),
    )

    if spec.mode not in FADE_MODES:
        raise ValueError(f"Unknown fade mode: {spec.mode!r}")
    if spec.curve not in FADE_CURVES:
        raise ValueError(f"Unknown curve: {spec.curve!r}")
    if spec.duration <= 0:
        raise ValueError("Duration must be positive")
    for color in spec.colors:
        parse_color(color)  # fail fast on unknown colors
    return spec


@dataclass(slots=True)
class FadeJob:
    """Handle for a running (or planned) fade."""

    spec: FadeSpec
    frames: list[FadeFrame]
    task: asyncio.Task | None = None
    cancel_reason: str | None = None
    frames_sent: int = 0
    _unsubscribe: CALLBACK_TYPE | None = None
    # Recent brightness values we commanded per entity, so a lagged state
    # echo of an older frame is not mistaken for an external change.
    _commanded: dict[str, list[int]] = field(default_factory=dict)

    def _remember(self, entity: str, brightness: int) -> None:
        history = self._commanded.setdefault(entity, [])
        history.append(brightness)
        del history[:-5]


class FadeEngine:
    """Runs stepped fades as background tasks; one job per target group."""

    def __init__(
        self,
        hass: HomeAssistant,
        default_interval: float = DEFAULT_FADE_STEP_INTERVAL,
        sleep_fn: SleepFn | None = None,
    ) -> None:
        """Initialize the engine."""
        self.hass = hass
        self.default_interval = default_interval
        self.sleep: SleepFn = sleep_fn or asyncio.sleep
        self._jobs: list[FadeJob] = []

    @property
    def jobs(self) -> tuple[FadeJob, ...]:
        """Active (non-cancelled) fade jobs."""
        return tuple(job for job in self._jobs if job.cancel_reason is None)

    def start(self, spec: FadeSpec) -> FadeJob:
        """Start a fade; supersedes any active fade on the same targets."""
        frames = plan_frames(spec, self.default_interval)
        self.cancel(spec.targets, reason="superseded")
        job = FadeJob(spec=spec, frames=frames)
        self._jobs.append(job)
        job.task = self.hass.async_create_task(self._async_run(job))
        _LOGGER.debug(
            "Fade start: %s mode=%s duration=%.1fs curve=%s (%d frames)",
            spec.targets,
            spec.mode,
            spec.duration,
            spec.curve,
            len(frames),
        )
        return job

    def cancel(
        self, targets: list[str] | None = None, reason: str = "cancelled"
    ) -> int:
        """Cancel active fades (all, or those touching targets). Returns count."""
        count = 0
        for job in list(self._jobs):
            if job.cancel_reason is not None:
                continue
            if targets is not None and not set(job.spec.targets) & set(targets):
                continue
            self.cancel_job(job, reason)
            count += 1
        return count

    def cancel_job(self, job: FadeJob, reason: str) -> None:
        """Cancel a single fade job."""
        if job.cancel_reason is None:
            job.cancel_reason = reason
        if job.task is not None and not job.task.done():
            job.task.cancel()

    async def async_shutdown(self) -> None:
        """Cancel everything and wait for the tasks to finish."""
        self.cancel(reason="shutdown")
        tasks = [job.task for job in self._jobs if job.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._jobs.clear()

    async def _async_run(self, job: FadeJob) -> None:
        """Send the planned frames, honoring cancellation and holds."""
        spec = job.spec
        job._unsubscribe = async_track_state_change_event(
            self.hass, spec.targets, self._make_guard(job)
        )
        try:
            for frame in job.frames:
                await self._async_send(job, frame)
                job.frames_sent += 1
                if frame.interval > 0:
                    await self.sleep(frame.interval)
            if spec.hold > 0 and job.cancel_reason is None:
                await self.sleep(spec.hold)
        except asyncio.CancelledError:
            _LOGGER.debug("Fade cancelled on %s: %s", spec.targets, job.cancel_reason)
        finally:
            if job._unsubscribe is not None:
                job._unsubscribe()
                job._unsubscribe = None
            if job in self._jobs:
                self._jobs.remove(job)
            _LOGGER.debug(
                "Fade done: %s frames_sent=%d reason=%s",
                spec.targets,
                job.frames_sent,
                job.cancel_reason,
            )

    def _make_guard(self, job: FadeJob) -> Callable[[Event], None]:
        """Build the external-state-change listener for a running fade."""

        @callback
        def _handle(event: Event) -> None:
            entity: str = event.data["entity_id"]
            new_state = event.data.get("new_state")
            if (
                entity not in job.spec.targets
                or job.cancel_reason is not None
                or new_state is None
            ):
                return
            history = job._commanded.get(entity)
            if not history:
                return  # nothing sent yet for this entity
            if new_state.state == "off":
                # An off we commanded ourselves (fade_in start, pulse off-frame,
                # fade_out end) may echo back a frame or two late — only the
                # last two commands can explain it; a staler zero cannot.
                recent = history[-2:]
                if all(value > EXTERNAL_BRIGHTNESS_TOLERANCE for value in recent):
                    _LOGGER.debug("External off on %s during fade; aborting", entity)
                    self.cancel_job(job, "external_state_change")
                return
            if new_state.state == "on":
                brightness = new_state.attributes.get("brightness")
                if brightness is not None and not any(
                    abs(brightness - commanded) <= EXTERNAL_BRIGHTNESS_TOLERANCE
                    for commanded in history
                ):
                    _LOGGER.debug(
                        "External brightness change on %s "
                        "(commanded %s, got %d); aborting",
                        entity,
                        history,
                        brightness,
                    )
                    self.cancel_job(job, "external_state_change")

        return _handle

    async def _async_send(self, job: FadeJob, frame: FadeFrame) -> None:
        """Send one frame to all targets of the job."""
        targets = job.spec.targets
        brightness = 0 if frame.turn_off else frame.brightness
        # Remember the intent *before* awaiting the call: the entity's state
        # echo can land (and the external-change guard fire) while the service
        # call is still in flight — otherwise our own frame looks external.
        for target in targets:
            job._remember(target, brightness)
        if frame.turn_off:
            await async_turn_off(
                self.hass, targets, transition=job.spec.transition or None
            )
        else:
            await async_turn_on(
                self.hass,
                targets,
                brightness=frame.brightness,
                rgb_color=frame.rgb_color,
                transition=job.spec.transition or None,
            )
