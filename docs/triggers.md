# Triggers

Subscriptions are diffed per case-insensitive routine ID and trigger definition.
Adding, editing or deleting another routine does not detach unchanged subscriptions
or reset their pending `for:` timers. Changing a routine's own trigger still replaces
its subscription, and unloading detaches all remaining subscriptions.

A routine can fire **itself** — no automation, no blueprint. Add a `trigger:` list to
the routine; the integration subscribes each trigger with Home Assistant's own trigger
engine and runs the routine through the same path as
`holiday_controller.run_routine`. Conditions, cooldown, the force-off override and the
overlap policy all still apply, so a trigger never bypasses the gate.

```yaml
routines:
  - id: porch_scare
    cooldown: 60               # seconds between accepted runs; 0 disables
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
      - play_sound: {asset: thunder}
      - fade: {entity_id: light.porch, mode: fade_in, colors: [orange, purple]}
```

Multiple triggers on one routine are **OR**-ed: any of them fires the routine.

## Supported platforms

These are the platform-style triggers the engine is built and tested against:

| Platform | Fires when | Notes |
|---|---|---|
| `state` | an entity changes state (`from` / `to` / `for`) | motion, doors, buttons |
| `numeric_state` | an entity crosses `above` / `below` | lux, temperature |
| `time` | at a clock time (`at: "17:00:00"`) | local time |
| `time_pattern` | on a recurring pattern (`hours`/`minutes`/`seconds`) | use sparingly |
| `sun` | `sunrise` / `sunset` (± `offset`) | holiday ambience |
| `homeassistant` | `event: start` / `shutdown` | warm-up routines |
| `event` | a bus event (`event_type`, optional `event_data`) | custom integrations |
| `webhook` | an HTTP request to `webhook_id` | external triggers |

Home Assistant 2026 also ships newer *descriptor-style* triggers (device-class triggers,
calendar, template, …). Advanced definitions can use HA's dotted trigger keys in the
`platform` field; `calendar.event_started` targeting the integration's own calendar is
tested. See [Calendar](calendar.md). Unsupported definitions are logged and skipped
without breaking the integration; the guided editor only covers the common shapes.

## Notes

- Triggers are validated with HA's own schemas when the routine loads. An invalid trigger
  is logged and skipped; the routine itself is kept so you can fix it (the editor shows
  it as invalid).
- Changing a routine's triggers — via the editor, `save_routine`, or a restart —
  re-subscribes only what actually changed. Unchanged triggers are never torn down and
  rebuilt, so a periodic refresh cannot drop an event.
- `webhook` requires a `webhook_id`; HA routes incoming requests to the trigger.
- Cooldown is shared with manual runs of the same routine. A burst of motion events
  cannot keep restarting an effect or extending its cooldown. Native trigger `for:`
  still controls how long the state must be stable before firing; it is not replaced
  by cooldown. See [Cooldown](routines.md#cooldown).

## Editing

In the **Routine editor** panel, add a trigger, choose its platform, and fill the guided
fields. Anything the guided form does not cover can be edited as **Advanced (JSON)** for
that one item.

See also [routines.md](routines.md), [fades.md](fades.md), [audio.md](audio.md).
