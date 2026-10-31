# PLAN — Home Assistant Holiday Automation Controller

Status: implementation and P1/P2 review fixes verified (2026-10-20)
Architecture decision: **pure Home Assistant custom component** — no separate server.
All triggers, actions, fades, audio, and UI live inside HA.

### Current code review / fix backlog

Review of `ced19ad` found 12 fix work items, including a reproduced public-service
entity-permission bypass, invalid/unbounded action validation, incorrect cancellation
outcomes and malformed-import failure isolation. **Do not equate green existing gates
with full correctness/release approval.** Full findings, priorities, reproductions,
acceptance tests and recommended sequence: [Review and fix plan](docs/review-and-fix-plan.md).

Review baseline: 527 Python tests /97.91%, 92 frontend tests, lint/hassfest/local HACS
passed. Additional isolated observations reproduce missing edge cases; live read-only/
delay-only verification left definitions/catalog unchanged. No application fixes have
been applied at the review baseline. The user subsequently authorized the four P1 fixes:
permission/context preflight, bounded shared action validation, final-child cancellation
outcomes and invalid-import isolation. Verification passed: **549 Python tests /97.23%
coverage**, **92 frontend tests**, lint/hassfest/local HACS. Permanent regressions cover
denied users/full affected target sets, caller context, preflight budgets, cancellation
and setup/reload with bad imports. P1 was committed/pushed as `e965ff1`.

The user subsequently authorized all eight P2 items R5–R12. Complete: all-player
playback/timeout outcomes, preserved trigger timers, shared adjacent-year date expansion
with missing fifth weekdays skipped, case-stable IDs, normalized standalone targets,
exact logical fade timing/transitions, lossless zero/alias/RGB editor values, and atomic
definition/control/audio stores. Verification: **569 Python tests /97.25%**, **95 frontend
tests**, lint/hassfest/local HACS. Live real-DOM HA selectors showed correct zero/alias/
RGB values without dirtying drafts or sending mutations; injected failed atomic commits
retained original JSON. Commits/pushes are now user-authorized with detailed messages.
No release version/tag change or hardware-completion certification is implied. Additional
hardening notes in the review document remain separate from these twelve resolved items.

### Approved GitHub distribution pipeline (2026-10-31)

GitLab Free/self-managed remains canonical. A final blocking manual `publish_github`
job is restricted to protected default-branch push pipelines and runs only after all
lint/test stages pass. An eligible human must click Run; this is not a separate
reviewer/two-person approval feature. Protected File credentials are scoped to
`github-publication`. The job publishes exactly the tested SHA to GitHub
`maarne/HA-Holiday-Controller` main with pinned SSH verification, serialization,
stale-pipeline checks and a normal non-force push. No tags, release creation or
automatic HA installation. See [Publication setup](docs/github-publication.md).
Validation: eight isolated publishing regressions and the full **577-test Python
suite /97.25% coverage**, lint/format, shell syntax and documentation links passed.
Real GitLab job execution/SSH access is intentionally left for human approval.

### Version 0.2.0 preparation and gated releases (2026-10-31)

