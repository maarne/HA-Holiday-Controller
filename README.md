# Home Assistant Holiday Automation Controller

A Home Assistant integration/controller for managing holiday-themed automations — lights, scenes, sounds, and displays that switch automatically when a holiday (or spooky season) rolls around.

## Overview

The Holiday Automation controller centralizes holiday-specific logic so you don't have to hand-edit automations every season. Define your holidays, date rules, and per-holiday automation payloads once, and the controller handles activation, transitions, and cleanup.

### Features

- **Holiday calendar** – built-in dates for major holidays plus support for custom/floating dates (e.g., "last Monday in May", nth-weekday rules).
- **Scene & light presets** – per-holiday scenes for lights, switches, media players, and climate.
- **Auto activation** – automations trigger on date/time boundaries with timezone awareness.
- **Schedules & windows** – define active hours (e.g., Halloween decorations run 5–10 PM only).
- **Manual overrides** – force a holiday on/off regardless of the calendar.
- **Seasonal themes** – chain holidays in order (Thanksgiving → Christmas → New Year) with graceful fallbacks.

## Requirements

- Home Assistant 2024.1 or newer
- HACS (recommended, for installation) or manual copy into `custom_components/`

## Installation

### HACS (recommended)

1. Add this repository as a custom repository in HACS (type: Integration).
2. Install **Holiday Automation Controller**.
3. Restart Home Assistant.

### Manual

1. Copy `custom_components/holiday_controller/` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

## Configuration

Add the integration via **Settings → Devices & Services → Add Integration**, or use YAML:

```yaml
# configuration.yaml
holiday_controller:
  holidays:
    - name: Halloween
      date: "10-31"
      active_hours: "17:00-22:00"
      scene: scene.halloween_vibes
    - name: Christmas
      date: "12-25"
      active_hours: "sunset-23:00"
      scene: scene.christmas_lights
    - name: Thanksgiving
      date: "11 fourth-thu"
```

## Usage

Expose the controller's state as a sensor for dashboards and templates:

```yaml
sensor:
  - platform: holiday_controller
    name: Current Holiday
```

Trigger your own automations off the sensor:

```yaml
automation:
  - alias: "Turn on porch lights for holiday"
    trigger:
      - platform: state
        entity_id: sensor.current_holiday
    condition:
      - condition: state
        entity_id: sensor.current_holiday
        state: "Halloween"
    action:
      - service: scene.turn_on
        target:
          entity_id: scene.halloween_vibes
```

## Development

```bash
# Run Home Assistant with this component mounted (Docker example)
docker run --rm -v "$PWD/config:/config" ghcr.io/home-assistant/home-assistant:stable
```

Contributions welcome — please open an issue first to discuss larger changes.

## License

MIT
