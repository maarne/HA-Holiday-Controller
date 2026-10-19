"""Palette validation, fallback precedence and immutable routine preparation."""

import pytest

from custom_components.holiday_controller.actions.sequence import (
    SequenceStep,
    _collect_targets,
)
from custom_components.holiday_controller.models import Holiday, Palette
from custom_components.holiday_controller.palettes import (
    fade_with_palette,
    palettes_from_list,
    prepare_steps,
)
from custom_components.holiday_controller.parsers import holiday_from_dict


def test_palette_parse_and_errors():
    palettes, errors = palettes_from_list(
        [
            {"id": "spooky", "colors": ["orange", "purple"], "default": True},
            {"id": "spooky", "colors": ["red"]},
            None,
            {},
            {"id": "", "colors": []},
            {"id": "empty", "colors": []},
            {"id": "bad", "colors": ["not-a-color"]},
        ]
    )
    assert len(palettes) == 1 and palettes[0].default
    assert len(errors) == 6


def test_palette_precedence():
    holiday = Holiday("x", "X", palette_id="spooky")
    data = {
        "holidays": [holiday],
        "active_holiday": "x",
        "palettes": [
            Palette("spooky", "Spooky", ["orange", "purple"]),
            Palette("default", "Default", ["blue"], default=True),
        ],
    }
    assert fade_with_palette({}, data)["colors"] == ["orange", "purple"]
    holiday.palette_colors = ["pink"]
    assert fade_with_palette({}, data)["colors"] == ["pink"]
    assert fade_with_palette({"palette": "default"}, data)["colors"] == ["blue"]
    assert fade_with_palette({"palette": "missing", "colors": ["red"]}, data)[
        "colors"
    ] == ["red"]
    data["active_holiday"] = None
    assert fade_with_palette({}, data)["colors"] == ["blue"]
    assert fade_with_palette({}, {}) == {}
    with pytest.raises(ValueError, match="Unknown palette"):
        fade_with_palette({"palette": "missing"}, data)


def test_holiday_palette_forms():
    assert holiday_from_dict({"name": "X", "palette": "spooky"}).palette_id == "spooky"
    assert holiday_from_dict({"name": "X", "palette": ["red"]}).palette_colors == [
        "red"
    ]
    for raw in (123, ["bad-color"]):
        with pytest.raises(ValueError):
            holiday_from_dict({"name": "X", "palette": raw})


def test_steps_snapshot():
    steps = [
        SequenceStep("play_sound", {"asset": "boo"}),
        SequenceStep("fade", {"palette": "x"}),
    ]
    data = {"palettes": [Palette("x", "X", ["red"])]}
    prepared = prepare_steps(steps, data, ["media_player.porch"])
    assert prepared[0].params["entity_id"] == ["media_player.porch"]
    assert prepared[1].params["colors"] == ["red"]
    assert steps[1].params == {"palette": "x"}


def test_targets_alias_participates_in_overlap_and_force_off_tracking():
    steps = [SequenceStep("turn_on", {"targets": ["light.porch"]})]
    assert _collect_targets(steps) == {"light.porch"}
