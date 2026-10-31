# Home Assistant Holiday Automation Controller

A Home Assistant custom integration for holiday-themed automations: define your
holidays, attach **routines** (a choreographed sequence of light/color fades, sounds
and delays), and trigger them from anything in HA — motion sensors, buttons, your own
automations — with holiday/time/weekday gating handled for you.

> **Status:** v0.2.0 prepared — publication requires the manually approved tag/release workflow.
> Shipped: holiday calendar, fades, sound, routines, blueprints, validated audio
> library, dashboard card, persistent overrides/master volume, busy sensors, named
> palettes, integration-owned triggers (no automation needed) and a sidebar routine
> editor. See [CHANGELOG.md](CHANGELOG.md).

Development since v0.1.0: the sidebar now also has a full **Holidays** manager,
so new and existing calendars can be edited without YAML, plus sun-relative holiday
windows such as `sunset-30 to sunrise+15` and Dark/Dusk presets.
Per-routine **cooldown** also prevents repeated manual/motion requests from restarting
an effect; configure seconds in the editor or `cooldown: 60` in a routine definition.
The integration now also exposes a read-only **HA calendar**, correlated routine
**lifecycle events**, and persistent per-routine **run-count/last-run sensors**.
The new **Overview**, **Palettes** and **Audio** tabs add a dashboard, visual palette
designer/browser-only fade simulator, and searchable sound library with local previews
and drag-and-drop uploads. See [Overview and studio](docs/studio.md).
Routines now have a **visual action timeline**, **live step/cooldown feedback**, and
**guided templates** with manual-only defaults, including a device-free demo.

## Documentation

- [Getting started](docs/getting-started.md) — install → first holiday → first routine.
- [Holidays](docs/holidays.md) — visual calendar editor, date rules, management services.
- [Sidebar editor](docs/editor.md) — HA-native controls, draft previews and safer editing.
- [Timeline and templates](docs/timeline.md) — draggable steps, live feedback and safe starters.
- [Accessibility](docs/accessibility.md) — responsive layouts, keyboard navigation and reduced motion.
- [Overview and studio](docs/studio.md) — dashboard, palette designer/simulator and audio browser.
- [HA calendar](docs/calendar.md) — all-day holiday dates, queries and native triggers.
- [Events & statistics](docs/observability.md) — lifecycle events, sensors and persistence.
- [Routines](docs/routines.md) — schema, conditions, steps, overlap policy.
- [Triggers](docs/triggers.md) — fire routines with no automation.
- [Fades](docs/fades.md) — modes, curves, colours, palettes, flood protection.
- [Audio](docs/audio.md) — upload/import, formats and limits, playback.
- [Changelog](CHANGELOG.md) — what changed in each release.

## Requirements

- Home Assistant **2026.10 or newer** (latest stable only — older releases are not supported).
- HACS (recommended) or a manual copy into `config/custom_components/`.

## Installation

GitLab maintainers can publish the GitHub mirror through a manually approved pipeline
job. See [GitHub publication](docs/github-publication.md) for setup and GitLab Free
approval controls. This publishes code, not an automatic HA deployment or release.

### HACS (recommended)

1. Add this repository as a custom repository in HACS (type: Integration).
2. Install **Holiday Automation Controller**.
3. Restart Home Assistant.

