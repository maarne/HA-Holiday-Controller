# PLAN — Home Assistant Holiday Automation Controller

Status: draft v1 (2026-10-19)
Architecture decision: **pure Home Assistant custom component** — no separate server.
All triggers, actions, fades, audio, and UI live inside HA.

### Decisions log (locked before Phase 0)

| Decision | Choice |
|---|---|
| Architecture | Pure HA custom component |
| Name / domain | `holiday_controller` (services, storage keys, media source URIs) |
| Config style | **UI config flow primary**, README YAML supported via import |
| Palette scope | Global palettes; holidays may reference or override |
| Supported HA versions | **Latest stable only** (CI pins current stable) |
| Test environment | Docker locally (dev compose + tests); `.gitlab-ci.yml` shipped, runner enabled later |
| Audio playback | Multi-player sync supported in v1 |
| License | MIT (LICENSE file added in Phase 0) |

### Phase 2 decisions (locked during Phase 2)

| Decision | Choice |
|---|---|
| Shipped services | `fade`, `play_sound`, `stop_sound`, `set_volume`, `stop` (`run_routine`/`run_sequence` deferred to Phase 3/6) |
| Fade curves | `linear`, `ease_in`, `ease_out`, `ease_in_out`, `accelerate` (`t^exponent`), `decelerate` — `exponent` exposed on `FadeSpec`, default **3.0** (resolves §8 Q1) |
| Fade modes | `fade_in`, `fade_out`, `cycle`, `pulse`; `mode: accelerate` = `fade_in` alias that sets `curve=accelerate` unless a curve is given explicitly |
| Frame math | `steps = max(1, floor(duration/interval))`, `frames = steps + 1`; interval recomputed as `duration/steps` |
| Step-interval floor | warn below **0.15 s**, hard clamp at **0.05 s** (`MIN_FADE_STEP_INTERVAL`) |
| Brightness-0 frames | sent as `light.turn_off` (uniform rule: fade_in start and fade_out end both work) |
| External-change guard | per-entity last-5 command history, tolerance **10**; guard reads history at state-echo time, so the command must be recorded **before** awaiting the light service (regression test: echo-during-send) |
| New fade vs. running one | supersedes intersecting fades (`superseded`); a superseded/aborted child aborts its parent sequence |
| Sequence policies | `queue` / `interrupt` / `skip`, default **interrupt** |
| Sound playback | asset id → `media-source://holiday_controller/audio/{asset}` (full URIs pass through); event-driven await of playback start (5 s grace) and stop (300 s timeout) |
| Coverage floor | `--cov-fail-under=90` in CI + `scripts/test.sh` (Phase 2 suite: 97 tests, 96 %) |

### Known gaps (found during Phase 2, not yet fixed)

- **Phase 1 milestone lists "status services"** — no status/query services were ever
  implemented (`sensor.current_holiday` covers some of it). Decide: implement in Phase 3
  or drop from the milestone list.
- **Coordinator does not parse `date_rule`** from stored holidays — holidays loaded from
  storage get `date_rule=None` and are skipped by the calendar engine, so persisted
  holidays are inert until this is wired (Phase 3 data-model work).

---

## 1. Product summary

A custom HA integration that lets you define **holidays** and, for each holiday (or
year-round), attach **routines**: *when something happens (trigger) → do a
choreographed show (actions)* — lights on/off, multi-color fades that speed up,
sounds from uploaded audio files — all gated by "is this holiday active, and is it
inside the allowed window".

### Goals
- Motion (and any HA entity) as a trigger for holiday routines.
- Actions: light on/off, brightness, **multi-color fades** (in / out / accelerating),
  **sound playback** from user-uploaded audio.
- Audio upload through HA's built-in Media panel (no custom backend needed).
- Holiday calendar with fixed and floating dates, active windows (e.g. 17:00–22:00).
- Configured from the HA UI where possible; YAML import for power users.

### Non-goals (v1)
- No standalone web server or cloud component.
- No video/GIF effects, no addressable LED (WLED) pixel patterns — WLED via
  `light.turn_on` still works as a normal light.
- No remote sharing of audio; assets stay local to the HA instance.

---

## 2. Core data model

| Object | Purpose | Example |
|---|---|---|
| **Holiday** | Date rule + active window | `Halloween`: Oct 31, 17:00–22:00, Fri–Sun only |
| **Palette** | Named set of colors (global; holidays reference or override) | `halloween: [#ff6600, #800080, #00ff00]` |
| **Fade profile** | Reusable motion/curve spec | `spooky_ramp`: 3s, ease-in, 3 stops |
| **Audio asset** | Uploaded file + metadata | `thunder.mp3`, duration, default volume |
| **Routine** | trigger(s) + condition(s) + action sequence | motion → sound + accelerating fade |
| **Season** | Ordered holidays with fallback | Thanksgiving → Christmas → New Year |

