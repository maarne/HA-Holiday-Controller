# Routines

The sidebar uses HA-native entity pickers and editing controls, with undo/redo,
inline errors and unsaved-change safeguards. See [Sidebar editor](editor.md).
Actions now have a draggable numbered timeline, duplication/collapse controls and
live progress. Guided templates create unsaved drafts with automatic triggers off
by default; see [Timeline and templates](timeline.md).

A **routine** is a named, reusable sequence: an optional set of triggers, an optional
list of conditions, and an ordered list of actions (steps). Routines can be stored in
`configuration.yaml` (imported on first start), created by the visual editor, or saved
through `holiday_controller.save_routine`.

## Schema

### Execution safety limits

Definition, control and audio-catalog stores now use Home Assistant atomic file
replacement as well as existing transaction locks/cancellation shielding. This keeps
a failed replacement from leaving partially written JSON; it is not a guarantee
against every filesystem/hardware failure. Stored data shapes and versions are unchanged.

Every action is preflighted before admission or any earlier action executes. Invalid
requests do not consume cooldown or execution counts. Interactive saves use the same
validators; invalid imported actions remain inspectable but cannot execute.

- At most **256 steps**, **64 colors per fade** and **72,001 planned fade frames**
  per sequence (pulse steps reserve their existing 2,000-frame cap).
- Delay: finite **0–86,400s**; fade duration **0.1–3,600s**, hold **0–3,600s**,
  transition **0–300s**, cycles **1–100**. Non-finite numbers and boolean numerics fail.
- Light actions require light entities; sound actions require media-player entities.
  Sound targets may be omitted only when configured default players can resolve them.
- Public actions check HA entity-control permissions for the full effect set before
  admission, including conflicting jobs they would cancel and stop-other-player targets.
  Override/master controls additionally check the controller select/number and managed
  affected entities. Device calls retain the originating HA user context; system
  automations retain system context.

These limits tighten previously under-validated API inputs. Existing stored raw
definitions are not silently deleted or rewritten when validation rejects execution.

```yaml
routines:
  - id: porch_scare           # required, unique, matched case-insensitively
    name: Porch Scare         # optional display name
    trigger: [ ... ]          # optional — see triggers.md (fires the routine itself)
    condition: [ ... ]        # optional — ALL must pass, or the run is skipped
    policy: interrupt         # queue | interrupt | skip (default: interrupt)
    cooldown: 60              # optional seconds between accepted runs (default: 0)
    actions: [ ... ]          # ordered steps, alias: steps
```

`id` is required and must be unique. If `name` is omitted it defaults to the id.

## Conditions

A condition list is an implicit **AND**. Supported forms:

```yaml
condition:
  - holiday: Halloween                       # date-active AND inside its own window/weekdays
  - time_window: "17:00-22:00"               # explicit clock window (wraps midnight)
  - weekdays: [fri, sat]
  - light_level: {entity: sensor.porch_lux, below: 25}    # or above:
  - not:                                     # NOT(AND(...)) for a list
      - {light_level: {entity: sensor.living_lux, below: 10}}
  - or:
      - {holiday: Halloween}
      - {holiday: Christmas}
```

- `holiday: <name>` means the holiday is **date-active** *and* the current time is inside
  that holiday's own `active_hours`/`weekdays`.
- `light_level` **fails closed**: a missing, `unknown`, `unavailable` or non-numeric
  state counts as `false`.
- Boolean groups: a list inside `and`/`or` is a group; `not` with a list is
  `NOT(AND(list))` (HA-style). An empty list is `true`.

Triggers do **not** bypass conditions — a triggered run is gated exactly like a manual
`run_routine` call.

## Steps (actions)

Each step is a single-key mapping; steps run in order:

| Step | Payload | Meaning |
|---|---|---|
| `turn_on` | `{entity_id, brightness?, color?, transition?}` | turn light(s) on |
| `turn_off` | `{entity_id, transition?}` | turn light(s) off |
| `fade` | full fade spec (see [fades.md](fades.md)) | colour/brightness ramp |
| `play_sound` | `{asset, entity_id?, volume?, stop_others?, await?}` | play an uploaded asset |
| `stop_sound` | `{entity_id}` | stop playback on the target(s) |
| `delay` | a number of seconds | wait (cancellable) |

