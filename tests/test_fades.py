"""Pure fade math tests: curves, frame planning, spec validation."""

from __future__ import annotations

import pytest

from custom_components.holiday_controller.actions.fades import (
    curve_position,
    plan_frames,
    spec_from_dict,
)
from custom_components.holiday_controller.actions.lights import parse_color
from custom_components.holiday_controller.const import MAX_PULSE_FRAMES
from custom_components.holiday_controller.models import FadeSpec


def test_linear_curve_is_identity() -> None:
    """Linear curve maps progress unchanged."""
    assert curve_position(0.0, "linear") == 0.0
    assert curve_position(0.5, "linear") == 0.5
    assert curve_position(1.0, "linear") == 1.0


def test_accelerate_is_dimmer_than_linear_midway() -> None:
    """An accelerate fade is dimmer than linear at the halfway point."""
    assert curve_position(0.5, "accelerate", 3.0) < 0.5
    assert curve_position(0.5, "decelerate", 3.0) > 0.5


def test_curves_hit_endpoints() -> None:
    """All curves start at 0 and end at 1."""
    for curve in ("linear", "ease_in", "ease_out", "ease_in_out", "accelerate"):
        assert curve_position(0.0, curve) == pytest.approx(0.0)
        assert curve_position(1.0, curve) == pytest.approx(1.0)


def test_curves_are_monotonic() -> None:
    """Curves never decrease as progress advances."""
    for curve in ("linear", "ease_in", "ease_out", "ease_in_out", "accelerate"):
        values = [curve_position(i / 20, curve, 3.0) for i in range(21)]
        assert values == sorted(values)


def test_unknown_curve_raises() -> None:
    """An unknown curve name is rejected."""
    with pytest.raises(ValueError, match="Unknown curve"):
        curve_position(0.5, "bogus")


def test_three_seconds_at_200ms_sends_16_frames() -> None:
    """3s @ 0.2s plans 16 frames — not 300 (flood regression gate)."""
    spec = FadeSpec(targets=["light.x"], duration=3.0, step_interval=0.2)
    frames = plan_frames(spec, 0.2)
    assert len(frames) == 16  # 15 steps + 1 final frame
    assert all(frame.interval == pytest.approx(0.2) for frame in frames[:-1])
    assert frames[-1].interval == 0
    assert sum(frame.interval for frame in frames) == pytest.approx(3)


def test_step_interval_floor_is_enforced() -> None:
    """A sub-floor interval is clamped so we never flood the radio."""
    spec = FadeSpec(targets=["light.x"], duration=3.0, step_interval=0.01)
    frames = plan_frames(spec, 0.2)
    # Clamped to 0.05s → 60 steps + 1 frame, well under the flood threshold.
    assert len(frames) == 61


def test_default_interval_used_when_unset() -> None:
    """A spec without step_interval uses the engine default."""
    spec = FadeSpec(targets=["light.x"], duration=1.0)
    frames = plan_frames(spec, 0.5)
    assert len(frames) == 3  # 2 steps + 1


def test_fade_in_ramps_from_dark_to_full() -> None:
    """fade_in starts at 0 and ends at 255."""
    spec = FadeSpec(
        targets=["light.x"], mode="fade_in", duration=2.0, step_interval=0.2
    )
    frames = plan_frames(spec, 0.2)
    assert frames[0].brightness == 0
    assert frames[-1].brightness == 255
    assert all(
        a.brightness <= b.brightness for a, b in zip(frames, frames[1:], strict=False)
    )


def test_fade_out_ends_at_zero_and_turns_off() -> None:
    """fade_out ends at brightness 0 via turn_off."""
    spec = FadeSpec(
        targets=["light.x"], mode="fade_out", duration=2.0, step_interval=0.2
    )
    frames = plan_frames(spec, 0.2)
    assert frames[0].brightness == 255
    assert frames[-1].brightness == 0
    assert frames[-1].turn_off is True


