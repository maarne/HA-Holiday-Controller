# Fades

The fade engine ramps one or more lights through colours and/or brightness over time.
It is available as the `holiday_controller.fade` service and as a `fade` step inside a
routine. Fades are cancellable: re-triggering, an external change to the target light, or
`holiday_controller.stop` aborts cleanly and leaves the light wherever it is.

## Fields

Non-pulse frame timestamps span exactly the requested duration: the endpoint frame
has no extra interval after it. An explicit `hold` is separate. Requested transitions
are forwarded to both on and off commands. Device service latency can still extend
wall-clock execution; this is a logical planner guarantee, not a hardware clock.
Pulse half-frame timing and its safety floor remain unchanged.

| Field | Default | Notes |
|---|---|---|
| `entity_id` | — | one id or a list (alias `targets`) |
| `mode` | `fade_in` | `fade_in`, `fade_out`, `cycle`, `pulse`, `accelerate` |
| `duration` | `3` | seconds (0.1–3600) |
| `curve` | `linear` | see below |
| `exponent` | `3` | 1–10; shapes `accelerate`/`decelerate` curves |
| `colors` | — | list of colours to pass through across `duration` |
| `palette` | — | a named palette id (see Palettes) |
| `from_brightness` / `to_brightness` | — | 0–255 endpoints |
| `step_interval` | engine default (200 ms) | seconds; flood guard |
| `transition` | `0` | pass native HA transitions for simple fades |
| `hold` | `0` | seconds to hold after the ramp |
| `cycles` | `1` | repeats for `cycle` mode |
| `pulse_period` | `1` | seconds per on/off cycle for `pulse` |
| `rate_acceleration` | `1` | per-cycle period multiplier (0.75 = speeding up) |

## Modes

- **`fade_in`** — ramp up to the target brightness/colour.
- **`fade_out`** — ramp down to off.
- **`cycle`** — sweep through `colors` `cycles` times.
- **`pulse`** — alternate on/off frames at `pulse_period`, optionally accelerating.
- **`accelerate`** — shorthand for `fade_in` with `curve: accelerate` (slow start, rushes
  to full). An explicit `curve` overrides the alias.

## Curves

`linear`, `ease_in`, `ease_out`, `ease_in_out`, `accelerate`, `decelerate`.

`accelerate` is `t ** exponent`; `decelerate` is `1 - (1 - t) ** exponent`. Raising
`exponent` makes the effect stronger. A 3 s `accelerate` fade at t = 0.5 s is
**dimmer** than linear.

## Colours and multi-colour fades

`colors` entries may be named (`orange`, `purple`, `black`, …), hex (`"#ff6600"`) or an
`[r, g, b]` list. With two or more stops the engine interpolates through each stop across
`duration`; unknown colours fail fast with a clear error.

## Flood protection

Cheap Zigbee/Z-Wave meshes drop frames when flooded. The engine caps the send rate:

- default step interval **200 ms** (configurable in **Configure**, floor 50 ms);
- values below **150 ms** log a warning;
- the hard floor is **50 ms**.

For simple two-segment fades the engine prefers a single native HA `transition` over many
calls, so the result looks smooth without flooding.

## Palettes

Create/edit palettes and preview their fades safely in **Holiday Controller →
Palettes**. See [Overview and studio](studio.md) for the designer, simulation and
admin management API. The simulator never starts a real fade or controls a device.

Fades can source their colours from a palette instead of an explicit `colors` list.
Precedence for a fade is:

1. explicit `colors` on the fade,
2. explicit `palette` id,
3. the current holiday's inline palette / palette reference,
4. the first global palette marked `default: true`,
5. a plain brightness-only fade.

Palette choices and default player targets are snapshotted before a routine starts, so a
routine never changes colour mid-run because an unrelated setting changed.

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
      palette: spooky
```

See also [routines.md](routines.md), [triggers.md](triggers.md), [audio.md](audio.md).
