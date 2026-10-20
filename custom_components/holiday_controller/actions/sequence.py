"""Sequence runner: ordered steps, cancellation, and overlap policies."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from ..const import SIGNAL_ROUTINES_UPDATED
from .fades import FadeEngine, FadeJob
from .fades import spec_from_dict as fade_spec_from_dict
from .lights import async_turn_off, async_turn_on, parse_color
from .sound import SoundPlayer
from .sound import spec_from_dict as sound_spec_from_dict

if TYPE_CHECKING:
    from ..statistics import RoutineRun

_LOGGER = logging.getLogger(__name__)

OVERLAP_POLICIES = ("queue", "interrupt", "skip")
STEP_KINDS = ("delay", "fade", "play_sound", "turn_on", "turn_off", "stop_sound")

SleepFn = Callable[[float], Any]


@dataclass(slots=True)
class SequenceStep:
    """One step in a sequence: a kind plus its parameters."""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)


def steps_from_list(raw_steps: list[Any]) -> list[SequenceStep]:
    """Parse README-style single-key step dicts into SequenceSteps."""
    from ..validation import MAX_STEPS

    if len(raw_steps) > MAX_STEPS:
        raise ValueError(f"Use at most {MAX_STEPS} action steps")
    steps: list[SequenceStep] = []
    for raw in raw_steps:
        if not isinstance(raw, dict) or len(raw) != 1:
            raise ValueError(f"Each step must be a single mapping, got {raw!r}")
        kind, params = next(iter(raw.items()))
        if kind not in STEP_KINDS:
            raise ValueError(f"Unknown step kind: {kind!r}")
        if not isinstance(params, dict):
            params = {"value": params}  # e.g. `delay: 8`
        steps.append(SequenceStep(kind=kind, params=params))
    return steps


@dataclass(slots=True)
class SequenceJob:
    """Handle for a running (or pending) sequence."""

    key: str
    steps: list[SequenceStep]
    policy: str = "interrupt"
    targets: set[str] = field(default_factory=set)
    task: asyncio.Task | None = None
    status: str = "pending"  # pending|running|done|cancelled|skipped|failed
    cancel_reason: str | None = None
    error: str | None = None
    error_type: str | None = None
    fade_jobs: list[FadeJob] = field(default_factory=list)
    routine_run: RoutineRun | None = None
    finalized: bool = False
    queued: bool = False
    action_revision: str | None = None
    step_index: int | None = None
    completed_steps: int = 0
    step_started: float | None = None


class SequenceRunner:
    """Runs action sequences as cancellable tasks with overlap policies."""

    def __init__(
        self,
        hass: HomeAssistant,
        fades: FadeEngine,
        sound: SoundPlayer,
        sleep_fn: SleepFn | None = None,
    ) -> None:
        """Initialize the runner."""
        self.hass = hass
        self.fades = fades
        self.sound = sound
        self.sleep: SleepFn = sleep_fn or asyncio.sleep
        self._jobs: list[SequenceJob] = []

    @property
    def jobs(self) -> tuple[SequenceJob, ...]:
        """All live (pending/running) sequence jobs."""
        return tuple(job for job in self._jobs if job.status in ("pending", "running"))

    def start(
        self,
        key: str,
        steps: list[SequenceStep],
        *,
        policy: str = "interrupt",
        routine_run: RoutineRun | None = None,
        action_revision: str | None = None,
    ) -> SequenceJob | None:
        """Start a sequence honoring the overlap policy.

        Returns the job, or None when the start was skipped due to overlap.
        """
        if policy not in OVERLAP_POLICIES:
            raise ValueError(f"Unknown overlap policy: {policy!r}")
        from ..validation import validate_steps

        # The standalone runner must use the same targets for conflict checks
        # and dispatch as the service/runtime preflight paths.
        steps = validate_steps(
            steps, resolved=True, default_interval=self.fades.default_interval
        )
        targets = _collect_targets(steps)
        conflicts = [
            job
            for job in self._jobs
            if job.status in ("pending", "running") and job.targets & targets
        ]

        if policy == "skip" and conflicts:
            _LOGGER.info(
                "Skipping sequence %s: overlaps %s",
                key,
                [job.key for job in conflicts],
            )
            return None
        if policy == "interrupt":
            for job in conflicts:
                _LOGGER.debug("Interrupting sequence %s for %s", job.key, key)
                self._cancel(job, "interrupted")
        elif policy == "queue" and conflicts:
            _LOGGER.debug(
                "Queueing sequence %s behind %s", key, [job.key for job in conflicts]
            )

        job = SequenceJob(
            key=key,
            steps=steps,
            policy=policy,
            targets=targets,
            routine_run=routine_run,
            queued=policy == "queue" and bool(conflicts),
            action_revision=action_revision,
        )
        self._jobs.append(job)
        async_dispatcher_send(self.hass, SIGNAL_ROUTINES_UPDATED)
        job.task = self.hass.async_create_task(
            self._async_run(job, conflicts if policy == "queue" else ()),
            eager_start=False,
        )
        job.task.add_done_callback(lambda task: self._task_done(job, task))
        return job

    def _task_done(self, job: SequenceJob, task: asyncio.Task) -> None:
        """Cancellation before coroutine entry still has exactly one terminal event."""
        if task.cancelled() and not job.finalized:
            job.status = "cancelled"
            job.cancel_reason = job.cancel_reason or "cancelled"
        self._finish_job(job)

    def _finish_job(self, job: SequenceJob) -> None:
        if job.finalized:
            return
        job.finalized = True
        if job in self._jobs:
            self._jobs.remove(job)
        if job.routine_run is not None:
            job.routine_run.finished(job.status, job.cancel_reason, job.error_type)
        async_dispatcher_send(self.hass, SIGNAL_ROUTINES_UPDATED)

    def cancel(
        self, targets: list[str] | None = None, reason: str = "cancelled"
    ) -> int:
        """Cancel live sequences (all, or those touching targets). Returns count."""
        count = 0
        for job in list(self._jobs):
            if job.status not in ("pending", "running"):
                continue
            if targets is not None and not job.targets & set(targets):
                continue
            self._cancel(job, reason)
            count += 1
        return count

    def _cancel(self, job: SequenceJob, reason: str) -> None:
        if job.cancel_reason is None:
            job.cancel_reason = reason
        for fade_job in job.fade_jobs:
            self.fades.cancel_job(fade_job, reason)
        if job.task is not None and not job.task.done():
            job.task.cancel()
        async_dispatcher_send(self.hass, SIGNAL_ROUTINES_UPDATED)

    async def async_shutdown(self) -> None:
        """Cancel everything and wait for the tasks to finish."""
        self.cancel(reason="shutdown")
        tasks = [job.task for job in self._jobs if job.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._jobs.clear()

    async def _async_run(
        self, job: SequenceJob, behind: tuple[SequenceJob, ...] = ()
    ) -> None:
        """Execute the steps; cancellable at any point."""
        try:
            for other in behind:
                if other.task is None:
                    continue
                try:
                    # Cancelling a queued job must not cancel its predecessor.
                    await asyncio.shield(other.task)
                except asyncio.CancelledError:
                    if (
                        job.cancel_reason is not None
                        or asyncio.current_task().cancelling()
                    ):
                        raise  # we were cancelled ourselves
                    # The predecessor died (interrupted/failed); proceed anyway.
            if job.cancel_reason is not None:
                raise asyncio.CancelledError()
            job.status = "running"
            if job.routine_run is not None:
                job.routine_run.started()
            _LOGGER.debug("Sequence %s running (%d steps)", job.key, len(job.steps))
            for index, step in enumerate(job.steps):
                job.step_index = index
                job.step_started = monotonic()
                await self._async_run_step(job, step)
                if job.cancel_reason is not None or asyncio.current_task().cancelling():
                    raise asyncio.CancelledError()
                job.completed_steps = index + 1
            job.status = "done"
            _LOGGER.debug("Sequence %s done", job.key)
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.cancel_reason = job.cancel_reason or "cancelled"
            _LOGGER.debug("Sequence %s cancelled: %s", job.key, job.cancel_reason)
        except Exception as err:  # noqa: BLE001 - jobs must not leak exceptions
            job.status = "failed"
            job.error = str(err)
            job.error_type = type(err).__name__
            _LOGGER.exception("Sequence %s failed: %s", job.key, err)
        finally:
            self._finish_job(job)

    async def _async_run_step(self, job: SequenceJob, step: SequenceStep) -> None:
        """Run one step; raises CancelledError when the job was cancelled."""
        if job.cancel_reason is not None:
            raise asyncio.CancelledError()
        _LOGGER.debug("Sequence %s step: %s %s", job.key, step.kind, step.params)
        if step.kind == "delay":
            await self.sleep(float(step.params.get("value", 0)))
        elif step.kind == "fade":
            spec = fade_spec_from_dict(step.params)
            fade_job = self.fades.start(spec)
            job.fade_jobs.append(fade_job)
            try:
                if fade_job.task is not None:
                    await fade_job.task
            except asyncio.CancelledError:
                if job.cancel_reason is None and fade_job.cancel_reason is not None:
                    # The fade died (superseded/external change); take its reason.
                    job.cancel_reason = fade_job.cancel_reason
                raise
            if fade_job.cancel_reason is not None and job.cancel_reason is None:
                # The fade aborted on its own — stop the rest of the sequence.
                job.cancel_reason = fade_job.cancel_reason
                raise asyncio.CancelledError()
        elif step.kind == "play_sound":
            sound_spec = sound_spec_from_dict(step.params)
            await self.sound.async_play(
                sound_spec.players,
                sound_spec.asset,
                volume=sound_spec.volume,
                stop_others=sound_spec.stop_others,
                await_playback=sound_spec.await_playback,
                content_type=sound_spec.content_type,
            )
        elif step.kind == "turn_on":
            targets = _targets_from(step.params)
            await async_turn_on(
                self.hass,
                targets,
                brightness=step.params.get("brightness"),
                rgb_color=parse_color(step.params["color"])
                if step.params.get("color")
                else None,
                transition=step.params.get("transition"),
            )
        elif step.kind == "turn_off":
            targets = _targets_from(step.params)
            await async_turn_off(
                self.hass, targets, transition=step.params.get("transition")
            )
        elif step.kind == "stop_sound":
            players = _targets_from(step.params)
            await self.sound.async_stop(players)


def _targets_from(params: dict[str, Any]) -> list[str]:
    """Extract the entity list from step params."""
    targets = (
        params.get("entity_id") or params.get("targets") or params.get("players") or []
    )
    if isinstance(targets, str):
        targets = [targets]
    return list(targets)


def _collect_targets(steps: list[SequenceStep]) -> set[str]:
    """Collect all light/media targets touched by the steps (overlap checks)."""
    targets: set[str] = set()
    for step in steps:
        if step.kind in ("fade", "turn_on", "turn_off", "play_sound", "stop_sound"):
            if step.kind == "fade":
                raw = step.params.get("entity_id") or step.params.get("targets") or []
            else:
                raw = (
                    step.params.get("entity_id")
                    or step.params.get("players")
                    or step.params.get("targets")
                    or []
                )
            if isinstance(raw, str):
                raw = [raw]
            targets.update(raw)
    return targets
