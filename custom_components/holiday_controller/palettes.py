"""Resolve global named palettes and per-holiday references/overrides for fades."""

from __future__ import annotations

from typing import Any

from .actions.lights import parse_color
from .actions.sequence import SequenceStep
from .models import Palette


def palettes_from_list(raw: Any) -> tuple[list[Palette], list[str]]:
    """Parse palette objects, logging individual invalid definitions upstream."""
    palettes, errors = [], []
    for index, item in enumerate(raw or []):
        try:
            palette_id = item["id"]
            if not isinstance(palette_id, str) or not palette_id.strip():
                raise ValueError("palette needs a non-empty id")
            colors = item["colors"]
            if not isinstance(colors, list) or not colors:
                raise ValueError("palette needs a non-empty colors list")
            for color in colors:
                parse_color(color)
            if any(p.id == palette_id for p in palettes):
                raise ValueError("duplicate palette id")
            palettes.append(
                Palette(
                    id=palette_id,
                    name=str(item.get("name", palette_id)),
                    colors=list(colors),
                    default=item.get("default", False) is True,
                )
            )
        except (TypeError, KeyError, ValueError) as err:
            errors.append(f"palettes[{index}]: {err}")
    return palettes, errors


def fade_with_palette(params: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Explicit colors win; otherwise select explicit/holiday/default palette."""
    result = dict(params)
    requested = result.pop("palette", None)
    if result.get("colors"):
        return result
    palettes = data.get("palettes", [])
    holiday = next(
        (h for h in data.get("holidays", []) if h.id == data.get("active_holiday")),
        None,
    )
    if requested is None and holiday is not None:
        if holiday.palette_colors:
            result["colors"] = list(holiday.palette_colors)
            return result
        requested = holiday.palette_id
    if requested is not None:
        palette = next((p for p in palettes if p.id == requested), None)
        if palette is None:
            raise ValueError(f"Unknown palette {requested!r}")
    else:
        palette = next((p for p in palettes if p.default), None)
    if palette is not None:
        result["colors"] = list(palette.colors)
    return result


def prepare_steps(
    steps: list[SequenceStep],
    data: dict[str, Any],
    default_players: list[str],
) -> list[SequenceStep]:
    """Snapshot palette/default-player choices before overlap targets are collected."""
    prepared = []
    for step in steps:
        params = dict(step.params)
        if step.kind == "fade":
            params = fade_with_palette(params, data)
        elif step.kind == "play_sound" and not (
            params.get("entity_id") or params.get("players")
        ):
            params["entity_id"] = list(default_players)
        prepared.append(SequenceStep(step.kind, params))
    return prepared
