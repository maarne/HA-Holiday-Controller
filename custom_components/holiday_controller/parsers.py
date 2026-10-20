"""Parse stored/YAML dicts into models (holidays, routines, rules, windows).

The store is the single source of truth (the YAML import seeds it once), so
everything that lands there is parsed here — per item, with clear errors so a
single bad entry is skipped instead of breaking the whole coordinator refresh.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping
from datetime import date
from typing import Any

from .actions.sequence import OVERLAP_POLICIES, steps_from_list
from .condition import WEEKDAY_NAMES, conditions_from_list, weekday_indices
from .const import MAX_ROUTINE_COOLDOWN
from .models import ActiveWindow, DateRule, Holiday, Routine
from .windows import format_endpoint, has_solar, parse_window_bounds

_LOGGER = logging.getLogger(__name__)

DATE_RULE_TYPES = ("fixed", "nth_weekday", "span", "relative")
_NTH_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}

_FIXED_RE = re.compile(r"^(\d{1,2})-(\d{1,2})$")
_NTH_RE = re.compile(
    r"^(\d{1,2})\s+(first|second|third|fourth|fifth)"
    r"-(mon|tue|wed|thu|fri|sat|sun)$",
    re.IGNORECASE,
)


def slug(text: str) -> str:
    """Turn a name into a stable lowercase id (`Porch Scare` → `porch_scare`)."""
    return re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")


# ---------------------------------------------------------------------------
# Dates and windows
# ---------------------------------------------------------------------------


def date_rule_from_value(value: Any) -> DateRule:
    """Parse a YAML `date:` value: `"10-31"`, `"11 fourth-thu"` or a mapping."""
    if isinstance(value, Mapping):
        return _date_rule_from_dict(value)
    if isinstance(value, str):
        text = value.strip()
        if match := _FIXED_RE.match(text):
            month, day = int(match.group(1)), int(match.group(2))
            return _validated_date_rule(DateRule(type="fixed", month=month, day=day))
        if " to " in text.lower():
            raise ValueError(
                f"span date strings ({value!r}) are not supported yet; use "
                "date: {type: span, from_month: 12, from_day: 25, "
                "to_month: 1, to_day: 1}"
            )
        if match := _NTH_RE.match(text):
            return _validated_date_rule(
                DateRule(
                    type="nth_weekday",
                    month=int(match.group(1)),
                    nth=_NTH_WORDS[match.group(2).lower()],
                    weekday=("mon", "tue", "wed", "thu", "fri", "sat", "sun").index(
                        match.group(3).lower()
                    ),
                )
            )
        raise ValueError(
            f'Unsupported date string {value!r}; use "MM-DD" (10-31), '
            '"MONTH nth-weekday" (11 fourth-thu), or a mapping like '
            "date: {type: fixed, month: 10, day: 31}"
        )
    raise ValueError(f"date expects a string or mapping, got {value!r}")


def _date_rule_from_dict(raw: Mapping[str, Any]) -> DateRule:
    rule_type = str(raw.get("type", "fixed"))
    if rule_type not in DATE_RULE_TYPES:
        raise ValueError(
            f"Unknown date rule type {rule_type!r}; expected one of: "
            f"{', '.join(DATE_RULE_TYPES)}"
        )
    kwargs: dict[str, Any] = {}
    for key in (
        "month",
        "day",
        "nth",
        "from_month",
        "from_day",
        "to_month",
        "to_day",
        "offset_days",
    ):
        if raw.get(key) is not None:
            kwargs[key] = _as_int(raw[key], key)
    if raw.get("weekday") is not None:
        kwargs["weekday"] = weekday_indices([raw["weekday"]])[0]
    if raw.get("name_template") is not None:
        kwargs["name_template"] = str(raw["name_template"])
    return _validated_date_rule(DateRule(type=rule_type, **kwargs))


def _validated_date_rule(rule: DateRule) -> DateRule:
    """Check the fields each rule type needs."""
    if rule.type == "fixed" and (rule.month is None or rule.day is None):
        raise ValueError("fixed date rule needs 'month' and 'day'")
    if rule.type == "nth_weekday" and (rule.nth is None or rule.weekday is None):
        raise ValueError("nth_weekday date rule needs 'nth' and 'weekday'")
    if rule.type == "span" and (
        rule.from_month is None
        or rule.from_day is None
        or rule.to_month is None
        or rule.to_day is None
    ):
        raise ValueError(
            "span date rule needs 'from_month', 'from_day', 'to_month', 'to_day'"
        )
    if rule.type == "relative" and (rule.month is None or rule.day is None):
        raise ValueError("relative date rule needs 'month' and 'day'")
    try:
        if rule.type == "span":
            date(2001, rule.from_month, rule.from_day)
            date(2001, rule.to_month, rule.to_day)
        elif rule.type == "nth_weekday":
            date(2000, rule.month if rule.month is not None else 1, 1)
            if not 1 <= rule.nth <= 5:
                raise ValueError("nth must be between 1 and 5")
        else:
            date(2000, rule.month, rule.day)
        if rule.offset_days is not None and not -366 <= rule.offset_days <= 366:
            raise ValueError("offset_days must be between -366 and 366")
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(f"Invalid date rule: {err}") from err
    return rule


def _as_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number, got {value!r}")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("whole number required")
        return int(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(f"{label} must be a number, got {value!r}") from err


def window_from_values(active_hours: Any, weekdays: Any = None) -> ActiveWindow | None:
    """Build an ActiveWindow from `active_hours` (str/mapping) + `weekdays`.

    Supports clocks, solar tokens/offsets, and dark/dusk presets.
    """
    start = end = None
    if active_hours is not None:
        start, end = parse_window_bounds(active_hours)
    days = weekday_indices(weekdays) if weekdays is not None else None
    if start is None and end is None and days is None:
        return None
    return ActiveWindow(start=start, end=end, weekdays=days)


# ---------------------------------------------------------------------------
# Holidays and routines
# ---------------------------------------------------------------------------


def holiday_from_dict(raw: Any) -> Holiday:
    """Parse one stored/YAML holiday."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"holiday must be a mapping, got {type(raw).__name__}")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("holiday needs a non-empty 'name'")
    name = name.strip()

    holiday_id = raw.get("id")
    if holiday_id is None:
        holiday_id = slug(name)
    if not isinstance(holiday_id, str) or not holiday_id.strip():
        raise ValueError("holiday 'id' must be a non-empty string")
    holiday_id = holiday_id.strip()

    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"holiday 'enabled' must be true/false, got {enabled!r}")

    date_rule = None
    if raw.get("date") is not None:
        date_rule = date_rule_from_value(raw["date"])
    else:
        _LOGGER.warning(
            "Holiday %r has no 'date' rule and will never be active", holiday_id
        )

    window: ActiveWindow | None = None
    try:
        if raw.get("active_window") is not None:
            window = window_from_values(raw["active_window"], raw.get("weekdays"))
        elif raw.get("active_hours") is not None or raw.get("weekdays") is not None:
            window = window_from_values(raw.get("active_hours"), raw.get("weekdays"))
    except ValueError as err:
        _LOGGER.warning(
            "Holiday %r: invalid active window (closed): %s", holiday_id, err
        )
        window = ActiveWindow(invalid=True)

    scene = raw.get("scene")
    if scene is not None and not isinstance(scene, str):
        raise ValueError(f"holiday 'scene' must be an entity id string, got {scene!r}")

    palette = raw.get("palette")
    if palette is not None and not isinstance(palette, (str, list)):
        raise ValueError("holiday palette must be an id or a list of colors")
    if isinstance(palette, list):
        from .actions.lights import parse_color

        for color in palette:
            parse_color(color)
    return Holiday(
        id=holiday_id,
        name=name,
        enabled=enabled,
        date_rule=date_rule,
        active_window=window,
        palette_id=palette if isinstance(palette, str) else None,
        palette_colors=list(palette) if isinstance(palette, list) else None,
        scene=scene,
    )