All objects persist in HA's `.storage/holiday_controller.*` (already git-ignored)
via `homeassistant.helpers.storage.Store`.

### Routine example (target YAML shape)

```yaml
routines:
  - id: porch_scare
    trigger:
      - platform: state
        entity_id: binary_sensor.porch_motion
        to: "on"
    condition:
      - holiday: Halloween            # holiday must be active
      - time_window: "17:00-22:00"    # within holiday window
      - weekdays: [fri, sat]
      - light_level: {entity: sensor.porch_lux, below: 25}
    actions:
      - play_sound: {asset: thunder, volume: 0.8}
      - fade:
          targets: [light.porch, light.hallway]
          mode: accelerate            # slow start, rushes to full
          duration: 3
          colors: [black, "#ff6600", "#800080"]   # multi-stop
          curve: ease_in
          step_interval: 0.2
      - delay: 8
      - fade: {targets: [light.porch], mode: fade_out, duration: 5, curve: linear}
      - turn_off: {targets: [light.hallway], transition: 2}
```

---

## 3. Feature design

### 3.1 Triggers
**Phase 1 (service + blueprint):** routines are executed by calling the service
`holiday_controller.run_routine` from any HA automation. Ship blueprints:
- `motion_to_routine.yaml` — motion sensor → routine, with holiday/window conditions.
- `holiday_window_condition.yaml` — reusable condition helper.

**Phase 3 (built-in engine):** the integration itself subscribes to
`async_track_state_change_event` for routine triggers, so **no HA automation is
needed** — you pick an entity in the UI and it just works.

Trigger platforms: `state` (motion, doors, buttons), `time`, `time_pattern`, `sun`
(sunset/sunrise ± offset), `event` (custom bus events), `webhook`, `homeassistant`
(start/stop), manual (dashboard button / `run_routine`).

Shared condition evaluator: `holiday_active`, `time_window`, `weekdays`,
`light_level`, `and/or/not` groups.

### 3.2 Actions

**Lights**
- `turn_on` / `turn_off` with `transition`, brightness, color.
- Colors accepted as: RGB hex, HS/XY, color-temp Kelvin, or **named palette colors**
  (`color: orange` resolves against active holiday's palette).
- Targets: entities, areas, groups (resolved at runtime).

**Fade engine** (`actions/fades.py`) — the heart of the app:
- Runs as an async task per target group; frames sent at `step_interval`
  (default 200 ms; documented floor of ~3 per second to avoid flooding Zigbee/Z-Wave).
- Modes: `fade_in`, `fade_out`, `cycle` (loop stops), `pulse`.
- Curves: `linear`, `ease_in`, `ease_out`, `ease_in_out`, **`accelerate`**,
  `decelerate`.
  - `accelerate` = "fading that speeds up": output mapped through `t^n (n>1)`, so the
    light creeps then rushes; optionally paired with shrinking step intervals for a
    strobe build-up (`pulse: {rate_acceleration: true}` — flashes get faster).
- **Multi-color**: interpolate through the stop list across the duration
  (RGB interpolation, with a short hold on the final color).
- Cancellation: a new fade on the same target cancels the running one; HA state
  changes made by the user mid-fade take precedence (fade aborts).
- Color math in `lights.py`: hex ↔ HS/XY ↔ RGB conversions (HA's
  `homeassistant.util.color` where possible).

**Sounds** (`actions/sound.py`)
- `play_sound: {asset, volume, players, await: bool, stop_others}` — resolves the
  asset to `media-source://holiday_controller/audio/<id>` and calls
  `media_player.play_media`.
- `stop_sound`, `set_volume`, `duck_lights` (drop light brightness while sound plays).
- Sequential (`await: true`) or parallel with the rest of the sequence.

**Sequences** (`actions/sequence.py`)
- Ordered steps: sound, fade, turn on/off, delay, repeat, parallel groups.
- Executed as a cancellable async task; `routine.busy` sensor exposed so two
  routines can't fight over the same lights (configurable overlap policy:
  `queue` | `interrupt` | `skip`).

### 3.3 Audio upload
- Custom **media source** `media-source://holiday_controller/` registered with
  `async_register_media_source`. HA's Media panel then shows a "Holiday Audio"
  folder **with a native Upload button** — zero custom upload UI needed.
