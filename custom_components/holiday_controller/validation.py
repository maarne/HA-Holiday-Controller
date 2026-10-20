"""Shared bounded action validation, without device calls or frame allocation."""

import math
import re
from copy import deepcopy

MAX_FRAMES = 72001
MAX_STEPS = 256


def finite(value, label, minimum, maximum, *, integer=False):
    """Reject booleans/non-finite values before comparisons and allocations."""
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ValueError
        if integer and not number.is_integer():
            raise ValueError
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(
            f"{label} must be a finite {'whole ' if integer else ''}number "
            f"between {minimum} and {maximum}"
        ) from err
    return int(number) if integer else number


def targets(value, domain, *, required=True):
    """Normalize entity aliases, never accepting arbitrary iterables or domains."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or (required and not value):
        raise ValueError(f"Choose {domain} target entities")
    if any(
        not isinstance(v, str) or not re.fullmatch(rf"{domain}\.[a-z0-9_]+", v)
        for v in value
    ):
        raise ValueError(f"Targets must be {domain} entity IDs")
    return list(dict.fromkeys(value))


def validate_steps(steps, *, resolved=False, default_interval=0.2):
    """Validate every step before any earlier step can produce side effects."""
    from .actions.fades import spec_from_dict as fade_spec
    from .actions.lights import parse_color
    from .actions.sequence import SequenceStep
    from .actions.sound import spec_from_dict as sound_spec

    if len(steps) > MAX_STEPS:
        raise ValueError(f"Use at most {MAX_STEPS} action steps")
    result = []
    budget = 0
    for step in steps:
        params = deepcopy(step.params)
        kind = step.kind
        if kind == "delay":
            params["value"] = finite(params.get("value", 0), "Delay", 0, 86400)
        else:
            domain = "media_player" if kind in ("play_sound", "stop_sound") else "light"
            raw = (
                params.get("entity_id")
                or params.get("targets")
                or params.get("players")
                or []
            )
            params["entity_id"] = targets(
                raw, domain, required=kind != "play_sound" or resolved
            )
            for alias in ("targets", "players"):
                params.pop(alias, None)
            if kind == "fade":
                spec = fade_spec(params)
                interval = max(spec.step_interval or default_interval, 0.05)
                budget += (
                    2000
                    if spec.mode == "pulse"
                    else max(1, math.floor(spec.duration / interval + 1e-9)) + 1
                )
            elif kind == "play_sound":
                if params.get("volume") is not None:
                    params["volume"] = finite(params["volume"], "Volume", 0, 1)
                for key in ("await", "await_playback", "stop_others"):
                    if key in params and not isinstance(params[key], bool):
                        raise ValueError(f"{key} must be a boolean")
                sound_spec(
                    {
                        **params,
                        "entity_id": params["entity_id"]
                        or ["media_player.validation_only"],
                    }
                )
            elif kind in ("turn_on", "turn_off"):
                if "brightness" in params:
                    params["brightness"] = finite(
                        params["brightness"], "Brightness", 0, 255, integer=True
                    )
                if "transition" in params:
                    params["transition"] = finite(
                        params["transition"], "Transition", 0, 300
                    )
                if "color" in params:
                    parse_color(params["color"])
        result.append(SequenceStep(kind, params))
    if budget > MAX_FRAMES:
        raise ValueError(f"Sequence exceeds the {MAX_FRAMES} frame budget")
    return result
