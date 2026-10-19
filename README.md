# Home Assistant Holiday Automation Controller

A Home Assistant custom integration for holiday-themed automations: define your
holidays, attach **routines** (a choreographed sequence of light/color fades, sounds
and delays), and trigger them from anything in HA — motion sensors, buttons, your own
automations — with holiday/time/weekday gating handled for you.

> **Status:** Phase 3 (triggers v1). Shipped: holiday calendar + sensor, fade engine,
> sound playback, sequence runner, `run_routine` service, and two blueprints. Audio
> upload, the dashboard card and integration-owned triggers arrive in later phases.

## Requirements

- Home Assistant **2026.10 or newer** (latest stable only — older releases are not supported).
- HACS (recommended) or a manual copy into `config/custom_components/`.

## Installation

### HACS (recommended)

1. Add this repository as a custom repository in HACS (type: Integration).
2. Install **Holiday Automation Controller**.
3. Restart Home Assistant.

### Manual

1. Copy `custom_components/holiday_controller/` into your Home Assistant
   `config/custom_components/` directory.
2. Copy `blueprints/automation/holiday_controller/` into
   `config/blueprints/automation/holiday_controller/` if you want the blueprints.
3. Restart Home Assistant.

### Blueprints

Blueprints must live in the `automation` folder with a subfolder that matches the
blueprint author/domain, i.e.:

```
config/blueprints/automation/holiday_controller/motion_to_routine.yaml
config/blueprints/automation/holiday_controller/holiday_window_condition.yaml
```

