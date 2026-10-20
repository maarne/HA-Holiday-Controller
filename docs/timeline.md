# Routine timeline, live feedback and safe starters

Open **Holiday Controller → Routines** as an administrator. The editor now combines
a visual action timeline, live execution snapshots and guided templates. No new
frontend dependency or separate server is required.

## Action timeline

Actions appear as ordered, numbered cards with icons, target names and duration
labels. Delay and fade durations are explicit; a device transition is labelled as a
device transition, **not** an extra wait. Non-awaited audio starts playback without
waiting; awaited playback has no promised duration/ETA.

- Drag a card's **Drag** handle onto another position to reorder.
- Use **↑ / ↓** instead on touch devices or with the keyboard.
- **Duplicate** deep-copies the whole action, including advanced fields.
- **Collapse / Expand** hides fields without deleting values. Running-step markers
  remain visible on the header. Validation expands an offending collapsed step.
- Undo/redo covers reordering, duplication, additions, deletion and field edits.
- Advanced JSON remains supported. Invalid/unapplied JSON must be valid before
  structural changes; it is never silently replaced by older parsed values.

These are **draft edits**. They do not save, reorder an already-running job or send
device commands. Collapsed state is temporary and may reset after structural edits.

## Live execution

The Routines editor and Overview update about once per second while visible.
HA state changes can prompt an earlier refresh. Polling pauses while the browser
document is hidden and stops when leaving live views or closing the panel; failed
requests back off and retry. Live refresh changes status only: it does not replace
draft fields, selection, raw JSON, focus or undo history.

For each admitted job, the editor shows:

- **Starting** or **Queued** before execution. Queue admission is not a run start.
- Actual current action index/kind and elapsed time since entering that action.
- Completed action count with a **step-based** progress bar, not a guessed time ETA.
- Run ID, cooldown remaining, latest completion/cancellation/failure/interruption,
  and a safe cancellation reason or exception type when available.

An opaque action revision identifies the job's admitted action definition (before
palette/default-player expansion). Timeline
highlights are shown only when the current editor actions match the current saved
actions **and** the running job has that saved revision. If actions were changed,
reordered or saved during a run, a warning replaces those highlights. The running
job continues its original snapshot. Name-only draft edits need not hide highlights.

Several runs of one routine may be pending/running concurrently; each has its own
progress row. Timeline markers can represent several matching active jobs. Completed
markers apply only when all displayed matching jobs have passed that step.

Very fast steps/runs may finish between snapshots. Their terminal statistics still
appear, but the UI does not invent missed frames or claim a physical device finished
its transition/audio. A successful sequence means its awaited calls finished; use
device feedback where physical confirmation is required.

### Accurate run admission

**Save & run now** uses the new admin-only optional-response
`holiday_controller.request_routine` action. It reports:

| Result | Meaning |
|---|---|
| `accepted` | A job was admitted; execution may start shortly |
| `queued` | Admitted behind conflicting work; not started yet |
| `skipped` / `conditions` | Conditions did not match |
| `skipped` / `cooldown` | Cooldown active; remaining seconds included |
| `skipped` / `overlap` | Skip policy rejected conflicting work |
| `skipped` / `force_off` | Controller is forced off |

Accepted responses include `accepted: true`, `status`, `routine_id` and `run_id`.
Skipped responses have `accepted: false`, `status: skipped`, `reason` and, for
cooldown, `cooldown_remaining`. No skipped request increases execution totals or
extends cooldown. Invalid/unknown routines still raise validation errors.

```yaml
action: holiday_controller.request_routine
data:
  routine_id: porch_scare
response_variable: admission
```

This is real execution, **not** a dry run. Conditions, cooldown and overlap apply;
the action offers no condition-bypass field. Existing `run_routine` remains a void
service with its established behavior, including a validation error during Force off.
Lifecycle event names/counting semantics are unchanged.

### Runtime API fields

Admin `list_routines` adds `action_revision`, the true `job_count` and up to 50
`jobs` per routine; the UI labels truncated displays explicitly.
Overview's bounded `jobs` use the same snapshots:

`routine_id`, `name`, `run_id`, `status`, `queued`, `action_revision`,
`step_index` (**zero-based**, null before an action starts), `step_kind`,
`total_steps`, `completed_steps`, `step_elapsed` (monotonic seconds, zero before entry).
`queued` records queue admission; `status` tells whether it is still pending.

Snapshots contain no action arguments, entity targets, media URLs or exception
messages. Fingerprints are opaque identities, not editable definitions. After a
terminal outcome the active job disappears and persistent aggregate statistics
provide the latest result, including the additive `last_reason` field.

## Guided onboarding and templates

The Overview **Quickstart and routine templates** section opens automatically when
there are no valid routines. It links to holiday dates, reusable palettes, sounds
and routine creation; the first three are optional depending on your use case.
An empty Routines editor also shows the template gallery.

Choose a template, explicitly configure its devices/gates, then select
**Create unsaved draft**. Review the generated timeline before saving:

| Template | Behavior |
|---|---|
| **Porch scare** | Selected lights fade orange/purple, optionally a selected sound plays on explicit speakers, then delay and lights off |
| **Christmas ambience** | Selected lights cycle red/gold/green; leaves them on; optional sunset trigger |
| **Motion-triggered sound** | Explicit motion sensor, catalog sound and speakers; volume 0.25, cooldown 60s, skip policy |
| **Safe timeline demo** | Two delays (2s + 1s), no devices/sounds/triggers; cooldown 5s |

**Automatic triggers are OFF by default for every template.** Motion templates do
not attach a trigger unless you opt in. If enabled in the wizard, **saving attaches
the trigger immediately** and effects can run without pressing Run. Without a
selected holiday gate, an enabled trigger is not holiday-restricted. The porch
template requires a motion sensor before opting in; ambience uses sunset.

Lights/speakers are never silently inferred, no sound is selected/imported for you,
and a template never creates a holiday/palette, saves or runs itself. Draft IDs get
an unused case-insensitive suffix when needed. Cancelling/navigation asks before
discarding template setup or existing edits.

New routine drafts use `save_routine` with **`create_only: true`**, checked atomically
under the shared storage lock. This prevents an ID collision from overwriting another
routine, including concurrent creation by another client. Existing API callers still
default to `create_only: false` (explicit create-or-replace); existing editor selections
remain editable normally. `create_only` is a service field, not part of a routine's
definition. If a concurrent client takes the suggested ID, choose a different ID.

See also: [Editor safeguards](editor.md), [Routine semantics](routines.md),
[Events/statistics](observability.md), [Overview and studio](studio.md).
