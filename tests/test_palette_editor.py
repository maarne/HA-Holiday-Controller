"""Persistent palette editing, bounded pure previews and dashboard reference data."""

import asyncio
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.util import dt as dt_util

from custom_components.holiday_controller.const import DATA_ENGINE, DOMAIN
from custom_components.holiday_controller.overview import overview_snapshot
from custom_components.holiday_controller.palettes import canonical_palette
from tests.test_holiday_editor import call, setup

PALETTE = {
    "id": "spooky",
    "name": "Spooky",
    "colors": ["orange", "#123", [1, 2, 3]],
    "default": True,
}


def test_palette_canonical_preserves_metadata_without_mutating_input():
    raw = {**deepcopy(PALETTE), "metadata": {"owner": "test"}}
    before = deepcopy(raw)
    assert canonical_palette(raw) == raw
    assert raw == before


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {},
        {**PALETTE, "colors": []},
        {**PALETTE, "colors": ["not-a-color"]},
        {**PALETTE, "colors": ["red"] * 65},
        {**PALETTE, "colors": [[1.5, 0, 0]]},
        {**PALETTE, "colors": [[True, 0, 0]]},
        {**PALETTE, "colors": [[256, 0, 0]]},
        {**PALETTE, "default": "yes"},
        {**PALETTE, "id": " "},
        {**PALETTE, "name": " "},
        {**PALETTE, "id": "x" * 101},
    ],
)
def test_palette_validation(raw):
    with pytest.raises(ValueError):
        canonical_palette(raw)


async def test_palette_save_defaults_order_reload_and_case_sensitive_identity(hass):
    entry, coordinator = await setup(hass)
    before = deepcopy(coordinator.data["stored"])
    await call(hass, "save_palette", {"palette": PALETTE})
    await call(
        hass,
        "save_palette",
        {"palette": {"id": "Spooky", "colors": ["white"], "default": True}},
    )
    listed = (await call(hass, "list_palettes"))["palettes"]
    assert [p["id"] for p in listed] == ["spooky", "Spooky"]
    assert listed[0]["definition"]["default"] is False
    assert listed[1]["definition"]["default"] is True
    assert listed[0]["rgb_colors"] == [[255, 128, 0], [17, 34, 51], [1, 2, 3]]
    assert coordinator.data["stored"]["routines"] == before["routines"]
    assert coordinator.data["stored"]["holidays"] == before["holidays"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert len((await call(hass, "list_palettes"))["palettes"]) == 2
    await call(hass, "delete_palette", {"palette_id": "spooky"})
    assert len((await call(hass, "list_palettes"))["palettes"]) == 1
    # References deliberately remain in holiday definitions.
    assert coordinator.data["stored"]["holidays"] == before["holidays"]
    with pytest.raises(ServiceValidationError, match="Unknown palette"):
        await call(hass, "delete_palette", {"palette_id": "spooky"})
    with pytest.raises(ServiceValidationError):
        await call(hass, "delete_palette", {"palette_id": " "})


@pytest.mark.parametrize("mode", ["fade_in", "fade_out", "cycle"])
@pytest.mark.parametrize("curve", ["linear", "ease_in_out"])
async def test_preview_is_bounded_and_never_starts_real_jobs(hass, mode, curve):
    _, coordinator = await setup(hass)
    before = deepcopy(coordinator.data["stored"])
    engine = hass.data[DOMAIN][DATA_ENGINE]
    result = await call(
        hass,
        "preview_palette",
        {
            "palette": PALETTE,
            "simulation": {"mode": mode, "curve": curve, "duration": 30},
        },
    )
    assert len(result["frames"]) == 121
    assert result["frames"][0]["time"] == 0
    assert result["frames"][-1]["time"] == 30
    assert all(0 <= f["brightness"] <= 255 for f in result["frames"])
    assert result["rgb_colors"] == [[255, 128, 0], [17, 34, 51], [1, 2, 3]]
    assert result["frames"][0]["brightness"] == (0 if mode == "fade_in" else 255)
    assert engine.sequences.jobs == ()
    assert not engine.fades.jobs
    assert not engine.managed_lights
    assert coordinator.data["stored"] == before


@pytest.mark.parametrize(
    "simulation",
    [
        {"duration": 31},
        {"duration": float("nan")},
        {"duration": 0},
        {"mode": "pulse"},
        {"curve": "unknown"},
        {"cycles": 11},
        {"entity_id": "light.real"},
    ],
)
async def test_preview_rejects_invalid_or_unbounded_simulations(hass, simulation):
    await setup(hass)
    with pytest.raises((ServiceValidationError, vol.Invalid)):
        await call(
            hass, "preview_palette", {"palette": PALETTE, "simulation": simulation}
        )


async def test_palette_services_admin_only(hass, hass_admin_user):
    await setup(hass)
    user = await hass.auth.async_create_user("Non-admin")
    for service, data in [
        ("list_palettes", {}),
        ("save_palette", {"palette": PALETTE}),
        ("preview_palette", {"palette": PALETTE}),
        ("delete_palette", {"palette_id": "spooky"}),
    ]:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, service, data, blocking=True, context=Context(user_id=user.id)
            )


