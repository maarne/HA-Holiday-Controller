# Code review and fix plan

**Reviewed:** 2026-10-20, commit `ced19ad` (clean working tree at review start).
**Scope:** Home Assistant integration, action engines, calendar/windows, persistence,
permissions, audio serving/imports, triggers, sidebar/card, tests and release gates.
**Implementation status:** all twelve user-authorized R1–R12 work items are implemented.
The findings/reproductions below preserve the original review history, not current bugs.
See `tests/test_p1_fixes.py`, `tests/test_p2_*.py` and frontend regressions.

**Post-fix verification:** 549 Python tests passed (97.23% coverage), 92 frontend
tests passed, lint/hassfest/local HACS passed. No live device actions or automatic
rewrite of stored definitions were performed. Reload HA/the integration to activate
the Python changes in an already-running instance.

**P2 verification:** 569 Python tests passed (97.25% coverage), 95 frontend tests passed,
lint/hassfest/local HACS passed. Real HA controls rendered zero delays, target/sound/
await aliases and RGB JSON without dirtying untouched drafts; that isolated browser
fixture intercepted all mutations and was removed. Atomic failure tests inject a failed
file commit in isolated test storage, never the live HA configuration. The rare missing
fifth weekday is skipped; no occurrence is fabricated on another day. Explicit calendar/
preview query horizons still apply. Additional hardening notes remain open separately.

## Historical review verdict (before fixes)

Normal-path functionality is well covered, but **full correctness is not verified**.
The existing tests pass while missing the failures below. Fix the P1 issues before
release, especially the reproduced entity-permission bypass. P1 means high-priority
security, availability or correctness; P2 means important functional/resilience work.
There are **12 fix work items**, some grouping closely related defects.

## Verification performed

| Check | Result |
|---|---|
| Full Python unit/service suite | **527 passed; 97.91% coverage** |
| Frontend suite | **92 passed** |
| Ruff lint/format | Passed; 81 files unchanged |
| hassfest | 1 integration, 0 invalid |
| Repository-local HACS checks | Passed |
| Additional isolated review probes | **15 observations reproduced**, including authorization bypass |
| Live dev HA | All five tabs, admin list APIs, holiday draft preview, actual bounded palette planner, calendar entity availability, delay-only ad-hoc execution |
| Live browser | Valid zero-delay/target-alias editor problems reproduced; console had no errors |
| Live cleanup | No active jobs; original definitions/catalog unchanged; clean editor left on Overview |

The additional probes intentionally assert **observed broken behavior**. Their green
result is evidence of reproducibility, **not** evidence that those behaviors are correct.
They ran outside the repository in the isolated HA pytest container; no production
tests were weakened. The normal suite still has the pre-existing `cache_dir` warning.

Live tests did not control lights/speakers, change overrides, save definitions or
upload/delete assets. The dev catalog currently has no audio, so actual live upload/
playback was not repeated; the existing audio/service/HTTP suites cover those paths.
Real hardware synchronization, every browser/screen reader, sudden power loss and
official GitHub API-backed HACS validation are **not certified by this review**.

## P1 — fix before release

### R1. Public action services bypass entity permissions

**Locations:** `custom_components/holiday_controller/services.py:150–234`,
`runtime.py:65–161`, `actions/lights.py:86–115`, `actions/sound.py:66–178`.

**Reproduced:** using HA's real entity-service permission resolver, a read-only user
is denied `light.turn_on` for a test entity but successfully controls that same entity
through `holiday_controller.run_sequence`. The nested light service receives a new
context with `user_id=None`. The routine's supplied context currently reaches lifecycle
events, not its device calls. Other public action/control paths need the same audit.

**Fix plan:**
- Define authorization at public entry points, before admission, cancellation,
  ownership claims or persistent control changes. Resolve palettes/default players
  and authorize all affected entities, including `stop_others`/managed shutdown targets.
- Preserve an appropriate caller/child HA context through the engine and nested
  device calls. Forwarding context alone is insufficient for direct changes to
  persistent override/master controls: authorize those before committing.
- Keep intentional system-context automations/triggers working; do not silently
  turn all public services into admin-only calls without deciding the API policy.

**Acceptance:** read-only/denied-entity users cannot proxy device or control changes;
authorized users/admins/system triggers still work. Denials cause no partial actions,
cooldown/statistics increments, override writes or cancellation of another user's job.

### R2. Action parameters are not consistently validated or resource-bounded