User approved version0.2.0. Manifest/README/changelog prepared; no tag or GitHub Release
created by the assistant. A separate protected stable-tag manual `publish_release`
job follows existing tests, uses `github-release`-scoped SSH File variables +masked
GH_TOKEN, checks manifest/changelog and exact GitLab/GitHub branch-tip commits, pushes
one tag and creates version-section release notes. Matching existing tags/releases are
safe to retry; conflicting tags or unexpected draft/prerelease states are not changed.
Branch and release jobs share serialization. Operator creates the protected tag only
after approving main publication; credentials and first live release remain manual.
See [release steps](docs/github-publication.md#manual-setup-for-the-first-release-v020).
Verification: **589 Python tests /97.25%**, **95 frontend tests**, Ruff lint/format,
hassfest/local HACS, version/changelog and relative-link checks passed. No live
GitHub release call or tag push was performed; real credentials await operator use.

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
| Shipped services | `run_routine`, `fade`, `play_sound`, `stop_sound`, `set_volume`, `stop` (`run_sequence` deferred to Phase 6) |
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

### Phase 3 decisions (locked during Phase 3)

| Decision | Choice |
|---|---|
| Trigger path now | **Service + blueprint only**: `holiday_controller.run_routine` is called from a normal HA automation. Built-in state listeners (no automation needed) are **Phase 6**. |
| `run_routine` fields | `routine_id` (required, matched case-insensitively), `skip_conditions` (bool, default false). Unknown id → `ServiceValidationError`; conditions fail → debug log + return (never raises). |
| Routine conditions | Evaluated by `condition.py` (pure, sync, no HA template engine): `holiday`, `time_window`, `weekdays`, `light_level`, `and`/`or`/`not`. A `holiday: <name>` check means *date-active* **and** inside that holiday's own window/weekdays. |
| `light_level` | Missing / `unknown` / `unavailable` / non-numeric → **False** (fails closed). |
| Boolean groups | A list inside `and`/`or` is a group; `not` with a **list** = `NOT(AND(list))` (HA-style). Empty list → True. Parse errors raise `ValueError` with a human-readable message. |
| Persisted data | `parsers.py` turns stored/YAML dicts into typed `Holiday` / `Routine` / `DateRule` / `ActiveWindow`. The coordinator parses on every refresh; unparseable entries are logged and skipped, and duplicate ids are dropped (first wins). |
| Store seeding | On first setup, if the store is empty and the entry carries imported YAML, the store is seeded once. The store is the source of truth afterwards; re-importing changed YAML requires deleting the config entry (documented, not automated). |
| Sensor extra state | `in_window` (bool, holiday window open *now*) + `active_window` (e.g. `"fri,sat 17:00-22:00"`), both omitted/False when no window is configured. |
| Blueprint mechanics | Only the `!input <name>` YAML tag creates inputs (`{{ input }}` does **not** substitute). Blueprint metadata key is `input:` (singular); a blueprint *instance* uses `use_blueprint: {path: ..., input: {...}}` — `inputs:` is rejected by HA. Blueprints live in `blueprints/automation/holiday_controller/` (folder must equal the blueprint domain). |
| Blueprint gate | hassfest has **no** blueprint check, so the gate is: metadata loads via `Blueprint(..., schema=AUTOMATION_BLUEPRINT_SCHEMA)`, full instantiation through the `automation` component (real discovery + substitution + trigger/condition/action validation), **and** a live load on the dev instance. An entity created as `unavailable` counts as a failure — existence alone is not enough. |
| Blueprint 1 — `motion_to_routine.yaml` | Inputs: `motion_entity`, `routine_id`, `from_state` (default `"off"`), `to_state` (default `"on"`). No gating in the automation — the routine's own conditions gate. `mode: single`, `max_exceeded: silent`. |
| Blueprint 2 — `holiday_window_condition.yaml` | Inputs: `triggers` (TriggerSelector), `holiday_check` (template, default reads `active` attr on the current-holiday sensor), `window_start`/`window_end` (default `"00:00"` = always), `weekdays` (default all 7), `actions`. Conditions = template + time + weekday. |
| Time condition semantics | Wraps midnight; `after == before` means *always true* (chosen neutral default); an empty `weekday: []` passes the schema but fails at runtime → default **all 7**. |
| Sun tokens in windows | Superseded by post-v0.1.0 Feature 2: holiday windows support solar events/offsets. Unavailable events and invalid imported windows fail closed instead of dropping restrictions. |

### Phase 4 decisions

| Decision | Choice |
|---|---|
| Upload UI | Native HA **Actions file selector**, not an invented custom-source Media upload hook; Media panel handles browse/playback (API findings in §3.3). |
| Storage | Private `config/holiday_audio/` plus independent `.storage/holiday_controller_audio`; authenticated/signed playback, not public `www`. |
| Validation | Actual container + duration via HA-provided `mutagen`; 20 MiB default cap (options 1–100); full SHA-256 dedup, stable ids, no conversion/transcoding. |
| Management | Admin-only `upload_audio`, `import_audio`, `update_audio`, `delete_audio`; optional response data. Renames preserve ids. |
| URL imports | Public HTTP(S) only, no redirects, 30 s deadline, size-bounded streaming, connector-time DNS filtering. |
| Lifecycle | Serialize and finish catalog transactions before propagating cancellation; unload joins active writes and rejects late imports before a reload can open a new catalog. |
| Dependencies | Explicit `file_upload`, `http`, `light`, `media_player`, `media_source`. `mutagen` is HA-provided (hassfest rejects listing it in custom manifest requirements). |
| Phase gate | 281 tests, 96.49% coverage; ruff check/format and hassfest green. Live native file-picker upload, restart persistence, Media browse/signed playback, default volume, delete/404 and private-URL rejection verified. |

### Phase 5 decisions

| Decision | Choice |
|---|---|
| Override | Native three-way **select** (`auto` / `force_on` / `force_off`), not an ambiguous two-state switch; `set_override` optionally selects an enabled holiday. Force on bypasses that holiday's date/own window, but explicit routine time/lux/weekday gates remain. |
| Force-off safety | Persist state, block new routine/fade/sound starts (including `skip_conditions`), cancel/join running work, stop managed audio, turn off controller-claimed lights for this session. No blanket all-light/all-player shutdown. |
| Master volume | Persistent 0–100% number plus `set_master_volume` (0–1 multiplier). Scales explicit/asset volume, updates managed players from unscaled baselines, does not compound repeated changes. External sounds use existing player volume if available. |
| Controls store | Independent `.storage/holiday_controller_controls`; complete commits/effects before propagating cancellation; join controls before entry reload. Audio and holiday/routine stores remain separate. |
| Options | Add default media-player targets. Resolve missing sound targets before overlap checks; explicit targets win. Existing fade interval/audio size settings remain. |
| Palettes | Parse global palettes and holiday references/inline overrides. Fade precedence: explicit colors → explicit palette id → holiday palette → first global default → brightness only. Snapshot choices per run; built-in color names are unchanged. |
| Busy state | Event-driven per-routine running binary sensor, plus routine/busy attributes on the main sensor for the card; pending jobs count as busy. |
| Dashboard | Dependency-free `custom:holiday-card` with visual title/entity editor, native HA styling, responsive layout, safe text rendering and no polling. Served at `/holiday_controller/holiday-card.js`; users register the module resource (we never rewrite their dashboards). |
| Tests | Python unit/service suites, dependency-free Node card smoke tests (`scripts/test-frontend.sh`, CI job), and live HA Lovelace/editor/override/volume checks. |
| Phase gate | **304 Python tests, 97.02% coverage; 10 frontend tests; ruff check/format and hassfest green.** Live card/editor, busy updates, cancellation, restart persistence, master multiplication and options/default targets verified. |

### Phase 6 decisions

| Decision | Choice |
|---|---|
| Trigger engine | Integration-owned subscriptions built on HA's generic trigger helpers (`async_validate_trigger_config` / `async_initialize_triggers`) rather than hand-rolled listeners. Supported platforms: `state`, `time`, `time_pattern`, `sun`, `event`, `homeassistant`, `numeric_state`, `webhook`. A trigger schedules the same routine runtime the service uses, so conditions/force-off/overlap policy still gate it. |
| Re-subscription | Subscriptions are keyed by routine id + canonical trigger JSON; the 60 s coordinator refresh is a no-op when nothing changed, and `save_routine`/`delete_routine` attach/detach listeners live — no integration reload. Invalid trigger configs are logged and skipped without failing setup. |
| Shared runtime | Routine execution extracted to `runtime.py` (`async_execute_routine`), called by both `run_routine` and the trigger action. |
| Editor UI | HA sidebar panel registered via `panel_custom.async_register_panel` (guarded by `frontend.async_panel_exists`), served as a dependency-free `holiday-panel` web component with guided trigger/condition/action editors plus a per-item raw-JSON fallback. The module URL is version-suffixed for cache-busting, and only response-returning services are called with `return_response` (`run_routine` is not). `panel_custom` is intentionally **not** a manifest dependency: it would force `frontend` setup, which fails in the pytest harness, while registration itself only needs `hass.data[DATA_PANELS]`. |
| Editor API | New services: `list_routines` (response), `save_routine`/`delete_routine` (admin-only, response), `run_sequence` (normal). Saves are atomic through a coordinator store lock that preserves holidays/palettes; `canonical_routine` keeps raw condition/action mappings so the editor round-trips losslessly. |
| Boundary refresh | Precise event-driven refresh via `async_track_point_in_utc_time` at the next window start/end or date rollover instead of relying on the 60 s tick; naive and aware clocks are normalised through `dt_util.as_utc`. |
| Tests | `tests/test_triggers.py`, `tests/test_routine_editor.py`, `tests/test_boundaries.py`, plus dependency-free Node panel smoke tests run by `scripts/test-frontend.sh`. |
| Phase gate | **337 Python tests, 96.91% coverage; 20 frontend tests; ruff check/format and hassfest green.** Live panel list/create/save/delete, a panel-created routine firing from a state change with no automation, and the sidebar panel rendering verified on the dev instance. |

### Phase 7 decisions

| Decision | Choice |
|---|---|
| Release packaging | `hacs.json` (name, `render_readme`, minimum `homeassistant`) plus a HACS-compliant `manifest.json`. Local brand assets ship under `custom_components/holiday_controller/brand/` (`icon.png` 256², `logo.png`/`dark_logo.png` 512×256) so the HACS “brands” check passes without needing a core-brands entry. |
| Docs | The README stays the quickstart; `docs/getting-started.md` is the hands-on walkthrough, and `docs/routines.md`, `docs/triggers.md`, `docs/fades.md`, `docs/audio.md` are the reference — all cross-linked from the README. `CHANGELOG.md` (Keep a Changelog) records `v0.1.0`. |
| Translations | `strings.json` and `translations/en.json` are kept byte-identical; every `services.yaml` entry has a matching `strings.json` `services` entry (checked) — nothing new to translate for this phase. |
| HACS validation | The official HACS action validates over the GitHub API, so it cannot run against this GitLab remote. `scripts/hacs.sh` re-uses that same action image's **own** schemas (`HACS_MANIFEST_JSON_SCHEMA`, `INTEGRATION_MANIFEST_JSON_SCHEMA`) for the repository-local checks — `hacs.json`, each `manifest.json`, the `brand/icon.png` asset and the README/info file — and a `hacs` CI job runs it. The API-backed checks (topics, description, license, archived, brands CDN) still run with the official action on a GitHub mirror. |
| CI | A `hacs` job joins `ruff`/`hassfest`; the `frontend` job now runs every `tests/frontend/*.test.cjs` (previously only the card file), matching `scripts/test-frontend.sh`. |
| Tests | No new Python suites: the release gate is the full existing suite (coverage floor ≥90%), the frontend suite, ruff, hassfest and the HACS checks, plus an extended dev-instance soak with clean logs. |
| Tagging | Tagging `v0.1.0` is a manual, user-owned step (the assistant never commits or tags). |
| Phase gate | **337 Python tests, 96.91% coverage; 20 frontend tests; ruff (59 files), hassfest (1 integration / 0 invalid) and the HACS checks green; dev-instance soak clean — 25 min / 40 iterations / 88 `holiday_controller` calls, 0 integration errors.** |

### Post-v0.1.0 enhancements (one feature at a time)

User-selected order: **1 → 2 → 3 → 9** from the proposed feature list.

| Feature | Scope | Status |
|---|---|---|
| 1 — Holiday manager | Admin `list_holidays` / `save_holiday` / `delete_holiday`; sidebar Routines/Holidays tabs; full builder + raw JSON; immediate calendar updates | Complete; 378 Python tests / 97.28%, 30 frontend tests; lint/hassfest/HACS green; live create/edit/disable/restart/delete passed |
| 2 — Sun-relative windows | Sunrise/sunset/dawn/dusk offsets for holiday windows; Dark/Dusk presets; accurate boundary scheduling and tests | Complete; 412 Python tests / 97.44%, 32 frontend tests; lint/hassfest/HACS green; live presets/offsets/mixed endpoints/restart/display/delete passed |
| 3 — Routine cooldown | Rate limit separate invocations; existing native trigger `for:` support remains unchanged | Complete; 449 Python tests / 97.55%, 34 frontend tests; lint/hassfest/HACS green; live manual/trigger/expiry/edit/restart/delete checks passed |
| 9 — Calendar, events, statistics | HA calendar entity, routine lifecycle events, last-run/run-count reporting | Complete; 477 Python tests / 97.74%, 35 frontend tests; lint/hassfest/HACS green; live calendar/events/entities/persistence/cleanup passed |

Feature 1 decisions: mirror routine management's admin-only optional-response API,
share the store lock, validate interactive saves strictly, preserve unrelated/unknown
metadata and holiday ordering. Keep IDs stable; deletion does not rewrite routines.
A deleted/disabled forced holiday evaluates inactive until an enabled selection is
chosen or Auto is restored. No implicit fallback and no cancellation of already-running
routines on calendar edits. Documentation lives in `docs/holidays.md` and the setup guide.

Feature 2 decisions: `sunset-30 to sunrise+15` or start/end mappings, offsets in minutes
(±1440) or signed HH:MM[:SS]; Dark = sunset→sunrise, Dusk = sunset→civil dusk. Resolve
through HA's astronomy helper/location, not `sun.sun`'s next-event attributes. Solar
offsets are elapsed UTC durations; overnight ends use their actual next date. Date and
weekday gates use the current local day, preserving clock-window behavior. Missing
polar events and malformed imported windows fail closed. Force on retains its existing
holiday-window bypass. Solar windows apply to holiday active_hours/active_window; explicit
routine time_window conditions remain clock-only. Midnight/endpoint timers refresh
directly (no debouncer delay), and core location/timezone updates request recalculation.

Feature 3 decisions: per-routine `cooldown` in seconds (0–86400; fractions allowed,
default 0 disables), keyed case-insensitively and shared by all invocation sources.
Start at accepted admission (including pending queue jobs); condition failures,
pre-admission validation failures, overlap skips and cooldown skips do not consume or
extend it. Already-queued work is not delayed by cooldown. Stop/cancellation/failure
and Force off/on do not reset it; skip_conditions does not bypass it. Monotonic
entry-owned runtime state survives edits/refreshes; current duration applies to the
last accepted run, even if cooldown was previously disabled. Successful deletion
clears it; reload/restart resets elapsed state but preserves configuration. Add editor
control and list_routines cooldown/remaining snapshots; no extra storage or timers.

Feature 9 decisions (user-selected): read-only **all-day holiday dates**, not timed
execution windows; **persistent per-routine aggregates** rather than session-only
counts or unbounded history. Calendar expands enabled date rules independently of
hours/weekdays/overrides, using exclusive event ends and stable occurrence UIDs.
Count actual execution starts, not queue admission or skipped attempts. Emit correlated
routine_started / routine_finished / routine_failed events; finished is exactly once
for every admitted job (including cancellation before start), with failed an extra
notification sharing the terminal payload. Propagate HA context, expose safe metadata
only, not raw exception/action/audio secrets. Persistent counters/timestamps live in
`.storage/holiday_controller_statistics`, fixed-window batched writes plus unload flush.
Unclean restored running state is marked interrupted without fabricated terminal events.
Deleting/recreating an ID cannot be updated by an old in-flight run. Add native count/
timestamp sensors, editor/API snapshots and live sensor/busy-entity lifecycle management.
Docs: `docs/calendar.md` and `docs/observability.md`. Keep elapsed cooldown session-only.

### Sidebar polish (second feature list: 2, 6, 9)

- **2 — Native HA controls:** HA selectors for text/number/select/boolean/entity;
  domain-filtered entity search and multi-target selection, friendly audio/palette
  names, native themed buttons and accessible themed confirmation dialogs.
- **6 — Holiday preview cards:** unsaved draft preview with enabled badge, current/
  upcoming inclusive date span, countdown, HA timezone, readable windows/solar offsets
  and weekdays. Admin `preview_holiday` is a read-only optional-response action using
  the existing validated Python calendar evaluator, not a duplicate browser engine.
  Debounced requests have generation guards; disabled drafts still preview dates.
- **9 — Safer editing:** actual dirty detection (including invalid/unapplied JSON),
  discard prompts for editor navigation/new/refresh/revert, bounded 100-snapshot
  undo/redo, native beforeunload warning, inline validation and accessible feedback.
  Save uses all current JSON buffers, never stale parsed values. Save/delete controls
  lock during requests; failures retain draft/history. IDs remain stable on rename.
  Browser warning cannot guarantee protection during HA SPA sidebar navigation;
  explicitly documented, no autosave claims. Ctrl/Cmd+S saves; text-field undo retained.
- Complete: **488 Python tests / 97.76% coverage**, **54 frontend tests**; lint,
  hassfest and HACS green. Live native controls/dialogs, disabled solar previews,
  inline date errors, JSON safety, save/delete and precise QA cleanup passed.
  Original definitions unchanged; no integration errors/warnings/tracebacks.
  Docs: `docs/editor.md`, updated setup/holiday/routine guides.

### Overview and studio (second feature list: 1, 4, 5)

- **1 — Overview:** default landing tab, current effective holiday/window, next enabled
  calendar event independent of override, active/queued named routine jobs, master
  controls and library counts. Live status follows controller/statistics entity changes,
  including renamed sensors; Refresh overview reloads all libraries. Latest-per-routine
  activity capped at20 and job display capped at50; true job total retained. No unbounded
  activity/history store. Extend admin list_routines with overview and public audio
  metadata/size limit; no new public HTTP endpoint.
- **4 — Palette studio:** persistent admin list/save/delete/preview_palette actions,
  shared holiday/routine storage lock, stable case-sensitive IDs (matching existing
  runtime), 1–64 validated colors, preserved metadata/order, atomic default clearing.
  Deletion does not rewrite references or alter already-snapshotted fades. Normalized
  swatches/gradients, color pickers/order editing and existing dirty/undo safeguards.
  Pure actual fade planner returns at most121 preview frames for 0.1–30s fade-in/out/
  cycle, with curves/cycles; no actual entity/job/device calls. Explicit browser-only
  animation/scrubbing, reduced-motion support and cleanup on edits/navigation.
- **5 — Audio browser:** searchable names/IDs/tags; duration/MIME/size; native local
  playback through authenticated fetch → blob URL (never tokens in src, never real
  HA players). One preview at a time, starting volume25%, abort/revoke on replacement/
  filtering/navigation/disconnect; autoplay restrictions retain manual Play fallback.
  Stable-ID name/tag/default-volume editing through existing update_audio; sequential
  up-to10-file drag/drop/native uploads through HA file staging + existing upload_audio,
  preserving server content/size/security validation and deduplication. Partial failures
  reported; UI locks during mutations and dirty metadata requires discard approval.
- Complete: **522 Python tests / 97.85% coverage**, **67 frontend tests**, lint/hassfest/
  HACS green. Live palette planning/animation without device jobs, authenticated WAV
  upload/local playback, metadata edits, live overview activity and restart persistence
  passed. Temporary palette/audio/delay-only routine removed, original definitions
  verified by identical before/after hash; registry cleanup automatic; logs clean.
  Docs: `docs/studio.md`, linked from editor, setup, audio, fades and README.

### Timeline, live feedback and onboarding (second feature list: 3, 7, 8)

- **3 — Visual action timeline:** numbered cards/icons, friendly targets and honest
  duration labels, native drag/drop from local handles with draft/token guards,
  keyboard/touch up/down alternatives, deep duplicate, collapse/expand and undo.
  Structural edits validate JSON first; validation expands offending collapsed fields.
  Timeline view edits never mutate admitted jobs or send device commands.
- **7 — Live execution:** actual per-job step index/kind, total/completed counters and
  monotonic current-step elapsed; step-count progress, no guessed playback/device ETA.
  New admin optional-response request_routine reports accepted/queued/skipped with
  conditions/cooldown/overlap/Force-off reasons; legacy void run_routine unchanged.
  list_routines returns action revisions, safe bounded job snapshots and true counts;
  overview uses the same snapshots. No action arguments/media URLs in snapshots.
  Persistent last_reason augments bounded statistics. Client refresh about1s while
  Overview/Routines visible, hidden/disconnect pause,5s error backoff, generation
  guards. Live refresh never replaces draft/JSON/focus/history. Highlights require
  matching current saved actions and the job's pre-expansion definition revision.
  Concurrent/queued jobs and truncated displays are explicit; skipped calls never
  fabricate runs or extend cooldown. No new public per-step bus event/history store.
- **8 — Guided starters:** quickstart checklist, empty-state gallery, explicit-device
  porch/Christmas/motion-sound setup plus delay-only demo. Templates remain unsaved
  drafts, automatic triggers off by default; opt-in triggers carry save-time warnings.
  No inferred lights/speakers/sounds, no automatic uploads/holiday/palette creation,
  no implicit Save/Run. Suggested routine IDs are collision-free case-insensitively;
  create_only service option rejects concurrent ID collisions atomically. Existing
  API save-or-replace callers keep their previous default. Dirty setup/discard guarded.
- Complete: **527 Python tests /97.91% coverage**, **81 frontend tests**, lint/hassfest/
  HACS green; all25 services translated. Live native drag/drop/undo, template defaults,
  three delay-only executions, real step0→1→2→done polling, cooldown skip, revision
  mismatch warnings and preserved dirty draft/native input passed. QA routine/entities/
  registry removed and original definitions restored exactly. No real device effects.
  Docs: `docs/timeline.md` plus editor/setup/routine/statistics/README updates.

### Responsive/accessibility finishing pass (second feature list: 10)

- Complete for the sidebar and dashboard card: container-based reflow, wrapping
  tabs/toolbars/long names, readable spacing/text, 44px custom targets, visible
  theme-aware focus, primary-text selector labels/helpers and forced-color cues.
- Labelled tab panels and manual-activation keyboard tabs (arrows/Home/End, native
  Enter/Space, RTL-aware direction), skip/jump navigation, editor/step/JSON focus
  restoration with generation/user-focus guards, described native modal dialogs.
  Selector hints/errors forwarded into native controls via helper; unique JSON IDs.
- Transitions announced without elapsed/cooldown polling chatter. Color swatches
  have text equivalents. Simulator pauses on scrubber focus, preference changes,
  hidden document and existing view/disconnect cleanup; spoken scrubber values.
  Dashboard buttons retain identity/focus across pending and live state updates;
  status regions avoid unchanged text writes. No backend/API changes or new runtime
  dependency; version stays 0.1.0 and changes remain under Unreleased.
- Verification: **527 Python tests /97.91%**, **92 frontend tests**, lint/hassfest/
  HACS green. Live 40-case sweep (5 tabs ×4 container widths320/375/768/1100 ×normal/
  200% root text) found no overflow/undersized custom controls. Native keyboard tab
  activation, timeline/JSON focus, dialog Escape/return, simulator keyboard pause
  and safe intercepted dashboard request/focus retention passed. Dashboard axe
  audits passed light/dark; panel findings are confined to native HA selector
  internals, documented without monkey-patching or claiming WCAG certification.
  No persisted QA definitions/assets/jobs or real device effects were created.
  See `docs/accessibility.md` for controls, verification and limitations.

### Resolved from the Phase 2 gap list

- ~~**Phase 1 milestone lists "status services"**~~ — **dropped in Phase 3** (user
  decision): the `sensor.current_holiday` state + attributes and the condition
  evaluator cover status. Milestone list updated in §5.
- ~~**Coordinator does not parse `date_rule`**~~ — **fixed in Phase 3**: the coordinator
  now parses stored holidays/routines through `parsers.py`.

### Known gaps (Phase 3, deferred by design)

- ~~**Palettes are accepted but not yet resolved**~~ — resolved in Phase 5 with
  named global palette ids and holiday inline/reference overrides.
- ~~**`routine.busy` sensor** not exposed~~ — resolved in Phase 5 with per-routine
  binary sensors and event-driven dashboard attributes.
- ~~**Window-boundary refresh**: the coordinator ticks every 60 s~~ — **resolved in
  Phase 6**: the coordinator schedules an exact refresh at the next window start/end or
  date rollover (`_next_boundary` + `async_track_point_in_utc_time`).
- ~~**Trigger subscription** (integration-owned listeners, no automation)~~ —
  **resolved in Phase 6** with `triggers.py::TriggerEngine`.
- **YAML re-import**: editing `holiday_controller:` YAML after the entry exists is
  ignored (single instance). Entry removal retains data: re-seeding requires an empty
  holiday/routine store too (back up first; clear only that store with HA stopped).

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
- Audio upload through HA's native Actions file picker, with Media-panel browsing
  (HA's custom-source API limitation is recorded in §3.3).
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
**Shipped in Phase 6 (built-in engine):** the integration itself subscribes to routine
triggers through HA's generic trigger helpers (`triggers.py::TriggerEngine`), so **no HA
automation is needed** — you pick an entity in the UI and it just works. `state`, `time`,
`time_pattern`, `sun`, `event`, `homeassistant`, `numeric_state` and `webhook` are
supported. A subscription fires the same `async_execute_routine` runtime the service
uses, so conditions, force-off and the overlap policy all still apply. Subscriptions are
keyed by routine id + trigger JSON so the periodic coordinator refresh never churns them,
and `save_routine`/`delete_routine` add or drop listeners live.

**Shipped in Phase 3 (service + blueprint):** routines are also executed by calling the
service `holiday_controller.run_routine` from any HA automation. Blueprints shipped:
- `motion_to_routine.yaml` — motion sensor → `run_routine` (the routine's own
  conditions do the holiday/window/weekday gating).
- `holiday_window_condition.yaml` — reusable trigger + holiday/time/weekday gate +
  action wrapper.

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

### 3.3 Audio upload (Phase 4)
- **Verified HA 2026.10 API correction:** custom sources are discovered through
  `media_source.py: async_get_media_source(hass)` (there is no
  `async_register_media_source`). The generic `MediaSource` supports browse/resolve,
  not upload/delete. HA's native Media-panel Upload/Delete controls only support its
  local `media_source` domain. We do not patch HA or pretend those hooks exist.
- **Native upload UI:** Developer Tools → Actions → `holiday_controller.upload_audio`
  uses HA's `file` selector and `/api/file_upload`, then consumes the temporary handle
  through `process_uploaded_file` in the executor. No custom server or frontend.
  The Media panel exposes **Holiday Audio** for browsing and playback, but has no
  custom-source Upload/Delete button. Revisit a Media-panel shortcut in Phase 5.
- **Private storage:** `config/holiday_audio/<slug>-<hash>.<ext>` (not public `www`);
  catalog in `.storage/holiday_controller_audio`. Metadata includes id, name, tags,
  duration, default volume and full SHA-256. Stable ids survive renames.
- **Validation:** MP3/WAV/Ogg (Vorbis/Opus)/FLAC/M4A, extension matched against the
  actual parsed container and a positive duration (HA's built-in `mutagen`). Size cap defaults
  to 20 MiB, configurable in options (1–100 MiB); bounded reads/downloads. Filesystem
  and decoder work use HA's executor; hashed filenames and catalog-id lookups prevent
  traversal. Repeated content deduplicates by full SHA-256 without overwriting metadata.
- **Admin actions:** `upload_audio`, `import_audio` (public URL), `update_audio`
  (name/tags/default volume), `delete_audio`. Optional action responses return metadata
  and the `media-source://holiday_controller/audio/<id>` URI. Playback uses an
  authenticated HA file view (signed URLs for players; supports ranges/HEAD).
- **URL safety:** HTTP(S), port 80/443, no embedded credentials, no redirects, no
  private/loopback/link-local/multicast destinations; DNS results checked by the actual
  connector resolver (prevents rebinding). 30-second timeout, bounded stream, no cookies
  or proxy environment. Content type headers are never trusted as validation.
- **Consistency:** audio catalog is separate from holiday/routine storage; serialized
  mutations + atomic file replacement and Store saves; failed catalog writes preserve
  previous metadata. Delete removes the catalog entry before removing the private file
  (a failed unlink logs an inaccessible orphan). Integration removal retains the library.

### 3.4 Holiday calendar
- Date rules: fixed (`10-31`), nth-weekday (`11 fourth-thu`), relative (`12-25 to 01-01`
  spans), computed (`last fri of oct`), and timezone/DST-safe evaluation.
- States exposed on `sensor.current_holiday`: `none | upcoming(<7d) | active | past`,
  attributes: days remaining, active window, season.
- One coordinator (`DataUpdateCoordinator`, 60 s tick + event-driven refresh on
  time-window boundaries) keeps every entity consistent.

### 3.5 UI (inside HA only)
- **Config/options flow** (Settings → Devices & Services) for the basics.
- **Lovelace card** `holiday-card` (Phase 5): current holiday, countdown, routine buttons,
  master volume, three-way override (force on / force off / auto), audio links.
- **Routine editor (Phase 6)**: a sidebar panel (`holiday-panel`, registered via
  `panel_custom`) for building routines visually — pick a routine, edit triggers,
  conditions and actions with guided fields, or drop to raw JSON per item. Saves go
  through the same admin services (`save_routine`/`delete_routine`/`list_routines`) and
  the same validation path as YAML/public actions; YAML remains fully supported. The
  panel module only builds DOM via `textContent`/`setAttribute`, never `innerHTML`.

---

## 4. Repository layout

```
test-project/
├── README.md · PLAN.md · CHANGELOG.md · LICENSE · hacs.json · .gitignore
├── custom_components/holiday_controller/
│   ├── __init__.py            # setup/unload, service registration, media source
│   ├── manifest.json          # domain, dependencies: light, media_player
│   ├── const.py
│   ├── config_flow.py         # config + options flow, YAML import
│   ├── coordinator.py         # holiday/window state
│   ├── models.py              # Holiday, Routine, FadeSpec, Palette, ActiveWindow
│   ├── calendar.py            # date-rules engine + window evaluation
│   ├── parsers.py             # stored/YAML dicts → Holiday/Routine/DateRule
│   ├── store.py               # .storage persistence
│   ├── condition.py           # condition evaluator (shared by both trigger paths)
│   ├── media_source.py        # lazy HA browse/resolve + authenticated file view
│   ├── audio.py               # private files, validation and persistent catalog
│   ├── audio_download.py      # bounded public-URL fetch with SSRF protection
│   ├── audio_services.py      # admin-only file-selector upload/import/update/delete
│   ├── sensor.py              # current-holiday sensor (state + attributes)
│   ├── select.py · number.py  # persistent override + master volume controls
│   ├── binary_sensor.py       # per-routine busy state via dispatcher
│   ├── palettes.py            # validation and per-run color/default-target snapshot
│   ├── runtime.py             # phase 6: shared routine execution (service + triggers)
│   ├── triggers.py            # phase 6: built-in trigger engine (HA trigger helpers)
│   ├── actions/
│   │   ├── lights.py          # color utils + light calls
│   │   ├── fades.py           # fade engine (curves, multi-color, accel)
│   │   ├── sound.py           # playback / volume
│   │   └── sequence.py        # routine runner, cancellation, overlap policy
│   ├── services.yaml
│   ├── strings.json · translations/en.json
│   ├── brand/                 # phase 7: local HACS/HA brand assets
│   │   └── icon.png · logo.png · dark_logo.png
│   └── panel/                 # phase 5/6 JS
│       ├── holiday-card.js    # card + visual card-config editor
│       └── holiday-panel.js   # sidebar routine editor
├── blueprints/automation/holiday_controller/
│   ├── motion_to_routine.yaml
│   └── holiday_window_condition.yaml
├── tests/                     # pytest + pytest-homeassistant-custom-component
│   ├── test_calendar.py · test_conditions.py · test_parsers.py · test_routines.py
│   ├── test_blueprints.py · test_sensor.py · test_fades.py · test_sequence.py
│   ├── test_services.py · test_media_source.py · test_init.py
│   ├── test_triggers.py · test_routine_editor.py · test_boundaries.py
│   └── frontend/               # node:test smoke tests (card + panel)
├── dev/mosquitto.conf         # fake-motion MQTT broker config (§6.3)
├── docs/  getting-started.md · routines.md · triggers.md · fades.md · audio.md
├── scripts/  lint.sh · hassfest.sh · hacs.sh (+ hacs_validate.py) · test.sh · test-frontend.sh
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
| **1 Calendar + palettes** | date engine, seasons, `sensor.current_holiday` (status services **dropped in Phase 3** — sensor + condition evaluator cover status) | M |
| **2 Action core** | light/color utils, **fade engine** (in/out/accelerate, multi-color), sound playback, sequence runner with cancellation | **L** |
| **3 Triggers v1** | `run_routine` service + condition evaluator + both blueprints + store parsing | M |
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
- **Blueprints** — metadata loads via `Blueprint(..., AUTOMATION_BLUEPRINT_SCHEMA)` and
  each blueprint is instantiated through the real `automation` component (discovery,
  `input:` substitution, full trigger/condition/action validation). Assert the
  resulting automation is **available** — a failed instantiation still creates the
  entity, but as `unavailable`.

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
  `mosquitto_pub` (docker service in the same compose file). **Not wired yet** — the
  MQTT integration still needs adding once via the UI (Settings → Devices & services);
  until then, trigger with any state change (e.g. a demo light or `input_boolean`).
- Blueprints are mounted from the repo: `./blueprints:/config/blueprints`
  (folder layout `automation/holiday_controller/*.yaml`). Note the mount hides HA's
  stock `homeassistant/*` blueprints from the running container, **and** HA copies its
  own bundled blueprints into the mounted folder — the stock paths
  (`blueprints/{automation,script}/homeassistant/`) are therefore `.gitignore`d.
- `logger: default: info / custom_components.holiday_controller: debug` to watch every
  fade frame, cancellation, and call latency.
- Manual checks per phase via Developer Tools (Services/States): trigger motion →
  sound + slow-then-fast ramp; re-trigger mid-fade → clean abort; override "force off"
  wins over a running routine.

### 6.4 CI — `.gitlab-ci.yml` (5 jobs on every push)

1. **ruff** — lint + format
2. **hassfest** — `ghcr.io/home-assistant/hassfest` validates manifest, services.yaml,
   translations
3. **hacs** — `ghcr.io/hacs/action` image runs `scripts/hacs_validate.py` for the
   repository-local HACS checks (hacs.json, manifest.json schemas, brand assets,
   information file)
4. **pytest --cov** — coverage floor ≥90% on pure logic (`calendar.py`, `fades.py`,
    `condition.py`)
5. **frontend** — Node built-in tests for card rendering, API calls, disabled/error
    states, busy indicators, safe text rendering and visual editor events (no npm deps).

File ships in Phase 0; **enable the GitLab runner later** — tests also run fully
local (`pytest`, `ruff`, hassfest, HACS via docker).

**HACS validation (Phase 7):** the API-backed half of the official HACS action (topics,
description, license, archived, brands CDN) requires a GitHub repository, so it runs on a
GitHub mirror. The GitLab CI job and `scripts/hacs.sh` cover everything checkable from the
repository contents, using the action image's own schema objects. For the mirror itself,
`.github/workflows/validate.yml` runs the official `hacs/action` (integration) and
`home-assistant/actions/hassfest`.

### 6.5 Phase gates

| Phase | Gate before moving on |
|---|---|
| 0 | CI green on a smoke test |
| 1 | Calendar suite passes incl. DST/year-rollover |
| 2 | Curve math + frame-count + cancellation tests; visual check on demo lights |
| 3 | Condition truth table; blueprints instantiate through HA's automation component (hassfest has no blueprint check) **and** load live on the dev instance |
| 4 | Upload validation + permissions + persistence suites; real native file-picker upload on dev instance, then Media-panel browse/playback (generic custom-source upload is not supported by HA) |
| 5 | Card + override + volume smoke tests; manual QA checklist |
| 6 | Python suites for triggers/editor/boundaries + Node panel smoke tests; live panel list/create/save/delete and a motion trigger firing with no automation |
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
2. ~~**Routine editor:** is the custom panel (phase 6) worth it, or is YAML +
   blueprint enough for your use?~~
   **Resolved in Phase 6:** shipped the visual editor as a sidebar panel, backed by the
   same validation/execution path as the public services; YAML + blueprints remain
   supported alongside it. (See Phase 6 decisions.)
