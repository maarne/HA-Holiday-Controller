"""Data models for Holiday Automation Controller."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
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
class ActiveWindow:
    """Active hours/time window for a holiday/routine."""

    start: time | None = None
    end: time | None = None
    weekdays: list[int] | None = None  # 0=Mon
    tz: str | None = None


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


@dataclass(slots=True)
class Season:
    """Ordered chain of holidays."""

    id: str
    name: str
    holidays: list[str] = field(default_factory=list)  # holiday IDs in order
    fallback_holiday_id: str | None = None
    enabled: bool = True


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