**Locations:** `parsers.py:219–333`, `services.py:219–335`,
`actions/sequence.py:41–53,248–299`, `actions/fades.py:66–116,168–212` under
`custom_components/holiday_controller/`.

**Reproduced:** `save_routine` accepts `actions: [{delay: "not-a-number"}]`;
`request_routine` accepts it, increments execution totals, then fails in the task.
`spec_from_dict` accepts a fade duration of `1e12`. No enormous plan was allocated
during testing. Non-pulse plans eagerly allocate duration/interval-sized lists on
the HA event loop, making missing limits an availability risk, not just a bad message.

**Fix plan:** implement shared, pure per-action validators/normalizers. Apply them to
interactive saves, ad-hoc execution and prepared runtime steps before any admission
side effect. Check finite numbers, bounds, supported aliases, target shapes/domains,
delay, brightness, durations, intervals, cycles, holds and boolean fields. Use the
same contract for direct services and stored routines. Add an explicit frame/work
budget before allocation; consider queue/step-count limits as separate documented caps.
Do not reject intentional default-player or palette references before resolution.

**Acceptance:** invalid requests return useful validation errors before executing any
earlier step, claiming devices or consuming cooldown. Oversized/non-finite plans are
rejected cheaply; all currently documented valid action forms remain compatible.

### R3. Cancelling the final child step can record successful completion

**Locations:** `actions/sequence.py:225–270`, `actions/fades.py:301–327`,
`actions/sound.py:206–225` under `custom_components/holiday_controller/`.

**Reproduced:** cancel a sequence whose sole/final step is a running fade or awaited
sound. Child tasks catch cancellation and return normally; the parent increments
`completed_steps`, sets `status="done"`, and increments `completed_count`, despite
`cancel_reason="stop_service"`. The current fade-abort check excludes the case where
the parent already has a cancellation reason. A subsequent step often masks the bug.

**Fix plan:** preserve/propagate cancellation across child awaits and check terminal
cancellation before marking a step or sequence complete. Keep exactly-once terminal
events and the original cancellation reason, including pre-start cancellation.

**Acceptance:** final/middle fade and sound cancellations via Stop, Force off,
interrupt and unload all have the correct terminal outcome/count/event. No subsequent
action executes; cancelled steps are not counted as completed.

### R4. Invalid imported entries can break the entire coordinator

**Locations:** `parsers.py:46–133,155–215,492–530`,
`calendar.py:71–109,138–230`, `coordinator.py:419–428` under
`custom_components/holiday_controller/`.

**Reproduced:** imported `{name: Bad, date: "13-01"}` passes `parse_stored` with no
errors, then raises during calendar evaluation. A bad imported date can prevent setup
or make every refresh fail, contrary to the per-entry isolation contract. Interactive
holiday saves validate more strictly. Color/type conversion exception handling also
needs review; catching only `ValueError` is not sufficient for every malformed value.

**Fix plan:** validate usable imported date/field ranges before including a model;
isolate malformed individual entries and report them as invalid/editable. Keep the
existing fail-closed handling of invalid imported windows. Do not silently broaden
conditions or remove stored raw definitions during recovery.

**Acceptance:** one invalid date/color/entry/container cannot hide valid holidays or
block startup. Calendar queries, entities and editor lists remain usable; errors identify
the offending entry. Include setup/reload tests, not only direct parser tests.

## P2 — functional and durability fixes

### R5. Awaited sound can complete before all players finish or after a timeout

**Locations:** `custom_components/holiday_controller/actions/sound.py:206–264`.

**Reproduced:** `_matches(players, ())` returns true when player A is idle even while
player B is playing, despite its documented "no player is playing" contract. A stop
wait returning false on timeout still sets `job.finished=True`; start timeout also
returns without communicating failure to the parent sequence.

**Fix:** use an explicit all-target completion predicate and defined unknown/
unavailable handling; model start/stop timeouts as explicit outcomes rather than
successful completion. Coordinate cancellation changes with R3.
**Acceptance:** asymmetric two/three-player playback, delayed starts, unavailable
players, both timeouts and cancellation cannot advance the sequence prematurely or
fabricate a successful physical playback completion.

### R6. Editing one trigger resets unchanged routines' subscriptions

**Locations:** `custom_components/holiday_controller/triggers.py:69–119`.