async def test_failed_palette_save_does_not_publish_and_unload_rejects(
    hass, monkeypatch
):
    entry, coordinator = await setup(hass)
    before = coordinator.data
    with monkeypatch.context() as patch:
        patch.setattr(
            coordinator.store, "async_save", AsyncMock(side_effect=OSError("disk"))
        )
        with pytest.raises(OSError):
            await coordinator.async_save_palette(PALETTE)
    assert coordinator.data is before
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ValueError, match="unloading"):
        await coordinator.async_save_palette(PALETTE)


async def test_concurrent_edits_preserve_palette_and_routine(hass):
    _, coordinator = await setup(hass)
    await asyncio.gather(
        coordinator.async_save_palette(PALETTE),
        coordinator.async_save_routine({"id": "new"}),
    )
    assert any(p["id"] == "spooky" for p in coordinator.data["stored"]["palettes"])
    assert any(r["id"] == "new" for r in coordinator.data["stored"]["routines"])


async def test_list_invalid_palette_imports_are_visible_for_repair(hass):
    await setup(hass, {"palettes": [{"id": "broken", "colors": []}, "not an object"]})
    listed = (await call(hass, "list_palettes"))["palettes"]
    assert len(listed) == 2
    assert all(not item["valid"] for item in listed)


async def test_overview_dates_ignore_force_off_and_no_unbounded_history(hass, freezer):
    freezer.move_to(datetime(2026, 10, 20, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE))
    await setup(
        hass,
        {
            "holidays": [{"name": "Halloween", "date": "10-31"}],
            "routines": [{"id": "test", "actions": [{"delay": 0}]}],
        },
    )
    await hass.services.async_call(
        DOMAIN, "set_override", {"mode": "force_off"}, blocking=True
    )
    result = await call(hass, "list_routines")
    overview = result["overview"]
    assert overview["current_holiday"] is None
    assert not overview["in_window"]
    assert overview["next_event"]["start"] == "2026-10-31"
    assert overview["next_event"]["days_until"] == 11
    assert overview["activity"] == []
    assert overview["jobs"] == []
    assert result["audio_max_bytes"] > 0
    await hass.services.async_call(
        DOMAIN, "set_override", {"mode": "auto"}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "run_routine", {"routine_id": "test"}, blocking=True
    )
    await hass.async_block_till_done()
    overview = (await call(hass, "list_routines"))["overview"]
    assert len(overview["activity"]) == 1
    assert overview["activity"][0]["status"] == "done"
    assert overview["activity"][0]["run_count"] == 1


def test_overview_jobs_and_latest_activity_have_hard_bounds():
    routines = [SimpleNamespace(id=str(i), name=f"Routine {i}") for i in range(30)]
    coordinator = SimpleNamespace(
        data={"routines": routines, "holidays": []},
        override_mode="auto",
        forced_holiday_id=None,
        master_volume=1,
        last_update_success=True,
    )
    run = SimpleNamespace(routine_id="0", name="Routine 0", run_id="unique")
    job = SimpleNamespace(
        routine_run=run,
        status="pending",
        queued=True,
        action_revision="revision",
        step_index=None,
        steps=[],
        completed_steps=0,
        step_started=None,
    )

    def snapshot(routine_id):
        return {
            "last_run": f"2026-10-20T12:{int(routine_id):02d}:00+00:00",
            "last_status": "done",
            "run_count": 1,
            "last_source": "trigger",
        }

    engine = SimpleNamespace(
        statistics=SimpleNamespace(snapshot=snapshot),
        sequences=SimpleNamespace(jobs=[job] * 60),
    )
    result = overview_snapshot(coordinator, engine)
    assert result["job_count"] == 60
    assert len(result["jobs"]) == 50
    assert result["jobs"][0]["status"] == "pending"
    assert len(result["activity"]) == 20
    assert result["activity"][0]["routine_id"] == "29"