def routine_from_dict(raw: Any) -> Routine:
    """Parse one stored/YAML routine."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"routine must be a mapping, got {type(raw).__name__}")
    name = raw.get("name")
    routine_id = raw.get("id")
    if routine_id is None and isinstance(name, str) and name.strip():
        routine_id = slug(name)
    if not isinstance(routine_id, str) or not routine_id.strip():
        raise ValueError("routine needs an 'id' (or a 'name' to derive one from)")
    routine_id = routine_id.strip()

    conditions = conditions_from_list(
        raw.get("condition")
        if raw.get("condition") is not None
        else raw.get("conditions")
    )

    actions = raw.get("actions") if raw.get("actions") is not None else raw.get("steps")
    if actions is None:
        actions = []
    if not isinstance(actions, list):
        raise ValueError(f"routine {routine_id!r}: 'actions' must be a list")
    steps = steps_from_list(actions)

    trigger = (
        raw.get("trigger") if raw.get("trigger") is not None else raw.get("triggers")
    )
    if trigger is None:
        trigger = []
    if not isinstance(trigger, list):
        raise ValueError(f"routine {routine_id!r}: 'trigger' must be a list")

    policy = raw.get("policy", "interrupt")
    if policy not in OVERLAP_POLICIES:
        raise ValueError(
            f"routine {routine_id!r}: unknown policy {policy!r}; expected one of: "
            f"{', '.join(OVERLAP_POLICIES)}"
        )

    raw_cooldown = raw.get("cooldown", 0)
    try:
        if isinstance(raw_cooldown, bool):
            raise ValueError("not a boolean")
        cooldown = float(raw_cooldown)
        if not math.isfinite(cooldown) or not 0 <= cooldown <= MAX_ROUTINE_COOLDOWN:
            raise ValueError("out of range")
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(
            f"routine {routine_id!r}: 'cooldown' must be seconds between 0 and "
            f"{MAX_ROUTINE_COOLDOWN}"
        ) from err

    return Routine(
        id=routine_id,
        name=(
            str(name).strip() if isinstance(name, str) and name.strip() else routine_id
        ),
        trigger=list(trigger),
        conditions=conditions,
        steps=steps,
        policy=policy,
        cooldown=cooldown,
    )


def stored_routine_id(item: Any) -> str | None:
    """Best-effort id for a raw stored routine, without full validation.

    Mirrors ``routine_from_dict``'s rule (explicit ``id`` wins, else a slug of
    ``name``) so editor saves can replace an existing entry even when another
    stored routine in the list is malformed.
    """
    if not isinstance(item, Mapping):
        return None
    routine_id = item.get("id")
    if isinstance(routine_id, str) and routine_id.strip():
        return routine_id.strip()
    name = item.get("name")
    if isinstance(name, str) and name.strip():
        return slug(name)
    return None


def canonical_routine(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a routine and return its canonical persisted form.

    The raw trigger/condition/action mappings are kept (so the visual editor
    round-trips every field, including ones it does not surface) while the
    accepted aliases (``triggers``/``conditions``/``steps``) are normalized to
    the canonical keys the parser reads.
    """
    routine = routine_from_dict(raw)
    from .validation import validate_steps

    validate_steps(routine.steps)

    condition = raw.get("condition")
    if condition is None:
        condition = raw.get("conditions")
    if condition is None:
        condition = []

    actions = raw.get("actions")
    if actions is None:
        actions = raw.get("steps")
    if actions is None:
        actions = []

    return {
        "id": routine.id,
        "name": routine.name,
        "trigger": list(routine.trigger),
        "condition": list(condition),
        "actions": list(actions),
        "policy": routine.policy,
        "cooldown": routine.cooldown,
    }


