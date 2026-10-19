"""Tests for light helpers: color parsing and interpolation."""

from __future__ import annotations

import pytest

from custom_components.holiday_controller.actions.lights import (
    async_turn_off,
    async_turn_on,
    interpolate_brightness,
    interpolate_colors,
    parse_color,
)


def test_parse_named_color() -> None:
    """Named colors resolve case-insensitively."""
    assert parse_color("orange") == (255, 128, 0)
    assert parse_color("  PURPLE ") == (128, 0, 255)


def test_parse_hex_colors() -> None:
    """Full and short hex forms parse."""
    assert parse_color("#ff8800") == (255, 136, 0)
    assert parse_color("#F80") == (255, 136, 0)


def test_parse_rgb_list() -> None:
    """RGB lists and tuples parse."""
    assert parse_color([10, 20, 30]) == (10, 20, 30)
    assert parse_color((255, 255, 255)) == (255, 255, 255)


def test_parse_color_errors() -> None:
    """Bad inputs raise ValueError."""
    with pytest.raises(ValueError, match="Unknown color"):
        parse_color("notacolor")
    with pytest.raises(ValueError, match="out of range"):
        parse_color([256, 0, 0])
    with pytest.raises(ValueError, match="Unsupported"):
        parse_color(42)


def test_interpolate_two_colors() -> None:
    """Two-stop interpolation hits the midpoint exactly."""
    red, blue = (255, 0, 0), (0, 0, 255)
    assert interpolate_colors([red, blue], 0.0) == red
    assert interpolate_colors([red, blue], 0.5) == (128, 0, 128)
    assert interpolate_colors([red, blue], 1.0) == blue


def test_interpolate_three_colors() -> None:
    """Three stops: quarter point sits between stop 0 and 1."""
    stops = [(0, 0, 0), (100, 0, 0), (100, 100, 0)]
    assert interpolate_colors(stops, 0.25) == (50, 0, 0)
    assert interpolate_colors(stops, 0.75) == (100, 50, 0)


def test_interpolate_single_stop_is_constant() -> None:
    """A single stop returns that color at any progress."""
    assert interpolate_colors([(7, 8, 9)], 0.5) == (7, 8, 9)


def test_interpolate_clamps_progress() -> None:
    """Progress outside 0..1 is clamped to the endpoints."""
    stops = [(0, 0, 0), (10, 10, 10)]
    assert interpolate_colors(stops, -0.5) == (0, 0, 0)
    assert interpolate_colors(stops, 1.5) == (10, 10, 10)


def test_interpolate_empty_stops_raises() -> None:
    """No stops is an error."""
    with pytest.raises(ValueError, match="stops"):
        interpolate_colors([], 0.5)


def test_interpolate_brightness() -> None:
    """Brightness lerp works and clamps."""
    assert interpolate_brightness(0, 255, 0.0) == 0
    assert interpolate_brightness(0, 255, 1.0) == 255
    assert interpolate_brightness(100, 200, 0.5) == 150
    assert interpolate_brightness(0, 255, 2.0) == 255  # clamped


async def test_async_turn_on_sends_params(hass, light_calls) -> None:
    """turn_on forwards brightness, color, and transition."""
    await async_turn_on(
        hass,
        ["light.x"],
        brightness=128,
        rgb_color=(255, 0, 0),
        transition=2.0,
    )
    assert light_calls == [
        {
            "service": "turn_on",
            "entity_id": ["light.x"],
            "brightness": 128,
            "rgb_color": (255, 0, 0),
            "transition": 2.0,
        }
    ]


async def test_async_turn_on_omits_unset_params(hass, light_calls) -> None:
    """Unset optional params are not sent."""
    await async_turn_on(hass, ["light.x"])
    assert light_calls == [{"service": "turn_on", "entity_id": ["light.x"]}]


async def test_async_turn_off_sends_transition(hass, light_calls) -> None:
    """turn_off forwards the transition."""
    await async_turn_off(hass, ["light.x"], transition=1.5)
    assert light_calls == [
        {"service": "turn_off", "entity_id": ["light.x"], "transition": 1.5}
    ]