**Reproduced:** applying routines A, then A+B, invokes A's remover and reattaches A.
The signature is global and `_remove_all()` replaces every subscription. This can
reset an unrelated state trigger's pending `for:` timer or lose events during churn.

**Fix:** keep signature/remover state per canonical routine ID; diff additions,
changes and deletions. Preserve subscriptions whose trigger definition is unchanged.
**Acceptance:** a pending `for:` on A retains its deadline when B is created/edited/
deleted; changed A detaches once; all remaining subscriptions drain on unload.

### R7. Calendar edge rules disagree with their intended dates

**Locations:** `custom_components/holiday_controller/calendar.py:54–68,138–230`.

**Reproduced:** in UTC on 2026-01-01, a relative `December 31 + 1 day` holiday appears
in `holiday_events` but is not active in `find_active_holiday`, which instead selects
2027-01-01. Runtime ignores previous-year non-span anchors. Also, the fifth Monday
of February 2026 evaluates to **Saturday February 28** because overflow is clamped
to the last calendar day.

**Fix:** share bounded adjacent-year occurrence expansion between runtime, preview
and calendar, accounting for the full allowed ±366-day offset range. Decide and
document missing-fifth semantics (skip nonexistent occurrence is the natural meaning;
last matching weekday is a different policy); never return the wrong weekday.
**Acceptance:** ±offset/New Year/leap-year tests agree across runtime, previews and
calendar; a nonexistent fifth never fires on a different weekday; ordering stays stable.

### R8. Imported routine/holiday IDs are not deduplicated case-insensitively

**Locations:** `custom_components/holiday_controller/parsers.py:504–528`,
`routine_entities.py:127–154`, `runtime.py:56–62`, `sensor.py:114–123`.

**Reproduced:** stored routines `SCARE` and `scare` both survive parsing with no errors.
Execution lookup picks the first, while entity synchronization keys by lowercase and
can select the other. Statistics/cooldown share one key and trigger subscriptions can
be duplicated. Routine replacement can also change stored ID casing, while some busy
comparisons still use exact strings.

**Fix:** use one identity rule for import deduplication, lookup, replacement, trigger
keys and entity busy tracking; preserve stable stored spelling on routine updates as
holiday updates already do. Do **not** change case-sensitive palette semantics.
**Acceptance:** first-defined duplicate behavior is consistent and reported; one set
of triggers/entities/statistics per logical ID; casing edits do not hide running jobs.

### R9. Sound-stop target resolution disagrees with overlap resolution

**Locations:** `custom_components/holiday_controller/actions/sequence.py:297–327`.

**Reproduced:** `{stop_sound: {players: [media_player.a]}}` claims A as an overlap
target but sends `media_stop` with `entity_id: []`. Collection recognizes `players`;
execution's `_targets_from` does not.

**Fix:** normalize supported target aliases once and use the same canonical targets
for validation, permissions, conflicts, ownership and dispatch. Reject unsupported
aliases rather than silently substituting defaults or empty targets.
**Acceptance:** `entity_id`/supported aliases stop precisely the requested players;
empty targets fail validation; conflict and permission sets equal actual dispatch.

### R10. Fade timing and transition dispatch do not match the exposed options

**Locations:** `custom_components/holiday_controller/actions/fades.py:92–116,307–313,371–390`.

**Reproduced:** a 1s fade at 0.25s intervals schedules five sleeps totaling **1.25s**,
because it sleeps after the endpoint frame. Requested `transition: 0.1` is included
for off frames but omitted from every on frame.

**Fix:** distinguish frame timestamps/inter-frame waits from the final hold; do not
add an unintended interval after non-pulse endpoint frames. Forward/document the
transition option consistently. Preserve pulse cadence/safety floors separately.
**Acceptance:** planned waits equal the requested non-pulse duration plus explicit
hold, and tests inspect transition data for both on/off frames. Do not promise device
latency-free wall-clock timing; the planner/simulator and runner should agree logically.

### R11. Guided editor misrepresents valid zero values and action aliases

**Locations:** `custom_components/holiday_controller/panel/holiday-panel.js:1067–1078,1900–1944`.

**Reproduced in live HA, unsaved drafts only:** `{delay: 0}` renders an empty required
Seconds field (`if (!params)` replaces zero with `{}`), so validation blocks it.
`{turn_on: {targets: [light.example]}}` renders empty Lights and fails required-field
validation even though the backend supports the target alias.

