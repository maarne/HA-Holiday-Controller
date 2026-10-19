"""Admin-only catalog mutations using HA's native file selector/upload API."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .audio import AudioCatalog
from .audio_download import async_download
from .const import DATA_AUDIO, DOMAIN

_METADATA = {
    vol.Optional("name"): cv.string,
    vol.Optional("tags"): [cv.string],
    vol.Optional("default_volume"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1)),
}


def get_catalog(hass: HomeAssistant) -> AudioCatalog:
    """Fetch the live catalog even from a cached media-source object."""
    if (catalog := hass.data.get(DOMAIN, {}).get(DATA_AUDIO)) is None:
        raise HomeAssistantError("Holiday Automation Controller is not loaded")
    return catalog


def _read_upload(
    hass: HomeAssistant, file_id: str, max_bytes: int
) -> tuple[str, bytes]:
    """Consume HA's uploaded-file handle, always cleaning its temporary file."""
    with (
        process_uploaded_file(hass, file_id) as path,
        Path(path).open("rb") as source,
    ):
        return path.name, source.read(max_bytes + 1)


async def _handle(call: ServiceCall) -> dict[str, Any]:
    catalog = get_catalog(call.hass)
    data = dict(call.data)
    try:
        if call.service == "delete_audio":
            await catalog.async_delete(data["asset_id"])
            return {"deleted": data["asset_id"]}
        if call.service == "update_audio":
            asset = await catalog.async_update(**data)
        else:
            if call.service == "upload_audio":
                filename, content = await call.hass.async_add_executor_job(
                    _read_upload, call.hass, data.pop("file_id"), catalog.max_bytes
                )
            else:
                filename, content = await async_download(
                    data.pop("url"), catalog.max_bytes
                )
            asset = await catalog.async_add(filename, content, **data)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    except OSError, aiohttp.ClientError, TimeoutError:
        # Never echo a remote URL (it might contain tokens in its query).
        raise ServiceValidationError(
            "Audio operation failed; check the file, size limit, or public URL"
        ) from None
    return {
        "asset": asdict(asset),
        "media_content_id": f"media-source://{DOMAIN}/audio/{asset.id}",
    }


@callback
def async_setup_audio_services(hass: HomeAssistant) -> None:
    """Register admin actions once; handlers use the currently loaded catalog."""
    for name, fields in (
        ("upload_audio", {vol.Required("file_id"): cv.string, **_METADATA}),
        ("import_audio", {vol.Required("url"): cv.string, **_METADATA}),
        ("update_audio", {vol.Required("asset_id"): cv.string, **_METADATA}),
        ("delete_audio", {vol.Required("asset_id"): cv.string}),
    ):
        if not hass.services.has_service(DOMAIN, name):
            async_register_admin_service(
                hass,
                DOMAIN,
                name,
                _handle,
                schema=vol.Schema(fields),
                supports_response=SupportsResponse.OPTIONAL,
            )