- Storage: `config/www/holiday_audio/<slug>-<hash>.<ext>`; catalog (id, name, tags,
  duration, default volume, sha256) in `.storage/holiday_controller/audio.json`.
- Validation: allow `mp3, wav, ogg, flac, m4a`; configurable size cap (default 20 MB);
  dedupe by hash; safe filename slugs; `audio/*` sniff check on first bytes.
- Extras: `holiday_controller.import_audio` service (fetch from URL), rename/delete
  via media source `delete_media` (HA media source API supports browse/delete; upload
  via `media_source` upload flow).

### 3.4 Holiday calendar
- Date rules: fixed (`10-31`), nth-weekday (`11 fourth-thu`), relative (`12-25 to 01-01`
  spans), computed (`last fri of oct`), and timezone/DST-safe evaluation.
- States exposed on `sensor.current_holiday`: `none | upcoming(<7d) | active | past`,
  attributes: days remaining, active window, season.
- One coordinator (`DataUpdateCoordinator`, 60 s tick + event-driven refresh on
  time-window boundaries) keeps every entity consistent.

### 3.5 UI (inside HA only)
- **Config/options flow** (Settings → Devices & Services) for the basics.
- **Lovelace card** `holiday-card`: current holiday, countdown, routine buttons,
  master volume, override switch (force on / force off / auto).
- **Routine editor**: phase 3 ships a custom panel (JS module served from the
  integration, panel registered the same way `panel_custom` does) for building
  routines visually; YAML remains fully supported.

---

## 4. Repository layout

```
test-project/
├── README.md · PLAN.md · LICENSE · .gitignore
├── custom_components/holiday_controller/
│   ├── __init__.py            # setup/unload, service registration, media source
│   ├── manifest.json          # domain, dependencies: light, media_player
│   ├── const.py
│   ├── config_flow.py         # config + options flow, YAML import
│   ├── coordinator.py         # holiday/window state
│   ├── models.py              # Holiday, Routine, FadeSpec, Palette, AudioAsset
│   ├── calendar.py            # date-rules engine
│   ├── store.py               # .storage persistence
│   ├── condition.py           # condition evaluator (shared by both trigger paths)
│   ├── media_source.py        # browse/upload/delete audio
│   ├── actions/
│   │   ├── lights.py          # color utils + light calls
│   │   ├── fades.py           # fade engine (curves, multi-color, accel)
│   │   ├── sound.py           # playback / volume
│   │   └── sequence.py        # routine runner, cancellation, overlap policy
│   ├── triggers/              # phase 3: built-in listeners
│   ├── services.yaml
│   ├── strings.json · translations/en.json
│   └── panel/                 # phase 3: holiday-card.js, routine-editor.js
├── blueprints/holiday_controller/
│   ├── motion_to_routine.yaml
│   └── holiday_window_condition.yaml
├── tests/                     # pytest + pytest-homeassistant-custom-component
│   ├── test_calendar.py · test_fades.py · test_sequence.py
│   ├── test_media_source.py · test_conditions.py
├── docs/  triggers.md · fades.md · audio.md · routines.md
├── requirements_test.txt
├── docker-compose.dev.yml     # local HA dev instance (see §6.3)
├── config/                    # dev instance HA config — GIT-IGNORED (contains secrets.yaml)
└── .gitlab-ci.yml             # hassfest + pytest + ruff
```

---

## 5. Milestones

| Phase | Deliverable | Est. |
|---|---|---|
| **0 Foundation** | manifest, config entry, storage layer, test harness, CI (hassfest/pytest/ruff) | S |
| **1 Calendar + palettes** | date engine, seasons, `sensor.current_holiday`, status services | M |
| **2 Action core** | light/color utils, **fade engine** (in/out/accelerate, multi-color), sound playback, sequence runner with cancellation | **L** |
| **3 Triggers v1** | `run_routine` service + motion blueprint + condition evaluator | M |
| **4 Audio upload** | media_source with upload/browse/delete, catalog + validation, URL import service | M |
| **5 Dashboard** | `holiday-card`, override switch, volume control, options flow | M |
| **6 Triggers v2** | built-in entity listeners (no automations needed), routine editor panel | L |
| **7 Polish** | docs, translations, hassfest clean, tag `v0.1.0` for HACS | S |

Critical path: 0 → 1 → 2 → 3 → 4. Phases 5–7 can parallelize after 4.

---

## 6. Testing

Three layers, plus CI gates. Strategy is fixed **before** Phase 0 so the scaffolding
includes the test harness from day one.

