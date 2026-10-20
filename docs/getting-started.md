# Getting started

A hands-on walkthrough: from an installed integration to a holiday routine that fires
from a motion sensor — with no separate server and no automation required.

If you only read one page, read this one. The deeper reference lives in
[routines.md](routines.md), [triggers.md](triggers.md), [fades.md](fades.md) and
[audio.md](audio.md).

**What you get:** a holiday calendar, routines (a choreographed sequence of light/colour
fades, sounds and delays), built-in triggers so routines fire themselves, a validated
audio library, a dashboard card, and a sidebar routine editor — all inside Home
Assistant.

---

## 1. Install

Requires **Home Assistant 2026.10 or newer**.

### With HACS (recommended)

1. In HACS, open the three-dot menu → **Custom repositories**.
2. Paste the repository's **GitHub** URL, choose type **Integration**, and add it.
   *(HACS installs from GitHub. If your canonical remote is hosted elsewhere — this
   project's origin is a GitLab instance — use the GitHub mirror's URL.)*
3. Search for **Holiday Automation Controller**, install it, and **restart Home
   Assistant**.

### Manually

1. Copy the integration into your config:

   ```
   <config>/custom_components/holiday_controller/
   ```

2. *(Optional)* copy the blueprints if you want them:

   ```
   <config>/blueprints/automation/holiday_controller/
   ```

3. **Restart Home Assistant.**

---

## 2. Add the integration and define a holiday

Holidays and routines can both be created in the sidebar editor — no YAML required.

1. Go to **Settings → Devices & services → + Add Integration**, search for
   **Holiday Automation Controller**, and add it (single instance, no required fields).
2. Open **Holiday Controller** in the sidebar (administrators only).
3. Select **Holidays → New holiday**. Enter a name, such as `Halloween`.
4. Choose **fixed**, month **10**, day **31**. Optionally set hours to `17:00-22:00`
   and weekdays to `fri,sat,sun`. Leave them blank for all day/every weekday.
   For sunset-driven effects, choose **Window preset → Dark** or set custom solar
   endpoints such as `sunset-30 to sunrise+15`; use HA's configured location.
5. Click **Save holiday**. The calendar and dashboard update immediately, without a
   restart. Reopen a holiday to change its date, window, palette, scene or enabled flag.

The guided builder also supports nth weekdays, date spans (including across New Year),
and offsets from a fixed date. **Edit as JSON** exposes the whole definition. See
[Holidays](holidays.md) for details and the management services.

IDs are generated from names; keep the same ID when editing so routine references stay
stable. Deleting a holiday does not delete routines. A condition naming that holiday no
longer matches; if it was forced on, select another holiday or return to Auto.

### Optional: one-time YAML import

If you prefer YAML, put your holidays (and optional routines) in `configuration.yaml`
**before adding the integration**, then restart. Home Assistant creates the entry and
imports the block once. For example:

```yaml
holiday_controller:
  holidays:
    - name: Halloween
      date: "10-31"
      active_hours: "17:00-22:00"
      weekdays: [fri, sat, sun]
```

### Verify

Under **Developer Tools → States**,
`sensor.holiday_automation_controller_current_holiday` shows `Halloween` while today is
date-active (October 31), `upcoming:Halloween` when the next holiday is within a week,
and `none` otherwise. Its `active` and `in_window` attributes tell you whether the
holiday's date is active and whether the time/weekday window is open right now.

You now have these entities plus a **Holiday Controller** entry in the **sidebar** (the
holiday/routine editor, administrators only):

| Entity | What it is |
|---|---|
| `sensor.holiday_automation_controller_current_holiday` | Active/upcoming holiday, window and weekday state |
| `select.holiday_automation_controller_override` | `auto` / `force_on` / `force_off` |
| `number.holiday_automation_controller_master_volume` | Global sound volume (0–100 %) |
| `calendar.holiday_automation_controller` | Read-only all-day calendar of enabled holiday dates |

Open HA's **Calendar** panel or add a native calendar card to see your holidays.
Dates remain visible independently of active hours and controller overrides. See
the [calendar guide](calendar.md).

> **After the first start the store wins.** Editing this YAML block later has no effect.
> Use the sidebar editor for subsequent changes, even if the integration was originally
> added through YAML. There is no need to clear storage or remove/re-add the integration.

More holiday shapes:

