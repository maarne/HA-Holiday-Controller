"""Blueprint tests (PLAN §3.1 / gate: blueprints valid under HA's own machinery).

hassfest has no blueprint check, so we validate the three layers ourselves:

1. Metadata: load with ``Blueprint`` + ``AUTOMATION_BLUEPRINT_SCHEMA``.
2. Full instantiation: let the ``automation`` component discover the blueprint
   from ``<config>/blueprints/automation/...`` and build an automation from it
   — that runs input extraction, substitution and the complete
   triggers/conditions/actions validation exactly like a user's config would.
3. The built-in holiday-check template actually renders.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
BLUEPRINT_DIR = REPO_ROOT / "blueprints" / "automation" / "holiday_controller"
MOTION = "motion_to_routine.yaml"
WINDOW = "holiday_window_condition.yaml"

MOTION_INPUTS: dict[str, Any] = {
    "motion_entity": "binary_sensor.porch_motion",
    "routine_id": "porch_scare",
    "from_state": "off",
    "to_state": "on",
}
WINDOW_INPUTS: dict[str, Any] = {
    "triggers": [
        {"trigger": "state", "entity_id": "binary_sensor.front_door", "to": "on"}
    ],
    "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}],
}


def _blueprint(name: str) -> Blueprint:
    """Load a blueprint file with HA's blueprint machinery."""
    path = BLUEPRINT_DIR / name
    return Blueprint(
        load_yaml(path),
        path=str(path),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )


def _install(hass: HomeAssistant, name: str) -> None:
    """Copy a blueprint into the test config dir where HA scans for them."""
    dest = (
        Path(hass.config.config_dir)
        / "blueprints"
        / "automation"
        / "holiday_controller"
    )
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(BLUEPRINT_DIR / name, dest / name)


# ---------------------------------------------------------------------------
# Layer 1: metadata
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", [MOTION, WINDOW])
def test_blueprint_metadata_valid(name: str) -> None:
    """Both files parse as automation blueprints with declared inputs."""
    blueprint = _blueprint(name)
    assert blueprint.domain == "automation"
    assert blueprint.name
    assert blueprint.inputs  # input: section discovered
    # Every referenced !input must be declared (Blueprint.__init__ enforces it).
    assert set(blueprint.inputs) <= {
        "motion_entity",
        "routine_id",
        "from_state",
        "to_state",
        "triggers",
        "actions",
        "holiday_check",
        "window_start",
        "window_end",
        "weekdays",
    }


def test_motion_blueprint_declares_expected_inputs() -> None:
    inputs = _blueprint(MOTION).inputs
    assert set(inputs) == {"motion_entity", "routine_id", "from_state", "to_state"}
    assert inputs["from_state"]["default"] == "off"
    assert inputs["to_state"]["default"] == "on"


def test_window_blueprint_declares_expected_inputs() -> None:
    inputs = _blueprint(WINDOW).inputs
    assert set(inputs) == {
        "triggers",
        "actions",
        "holiday_check",
        "window_start",
        "window_end",
        "weekdays",
    }
    # Neutral defaults: equal window bounds allow any time, all weekdays.
    assert inputs["window_start"]["default"] == "00:00"
    assert inputs["window_end"]["default"] == "00:00"
    assert len(inputs["weekdays"]["default"]) == 7


# ---------------------------------------------------------------------------
# Layer 2: full instantiation through the automation component
# ---------------------------------------------------------------------------


def _automation_config(alias: str, name: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """A YAML automation config that uses one of our blueprints."""
    # `input:` (singular) is the ONLY accepted key — `inputs:` is rejected by
    # HA with "not a valid option, did you mean 'input'?" (caught live).
    return {
        "alias": alias,
        "use_blueprint": {
            "path": f"holiday_controller/{name}",
            "input": inputs,
        },
    }


async def _setup_automation(
    hass: HomeAssistant, name: str, inputs: dict[str, Any]
) -> State | None:
    """Instantiate a blueprint through the automation component.

    Returns the automation entity's state (None if no entity was created).
    A failed blueprint instantiation STILL creates the entity — but marks it
    unavailable — so callers must assert the state is available.
    """
    _install(hass, name)
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": [_automation_config("blueprint under test", name, inputs)]},
    )
    await hass.async_block_till_done()
    return hass.states.get("automation.blueprint_under_test")