### 6.1 Unit tests — the workhorse (no HA instance, runs everywhere)

`pytest` + `pytest-homeassistant-custom-component` (provides a real `hass` fixture).
Catches ~90% of bugs before anything touches hardware:

- **Calendar engine** — pure tests: `10-31`, `11 fourth-thu`, DST boundaries, year
  rollover, window edges (event at 16:59 vs 17:00).
- **Fade math** — curves are pure functions: a 3s `accelerate` fade at t=0.5s must be
  dimmer than linear; multi-color interpolation hits stops at exact times; `fade_out`
  ends at 0.
- **Condition evaluator** — holiday × window × weekdays truth table.
- **Audio validation** — oversize rejected, wrong type rejected, dedupe by sha256,
  slug generation.
- **Lifecycle** — config flow, service registration, unload/reload leaks no tasks.

Async timing (fades, cancellation) uses the `freezer` fixture /
`async_fire_time_changed` — tests stay instant and deterministic, no real waits.

### 6.2 Service-level integration tests

Full chain: `run_routine` → sequence → asserted `light.turn_on` /
`media_player.play_media` calls. Assert **frame counts**: a 3s fade @200 ms must send
~15 calls, not 300 (flood-regression guard). Cancellation tests: re-trigger mid-fade →
first task cancelled, lights settle in the right state; unload mid-routine → tasks
cleaned up.

### 6.3 Dev HA instance (hands-on / visual testing)

`docker-compose.dev.yml` mounts `./custom_components` into
`ghcr.io/home-assistant/home-assistant:stable` with `./config` as HA config.

- Use the built-in **`demo:`** integration — virtual color-capable lights and media
  players, so fades/colors are visible with zero hardware.
- Fake motion via **MQTT**: a `binary_sensor` on a state topic, toggled with
  `mosquitto_pub` (docker service in the same compose file).
- `logger: default: info / custom_components.holiday_controller: debug` to watch every
  fade frame, cancellation, and call latency.
- Manual checks per phase via Developer Tools (Services/States): trigger motion →
  sound + slow-then-fast ramp; re-trigger mid-fade → clean abort; override "force off"
  wins over a running routine.

### 6.4 CI — `.gitlab-ci.yml` (3 fast jobs on every push)

1. **ruff** — lint + format
2. **hassfest** — `ghcr.io/home-assistant/hassfest` validates manifest, services.yaml,
   translations
3. **pytest --cov** — coverage floor ≥90% on pure logic (`calendar.py`, `fades.py`,
   `condition.py`)

File ships in Phase 0; **enable the GitLab runner later** — tests also run fully
local (`pytest`, `ruff`, hassfest via docker).

HACS validation added at `v0.1.0` release.

### 6.5 Phase gates

| Phase | Gate before moving on |
|---|---|
| 0 | CI green on a smoke test |
| 1 | Calendar suite passes incl. DST/year-rollover |
| 2 | Curve math + frame-count + cancellation tests; visual check on demo lights |
| 3 | Condition truth table; blueprint passes hassfest |
| 4 | Upload validation suite; real upload via Media panel on dev instance |
| 5–6 | Card smoke tests + manual QA checklist |
| 7 | Full suite + evening soak, logs clean |

---

## 7. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Light flooding (cheap Zigbee bulbs drop frames/messages) | min step interval guard (≥150 ms default, warn below), prefer HA `transition` for 2-segment fades, batch identical calls |
| Fights with user/other automations | cancellation on external state change; overlap policy; expose `busy` sensor |
| Chromecast/media players rejecting formats | documented format list; convert-on-upload only if `ffmpeg` binary present (optional dep) |
| Audio uploads bypass repo ignore rules | uploads land in the **HA instance's** `config/www/` — `/www/` and `.storage/` already in `.gitignore`; if the repo ever mirrors a live HA config, those rules already cover it (will re-audit `.gitignore` whenever a new data path is added) |
| Timezone/DST edge cases in windows | evaluate windows via HA's `async_track_time_change` with local tz, unit tests across DST boundaries |
| Scope creep (video, WLED pixels, TTS) | non-goals above; TTS is the first post-v1 candidate |

---

## 8. Open questions (decide during phases)

1. ~~**`accelerate` default curve exponent** — expose `n` or ship presets?~~
   **Resolved in Phase 2:** expose `exponent` (1–10, default **3.0**) on the `fade`
   service; presets can be layered on later if needed. (See Phase 2 decisions.)
2. **Routine editor:** is the custom panel (phase 6) worth it, or is YAML +
   blueprint enough for your use?