def stored_holiday_id(item: Any) -> str | None:
    """Best-effort id for a raw stored holiday, without full validation.

    Mirrors ``holiday_from_dict``'s rule (explicit ``id`` wins, else a slug of
    ``name``) so an editor save can replace an existing entry even when another
    stored holiday in the list is malformed.
    """
    if not isinstance(item, Mapping):
        return None
    holiday_id = item.get("id")
    if isinstance(holiday_id, str) and holiday_id.strip():
        return holiday_id.strip()
    name = item.get("name")
    if isinstance(name, str) and name.strip():
        return slug(name)
    return None


def date_rule_to_dict(rule: DateRule) -> dict[str, Any]:
    """Serialize a date rule into the canonical mapping form readers accept.

    Keeps the store and the visual editor on one shape regardless of how the
    input was spelled (`"10-31"` or a mapping); ``weekday`` is written as the
    three-letter name the editor shows, which ``weekday_indices`` reads back.
    """
    if rule.type == "nth_weekday":
        return {
            "type": "nth_weekday",
            "month": rule.month if rule.month is not None else 1,
            "nth": rule.nth,
            "weekday": WEEKDAY_NAMES[rule.weekday or 0],
        }
    if rule.type == "span":
        return {
            "type": "span",
            "from_month": rule.from_month,
            "from_day": rule.from_day,
            "to_month": rule.to_month,
            "to_day": rule.to_day,
        }
    if rule.type == "relative":
        payload: dict[str, Any] = {
            "type": "relative",
            "month": rule.month,
            "day": rule.day,
        }
        if rule.offset_days is not None:
            payload["offset_days"] = rule.offset_days
        if rule.name_template is not None:
            payload["name_template"] = rule.name_template
        return payload
    return {"type": "fixed", "month": rule.month, "day": rule.day}