async def test_motion_blueprint_instantiates(hass: HomeAssistant) -> None:
    """The motion blueprint builds a valid automation via substitution."""
    state = await _setup_automation(hass, MOTION, MOTION_INPUTS)
    assert state is not None
    # Available (not "unavailable") → substitution + trigger/action validated.
    assert state.state == "on"


async def test_window_blueprint_instantiates(hass: HomeAssistant) -> None:
    """The window blueprint builds a valid automation via substitution."""
    state = await _setup_automation(hass, WINDOW, WINDOW_INPUTS)
    assert state is not None
    assert state.state == "on"


async def test_window_blueprint_with_default_inputs(hass: HomeAssistant) -> None:
    """Only required inputs provided: defaults fill the gates (neutral)."""
    state = await _setup_automation(hass, WINDOW, dict(WINDOW_INPUTS))
    assert state is not None
    assert state.state == "on"


async def test_missing_required_input_fails_to_build(hass: HomeAssistant) -> None:
    """Omitting a required input without a default is rejected by HA."""
    _install(hass, MOTION)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                _automation_config(
                    "missing input", MOTION, {"motion_entity": "binary_sensor.x"}
                )
            ]
        },
    )
    await hass.async_block_till_done()
    # MissingInput → HA keeps the entity but marks it unavailable.
    state = hass.states.get("automation.missing_input")
    assert state is not None
    assert state.state == "unavailable"


async def test_invalid_input_value_fails_to_build(hass: HomeAssistant) -> None:
    """A value the selector rejects (bad time) is rejected by HA."""
    state = await _setup_automation(
        hass, WINDOW, {**WINDOW_INPUTS, "window_start": "25:99"}
    )
    assert state is not None
    assert state.state == "unavailable"


async def test_plural_inputs_key_is_rejected(hass: HomeAssistant) -> None:
    """`use_blueprint.inputs:` (plural) is invalid — the key is `input:`.

    Regression guard for the bug the live dev-instance check found: the tests
    above had used `inputs:` and only asserted the entity existed, so every
    automation was silently created as `unavailable`.
    """
    _install(hass, MOTION)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "wrong key",
                    "use_blueprint": {
                        "path": f"holiday_controller/{MOTION}",
                        "inputs": MOTION_INPUTS,  # ← the mistake
                    },
                }
            ]
        },
    )
    await hass.async_block_till_done()
    state = hass.states.get("automation.wrong_key")
    assert state is not None
    assert state.state == "unavailable"


async def test_unknown_blueprint_path_fails_to_build(hass: HomeAssistant) -> None:
    """A path HA cannot find is rejected."""
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": [_automation_config("no blueprint", "does_not_exist.yaml", {})]},
    )
    await hass.async_block_till_done()
    state = hass.states.get("automation.no_blueprint")
    assert state is not None
    assert state.state == "unavailable"


# ---------------------------------------------------------------------------
# Layer 3: the holiday-check template renders
# ---------------------------------------------------------------------------


async def test_default_holiday_check_template_renders(hass: HomeAssistant) -> None:
    """The default holiday gate is valid Jinja and reads the sensor."""
    inputs = _blueprint(WINDOW).inputs
    default = inputs["holiday_check"]["default"]
    template = Template(default, hass)
    # No holiday sensor exists in this test → False, but no TemplateError.
    assert template.async_render() in (False, "False", "off", "unknown", "none")


async def test_holiday_check_template_specific_holiday(hass: HomeAssistant) -> None:
    """The documented specific-holiday form renders too."""
    hass.states.async_set(
        "sensor.holiday_automation_controller_current_holiday",
        "halloween",
        {"holiday_id": "halloween"},
    )
    template = Template(
        "{{ is_state_attr('sensor.holiday_automation_controller_current_holiday'"
        ", 'holiday_id', 'halloween') }}",
        hass,
    )
    assert str(template.async_render()).lower() in ("true", "on")