They then show up under **Settings → Automations & Scenes → Blueprints**, or can be
referenced directly in YAML (see [Blueprints](#blueprints-1) below).

## Configuration

The integration is configured through the UI (**Settings → Devices & Services → Add
Integration → Holiday Automation Controller**). A `holiday_controller:` block in
`configuration.yaml` is also supported: on first start it is imported into a config
entry and seeds the persistent store. After that the store is the source of truth —
editing the YAML block later has no effect unless you delete and re-add the entry
(which re-imports it into an empty store).

```yaml
# configuration.yaml
holiday_controller:
  holidays:
    - name: Halloween
      date: "10-31"                # fixed date (MM-DD)
      active_hours: "17:00-22:00"  # optional window
      weekdays: [fri, sat, sun]    # optional weekday filter
    - name: Thanksgiving
      date: "11 fourth-thu"        # nth weekday of a month
    - name: Christmas Season
      date:                        # spans work as a mapping
        type: span
        from_month: 12
        from_day: 24
        to_month: 12
        to_day: 26

  routines:
    - id: porch_scare
      condition:                   # all must pass; omit for "always"
        - holiday: Halloween       # date-active + inside that holiday's window
        - weekdays: [fri, sat]
        - light_level: {entity: sensor.porch_lux, below: 25}
      policy: interrupt            # queue | interrupt | skip (default: interrupt)
      actions:
        - turn_on: {entity_id: light.porch}
        - play_sound: {entity_id: media_player.porch, asset: thunder, volume: 0.8}
        - fade:
            entity_id: light.porch
            mode: accelerate       # slow start, rushes to full
            duration: 3
            colors: [black, "#ff6600", "#800080"]
            step_interval: 0.2
        - delay: 8
        - fade: {entity_id: light.porch, mode: fade_out, duration: 5}
        - turn_off: {entity_id: light.porch}
```

### Date rules

| Form | Example | Notes |
|---|---|---|
| Fixed | `"10-31"` | every year |
| nth weekday | `"11 fourth-thu"` | `first`…`fifth` + `mon`…`sun` |
| Mapping | `{type: fixed, month: 12, day: 25}` | explicit form |
| Span (mapping only) | `{type: span, from_month: 12, from_day: 24, to_month: 12, to_day: 26}` | wraps the new year |

Spans written as the string `"12-25 to 01-01"` are rejected with a guiding error —
use the mapping form. Sun tokens (`sunrise`/`sunset`) are **not** supported inside
`active_hours` yet: such a holiday is kept, but logs a warning and has no window.

### Conditions

A list of conditions is an implicit AND. Supported forms:

```yaml
condition:
  - holiday: Halloween                      # date-active AND in its own window
  - time_window: "17:00-22:00"              # explicit clock window (wraps midnight)
  - weekdays: [fri, sat]
  - light_level: {entity: sensor.porch_lux, below: 25}   # or above:
  - not:                                    # NOT(AND(...)) for a list
      - {light_level: {entity: sensor.living_lux, below: 10}}
  - or:
      - {holiday: Halloween}
      - {holiday: Christmas}
```

`light_level` fails closed: a missing, `unknown`, `unavailable` or non-numeric state
counts as **false**.

## Services

All services are under the `holiday_controller` domain and can be called from Developer
Tools, automations, scripts or the dashboard.

| Service | Required fields | Optional fields |
|---|---|---|
| `run_routine` | `routine_id` | `skip_conditions` (bool, default false) |
| `fade` | `entity_id` | `mode`, `duration`, `curve`, `exponent`, `colors`, `from_brightness`, `to_brightness`, `step_interval`, `transition`, `hold`, `cycles`, `pulse_period`, `rate_acceleration` |
| `play_sound` | `entity_id`, `asset` | `volume`, `stop_others`, `await`, `content_type` |
| `stop_sound` | `entity_id` | — |
| `set_volume` | `entity_id`, `volume_level` | — |
| `stop` | — | `entity_id` (cancel fades/routines for specific targets) |

`routine_id` is matched case-insensitively. An unknown id raises a validation error;
if the routine's conditions fail, the call logs at debug level and returns without
starting any action (use `skip_conditions: true` to force a run). Audio assets resolve
to `media-source://holiday_controller/audio/<asset>`; a full URI passed as `asset`
is used as-is.

### Fade modes and curves

- Modes: `fade_in`, `fade_out`, `cycle`, `pulse`. The alias `mode: accelerate` behaves
  like `fade_in` with `curve: accelerate`.
- Curves: `linear`, `ease_in`, `ease_out`, `ease_in_out`, `accelerate`, `decelerate`.
- Multi-color fades pass through the `colors` list across `duration`.
- The default step interval is 200 ms; values below 150 ms log a warning and the
  hard floor is 50 ms (protects Zigbee/Z-Wave meshes from flooding).

## The current-holiday sensor

The integration creates one sensor, `sensor.holiday_automation_controller_current_holiday`.

- **State:** the active holiday name, `upcoming:<name>` when one is within a week, or
  `none`.
- **Attributes:** `active`, `in_window` (is the holiday's window open *now*),
  `active_window` (e.g. `"fri,sat 17:00-22:00"`), `holiday_id`, `name`, `start_date`,
  `end_date`, `days_until`, `days_since`, `holidays_count`.

Trigger your own automations off it, for example:

```yaml
automation:
  - alias: "Turn on porch lights for Halloween"
    triggers:
      - trigger: state
        entity_id: sensor.holiday_automation_controller_current_holiday
        to: "Halloween"
    actions:
      - action: holiday_controller.run_routine
        data:
          routine_id: porch_scare
```

## Blueprints

Both blueprints run `holiday_controller.run_routine`; gating belongs on the routine's
own `condition` list.

### Motion → routine

`holiday_controller/motion_to_routine.yaml` — fire a routine when a motion sensor goes
from one state to another.

```yaml
automation:
  - alias: "Porch scare"
    use_blueprint:
      path: holiday_controller/motion_to_routine.yaml
      input:
        motion_entity: binary_sensor.porch_motion
        routine_id: porch_scare
        from_state: "off"   # default
        to_state: "on"      # default
```

### Holiday window gate

`holiday_controller/holiday_window_condition.yaml` — wrap any trigger and action with
a holiday check and an optional time/weekday window.

```yaml
automation:
  - alias: "Halloween window show"
    use_blueprint:
      path: holiday_controller/holiday_window_condition.yaml
      input:
        triggers:
          - trigger: state
            entity_id: binary_sensor.porch_motion
            to: "on"
        holiday_check: "{{ is_state_attr('sensor.holiday_automation_controller_current_holiday', 'active', true) }}"
        window_start: "17:00"
        window_end: "22:00"
        weekdays: [fri, sat, sun]
        actions:
          - action: holiday_controller.run_routine
            data:
              routine_id: porch_scare
```

The defaults make the gate neutral: `window_start`/`window_end` both `"00:00"` (which
means *any time*) and all seven weekdays. If `after == before`, the time condition is
always true.

> **Careful:** in a blueprint *instance* the input block is `input:` (singular).
> `inputs:` is rejected by Home Assistant with
> `not a valid option, did you mean 'input'?`.

## Limitations (v0.1)

- Palettes are parsed and persisted but named-color lookup inside fades is not wired
  yet — use hex names (e.g. `"#ff6600"`) or HA color names.
- No `routine.busy` sensor yet (the overlap policy is enforced internally).
- The coordinator refreshes every 60 s; window boundaries are not event-driven yet.
- Triggers are driven by blueprints/automations; the integration does not subscribe to
  entity state changes itself (planned).

## Development

```bash
# Dev Home Assistant instance (mounts ./custom_components and ./blueprints)
docker compose -f docker-compose.dev.yml up -d

# Gates (Docker, Python 3.14 — HA 2026.10 needs it)
./scripts/lint.sh          # ruff check + format
./scripts/test.sh          # pytest + coverage floor 90%
./scripts/hassfest.sh      # official hassfest validation
```

See `PLAN.md` for the design, phase roadmap and testing strategy.

## License

MIT
