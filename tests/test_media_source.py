"""Full HA upload/action/browse/resolve/download/delete chain and access control."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from aiohttp import FormData
from homeassistant.components import media_source
from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import BrowseError
from homeassistant.components.media_source import MediaSourceItem
from homeassistant.core import Context
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)

from custom_components.holiday_controller.audio_services import get_catalog
from custom_components.holiday_controller.const import DATA_AUDIO, DATA_ENGINE, DOMAIN
from custom_components.holiday_controller.media_source import (
    URL_PREFIX,
    HolidayAudioSource,
)
from tests.conftest import install_media_recorder
from tests.test_audio import wav_bytes


@pytest.fixture
async def loaded(hass, mock_config_entry, tmp_path):
    hass.config.config_dir = str(tmp_path)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry


async def _call(hass, service, data):
    return await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=True
    )


async def test_real_upload_browse_resolve_serve_delete(hass, loaded, hass_client):
    """Use HA's real file_upload endpoint; do not mock the native upload path."""
    client = await hass_client()
    form = FormData()
    form.add_field("file", wav_bytes(), filename="Boo.wav", content_type="audio/wav")
    response = await client.post("/api/file_upload", data=form)
    assert response.status == 200
    file_id = (await response.json())["file_id"]
    result = await _call(
        hass,
        "upload_audio",
        {
            "file_id": file_id,
            "tags": ["halloween"],
            "default_volume": 0.4,
        },
    )
    asset = result["asset"]
    uri = result["media_content_id"]
    assert uri.endswith("/audio/" + asset["id"])
    assert asset["duration_s"] == pytest.approx(0.1)

    # A file handle is consumed even after successful validation.
    with pytest.raises(ServiceValidationError):
        await _call(hass, "upload_audio", {"file_id": file_id})

    root = await media_source.async_browse_media(hass, "")
    assert any(child.title == "Holiday Audio" for child in root.children)
    listing = await media_source.async_browse_media(hass, f"media-source://{DOMAIN}")
    assert listing.children[0].media_content_id == uri
    assert listing.children[0].title == "Boo"
    resolved = await media_source.async_resolve_media(hass, uri, None)
    response = await client.get(resolved.url)
    assert response.status == 200
    assert response.content_type == "audio/wav"
    assert await response.read() == wav_bytes()
    response = await client.head(resolved.url)
    assert response.status == 200
    response = await client.get(resolved.url, headers={"Range": "bytes=0-3"})
    assert response.status == 206
    assert await response.read() == b"RIFF"

    updated = await _call(
        hass,
        "update_audio",
        {
            "asset_id": asset["id"],
            "name": "Ghost",
            "tags": [],
            "default_volume": 0.2,
        },
    )
    assert updated["asset"]["id"] == asset["id"]
    assert updated["asset"]["name"] == "Ghost"
    assert (await _call(hass, "delete_audio", {"asset_id": asset["id"]}))[
        "deleted"
    ] == asset["id"]
    assert (await client.get(resolved.url)).status == 404
    assert not (
        await media_source.async_browse_media(hass, f"media-source://{DOMAIN}")
    ).children
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(hass, uri, None)


async def test_failed_upload_is_consumed(hass, loaded, hass_client):
    client = await hass_client()
    form = FormData()
    form.add_field("file", b"not audio", filename="bad.mp3")
    response = await client.post("/api/file_upload", data=form)
    file_id = (await response.json())["file_id"]
    for _ in range(2):
        with pytest.raises(ServiceValidationError):
            await _call(hass, "upload_audio", {"file_id": file_id})
    assert get_catalog(hass).assets == ()


async def test_file_serving_requires_auth(hass, loaded, hass_client_no_auth):
    asset = await get_catalog(hass).async_add("one.wav", wav_bytes())
    client = await hass_client_no_auth()
    assert (await client.get(f"{URL_PREFIX}/{asset.id}")).status == 401


async def test_file_serving_supports_signed_urls(
    hass, loaded, hass_client, hass_access_token
):
    client = await hass_client()
    # Supply a real refresh-token id to HA's signing helper.
    token = hass.auth.async_validate_access_token(hass_access_token)
    assert token is not None
    asset = await get_catalog(hass).async_add("one.wav", wav_bytes())
    url = async_sign_path(
        hass,
        f"{URL_PREFIX}/{asset.id}",
        timedelta(seconds=60),
        refresh_token_id=token.id,
    )
    response = await client.get(url, headers={"Authorization": ""})
    assert response.status == 200


