"""Data models for Holiday Automation Controller."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time, timedelta
from typing import Any, Literal


@dataclass(slots=True)
class DateRule:
    """Represents a holiday date rule."""

    type: Literal["fixed", "nth_weekday", "span", "relative"] = "fixed"
    month: int | None = None
    day: int | None = None
    nth: int | None = None  # 1-5 (first, second...)
    weekday: int | None = None  # 0=Monday per ISO? or 0=Sun? We'll use ISO (Mon=0)
    from_month: int | None = None
    from_day: int | None = None
    to_month: int | None = None
    to_day: int | None = None
    offset_days: int | None = None
    name_template: str | None = None


@dataclass(slots=True)
class SolarTime:
    """A local day's astronomical event plus an elapsed-time offset."""

    event: Literal["sunrise", "sunset", "dawn", "dusk"]
    offset: timedelta = timedelta()


@dataclass(slots=True)
class ActiveWindow:
    """Active hours/time window for a holiday/routine."""

    start: time | SolarTime | None = None
    end: time | SolarTime | None = None
    weekdays: list[int] | None = None  # 0=Mon
    tz: str | None = None
    invalid: bool = False  # malformed imported restrictions must fail closed


@dataclass(slots=True)
class Palette:
    """A named color palette (global or referenced)."""

    id: str
    name: str
    colors: list[str] = field(default_factory=list)
    default: bool = False


@dataclass(slots=True)
class Holiday:
    """A holiday definition with date rules and behavior."""

    id: str
    name: str
    enabled: bool = True
    date_rule: DateRule | None = None
    active_window: ActiveWindow | None = None
    palette_id: str | None = None
    palette_colors: list[str] | None = None  # override
    scene: str | None = None
    priority: int = 0
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


ROUTINE_POLICIES = ("queue", "interrupt", "skip")


@dataclass(slots=True)
class Routine:
    """A named sequence of actions gated by conditions (PLAN §2/§3.2)."""

    id: str
    name: str = ""
    # Raw HA-native trigger config; subscribed by the integration itself.
    trigger: list[Any] = field(default_factory=list)
    # Parsed condition.Condition objects (implicit AND); see condition.py.
    conditions: list[Any] = field(default_factory=list)
    # Parsed actions.sequence.SequenceStep objects.
    steps: list[Any] = field(default_factory=list)
    policy: str = "interrupt"  # queue | interrupt | skip
    cooldown: float = 0.0  # minimum seconds between accepted invocations


@dataclass(slots=True)
class Season:
    """Ordered chain of holidays."""

    id: str
    name: str
    holidays: list[str] = field(default_factory=list)  # holiday IDs in order
    fallback_holiday_id: str | None = None
    enabled: bool = True


FADE_MODES = ("fade_in", "fade_out", "cycle", "pulse")
FADE_CURVES = (
    "linear",
    "ease_in",
    "ease_out",
    "ease_in_out",
    "accelerate",
    "decelerate",
)
# `mode: accelerate` is shorthand for fade_in with the accelerate curve,
# unless an explicit curve is given (README example uses both).
FADE_MODE_ALIASES: dict[str, tuple[str, str | None]] = {
    "accelerate": ("fade_in", "accelerate"),
}


@dataclass(slots=True)
class FadeSpec:
    """A fully-resolved fade request."""

    targets: list[str]
    mode: str = "fade_in"
    duration: float = 3.0
    curve: str = "linear"
    exponent: float = 3.0
    colors: list[str] = field(default_factory=list)  # raw stop values
    from_brightness: int | None = None
    to_brightness: int | None = None
    step_interval: float | None = None  # None → engine default
    transition: float = 0.0
    hold: float = 0.0
    cycles: int = 1
    pulse_period: float = 1.0
    rate_acceleration: float = 1.0  # per-cycle period multiplier (0.75 = speeding up)


@dataclass(slots=True)
class AudioAsset:
    """Uploaded audio asset metadata."""

    id: str
    name: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    duration_s: float | None = None
    default_volume: float = 0.8
    tags: list[str] = field(default_factory=list)
