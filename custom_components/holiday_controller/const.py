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
# Below this, warn: cheap Zigbee/Z-Wave bulbs drop messages when flooded.
WARN_FADE_STEP_INTERVAL = 0.15

# Fade engine
EXTERNAL_BRIGHTNESS_TOLERANCE = 10  # brightness units before a fade aborts
MAX_PULSE_FRAMES = 2000  # hard cap so accelerating pulses can't run forever
PULSE_INTERVAL_FLOOR = 2 * MIN_FADE_STEP_INTERVAL

# Sound playback
SOUND_START_GRACE = 5.0
SOUND_STOP_TIMEOUT = 300.0

# Services
SERVICE_FADE = "fade"
SERVICE_PLAY_SOUND = "play_sound"
SERVICE_STOP_SOUND = "stop_sound"
SERVICE_SET_VOLUME = "set_volume"
SERVICE_STOP = "stop"
SERVICE_RUN_ROUTINE = "run_routine"

# hass.data keys
DATA_ENGINE = "engine"
DATA_COORDINATOR = "coordinator"

# Storage (Home Assistant .storage/holiday_controller)
STORAGE_VERSION = 1
STORAGE_KEY = "holiday_controller"

# Coordinator
UPDATE_INTERVAL_SECONDS = 60