```yaml
holiday_controller:
  holidays:
    - name: Thanksgiving
      date: "11 fourth-thu"                 # 4th Thursday of November
    - name: Christmas Season
      date:                                # a span (wraps the new year)
        type: span
        from_month: 12
        from_day: 24
        to_month: 1
        to_day: 2
    - name: Weekend lights
      date:                                # the whole of December…
        type: span
        from_month: 12
        from_day: 1
        to_month: 12
        to_day: 31
      weekdays: [sat, sun]                 # …but only on weekends
```

See the README for every date rule (`"10-31"`, `"11 fourth-thu"`, mappings, spans).

---

## 3. Create a routine

A **routine** is a named sequence: optional triggers, optional conditions, and ordered
actions. You can write it in YAML (above, in the same block) or build it visually.

### Option A — the visual editor (no YAML)

1. Open **Holiday Controller → Routines** in the sidebar.
2. Click **New routine**, give it an id like `porch_scare`.
3. Add **actions**: e.g. *Turn on* `light.porch`, then *Fade* with mode `accelerate`,
   then *Delay 8* s, then *Fade out*, then *Turn off*.
4. *(Optional)* add a **condition** — e.g. holiday `Halloween`.
5. *(Optional)* add a **trigger** — e.g. state `binary_sensor.porch_motion` → `on`.
6. Optionally set **Cooldown (seconds)**, e.g. `60`, to ignore repeat requests for
   one minute after a run is accepted. `0` disables it. Manual and triggered runs share
   the timer; it resets on integration reload/restart, while the setting persists.
7. Click **Save**. With a trigger attached, the routine now fires **by itself** — no
   automation needed. **Save & run now** saves and tries it immediately.

The editor covers the common shapes with guided fields; anything unusual can be edited
as raw JSON per item.
Fields now use HA's native controls and searchable entity pickers. Holiday drafts
have date/window/countdown previews; both editors offer unsaved-change indicators,
undo/redo and inline validation. See the [editor guide](editor.md) for safeguards
and keyboard shortcuts.

Each saved routine also gets **run count**, **last run** and **busy** entities, without
a restart. The count increases when execution actually starts; skipped/cooldown requests
do not count. Counts/timestamps survive restarts. The editor updates step progress,
cooldown and terminal feedback live. For a device-free first test, choose the **Safe
timeline demo** template. Other templates are unsaved/manual-only until you explicitly
enable triggers and save. See [Timeline and templates](timeline.md) and
[events and statistics](observability.md).

### Option B — YAML

Routines live under the **same** `holiday_controller:` key as your holidays — one block,
two lists. The whole block is imported on the **first** start, so if you plan to author
routines in YAML, include them the first time; afterwards use the sidebar editor (which
writes straight to the store).

```yaml
holiday_controller:
  routines:
    - id: porch_scare
      name: Porch Scare
      trigger:
        - platform: state
          entity_id: binary_sensor.porch_motion
          to: "on"
      condition:
        - holiday: Halloween
      policy: interrupt
      actions:
        - turn_on: {entity_id: light.porch}
        - play_sound: {entity_id: media_player.porch, asset: thunder, volume: 0.8}
        - fade:
            entity_id: light.porch
            mode: accelerate
            duration: 3
            colors: [black, "#ff6600", "#800080"]
        - delay: 8
        - fade: {entity_id: light.porch, mode: fade_out, duration: 5}
        - turn_off: {entity_id: light.porch}
```

`actions`/`steps` run in order. Conditions are an implicit **AND** and gate every run —
including triggered ones. Parts you can copy from:

- **Actions:** `turn_on`, `turn_off`, `fade`, `play_sound`, `stop_sound`, `delay`.
- **Conditions:** `holiday`, `time_window`, `weekdays`, `light_level`, `and`/`or`/`not`.
- **Triggers:** `state`, `numeric_state`, `time`, `time_pattern`, `sun`, `homeassistant`,
  `event`, `webhook`. See [triggers.md](triggers.md).

Full grammar: [routines.md](routines.md).

---

## 4. Run it

| Way | How |
|---|---|
| **Trigger** | Add a `trigger:` to the routine (fire-and-forget; no automation). |
| **Service** | Developer Tools → Actions → `Holiday Automation Controller: Run routine`, `routine_id: porch_scare`. |
| **Card button** | Add the dashboard card (below) and press the routine's button. |
| **Editor** | **Save & run now** in the sidebar editor. |

Try it without any hardware: HA's `demo:` integration gives you virtual lights and media
players, and any `input_boolean` works as a fake motion sensor.