`entity_id` may be a single id or a list (the alias `targets` also works). A `delay`
written as bare `delay: 8` is read as 8 seconds.

```yaml
actions:
  - turn_on: {entity_id: light.porch}
  - play_sound: {entity_id: media_player.porch, asset: thunder, volume: 0.8}
  - fade:
      entity_id: light.porch
      mode: accelerate          # slow start, rushes to full
      duration: 3
      colors: [black, "#ff6600", "#800080"]
      step_interval: 0.2
  - delay: 8
  - fade: {entity_id: light.porch, mode: fade_out, duration: 5}
  - turn_off: {entity_id: light.porch}
```

## Overlap policy

When a routine is triggered while a job is already touching the same light/media
entities:

| Policy | Behaviour |
|---|---|
| `interrupt` | cancel the running job, start the new one (default) |
| `queue` | wait for the running job(s) to finish, then run |
| `skip` | do nothing; the new run is dropped |

Running jobs are also cancelled automatically when the target light is changed by
something else (external state change), so routines never fight your other automations.
A per-routine `binary_sensor` reflects the immediate `busy` state.
Native count/last-run sensors and correlated lifecycle events expose actual execution;
see [Events and statistics](observability.md). New routine entities appear immediately,
and successful deletion removes them along with that routine's statistics.

## Cooldown

Set **Cooldown (seconds)** in **Holiday Controller → Routines**, or add
`cooldown: 60` to the routine definition. Values are seconds from **0 to 86400**;
fractions are allowed. Omitted/`0` disables the limit, preserving existing behavior.
The setting is stored by `save_routine` and can also be seeded by YAML import.

- All invocations of the same routine (triggers, services, card, editor) share one
  timer, keyed case-insensitively by routine ID. Different routines are independent.
- The timer starts when a run is **accepted**, not when it finishes. For `queue`,
  acceptance into the queue starts it. Cooldown limits admission, **not** the spacing
  between execution of jobs already queued; accepted jobs run normally afterwards.
- Attempts during cooldown are ignored and logged at debug level. They neither
  restart the routine nor extend the timer. At expiry, a new attempt is allowed;
  skipped attempts are not saved for later execution.
- Failed conditions, pre-admission validation failures and overlap-policy `skip`
  do not consume cooldown. Once admitted, cancellation, `stop`, force-off and job
  failures do not reset it.
- `skip_conditions: true` skips **conditions only**, not cooldown or force-off.
  **Force on** likewise does not bypass cooldown. `run_routine` remains a void
  service; a successful response is not a promise that a job started.
- Edits and coordinator refreshes preserve the last accepted invocation. Changing
  the duration immediately applies the new value relative to that invocation.
  Accepted runs are tracked even with cooldown disabled, so enabling it afterwards
  uses the latest run. Deleting a routine clears its timer.
- Durations use a monotonic clock (wall-clock/DST changes cannot shorten them).
  Elapsed cooldown is **runtime-only** and resets on integration reload or HA
  restart. The configured duration persists. There are no per-routine timer tasks
  or extra storage files.

Admin `list_routines` returns `cooldown` and `cooldown_remaining` (seconds) for each
routine. Remaining time is a **snapshot at request time**, not a live countdown;
request again to refresh it. Direct actions such as `fade`, `play_sound` and ad-hoc
`run_sequence` are not named routine invocations and do not use this limit.

Native HA trigger `for:` is independent: it requires a state to remain stable before
the trigger fires. Cooldown prevents repeated accepted invocations after firing;
use both when needed.

## Running routines

- **Trigger** — add a `trigger:` list ([triggers.md](triggers.md)); no automation needed.
- **Service** — `holiday_controller.run_routine` with `routine_id` (and optional
  `skip_conditions: true`).
- **Dashboard card** — a button per routine.
- **Editor** — **Save & run now** saves first, then requests a run (conditions,
  cooldown and overlap policy still apply).

See also [triggers.md](triggers.md), [fades.md](fades.md), [audio.md](audio.md).
