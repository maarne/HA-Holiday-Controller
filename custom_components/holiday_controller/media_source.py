"""Holiday Audio media source; HA discovers this platform lazily."""

from __future__ import annotations

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.media_player import BrowseError, MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .audio_services import get_catalog
from .const import DOMAIN

URL_PREFIX = f"/api/{DOMAIN}/audio"


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Return a cached source whose catalog lookup follows entry reloads."""
    return HolidayAudioSource(hass)


class HolidayAudioSource(MediaSource):
    """A browsable catalog with stable ids and authenticated playback URLs."""

    name = "Holiday Audio"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        try:
            catalog = get_catalog(self.hass)
            if item.identifier not in (None, "", "audio"):
                raise ValueError("Unknown audio folder")
        except (ValueError, HomeAssistantError) as err:
            raise BrowseError(str(err)) from err
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier="audio",
            title=self.name,
            media_class=MediaClass.DIRECTORY,
            media_content_type="audio",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.MUSIC,
            children=[
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"audio/{asset.id}",
                    title=asset.name,
                    media_class=MediaClass.MUSIC,
                    media_content_type=asset.content_type,
                    can_play=True,
                    can_expand=False,
                )
                for asset in sorted(
                    catalog.assets, key=lambda asset: asset.name.casefold()
                )
            ],
        )

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        try:
            catalog = get_catalog(self.hass)
            prefix, separator, asset_id = (item.identifier or "").partition("/")
            if prefix != "audio" or not separator:
                raise ValueError("Invalid audio identifier")
            asset = catalog.get(asset_id)
            path = await self.hass.async_add_executor_job(catalog.path, asset)
            if not await self.hass.async_add_executor_job(path.is_file):
                raise ValueError("Audio file is missing")
        except (ValueError, OSError, HomeAssistantError) as err:
            raise Unresolvable(str(err)) from err
        return PlayMedia(f"{URL_PREFIX}/{asset.id}", asset.content_type, path=path)


class AudioFileView(HomeAssistantView):
    """Serve private files with HA auth (players can use HA signed URLs)."""

    url = URL_PREFIX + "/{asset_id}"
    name = f"api:{DOMAIN}:audio"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def head(self, request: web.Request, asset_id: str) -> web.FileResponse:
        """Players may probe the file before issuing a GET."""
        return await self.get(request, asset_id)

    async def get(self, request: web.Request, asset_id: str) -> web.FileResponse:
        try:
            catalog = get_catalog(self.hass)
            asset = catalog.get(asset_id)
            path = await self.hass.async_add_executor_job(catalog.path, asset)
            if not await self.hass.async_add_executor_job(path.is_file):
                raise ValueError("Audio file is missing")
        except (ValueError, OSError, HomeAssistantError) as err:
            raise web.HTTPNotFound from err
        return web.FileResponse(path, headers={"Content-Type": asset.content_type})