def test_multicolor_interpolation_hits_stops_at_exact_times() -> None:
    """With linear curve, the middle stop is hit exactly at the midpoint."""
    spec = FadeSpec(
        targets=["light.x"],
        mode="fade_in",
        duration=2.0,
        step_interval=0.2,
        colors=["#ff0000", "#00ff00", "#0000ff"],
    )
    frames = plan_frames(spec, 0.2)
    assert frames[0].rgb_color == parse_color("#ff0000")
    assert frames[len(frames) // 2].rgb_color == parse_color("#00ff00")
    assert frames[-1].rgb_color == parse_color("#0000ff")


def test_cycle_loops_colors_at_constant_brightness() -> None:
    """cycle mode loops the stops and holds brightness."""
    spec = FadeSpec(
        targets=["light.x"],
        mode="cycle",
        duration=2.0,
        step_interval=0.2,
        cycles=2,
        colors=["red", "blue"],
    )
    frames = plan_frames(spec, 0.2)
    assert all(frame.brightness == 255 for frame in frames)
    # Two cycles of red→blue: back to red at the end of each cycle.
    assert frames[0].rgb_color == parse_color("red")
    assert frames[len(frames) // 2].rgb_color == parse_color("red")
    assert frames[-1].rgb_color == parse_color("red")


def test_pulse_alternates_on_and_off() -> None:
    """Pulse mode alternates on/off frames."""
    spec = FadeSpec(
        targets=["light.x"],
        mode="pulse",
        duration=2.0,
        pulse_period=1.0,
        rate_acceleration=1.0,
    )
    frames = plan_frames(spec, 0.2)
    assert frames[0].brightness == 255
    assert frames[1].turn_off is True
    assert frames[2].brightness == 255


def test_pulse_acceleration_shrinks_period() -> None:
    """rate_acceleration < 1 makes each blink faster."""
    spec = FadeSpec(
        targets=["light.x"],
        mode="pulse",
        duration=4.0,
        pulse_period=1.0,
        rate_acceleration=0.5,
    )
    frames = plan_frames(spec, 0.2)
    on_frames = [frame for frame in frames if not frame.turn_off]
    assert on_frames[0].interval > on_frames[-1].interval
    # The floor still applies: never faster than the hard minimum step.
    assert all(frame.interval >= 0.05 for frame in frames)


def test_pulse_is_capped_at_max_frames() -> None:
    """A pathological pulse cannot plan unbounded frames."""
    spec = FadeSpec(
        targets=["light.x"],
        mode="pulse",
        duration=86400.0,
        pulse_period=0.1,
        rate_acceleration=1.0,
    )
    frames = plan_frames(spec, 0.05)
    assert len(frames) == MAX_PULSE_FRAMES


def test_spec_from_dict_parses_readme_shape() -> None:
    """The README fade shape parses into a full spec."""
    spec = spec_from_dict(
        {
            "entity_id": ["light.porch", "light.hallway"],
            "mode": "accelerate",
            "duration": 3,
            "colors": ["black", "#ff6600", "#800080"],
            "curve": "ease_in",
            "step_interval": 0.2,
        }
    )
    assert spec.targets == ["light.porch", "light.hallway"]
    assert spec.mode == "fade_in"  # accelerate is an alias
    assert spec.curve == "ease_in"  # explicit curve wins over the alias
    assert spec.colors == ["black", "#ff6600", "#800080"]
    assert spec.duration == 3.0


def test_spec_from_dict_accelerate_alias_sets_curve() -> None:
    """mode: accelerate without an explicit curve uses the accelerate curve."""
    spec = spec_from_dict({"entity_id": "light.x", "mode": "accelerate"})
    assert spec.mode == "fade_in"
    assert spec.curve == "accelerate"


def test_spec_from_dict_accepts_comma_separated_colors() -> None:
    """Colors may be given as a comma-separated string."""
    spec = spec_from_dict({"entity_id": ["light.x"], "colors": "red, #00ff00"})
    assert spec.colors == ["red", "#00ff00"]


def test_spec_from_dict_rejects_bad_input() -> None:
    """Bad mode, curve, duration, and colors are rejected."""
    with pytest.raises(ValueError, match="No target"):
        spec_from_dict({})
    with pytest.raises(ValueError, match="Unknown fade mode"):
        spec_from_dict({"entity_id": ["light.x"], "mode": "wobble"})
    with pytest.raises(ValueError, match="Unknown curve"):
        spec_from_dict({"entity_id": ["light.x"], "curve": "wobble"})
    with pytest.raises(ValueError, match="duration"):
        spec_from_dict({"entity_id": ["light.x"], "duration": 0})
    with pytest.raises(ValueError, match="Unknown color"):
        spec_from_dict({"entity_id": ["light.x"], "colors": ["notacolor"]})
