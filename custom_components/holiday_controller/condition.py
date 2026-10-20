"""Shared condition evaluator for routines (PLAN §3.1, Phase 3).

Conditions are small single-key mappings in YAML:

    condition:
      - holiday: Halloween           # date-active + inside the holiday's own window
      - time_window: "17:00-22:00"   # explicit clock window (supports overnight)
      - weekdays: [fri, sat]
      - light_level: {entity: sensor.porch_lux, below: 25}
      - not:
          or:
            - {light_level: {entity: sensor.living_lux, below: 10}}

A list of conditions is an implicit AND; `and`/`or`/`not` groups compose.

Parsing happens once at load (invalid routines are skipped with a log);
evaluation is pure and synchronous so it can be unit-tested as a truth table.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .calendar import HolidayOccurrence, is_within_window
from .models import ActiveWindow, Holiday

CONDITION_KINDS = (
    "holiday",
    "time_window",
    "weekdays",
    "light_level",
    "and",
    "or",
    "not",
)

# Mon=0 .. Sun=6, matching datetime.weekday() and ActiveWindow.weekdays.
WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_FULL_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


@dataclass(slots=True)
class Condition:
    """A parsed condition: a kind plus its validated parameters."""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ConditionContext:
    """Everything needed to evaluate a condition list at a point in time."""

    hass: HomeAssistant
    now: datetime
    holidays: list[Holiday] = field(default_factory=list)
    occurrence: HolidayOccurrence | None = None
    force_holiday: bool = False


# ---------------------------------------------------------------------------
# Parsing (raises ValueError with a human-readable message)
# ---------------------------------------------------------------------------


def conditions_from_list(raw: Any) -> list[Condition]:
    """Parse a YAML `condition:` list into Condition objects (implicit AND)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"condition must be a list, got {type(raw).__name__}")
    return [condition_from_dict(item) for item in raw]


def condition_from_dict(raw: Any) -> Condition:
    """Parse a single condition mapping."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"condition must be a mapping, got {type(raw).__name__}")
    if len(raw) != 1:
        raise ValueError(
            f"condition must have exactly one key, got {sorted(str(k) for k in raw)}"
        )
    kind, value = next(iter(raw.items()))
    kind = str(kind)
    parser = _PARSERS.get(kind)
    if parser is None:
        raise ValueError(
            f"Unknown condition {kind!r}; expected one of: {', '.join(CONDITION_KINDS)}"
        )
    return parser(value)


def _parse_holiday(value: Any) -> Condition:
    """`holiday: Halloween` (name or id) or `holiday: true` (any holiday)."""
    if value is True or value is None:
        return Condition("holiday", {"name": None})
    if value is False:
        raise ValueError(
            "holiday condition cannot be false; use a 'not' group to invert"
        )
    if isinstance(value, str):
        name = value.strip().lower()
        if not name:
            raise ValueError("holiday condition needs a holiday name or id")
        return Condition("holiday", {"name": name})
    raise ValueError(
        f"holiday condition expects a holiday name/id or true, got {value!r}"
    )


def _parse_time_window(value: Any) -> Condition:
    """`time_window: "17:00-22:00"` or `{start: ..., end: ...}` (overnight ok)."""
    if isinstance(value, str):
        parts = value.split("-")
        if len(parts) != 2:
            raise ValueError(f'time_window expects "HH:MM-HH:MM", got {value!r}')
        start_raw, end_raw = parts[0].strip(), parts[1].strip()
    elif isinstance(value, Mapping):
        if "start" not in value or "end" not in value:
            raise ValueError("time_window mapping needs both 'start' and 'end'")
        start_raw, end_raw = value["start"], value["end"]
    else:
        raise ValueError(f'time_window expects "HH:MM-HH:MM", got {value!r}')

    start = dt_util.parse_time(str(start_raw)) if start_raw not in (None, "") else None
    end = dt_util.parse_time(str(end_raw)) if end_raw not in (None, "") else None
    if start is None:
        raise ValueError(
            f"Invalid time_window start {start_raw!r} (expected HH:MM; "
            "solar tokens are supported in holiday active_hours, not this condition)"
        )
    if end is None:
        raise ValueError(f"Invalid time_window end {end_raw!r} (expected HH:MM)")
    return Condition("time_window", {"window": ActiveWindow(start=start, end=end)})


def _parse_weekdays(value: Any) -> Condition:
    """`weekdays: [fri, sat]` — three-letter or full names, or 0-6 ints."""
    return Condition("weekdays", {"days": weekday_indices(value)})


def weekday_indices(value: Any) -> list[int]:
    """Parse weekday names/ints into sorted unique Mon=0 indices."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("weekdays expects a non-empty list, e.g. [fri, sat]")
    return sorted({_weekday_index(v) for v in value})


