# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-10-31

### Added

- Separate protected-tag manual release workflow with manifest/changelog and approved
  commit checks, exact tag publishing, retry-safe GitHub Release creation and scoped
  release credentials. Nothing releases automatically when a tag is created.
- GitLab Free-compatible manual GitHub publishing stage: protected default-branch
  push pipelines only, after existing checks, using scoped File credentials and
  verified SSH host keys. Publishes only the tested commit to the GitHub mirror's
  main branch; rejects stale pipelines and never force-pushes or publishes tags.
  Includes isolated fake-git regression tests and an operator setup guide.
- **Responsive/accessibility finishing pass** — container-based sidebar/card layouts,
  wrapping controls and long labels, 44px custom targets, visible themed focus,
  labelled tab panels with manual keyboard activation, editor/timeline/JSON focus
  restoration, described dialogs and native-selector helper forwarding. Textual color
  equivalents, transition-only live announcements, reduced-motion/visibility pausing,
  and dashboard routine buttons that retain identity through live updates. See
  `docs/accessibility.md` for verification and native HA/browser limitations.
- **Visual routine timeline** — numbered action cards, icons/target/duration summaries,
  drag/drop plus keyboard/touch reorder controls, deep duplication and collapsible
  fields. Structural edits preserve JSON and undo history; invalid collapsed steps
  expand for validation.
- **Live execution feedback** — actual step counters/indices, step-based progress,
  queue state, cooldown countdowns and terminal/cancellation feedback without Refresh.
  Live snapshots never overwrite editor drafts; revision checks prevent highlighting
  edited steps as the executing snapshot. No guessed audio/device completion ETA.
- **Safe guided starters** — quickstart checklist and porch/ambience/motion-sound/
  device-free demo templates. Explicit device choices, unsaved drafts, automatic
  triggers off by default, and atomic create-only new routine saves.
- Admin `request_routine` returns admission status/reason without changing the existing
  void `run_routine` contract. `list_routines` includes safe job snapshots/action
  revisions; statistics include the latest cancellation reason.
- **Overview dashboard** — effective holiday/window, next calendar event, live named
  routine jobs, bounded latest-per-routine activity, library counts and master controls.
- **Palette studio** — persistent palette management with normalized swatches,
  gradients, color-stop editing and a browser-only fade simulator using the real frame
  planner. New admin `list_palettes` / `save_palette` / `delete_palette` / `preview_palette`.
  Palette IDs remain case-sensitive; default changes are atomic with shared storage.
- **Integrated audio browser** — search, duration/format/size/tags, native local
  playback, metadata/default-volume editing and sequential drag-and-drop uploads
  through HA's existing authenticated upload and catalog validation APIs. One preview
  at a time, with cleanup/URL revocation, separate from real media-player playback.
- **Editor polish** — HA-native selectors, switches and themed buttons/dialogs,
  friendly-name entity picking with multiple targets, and readable holiday draft
  previews (dates, countdown, enabled state, hours/solar offsets and weekdays).
  New admin-only `preview_holiday` validates without saving or activating anything.
- **Safer editing** — dirty-state indicators and discard warnings, bounded undo/redo,
  inline validation, consistent save notifications, keyboard save, and single-flight
  saves/deletions. All visible JSON is honored on save; malformed/unapplied JSON
  cannot silently fall back to old actions. Imported inferred IDs remain stable
  when renaming display names.
- **HA calendar** — a read-only all-day calendar for enabled holiday date rules,
  including overlapping/cross-year events, native event queries and calendar triggers.
- **Routine lifecycle events** — correlated started/finished/failed events with run
  IDs, source, UTC timestamps, duration and final status, without raw action secrets.
- **Persistent run statistics** — native per-routine count/last-run sensors, aggregate
  completion/cancellation/failure totals, editor summaries and `list_routines` snapshots.
  Batched storage is flushed on unload; entities are added/deleted live with routines.
- **Routine cooldown** — configurable seconds (0–86400, default disabled), shared
  across manual and triggered runs using a monotonic clock. Accepted/queued jobs
  start the interval; rejected attempts do not extend it. Includes editor controls,
  validation and `list_routines` remaining-time snapshots. Duration persists; elapsed
  cooldown resets on reload/restart. Condition bypasses do not bypass cooldown.
- **Sun-relative holiday windows** — sunrise/sunset/dawn/dusk endpoints, signed
  minute or HH:MM:SS offsets, mixed clock/solar windows, Dark/Dusk presets and
  guided editor controls. Uses HA's location/timezone and reschedules boundaries
  after calendar/control/location changes; solar offsets remain accurate over DST.
- Missing polar events and malformed imported windows fail closed rather than
  becoming unrestricted; solar expressions are preserved by storage and sensor UI.
