"""Light helpers: color parsing and light service calls."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from ..authorization import ACTION_CONTEXT

RGBColor = tuple[int, int, int]

# A practical palette of named colors (holiday sets included).
NAMED_COLORS: dict[str, RGBColor] = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "orange": (255, 128, 0),
    "purple": (128, 0, 255),
    "magenta": (255, 0, 255),
    "cyan": (0, 255, 255),
    "pink": (255, 105, 180),
    "gold": (255, 215, 0),
    "silver": (192, 192, 192),
    "lime": (191, 255, 0),
    "teal": (0, 128, 128),
    "indigo": (75, 0, 130),
    "brown": (139, 69, 19),
    "ghostwhite": (248, 248, 255),
}

# Colors used when a caller passes "#rgb" short form or "#rrggbb".
_HEX_DIGITS = "0123456789abcdef"


def parse_color(value: Any) -> RGBColor:
    """Parse a color from a name, hex string, or [r, g, b] list."""
    if isinstance(value, (list, tuple)) and len(value) == 3:
        channels = [int(c) for c in value]
        if all(0 <= c <= 255 for c in channels):
            return (channels[0], channels[1], channels[2])
        raise ValueError(f"RGB channels out of range: {value!r}")

    if isinstance(value, str):
        text = value.strip().lower()
        if text in NAMED_COLORS:
            return NAMED_COLORS[text]
        if text.startswith("#"):
            hexpart = text[1:]
            if len(hexpart) == 3:
                hexpart = "".join(ch * 2 for ch in hexpart)
            if len(hexpart) == 6 and all(c in _HEX_DIGITS for c in hexpart):
                return (
                    int(hexpart[0:2], 16),
                    int(hexpart[2:4], 16),
                    int(hexpart[4:6], 16),
                )
        raise ValueError(f"Unknown color: {value!r}")

    raise ValueError(f"Unsupported color value: {value!r}")


def interpolate_colors(stops: list[RGBColor], progress: float) -> RGBColor:
    """Interpolate through color stops at progress (0..1), linear RGB."""
    if not stops:
        raise ValueError("No color stops provided")
    if len(stops) == 1:
        return stops[0]

    pos = min(max(progress, 0.0), 1.0) * (len(stops) - 1)
    index = int(pos)
    if index >= len(stops) - 1:
        return stops[-1]
    frac = pos - index
    low, high = stops[index], stops[index + 1]
    return tuple(round(low[ch] + (high[ch] - low[ch]) * frac) for ch in range(3))  # type: ignore[return-value]


def interpolate_brightness(start: int, end: int, progress: float) -> int:
    """Lerp brightness (0-255) at progress (0..1)."""
    pos = min(max(progress, 0.0), 1.0)
    return round(start + (end - start) * pos)


async def async_turn_on(
    hass: HomeAssistant,
    entity_ids: list[str],
    *,
    brightness: int | None = None,
    rgb_color: RGBColor | None = None,
    transition: float | None = None,
) -> None:
    """Call light.turn_on with the given parameters."""
    data: dict[str, Any] = {"entity_id": entity_ids}
    if brightness is not None:
        data["brightness"] = brightness
    if rgb_color is not None:
        data["rgb_color"] = rgb_color
    if transition is not None:
        data["transition"] = transition
    await hass.services.async_call(
        "light", "turn_on", data, blocking=True, context=ACTION_CONTEXT.get()
    )


async def async_turn_off(
    hass: HomeAssistant,
    entity_ids: list[str],
    *,
    transition: float | None = None,
) -> None:
    """Call light.turn_off with the given parameters."""
    data: dict[str, Any] = {"entity_id": entity_ids}
    if transition is not None:
        data["transition"] = transition
    await hass.services.async_call(
        "light", "turn_off", data, blocking=True, context=ACTION_CONTEXT.get()
    )