def _weekday_index(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Unknown weekday {value!r}; use mon..sun")
    if isinstance(value, int):
        if 0 <= value <= 6:
            return value
        raise ValueError(f"Unknown weekday {value!r}; use 0 (mon) .. 6 (sun)")
    if isinstance(value, str):
        name = value.strip().lower()
        if name in WEEKDAY_NAMES:
            return WEEKDAY_NAMES.index(name)
        if name in _FULL_WEEKDAYS:
            return _FULL_WEEKDAYS[name]
    raise ValueError(f"Unknown weekday {value!r}; use mon..sun")


def _parse_light_level(value: Any) -> Condition:
    """`light_level: {entity: sensor.x, below: 25}` (or `above`)."""
    if not isinstance(value, Mapping):
        raise ValueError(
            "light_level expects a mapping like {entity: sensor.x, below: 25}"
        )
    entity = value.get("entity")
    if not isinstance(entity, str) or not entity.strip():
        raise ValueError("light_level needs a non-empty 'entity'")
    below = value.get("below")
    above = value.get("above")
    if (below is None) == (above is None):
        raise ValueError("light_level needs exactly one of 'below' or 'above'")
    return Condition(
        "light_level",
        {
            "entity": entity.strip(),
            "below": _as_float(below, "below") if below is not None else None,
            "above": _as_float(above, "above") if above is not None else None,
        },
    )


def _as_float(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"light_level {label} must be a number, got {value!r}")
    try:
        return float(value)
    except (TypeError, ValueError) as err:
        raise ValueError(
            f"light_level {label} must be a number, got {value!r}"
        ) from err


def _parse_group(kind: str):
    """Build a parser for `and:`/`or:` (non-empty list of conditions)."""

    def parser(value: Any) -> Condition:
        if not isinstance(value, list) or not value:
            raise ValueError(f"'{kind}' condition expects a non-empty list")
        return Condition(
            kind, {"conditions": [condition_from_dict(item) for item in value]}
        )

    return parser


def _parse_not(value: Any) -> Condition:
    """`not: <condition>` or `not: [c1, c2]` (the list form is NOT(AND ...))."""
    if isinstance(value, Mapping):
        items = [value]
    elif isinstance(value, list) and value:
        items = value
    else:
        raise ValueError("'not' expects a condition or a non-empty list of conditions")
    return Condition("not", {"conditions": [condition_from_dict(i) for i in items]})


_PARSERS = {
    "holiday": _parse_holiday,
    "time_window": _parse_time_window,
    "weekdays": _parse_weekdays,
    "light_level": _parse_light_level,
    "and": _parse_group("and"),
    "or": _parse_group("or"),
    "not": _parse_not,
}


# ---------------------------------------------------------------------------
# Evaluation (pure; empty condition list = always true)
# ---------------------------------------------------------------------------


def evaluate(conditions: list[Condition], context: ConditionContext) -> bool:
    """Evaluate a parsed condition list as an implicit AND."""
    return all(evaluate_condition(cond, context) for cond in conditions)


def evaluate_condition(cond: Condition, context: ConditionContext) -> bool:
    """Evaluate a single condition."""
    kind = cond.kind
    if kind == "holiday":
        return _eval_holiday(cond.params, context)
    if kind == "time_window":
        return is_within_window(context.now, cond.params["window"])
    if kind == "weekdays":
        return context.now.weekday() in cond.params["days"]
    if kind == "light_level":
        return _eval_light_level(cond.params, context)
    if kind == "and":
        return all(evaluate_condition(c, context) for c in cond.params["conditions"])
    if kind == "or":
        return any(evaluate_condition(c, context) for c in cond.params["conditions"])
    if kind == "not":
        return not evaluate(cond.params["conditions"], context)
    raise ValueError(f"Unknown condition kind {kind!r}")  # pragma: no cover


def _eval_holiday(params: dict[str, Any], context: ConditionContext) -> bool:
    """The matched holiday must be date-active and inside its own window."""
    occ = context.occurrence
    if occ is None or not occ.is_active:
        return False
    name = params["name"]
    if name is not None and name not in (occ.name.lower(), occ.holiday_id.lower()):
        return False
    if context.force_holiday:
        return True
    # A holiday's active window (when configured) gates `holiday:` too:
    # a holiday with 17:00-22:00 is only "active" during those hours.
    holiday = next((h for h in context.holidays if h.id == occ.holiday_id), None)
    window = holiday.active_window if holiday else None
    return is_within_window(context.now, window, context.hass)


def _eval_light_level(params: dict[str, Any], context: ConditionContext) -> bool:
    """Numeric state comparison; unknown/unavailable/missing = false (safe)."""
    state = context.hass.states.get(params["entity"])
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return False
    try:
        value = float(state.state)
    except TypeError, ValueError:
        return False
    if params["below"] is not None:
        return value < params["below"]
    return value > params["above"]