async def test_admin_only_mutations(hass, loaded, hass_admin_user):
    user = await hass.auth.async_create_user("Non-admin")
    assert not user.is_admin
    for service, data in (
        ("upload_audio", {"file_id": "x"}),
        ("import_audio", {"url": "https://example.com/a.wav"}),
        ("update_audio", {"asset_id": "x", "name": "x"}),
        ("delete_audio", {"asset_id": "x"}),
    ):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, service, data, blocking=True, context=Context(user_id=user.id)
            )


async def test_import_action(hass, loaded):
    with patch(
        "custom_components.holiday_controller.audio_services.async_download",
        new=AsyncMock(return_value=("thunder.wav", wav_bytes())),
    ):
        result = await _call(
            hass, "import_audio", {"url": "https://example.com/thunder.wav"}
        )
    assert result["asset"]["name"] == "thunder"
    with pytest.raises(ServiceValidationError):
        await _call(hass, "import_audio", {"url": "http://127.0.0.1/private.wav"})


@pytest.mark.parametrize("error", [OSError, aiohttp.ClientError, TimeoutError])
async def test_import_network_errors_do_not_echo_urls(hass, loaded, error):
    with (
        patch(
            "custom_components.holiday_controller.audio_services.async_download",
            new=AsyncMock(side_effect=error("https://example.com/?token=secret")),
        ),
        pytest.raises(ServiceValidationError) as raised,
    ):
        await _call(hass, "import_audio", {"url": "https://example.com/a.wav"})
    assert "secret" not in str(raised.value)


async def test_default_volume_and_explicit_override(hass, loaded, media_calls):
    asset = await get_catalog(hass).async_add(
        "one.wav", wav_bytes(), default_volume=0.3
    )
    install_media_recorder(hass, media_calls)
    sound = hass.data[DOMAIN][DATA_ENGINE].sound
    await sound.async_play(["media_player.porch"], asset.id)
    assert media_calls[0]["volume_level"] == 0.3
    media_calls.clear()
    await sound.async_play(["media_player.porch"], asset.id, volume=0.6)
    assert media_calls[0]["volume_level"] == 0.6
    media_calls.clear()
    await sound.async_play(["media_player.porch"], "https://example.com/a.wav")
    assert media_calls[0]["service"] == "play_media"


async def test_missing_unsafe_and_unloaded_source(hass, loaded, hass_client):
    client = await hass_client()
    for identifier in ("audio/missing", "audio/../secret", "bad", "audio/"):
        with pytest.raises(media_source.Unresolvable):
            await media_source.async_resolve_media(
                hass, f"media-source://{DOMAIN}/{identifier}", None
            )
    with pytest.raises(BrowseError):
        await media_source.async_browse_media(hass, f"media-source://{DOMAIN}/bogus")
    assert (await client.get(f"{URL_PREFIX}/missing")).status == 404
    asset = await get_catalog(hass).async_add("one.wav", wav_bytes())
    get_catalog(hass).path(asset).unlink()
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(
            hass, f"media-source://{DOMAIN}/audio/{asset.id}", None
        )
    assert (await client.get(f"{URL_PREFIX}/{asset.id}")).status == 404

    # Cached source must follow unload/reload instead of holding the old catalog.
    source = HolidayAudioSource(hass)
    item = MediaSourceItem(hass, DOMAIN, "audio", None)
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert DATA_AUDIO not in hass.data[DOMAIN]
    with pytest.raises(BrowseError):
        await source.async_browse_media(item)
    with pytest.raises(HomeAssistantError, match="not loaded"):
        await _call(hass, "delete_audio", {"asset_id": asset.id})
    assert (await client.get(f"{URL_PREFIX}/{asset.id}")).status == 404
    assert await hass.config_entries.async_setup(loaded.entry_id)
    assert len((await source.async_browse_media(item)).children) == 1


async def test_size_option_reload(hass, loaded):
    hass.config_entries.async_update_entry(loaded, options={"audio_max_size_mb": 1})
    await hass.async_block_till_done()
    assert get_catalog(hass).max_bytes == 1024 * 1024