def canonical_holiday(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a holiday and return its canonical persisted form.

    The date rule and active window are written back in canonical form so the
    store (and the visual editor) always see one shape, however the input
    spelled them. Unlike :func:`holiday_from_dict` — which only warns — a bad
    or missing window/date is an error here: silently storing an entry that can
    never activate would strand the caller who just asked to save it.
    """
    if not isinstance(raw, Mapping):
        raise ValueError("holiday must be a mapping")
    # Imported definitions remain tolerant; interactive saves must fail closed.
    if raw.get("date") is None:
        raise ValueError('holiday needs a date rule (e.g. "10-31")')
    if isinstance(raw["date"], Mapping):
        for key, value in raw["date"].items():
            if (
                key
                in (
                    "month",
                    "day",
                    "nth",
                    "from_month",
                    "from_day",
                    "to_month",
                    "to_day",
                    "offset_days",
                )
                and isinstance(value, float)
                and not value.is_integer()
            ):
                raise ValueError(f"{key} must be a whole number")
    rule = date_rule_from_value(raw["date"])
    try:
        if rule.type == "span":
            # Span endpoints are constructed directly for every year (unlike
            # fixed dates, which the calendar clamps for leap years).
            date(2001, rule.from_month, rule.from_day)
            date(2001, rule.to_month, rule.to_day)
        elif rule.type == "nth_weekday":
            date(2000, rule.month if rule.month is not None else 1, 1)
            if not 1 <= rule.nth <= 5:
                raise ValueError("nth must be between 1 and 5")
        else:
            date(2000, rule.month, rule.day)
        if rule.offset_days is not None and not -366 <= rule.offset_days <= 366:
            raise ValueError("offset_days must be between -366 and 366")
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(f"Invalid date rule: {err}") from err
    if raw.get("active_window") is not None:
        window = window_from_values(raw["active_window"], raw.get("weekdays"))
    elif raw.get("active_hours") is not None or raw.get("weekdays") is not None:
        window = window_from_values(raw.get("active_hours"), raw.get("weekdays"))
    else:
        window = None

    holiday = holiday_from_dict(raw)
    if not holiday.id:
        raise ValueError(
            "holiday needs a non-empty id (or a name with letters/numbers)"
        )

    canonical: dict[str, Any] = {
        **dict(raw),
        "id": holiday.id,
        "name": holiday.name,
        "enabled": holiday.enabled,
        "date": {
            **(dict(raw["date"]) if isinstance(raw["date"], Mapping) else {}),
            **date_rule_to_dict(rule),
        },
    }
    canonical.pop("active_window", None)
    canonical.pop("active_hours", None)
    canonical.pop("weekdays", None)
    if window is not None:
        if window.start is not None and window.end is not None:
            if has_solar(window):
                canonical["active_hours"] = {
                    "start": format_endpoint(window.start),
                    "end": format_endpoint(window.end),
                }
            else:
                canonical["active_hours"] = (
                    f"{format_endpoint(window.start)}-{format_endpoint(window.end)}"
                )
        if window.weekdays:
            canonical["weekdays"] = [WEEKDAY_NAMES[day] for day in window.weekdays]
    if holiday.palette_id is not None:
        canonical["palette"] = holiday.palette_id
    elif holiday.palette_colors:
        canonical["palette"] = list(holiday.palette_colors)
    if holiday.scene is not None:
        canonical["scene"] = holiday.scene
    return canonical


# ---------------------------------------------------------------------------
# Whole store
# ---------------------------------------------------------------------------


def parse_stored(
    stored: Mapping[str, Any],
) -> tuple[list[Holiday], list[Routine], list[str]]:
    """Parse stored holidays and routines; return (items, errors).

    Errors are human-readable strings for the coordinator to log; invalid
    items are skipped so one typo cannot break the integration.
    """
    holidays: list[Holiday] = []
    routines: list[Routine] = []
    errors: list[str] = []

    seen_holidays: set[str] = set()
    raw_holidays = stored.get("holidays") or []
    if not isinstance(raw_holidays, list):
        errors.append("holidays must be a list")
        raw_holidays = []
    for index, item in enumerate(raw_holidays):
        try:
            holiday = holiday_from_dict(item)
        except (TypeError, ValueError, OverflowError) as err:
            errors.append(f"holidays[{index}]: {err}")
            continue
        if holiday.id.lower() in seen_holidays:
            errors.append(f"holidays[{index}]: duplicate holiday id {holiday.id!r}")
            continue
        seen_holidays.add(holiday.id.lower())
        holidays.append(holiday)

    seen_routines: set[str] = set()
    raw_routines = stored.get("routines") or []
    if not isinstance(raw_routines, list):
        errors.append("routines must be a list")
        raw_routines = []
    for index, item in enumerate(raw_routines):
        try:
            routine = routine_from_dict(item)
        except (TypeError, ValueError, OverflowError) as err:
            errors.append(f"routines[{index}]: {err}")
            continue
        if routine.id.lower() in seen_routines:
            errors.append(f"routines[{index}]: duplicate routine id {routine.id!r}")
            continue
        seen_routines.add(routine.id.lower())
        routines.append(routine)

    return holidays, routines, errors