> A triggered run is gated exactly like a manual one. If the routine's conditions fail,
> nothing starts. Use `skip_conditions: true` on `run_routine` to force one run.
> This skips conditions only — it does not bypass cooldown or Force off.

---

## 5. Add the dashboard card

The integration ships a dependency-free card; it does **not** touch your dashboards for
you.

1. Go to **Settings → Dashboards → ⋮ → Resources → + Add resource**.
2. URL: `/holiday_controller/holiday-card.js`, type **JavaScript module**, and save.
   *(Add `?v=<version>` to bust caches after an update if your browser is stubborn.)*
3. Edit a dashboard, **Add card → Manual**, and paste:

   ```yaml
   type: custom:holiday-card
   entity: sensor.holiday_automation_controller_current_holiday  # optional, auto-detected
   title: Holiday Controller                                     # optional
   ```

The card shows the current/upcoming holiday and countdown, routine buttons with live
busy indicators, a holiday picker, the three-way override, a master-volume slider, a stop
button, and links to HA's audio browser/actions. It has a simple visual editor for the
title and sensor.

---

## 6. Add a sound (optional)

1. Go to **Developer Tools → Actions → Holiday Automation Controller: Upload audio**.
2. Use the **Audio file** picker (MP3, WAV, Ogg, FLAC or M4A). It returns an `asset` id.
3. Browse and preview under **Media → Holiday Audio**.
4. Reference it in a routine step or the `play_sound` service with
   `asset: <id-or-media_content_id>`.

The library de-duplicates identical files (SHA-256), enforces a size cap you can raise in
the integration's **Configure** options, and can also import from a public URL. Details:
[audio.md](audio.md).

---

## 7. Fine-tune

- **Override** (`select.holiday_automation_controller_override` or the card):
  `auto` follows the calendar, `force_on` selects a holiday even outside its dates,
  `force_off` cancels running routines/fades and stops managed audio and blocks new ones
  (including `skip_conditions: true`).
- **Master volume** (number entity or the card slider): multiplies every sound's volume.
- **Options** — **Settings → Devices & services → Holiday Automation Controller →
  Configure**:
  - *Fade step interval* (seconds; default `0.2`, floor `0.05`) — raise it if cheap
    Zigbee/Wi-Fi bulbs drop frames.
  - *Audio max size* (MiB).
  - *Default sound players* — used when a sound step/call omits targets.
- **Blueprints** (if you copied them) appear under
  **Settings → Automations & Scenes → Blueprints**: `motion_to_routine` and
  `holiday_window_condition`.

---

## 8. Troubleshooting

| Symptom | Check |
|---|---|
| Routine never runs | Are its conditions satisfied, cooldown expired, and override not `force_off`? Are the targets reachable? `list_routines` reports remaining cooldown seconds. |
| Trigger does nothing | The routine must list the trigger. Test the platform (e.g. `state` `to: "on"`) — an invalid trigger is logged and skipped, the routine is kept. |
| Sensor shows `none` | No holiday is active or upcoming. Open the Holidays tab and check its date and enabled flag. YAML is imported only once (§2). |
| Sound doesn't play | Is the asset uploaded and its format supported? Are default players configured, or targets given? Watch **Settings → System → Logs** for `holiday_controller`. |
| Card shows an error | Register the resource as a **JavaScript module** (§5), then hard-refresh the browser. |
| Changed my YAML, nothing happened | Expected after first start — use the Holidays/Routines tabs to edit the stored configuration (§2). |

Enable debug logging when reporting a problem:

```yaml
logger:
  default: warning
  logs:
    custom_components.holiday_controller: debug
```

---

## Where things are stored

The sidebar now opens on **Overview**. Use **Palettes** to save reusable color sets
and safely simulate fades, and **Audio** to upload/search/edit sounds and preview
them locally. These previews never control lights or HA media players. See the
[Overview and studio guide](studio.md).

| Data | Location | In backups? |
|---|---|---|
| Holidays & routines | `.storage/holiday_controller` | yes |
| Audio metadata | `.storage/holiday_controller_audio` | yes |
| Uploaded audio files | `<config>/holiday_audio/` | yes |
| Override & master volume | `.storage/holiday_controller_controls` | yes |
| Routine totals/latest timestamps | `.storage/holiday_controller_statistics` | yes |

Removing the integration keeps this data, so re-adding it does not erase your setup.

Next: the [routines](routines.md), [triggers](triggers.md), [fades](fades.md) and
[audio](audio.md) references, and the [changelog](../CHANGELOG.md).