**Fix:** distinguish missing/null values from legitimate zero; render effective
canonical/alias values consistently with the server. Preserve unknown raw fields and
JSON buffers. Audit other supported aliases (`players`, `sound`, `await_playback`) and
non-string color lists rather than fixing only these two examples.
**Acceptance:** valid imported/API-authored forms can be opened and saved without
spurious required errors or silent target changes. Add real-DOM checks alongside Node
tests; dirty/undo/JSON behavior must remain intact.

### R12. Three stores do not opt into Home Assistant atomic writes

**Locations:** `custom_components/holiday_controller/store.py:38–40`,
`coordinator.py:60–62`, `audio.py:90`; compare `statistics.py:49–51`.

**Verified against the installed HA Store implementation:** definition, control and
audio stores have `_atomic_writes=False`; only statistics opts in. HA selects direct
UTF-8 writes for the former. The transaction lock/shield protects concurrency and
caller cancellation, **not process interruption during a write**.

**Fix:** opt these stores into atomic writes, retain existing locks/shielding, and
document the distinction between transaction serialization and crash-safe replacement.
**Acceptance:** fault-injected writes preserve a readable old or new store rather
than partial JSON; preserve unknown definition metadata and audio file/catalog ordering.
Do not power-cycle or corrupt the user's live HA configuration to test this.

## Recommended implementation order

1. **Authorization (R1):** first add permanent denied-user regression tests, then fix
   permission/context boundaries for all public device/control services.
2. **Validation and import resilience (R2, R4, R8, R9):** introduce shared action and
   identity contracts; preflight all execution; isolate corrupt legacy entries.
3. **Cancellation/audio/fade lifecycle (R3, R5, R10):** fix terminal semantics and
   waits together; prove events/counters/device call sequences under cancellation.
4. **Scheduling/calendar (R6, R7):** preserve unchanged trigger timers and use a
   consistent occurrence engine. Lock missing-fifth semantics before implementing.
5. **Storage and editor compatibility (R12, R11):** atomic stores and faithful guided
   rendering, with migration/round-trip/focus/undo regressions.
6. **Re-run all gates and safe soak:** no release approval until P1 regressions pass.

Each batch should contain the failing desired-behavior tests and its narrow fix.
Keep the public service API compatible where safe; explicitly document any tightened
validation. No unrelated features, dependency overhaul or automatic migration/deletion.

## Final verification plan after fixes

- Run Python, frontend, lint, hassfest and local HACS gates; maintain ≥90% coverage.
- Use real HA permission resolution for denied users, not only recording handlers
  that omit permission checks. Capture child contexts in device-service tests.
- Test final-step and pre-start cancellation, queued/interrupt/skip admission, failed
  preflight, cooldown invariants, exactly-once events and restart statistics.
- Use fake clocks and multiple independent players for timing and trigger tests.
- Fault-test storage in an isolated HA instance; reload after normal saves and faults.
- Live HA: CRUD/import/preview, native triggers, calendar/date/window boundaries,
  audio upload/authenticated playback/metadata, palettes, override/master volume,
  dashboard/card and keyboard/mobile layouts. Use demo entities only; back up and
  restore definitions, controls, assets and registry state.
- Run an extended safe soak and inspect HA/browser logs. Validate physical multi-player
  behavior on supported hardware separately; grouped dispatch is not a clock-sync test.

## Additional hardening/known limitations

- Sequence debug logging currently includes raw action arguments (`sequence.py:252`),
  and exception logging can include service error text. Redact media URL credentials/
  query tokens before enabling verbose production logging; safe lifecycle event
  metadata does not automatically make all logs safe.
- Exercise platform-unload-failure recovery: teardown currently removes runtime data
  before `async_unload_platforms` reports success. This is a remaining lifecycle risk,
  not an independently reproduced failure in this review.
- The existing native HA selector accessibility findings and HA-sidebar SPA unsaved-
  navigation limitation remain documented in [Accessibility](accessibility.md) and
  [Editor](editor.md); this review does not certify them as resolved.
- Choose a release version/cache-busting policy when releasing. Keeping manifest
  `0.1.0` throughout unreleased development requires manual asset-cache refreshes;
  no version/tag/push is made as part of this review.
  Subsequent user authorization prepared `0.2.0` and the separate manual release
  workflow; actual tags/releases remain operator-triggered.

The user has authorized local commits and GitLab pushes with detailed messages.
Release versions, tags and force pushes still require explicit approval.
