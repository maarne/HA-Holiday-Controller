"""Constants for the Holiday Automation Controller integration."""

from __future__ import annotations

DOMAIN = "holiday_controller"
ENTRY_TITLE = "Holiday Automation Controller"

# Config entry data keys
CONF_IMPORTED = "imported"

# Options keys
CONF_FADE_STEP_INTERVAL = "fade_step_interval"
DEFAULT_FADE_STEP_INTERVAL = 0.2
MIN_FADE_STEP_INTERVAL = 0.05
MAX_FADE_STEP_INTERVAL = 2.0

# Storage (Home Assistant .storage/holiday_controller)
STORAGE_VERSION = 1
STORAGE_KEY = "holiday_controller"

# Coordinator
UPDATE_INTERVAL_SECONDS = 60