> HACS installs from **GitHub**. If your canonical remote is hosted elsewhere (this
> project's origin is a GitLab instance), add the GitHub mirror's URL in step 1 instead.

### Manual

1. Copy `custom_components/holiday_controller/` into your Home Assistant
   `config/custom_components/` directory.
2. Copy `blueprints/automation/holiday_controller/` into
   `config/blueprints/automation/holiday_controller/` if you want the blueprints.
3. Restart Home Assistant.

### Blueprints

Copy the supplied blueprints under HA's `automation` blueprint directory, preserving
the `holiday_controller` subfolder used by the examples:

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
editing the YAML block later has no effect. Removing the entry retains persisted
configuration too. Both holidays and routines can be created/edited in the sidebar
**Holiday Controller** panel (**Holidays** / **Routines** tabs). No YAML or restart is
needed for editor changes, including when the entry was originally added through the
UI. See [Holidays](docs/holidays.md). Re-importing into an existing store is not supported;
use the editor/services instead of clearing storage.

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
use the mapping form. Holiday `active_hours` accepts clock or solar endpoints, e.g.
`"sunset-30 to sunrise+15"`, `{start: sunset, end: "23:00"}`, or presets `dark` / `dusk`.
Solar offsets are minutes (±1440); calculations follow HA's location and timezone.
Unavailable solar events and malformed imported windows fail closed. See
[Solar windows](docs/holidays.md#solar-windows) for overnight/DST/polar semantics.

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
| `fade` | `entity_id` | `palette`, `mode`, `duration`, `curve`, `exponent`, `colors`, `from_brightness`, `to_brightness`, `step_interval`, `transition`, `hold`, `cycles`, `pulse_period`, `rate_acceleration` |
| `play_sound` | `asset` | `entity_id` (defaults from options), `volume`, `stop_others`, `await`, `content_type` |
| `stop_sound` | `entity_id` | — |
| `set_volume` | `entity_id`, `volume_level` | — |
| `stop` | — | `entity_id` (cancel fades/routines for specific targets) |
| `upload_audio` | `file_id` (native file picker) | `name`, `tags`, `default_volume` |
| `import_audio` | `url` | `name`, `tags`, `default_volume` |
| `update_audio` | `asset_id` | `name`, `tags`, `default_volume` |
| `delete_audio` | `asset_id` | — |
| `set_override` | `mode` (`auto`, `force_on`, `force_off`) | `holiday_id` |
| `set_master_volume` | `volume_level` (0–1 multiplier) | — |
| `run_sequence` | `steps` (list) | `policy` |
| `request_routine` | `routine_id` | — (admin only; response reports accepted/queued/skipped) |
| `list_routines` | — | — (returns routines + holidays/palettes/audio/policies) |
| `save_routine` | `routine` (mapping) | `create_only` (admin only; default false, new editor drafts use true) |
| `delete_routine` | `routine_id` | — (admin only) |
| `list_holidays` | — | — (admin only; returns holidays + palettes) |
| `save_holiday` | `holiday` (mapping) | — (admin only; full replacement by `id`) |
| `delete_holiday` | `holiday_id` | — (admin only) |
| `preview_holiday` | `holiday` (mapping) | — (admin only; read-only draft dates/status) |
| `list_palettes` | — | — (admin only; definitions + RGB swatches) |
| `save_palette` | `palette` (mapping) | — (admin only; replacement by case-sensitive ID) |
| `delete_palette` | `palette_id` | — (admin only; does not rewrite references) |
| `preview_palette` | `palette` (mapping) | `simulation` (mode, curve, duration, cycles; admin only, no device actions) |

`run_sequence` runs an ad-hoc ordered list of routine steps (the same step grammar as a
routine's `actions`) without storing a routine. `list_routines`, `save_routine` and
`delete_routine` back the visual editor; see **Routine editor** below.
Holiday management uses the parallel `list_holidays` / `save_holiday` /
`delete_holiday` services; see [Holidays](docs/holidays.md).

`routine_id` is matched case-insensitively. An unknown id raises a validation error;
if the routine's conditions fail, the call logs at debug level and returns without
starting any action (use `skip_conditions: true` to skip those checks). A configured
routine `cooldown` (0–86400 seconds, default 0) gates both manual and triggered runs;
skipped attempts do not extend it. `skip_conditions` and Force on do not bypass it.
Cooldown starts at acceptance (including queue admission), not completion; elapsed
state resets on reload/restart. Admin `list_routines` reports remaining-time snapshots.
See [Cooldown](docs/routines.md#cooldown). Audio assets resolve
to `media-source://holiday_controller/audio/<asset>`; a full URI passed as `asset`
is used as-is.

## Audio library

1. Open **Developer Tools → Actions**, select **Holiday Automation Controller:
   Upload audio**, and use the **Audio file** picker. Select an MP3, WAV, Ogg
   (Vorbis/Opus), FLAC or M4A file, then perform the action. Administrator required.
2. Browse **Media → Holiday Audio** to find and play it. Upload/import action responses
   include its `asset.id` and `media_content_id`; use either the id or that full URI
   in `play_sound.asset` or a routine step.
3. Use `update_audio` to rename, retag, or set default volume; use `delete_audio` to
   remove it. Renaming keeps its id stable; deletion does not rewrite your routines.

**HA API limitation:** the Media panel's native Upload/Delete buttons are only for
“My media”, not custom media sources. Holiday Audio therefore uses HA's native file
picker in Actions, not an Upload button in the Media panel. No separate UI or server
is needed. In YAML, `file_id` is the temporary handle returned by HA's
`POST /api/file_upload`, not a filesystem path; handles are single-use.

```yaml
action: holiday_controller.import_audio
data:
  url: "https://example.com/sounds/thunder.wav"  # replace with a real direct URL
  name: Thunder
  tags: [halloween, outdoors]
  default_volume: 0.6
response_variable: imported
```

Imports allow public HTTP(S) URLs on port 80/443 only: no redirects, credentials,
private-network addresses or localhost. The file extension must match the actual
audio format; renaming a non-audio file to `.mp3` will not work. The maximum size is
20 MiB by default (**Settings → Devices & services → Holiday Automation Controller →
Configure**, 1–100 MiB). Downloads also have a 30-second deadline.

Duplicate content reuses the existing asset, including its name/tags/default volume.
Explicit `play_sound.volume` wins over the asset's default; otherwise catalog sounds
use their saved default (initially 0.8). External URIs retain the player's volume.

Files are private under `config/holiday_audio/`; metadata is stored in
`.storage/holiday_controller_audio`. Back up both. HA serves playback using authenticated
or time-limited signed URLs, **not** a public `/local/` directory. Removing the integration
retains this library so re-adding it does not erase uploads.

### Fade modes and curves

- Modes: `fade_in`, `fade_out`, `cycle`, `pulse`. The alias `mode: accelerate` behaves
  like `fade_in` with `curve: accelerate`.
- Curves: `linear`, `ease_in`, `ease_out`, `ease_in_out`, `accelerate`, `decelerate`.
- Multi-color fades pass through the `colors` list across `duration`.
- The default step interval is 200 ms; values below 150 ms log a warning and the
  hard floor is 50 ms (protects Zigbee/Z-Wave meshes from flooding).

## The current-holiday sensor

The main sensor is `sensor.holiday_automation_controller_current_holiday`.

- **State:** the active holiday name, `upcoming:<name>` when one is within a week, or
  `none`.
- **Attributes:** `active`, `in_window` (is the holiday's window open *now*),
  `active_window` (e.g. `"fri,sat 17:00-22:00"`), `holiday_id`, `name`, `start_date`,
  `end_date`, `days_until`, `days_since`, `holidays_count`.
- **Dashboard attributes:** `override_mode`, `forced_holiday_id`, `master_volume`,
  enabled `holidays` and `routines` (including immediate `busy` state).

Native controls are also available without the custom card:
- `select.holiday_automation_controller_override` — Auto / force on / force off.
- `number.holiday_automation_controller_master_volume` — 0–100%.
- A `binary_sensor` per routine, with its `routine_id` attribute, shows whether a
  job is queued/running. Busy changes are event-driven, not delayed by the calendar tick.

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

The motion blueprint calls `holiday_controller.run_routine`; its routine's own
`condition` list supplies gating. The window blueprint wraps any actions with a gate.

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

## Built-in triggers (no automation needed)

From v0.1.0 the integration also subscribes to routine triggers itself, so a routine can
fire with **no automation and no blueprint**. Add a `trigger` list to a routine; supported
platforms are `state`, `time`, `time_pattern`, `sun`, `event`, `homeassistant`,
`numeric_state` and `webhook`. When a trigger fires, the routine runs through the same
path as `run_routine`, so its `condition` list, the force-off override and the overlap
policy all still apply.

```yaml
routines:
  - id: porch_scare
    trigger:
      - platform: state
        entity_id: binary_sensor.porch_motion
        to: "on"
      - platform: sun
        event: sunset
        offset: "-00:30"
    condition:
      - holiday: Halloween
    actions:
      - play_sound: { asset: thunder }
      - fade: { entity_id: light.porch, mode: fade_in, colors: [orange, purple] }
```

Triggers are validated with HA's own trigger schemas; an invalid trigger is logged and
skipped without stopping the integration. Changing a routine (e.g. via the editor or a
restart) re-registers only what actually changed.

## Routine editor (sidebar panel)

The integration registers a **Holiday Controller** entry in the HA sidebar (same idea as
`panel_custom`). Its **Routines** and **Holidays** tabs provide separate lists and
builders. In the **Routines** tab:

- pick a routine on the left, edit its name/ID, overlap policy, triggers, conditions and
  actions on the right with guided fields;
- any item can be switched to **Advanced (JSON)** to edit the raw mapping when the guided
  form does not cover a case;
- **Save** validates through the same parser as YAML import and returns errors as text;
  **Save & run now** requests execution (conditions/cooldown/policy still apply);
  **Delete** removes it. Native entity pickers, holiday draft previews and editing
  safeguards are described in the [editor guide](docs/editor.md).

Administrator access is required. Saves are atomic and update live trigger subscriptions
without an integration reload. YAML and the blueprints keep working alongside the editor.
In **Holidays**, create/edit/enable/delete holidays with guided date rules, time/weekday
windows, palette and scene, or edit the whole definition as JSON. Calendar changes take
effect immediately. See [Holidays](docs/holidays.md) for reference and deletion semantics.

## Dashboard card

The integration serves its card from HA itself; no npm install or external CDN is needed.

1. In **Settings → Dashboards → Resources**, add
   `/holiday_controller/holiday-card.js?v=1` as a **JavaScript module**.
   Resources may be under the top-right menu; enable Advanced mode in your profile
   if that menu is not visible. Refresh the browser after adding/updating the resource.
2. Edit a dashboard → Add card → **Holiday Controller**, or use:

```yaml
type: custom:holiday-card
entity: sensor.holiday_automation_controller_current_holiday  # optional; auto-discovered
title: Holiday Controller                                   # optional
```

The card includes current/upcoming holiday and countdown, window status, routine
buttons (with live busy indicators), a holiday picker, three-way override, master
volume slider, stop button, and links to HA's audio browser/Actions tool. A simple
visual card editor configures its title and sensor. The integration does **not**
automatically modify your dashboard or resources.

### Manual overrides

- **Auto:** follows the normal date/window rules.
- **Force on:** selects an enabled holiday even outside its date and own window.
  If `holiday_id` is omitted, reuse the previous selection, then the current holiday,
  then the first enabled holiday. Explicit routine `time_window`, `weekdays`, and
  `light_level` checks still apply. Force on does **not** start a routine automatically.
- **Force off:** cancels controller sequences/fades and stops its managed audio;
  turns off light targets claimed by controller runs/fades in this HA session.
  Blocks new routines, fades and sounds, **including** `skip_conditions: true`.
  It does not turn off every light or stop unrelated media players.

Overrides and master volume persist across restart/reload in
`.storage/holiday_controller_controls` (include it in backups).

### Master volume and defaults

The master number/card slider uses percent; `set_master_volume.volume_level` uses
0–1. It **multiplies** explicit/asset volume: an asset at 0.8 with master 50% plays
at 0.4. Changes update controller-managed players without compounding previous
multipliers. For external/legacy sounds with no base volume, the existing player
volume is the baseline when available (otherwise 1); master 100% leaves a newly
started external sound's volume unchanged.

Configure **Default sound players** in the integration's options. They are used when
`play_sound` or a routine's sound step omits targets. Explicit targets always win.
The existing low-level `set_volume` service still sets an absolute player volume.
Saving options reloads the entry: active light jobs are cancelled and managed audio
is stopped so playback is not left behind without its ownership/volume baseline.

### Palettes

Define global named palettes alongside `holidays` and `routines`:

```yaml
holiday_controller:
  palettes:
    - id: spooky
      name: Spooky
      colors: ["#ff6600", "#800080"]
      default: true
  holidays:
    - name: Halloween
      date: "10-31"
      palette: spooky           # or an inline override: [red, orange]
```

For fades, precedence is: explicit `colors` → explicit `palette` id → current
holiday's inline palette/reference → first global `default: true` palette → the
normal brightness-only fade. Example: `fade: {entity_id: light.porch, palette: spooky}`.
Named colors such as `orange` remain built-in color names, not palette labels.
Palette choices and default player targets are snapshotted before a routine starts.

## Limitations (v0.1)

- The panel editor covers the common trigger/condition/action shapes with guided fields;
  anything else is editable as raw JSON per item.
- Only the trigger platforms listed above are supported; other HA trigger types fall back
  to a raw-JSON trigger the engine may reject (shown as an error).

## Development

```bash
# Dev Home Assistant instance (mounts ./custom_components and ./blueprints)
docker compose -f docker-compose.dev.yml up -d

# Gates (Docker, Python 3.14 — HA 2026.10 needs it)
./scripts/lint.sh          # ruff check + format
./scripts/test.sh          # pytest + coverage floor 90%
./scripts/hassfest.sh      # official hassfest validation
./scripts/hacs.sh          # repository-local HACS validation
./scripts/test-frontend.sh # dependency-free Node card + panel smoke tests
```

See `PLAN.md` for the design, phase roadmap and testing strategy.

## License

MIT
