"""Admin palette editing and pure, bounded fade previews (never start jobs)."""

from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service

from .actions.fades import plan_frames, spec_from_dict
from .actions.lights import parse_color
from .const import DOMAIN
from .palettes import canonical_palette
from .runtime import get_coordinator


async def _handle(call: ServiceCall) -> dict[str, Any]:
    coordinator = get_coordinator(call.hass)
    try:
        if call.service == "list_palettes":
            entries = []
            for raw in (coordinator.data.get("stored") or {}).get("palettes") or []:
                valid, rgb = True, []
                try:
                    canonical = canonical_palette(raw)
                    rgb = [list(parse_color(c)) for c in canonical["colors"]]
                except ValueError, TypeError, OverflowError:
                    valid = False
                item = raw if isinstance(raw, dict) else {}
                entries.append(
                    {
                        "id": item.get("id", ""),
                        "name": item.get("name") or item.get("id", "Invalid palette"),
                        "valid": valid,
                        "definition": raw,
                        "rgb_colors": rgb,
                    }
                )
            return {"palettes": entries}
        if call.service == "delete_palette":
            if not await coordinator.async_delete_palette(call.data["palette_id"]):
                raise ValueError("Unknown palette")
            return {"deleted": call.data["palette_id"]}
        canonical = canonical_palette(call.data["palette"])
        if call.service == "save_palette":
            return {"palette": await coordinator.async_save_palette(canonical)}
        options = dict(call.data.get("simulation", {}))
        if options.get("mode", "fade_in") not in ("fade_in", "fade_out", "cycle"):
            raise ValueError("Preview modes: fade_in, fade_out, cycle")
        duration = float(options.get("duration", 3))
        if not 0.1 <= duration <= 30:
            raise ValueError("Preview duration must be between 0.1 and 30 seconds")
        # Fixed dummy target is only a validator input. Neither the engine nor
        # service registry ever receives these frames/targets.
        spec = spec_from_dict(
            {
                **options,
                "entity_id": ["light.preview_only"],
                "colors": canonical["colors"],
                "step_interval": 0.25,
            }
        )
        frames = plan_frames(spec, 0.25)
        return {
            "rgb_colors": [list(parse_color(c)) for c in canonical["colors"]],
            "duration": duration,
            "frames": [
                {
                    "time": i * frames[0].interval,
                    "brightness": frame.brightness,
                    "rgb_color": list(frame.rgb_color)
                    if frame.rgb_color
                    else [255, 255, 255],
                }
                for i, frame in enumerate(frames)
            ],
        }
    except (TypeError, ValueError, OverflowError) as err:
        raise ServiceValidationError(str(err)) from err


@callback
def async_setup_palette_services(hass: HomeAssistant) -> None:
    """Register public, admin-only optional-response actions."""
    simulation = vol.Schema(
        {
            vol.Optional("mode"): str,
            vol.Optional("duration"): vol.Coerce(float),
            vol.Optional("curve"): str,
            vol.Optional("cycles"): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
        }
    )
    for name, schema in (
        ("list_palettes", {}),
        ("save_palette", {vol.Required("palette"): dict}),
        ("delete_palette", {vol.Required("palette_id"): str}),
        (
            "preview_palette",
            {vol.Required("palette"): dict, vol.Optional("simulation"): simulation},
        ),
    ):
        if not hass.services.has_service(DOMAIN, name):
            async_register_admin_service(
                hass,
                DOMAIN,
                name,
                _handle,
                schema=vol.Schema(schema),
                supports_response=SupportsResponse.OPTIONAL,
            )
