# Routines

A **routine** is a named, reusable sequence: an optional set of triggers, an optional
list of conditions, and an ordered list of actions (steps). Routines can be stored in
`configuration.yaml` (imported on first start), created by the visual editor, or saved
through `holiday_controller.save_routine`.

## Schema

```yaml
routines:
  - id: porch_scare           # required, unique, matched case-insensitively
    name: Porch Scare         # optional display name
    trigger: [ ... ]          # optional — see triggers.md (fires the routine itself)
    condition: [ ... ]        # optional — ALL must pass, or the run is skipped
    policy: interrupt         # queue | interrupt | skip (default: interrupt)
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

## Running routines

- **Trigger** — add a `trigger:` list ([triggers.md](triggers.md)); no automation needed.
- **Service** — `holiday_controller.run_routine` with `routine_id` (and optional
  `skip_conditions: true`).
- **Dashboard card** — a button per routine.
- **Editor** — **Save & run now** saves first, then runs (conditions still apply).

See also [triggers.md](triggers.md), [fades.md](fades.md), [audio.md](audio.md).
