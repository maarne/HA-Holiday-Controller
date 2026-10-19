"""Validation, persistence, safe filenames, dedup and atomic catalog mutations."""

import asyncio
import wave
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.holiday_controller.audio import AudioCatalog, inspect_audio


def wav_bytes() -> bytes:
    """A tiny real mono PCM WAV (no network/binary fixture needed)."""
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 800)
    return output.getvalue()


@pytest.fixture
async def catalog(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    result = AudioCatalog(hass, 10000)
    await result.async_load()
    return result


def test_valid_wav():
    mime, duration = inspect_audio("Spooky.WAV", wav_bytes(), 10000)
    assert mime == "audio/wav"
    assert duration == pytest.approx(0.1)


def test_zero_duration_rejected():
    data = bytearray(wav_bytes()[:44])
    data[4:8] = (36).to_bytes(4, "little")
    data[40:44] = (0).to_bytes(4, "little")
    with pytest.raises(ValueError, match="positive duration"):
        inspect_audio("empty.wav", bytes(data), 10000)


@pytest.mark.parametrize(
    "extension,mime",
    [
        ("mp3", "audio/mpeg"),
        ("ogg", "audio/ogg"),
        ("flac", "audio/flac"),
        ("m4a", "audio/mp4"),
    ],
)
def test_real_compressed_formats(extension, mime):
    path = Path(__file__).parent / "fixtures" / "audio" / f"tone.{extension}"
    actual_mime, duration = inspect_audio(path.name, path.read_bytes(), 10000)
    assert actual_mime == mime
    assert duration > 0


@pytest.mark.parametrize(
    "name,data,limit",
    [
        ("a.wav", b"", 10000),
        ("a.wav", wav_bytes(), 1),
        ("../a.wav", wav_bytes(), 10000),
        ("a\\b.wav", wav_bytes(), 10000),
        ("a\0.wav", wav_bytes(), 10000),
        ("a.txt", wav_bytes(), 10000),
        ("a.mp3", wav_bytes(), 10000),
        ("a.m4a", b"not audio", 10000),
        ("a.wav", b"RIFFbad WAVE", 10000),
    ],
)
def test_invalid_audio(name, data, limit):
    with pytest.raises(ValueError):
        inspect_audio(name, data, limit)


async def test_add_dedup_persist_update_delete(catalog, hass):
    data = wav_bytes()
    first = await catalog.async_add("sound.wav", data, name="Boo!", tags=["halloween"])
    assert first.name == "Boo!"
    assert first.id.startswith("boo-")
    assert first.duration_s == pytest.approx(0.1)
    path = catalog.path(first)
    assert path.read_bytes() == data
    same = await catalog.async_add("other.wav", data, name="Another name")
    assert same.id == first.id
    assert same.name == "Boo!"  # dedup does not silently overwrite metadata
    assert len(catalog.assets) == 1
    updated = await catalog.async_update(
        first.id, name="Ghost", tags=[], default_volume=0.3
    )
    assert updated.id == first.id
    assert updated.tags == []
    second = AudioCatalog(hass, 10000)
    await second.async_load()
    assert second.get(first.id) == updated
    await second.async_delete(first.id)
    assert not path.exists()
    assert second.assets == ()
    await second.async_load()
    assert second.assets == ()


async def test_concurrent_uploads_deduplicate(catalog):
    a, b = await asyncio.gather(
        catalog.async_add("one.wav", wav_bytes()),
        catalog.async_add("two.wav", wav_bytes()),
    )
    assert a.id == b.id
    assert len(catalog.assets) == 1


async def test_snapshot_does_not_allow_mutation(catalog):
    asset = await catalog.async_add("one.wav", wav_bytes(), tags=["a"])
    catalog.assets[0].tags.append("oops")
    catalog.get(asset.id).name = "oops"
    assert catalog.get(asset.id).tags == ["a"]
    assert catalog.get(asset.id).name == "one"


async def test_missing_file_restored_by_dedup(catalog):
    asset = await catalog.async_add("one.wav", wav_bytes())
    catalog.path(asset).unlink()
    assert await catalog.async_add("one.wav", wav_bytes()) == asset
    assert catalog.path(asset).is_file()


@pytest.mark.parametrize(
    "metadata",
    [
        {"name": " "},
        {"name": "a" * 201},
        {"tags": [""]},
        {"tags": ["a"] * 31},
        {"tags": ["a" * 81]},
        {"default_volume": -1},
        {"default_volume": float("nan")},
    ],
)
async def test_invalid_metadata(catalog, metadata):
    with pytest.raises(ValueError):
        await catalog.async_add("one.wav", wav_bytes(), **metadata)


@pytest.mark.parametrize("asset_id", ["../x", "/absolute", "audio/x", "missing", ""])
async def test_invalid_ids(catalog, asset_id):
    with pytest.raises(ValueError):
        catalog.get(asset_id)
    with pytest.raises(ValueError):
        await catalog.async_delete(asset_id)


async def test_catalog_save_failure_rolls_back(catalog):
    with (
        patch.object(catalog._store, "async_save", side_effect=OSError("disk full")),
        pytest.raises(OSError),
    ):
        await catalog.async_add("one.wav", wav_bytes())
    assert catalog.assets == ()
    assert list(catalog.directory.iterdir()) == []


async def test_update_delete_save_failure_preserves_asset(catalog):
    asset = await catalog.async_add("one.wav", wav_bytes())
    with patch.object(catalog._store, "async_save", side_effect=OSError):
        with pytest.raises(OSError):
            await catalog.async_update(asset.id, name="new")
        with pytest.raises(OSError):
            await catalog.async_delete(asset.id)
    assert catalog.get(asset.id) == asset
    assert catalog.path(asset).is_file()


async def test_delete_unlink_failure_logs_orphan(catalog, caplog):
    asset = await catalog.async_add("one.wav", wav_bytes())
    with patch.object(Path, "unlink", side_effect=OSError):
        await catalog.async_delete(asset.id)
    assert catalog.assets == ()
    assert "orphaned audio" in caplog.text


async def test_load_skips_unsafe_entries(catalog, caplog):
    asset = await catalog.async_add("one.wav", wav_bytes())
    good = asdict(asset)
    with patch.object(
        catalog._store,
        "async_load",
        new=AsyncMock(
            return_value={
                "assets": [
                    None,
                    {},
                    {**good, "filename": "../../secret.wav"},
                    {**good, "id": "../bad"},
                    {**good, "default_volume": 2},
                    good,
                ]
            }
        ),
    ):
        await catalog.async_load()
    assert len(catalog.assets) == 1
    assert "Skipping invalid audio" in caplog.text


async def test_symlink_escape_is_rejected(catalog, tmp_path):
    asset = await catalog.async_add("one.wav", wav_bytes())
    path = catalog.path(asset)
    path.unlink()
    outside = tmp_path / "secret.wav"
    outside.write_bytes(wav_bytes())
    path.symlink_to(outside)
    with pytest.raises(ValueError, match="outside"):
        catalog.path(asset)


async def test_cancellation_joins_catalog_transaction(catalog):
    entered = asyncio.Event()
    release = asyncio.Event()
    original = catalog._store.async_save

    async def slow_save(data):
        entered.set()
        await release.wait()
        await original(data)

    with patch.object(catalog._store, "async_save", new=slow_save):
        task = asyncio.create_task(catalog.async_add("one.wav", wav_bytes()))
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()  # cancellation must not release the catalog lock
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(catalog.assets) == 1
    assert catalog.path(catalog.assets[0]).read_bytes() == wav_bytes()


async def test_shutdown_joins_writes_and_rejects_late_mutations(catalog):
    entered = asyncio.Event()
    release = asyncio.Event()
    original = catalog._store.async_save

    async def slow_save(data):
        entered.set()
        await release.wait()
        await original(data)

    with patch.object(catalog._store, "async_save", new=slow_save):
        task = asyncio.create_task(catalog.async_add("one.wav", wav_bytes()))
        await entered.wait()
        shutdown = asyncio.create_task(catalog.async_shutdown())
        await asyncio.sleep(0)
        assert not shutdown.done()
        release.set()
        asset = await task
        await shutdown
    for operation in (
        catalog.async_add("one.wav", wav_bytes()),
        catalog.async_update(asset.id, name="late"),
        catalog.async_delete(asset.id),
    ):
        with pytest.raises(ValueError, match="unloading"):
            await operation