- **Holiday manager** — Holidays/Routines tabs in the sidebar, with a full holiday
  builder (fixed/nth-weekday/span/relative dates, enabled flag, hours, weekdays,
  palette, scene) and whole-definition JSON editing. Changes apply without restart.
- Admin-only `list_holidays`, `save_holiday`, and `delete_holiday` services, with
  validated writes and shared storage locking. Existing YAML-imported holidays are
  editable; UI-only setups no longer require YAML to populate their calendar.

### Fixed

- P2 review findings R5–R12: awaited audio now requires all selected players and fails
  explicitly on start/completion timeout; unchanged trigger subscriptions retain pending
  `for:` timers; calendar/runtime share adjacent-year occurrence expansion and skip
  nonexistent fifth weekdays; imported IDs deduplicate case-insensitively and updates
  preserve stored spelling. Standalone target aliases are normalized before admission.
- Non-pulse fades no longer wait an extra interval after their endpoint, and both on/off
  commands receive requested transitions. Definition/control/audio stores use atomic
  replacement. Guided actions preserve zero delays, aliases and RGB-triplet JSON values
  without dirtying or rewriting untouched drafts.
- P1 review findings: enforce entity-control permissions before public action/control
  effects and retain caller context in nested device calls; validate every action before
  admission with finite bounds and sequence/frame budgets; preserve cancellation outcomes
  when the final fade/sound child swallows task cancellation; isolate invalid imported
  dates/colors/collection shapes without deleting stored definitions.

- Cancelling a queued job no longer cancels its predecessor; jobs cancelled before
  task entry are finalized once. Deferred sequence entry keeps cooldown admission
  atomic before lifecycle-triggered automations can run.
- Boundary refresh callbacks are marked HA event-loop callbacks, avoiding worker-
  thread task creation. Repeated shutdown no longer removes a listener twice.
- **Save & run now** reports a run request rather than promising execution when
  conditions, cooldown or overlap policy may skip the job.
- Precise window-boundary callbacks bypass refresh debouncing; inclusive window
  ends get a follow-up refresh immediately after closing instead of waiting for
  a periodic poll.

## [0.1.0] - 2026-10-19

Initial release. Requires Home Assistant **2026.10** or newer.

### Added

- **Holiday calendar** — fixed dates (`10-31`), nth weekday (`11 fourth-thu`),
  explicit mappings, and spans that wrap the new year; optional per-holiday
  `active_hours` window and `weekdays` filter. `sensor.current_holiday` exposes the
  active/upcoming holiday, window and weekday state.
- **Routines** — named, reusable sequences of light/color fades, sounds and delays,
  with holiday/time/weekday/`light_level` conditions (including `and`/`or`/`not`
  groups) and an overlap policy (`interrupt` / `queue` / `skip`).
- **Fade engine** — `fade_in`, `fade_out`, `cycle`, `pulse` and `accelerate` modes,
  multi-color interpolation, selectable curves and `exponent`, and a
  `step_interval` flood guard. Prefers native `transition` for simple two-segment
  fades.
- **Sound** — `play_sound` / `stop_sound` / `set_volume`, multi-player playback with
  a persistent master-volume multiplier, per-asset default volume and
  `stop_others`.
- **Audio library** — native file-picker `upload_audio`, URL `import_audio`
  (public HTTP(S) only), `update_audio` / `delete_audio`, real format/duration
  validation, size cap, SHA-256 de-duplication and stable ids. Uploads live in a
  private directory and are played back through an authenticated media source.
- **Built-in triggers** — the integration subscribes to routine triggers itself
  (`state`, `time`, `time_pattern`, `sun`, `event`, `homeassistant`,
  `numeric_state`, `webhook`), so routines fire with **no automation** required.
- **Visual routine editor** — a `holiday-panel` entry in the sidebar for building and
  saving routines, with guided fields and a per-item raw-JSON fallback. Admin only.
- **Dashboard card** — dependency-free `holiday-card` with current/upcoming holiday,
  countdown, routine buttons, master volume and a three-way override
  (`auto` / `force_on` / `force_off`), plus a visual card-config editor.
- **Palettes** — global fade palettes referenced or overridden per holiday, with
  per-run snapshots.
- **Blueprints** — `motion_to_routine.yaml` and `holiday_window_condition.yaml`.
- **Config UI** — config/options flow plus one-time import of a
  `holiday_controller:` YAML block.
- **Busy sensors** — a per-routine `binary_sensor` that reflects whether a routine is
  currently running.

[0.2.0]: https://github.com/maarne/HA-Holiday-Controller/releases/tag/v0.2.0
[0.1.0]: https://gitlab.arnefam.com/arnefam/home-assistant-holidays/-/releases/v0.1.0
