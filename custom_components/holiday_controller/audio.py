"""Private audio files and an atomic, serialized audio catalog.

All filesystem/decoder work runs in HA's executor. Uploads are untrusted: neither
their filenames nor their declared content types determine the stored path/type.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import tempfile
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import mutagen
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from .models import AudioAsset
from .store import async_finish_transaction

_LOGGER = logging.getLogger(__name__)
FORMATS = {
    ".mp3": ((MP3,), "audio/mpeg"),
    ".wav": ((WAVE,), "audio/wav"),
    ".ogg": ((OggVorbis, OggOpus), "audio/ogg"),
    ".flac": ((FLAC,), "audio/flac"),
    ".m4a": ((MP4,), "audio/mp4"),
}
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,100}")


def inspect_audio(filename: str, data: bytes, max_bytes: int) -> tuple[str, float]:
    """Validate size, name, extension, actual container and audio metadata."""
    if not data or len(data) > max_bytes:
        raise ValueError("Audio is empty or exceeds the configured size limit")
    if not filename or any(c in filename for c in ("/", "\\", "\0")):
        raise ValueError("Audio filename must not contain a path")
    ext = Path(filename).suffix.lower()
    if ext not in FORMATS:
        raise ValueError("Supported audio extensions: mp3, wav, ogg, flac, m4a")
    try:
        audio = mutagen.File(BytesIO(data))
    except (mutagen.MutagenError, ValueError, EOFError) as err:
        raise ValueError("Invalid audio content") from err
    kinds, mime = FORMATS[ext]
    if not isinstance(audio, kinds):
        raise ValueError("Audio content does not match its extension")
    # MP4 is a container: reject video-only MP4s masquerading as M4A.
    duration = float(audio.info.length)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Audio must have a positive duration")
    return mime, duration


def validate_metadata(name: str, tags: list[str], volume: float) -> None:
    """Keep catalog metadata bounded and valid (also used when loading it)."""
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ValueError("Audio name must contain 1–200 characters")
    if (
        not isinstance(tags, list)
        or len(tags) > 30
        or any(
            not isinstance(tag, str) or not tag.strip() or len(tag) > 80 for tag in tags
        )
    ):
        raise ValueError("Use at most 30 non-empty tags, each at most 80 characters")
    if not isinstance(volume, (float, int)) or not 0 <= volume <= 1:
        raise ValueError("Default volume must be between 0 and 1")


class AudioCatalog:
    """Own the catalog and serialize every mutation (dedup is by full hash)."""

    def __init__(self, hass: HomeAssistant, max_bytes: int) -> None:
        self.hass = hass
        self.max_bytes = max_bytes
        self.directory = Path(hass.config.path("holiday_audio"))
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, "holiday_controller_audio", atomic_writes=True
        )
        self._assets: dict[str, AudioAsset] = {}
        self._lock = asyncio.Lock()
        self._closed = False

    async def async_shutdown(self) -> None:
        """Reject late imports and join disk mutations before an entry reload."""
        self._closed = True
        async with self._lock:
            pass

    def _ensure_open(self) -> None:
        if self._closed:
            raise ValueError("Audio library is unloading")

    @property
    def assets(self) -> tuple[AudioAsset, ...]:
        """Return a stable read-only snapshot of the catalog."""
        return tuple(
            replace(asset, tags=list(asset.tags)) for asset in self._assets.values()
        )

    def get(self, asset_id: str) -> AudioAsset:
        """Look up an id; never interpret caller input as a path."""
        if not isinstance(asset_id, str) or not _ID.fullmatch(asset_id):
            raise ValueError("Invalid audio asset id")
        if (asset := self._assets.get(asset_id)) is None:
            raise ValueError("Unknown audio asset")
        return replace(asset, tags=list(asset.tags))

    def path(self, asset: AudioAsset) -> Path:
        """Reject corrupted catalog paths and symlinks escaping the audio folder."""
        path = self.directory / asset.filename
        if path.resolve().parent != self.directory.resolve():
            raise ValueError("Audio file is outside the audio directory")
        return path

    async def async_load(self) -> None:
        """Load persisted metadata; skip corrupt entries rather than unsafe paths."""
        stored = await self._store.async_load() or {}
        assets: dict[str, AudioAsset] = {}
        for raw in stored.get("assets", []):
            try:
                asset = AudioAsset(**raw)
                if (
                    not _ID.fullmatch(asset.id)
                    or asset.filename != (asset.id + Path(asset.filename).suffix)
                    or Path(asset.filename).suffix not in FORMATS
                ):
                    raise ValueError("Invalid catalog filename or id")
                validate_metadata(asset.name, asset.tags, asset.default_volume)
                if (
                    asset.content_type != FORMATS[Path(asset.filename).suffix][1]
                    or not isinstance(asset.size_bytes, int)
                    or asset.size_bytes <= 0
                    or not isinstance(asset.sha256, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", asset.sha256)
                ):
                    raise ValueError("Invalid audio catalog metadata")
                await self.hass.async_add_executor_job(self.path, asset)
            except (TypeError, ValueError) as err:
                _LOGGER.warning("Skipping invalid audio catalog entry: %s", err)
                continue
            assets.setdefault(asset.id, asset)
        self._assets = assets

    async def _save(self, assets: dict[str, AudioAsset]) -> None:
        await self._store.async_save({"assets": [asdict(a) for a in assets.values()]})
        self._assets = assets

    async def async_add(
        self,
        filename: str,
        data: bytes,
        *,
        name: str | None = None,
        tags: list[str] | None = None,
        default_volume: float = 0.8,
    ) -> AudioAsset:
        """Validate, deduplicate, write atomically and persist the catalog."""
        name = name if name is not None else Path(filename).stem
        tags = list(tags or [])
        validate_metadata(name, tags, default_volume)
        mime, duration = await self.hass.async_add_executor_job(
            inspect_audio, filename, data, self.max_bytes
        )
        digest = await self.hass.async_add_executor_job(
            lambda: sha256(data).hexdigest()
        )
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "audio"
        asset_id = f"{slug}-{digest[:16]}"
        asset = AudioAsset(
            id=asset_id,
            name=name.strip(),
            filename=asset_id + Path(filename).suffix.lower(),
            content_type=mime,
            size_bytes=len(data),
            sha256=digest,
            duration_s=duration,
            default_volume=default_volume,
            tags=tags,
        )
        return await async_finish_transaction(self._async_add_validated(asset, data))

    async def _async_add_validated(self, asset: AudioAsset, data: bytes) -> AudioAsset:
        async with self._lock:
            self._ensure_open()
            for existing in self._assets.values():
                if existing.sha256 == asset.sha256:
                    exists = await self.hass.async_add_executor_job(
                        lambda existing=existing: self.path(existing).is_file()
                    )
                    if not exists:
                        # Restore an accidentally removed file on a repeated upload.
                        await self.hass.async_add_executor_job(
                            self._write, existing, data
                        )
                    return self.get(existing.id)
            if asset.id in self._assets:
                raise ValueError("Audio id collision")
            await self.hass.async_add_executor_job(self._write, asset, data)
            try:
                await self._save({**self._assets, asset.id: asset})
            except Exception:
                await self.hass.async_add_executor_job(
                    lambda: self.path(asset).unlink()
                )
                raise
        return self.get(asset.id)

    def _write(self, asset: AudioAsset, data: bytes) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.path(asset)
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as output:
            temporary = Path(output.name)
            try:
                output.write(data)
                output.close()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)

    async def async_update(
        self,
        asset_id: str,
        *,
        name: str | None = None,
        tags: list[str] | None = None,
        default_volume: float | None = None,
    ) -> AudioAsset:
        """Rename/tag an asset without changing its id (routines stay valid)."""
        return await async_finish_transaction(
            self._async_update(asset_id, name, tags, default_volume)
        )

    async def _async_update(
        self,
        asset_id: str,
        name: str | None,
        tags: list[str] | None,
        default_volume: float | None,
    ) -> AudioAsset:
        async with self._lock:
            self._ensure_open()
            old = self.get(asset_id)
            updated = replace(
                old,
                name=name if name is not None else old.name,
                tags=list(tags) if tags is not None else old.tags,
                default_volume=(
                    default_volume if default_volume is not None else old.default_volume
                ),
            )
            validate_metadata(updated.name, updated.tags, updated.default_volume)
            updated.name = updated.name.strip()
            await self._save({**self._assets, asset_id: updated})
            return self.get(asset_id)

    async def async_delete(self, asset_id: str) -> None:
        """Remove metadata then the private file; orphan cleanup is safe to retry."""
        await async_finish_transaction(self._async_delete(asset_id))

    async def _async_delete(self, asset_id: str) -> None:
        async with self._lock:
            self._ensure_open()
            asset = self.get(asset_id)
            path = await self.hass.async_add_executor_job(self.path, asset)
            await self._save(
                {key: a for key, a in self._assets.items() if key != asset_id}
            )
            try:
                await self.hass.async_add_executor_job(
                    lambda: path.unlink(missing_ok=True)
                )
            except OSError:
                # Catalog removal is committed. Do not report failure and invite a
                # retry against an id that no longer exists. No public URL remains.
                _LOGGER.warning("Could not remove orphaned audio file %s", path.name)
