# Holidays

Create and edit holidays in **Holiday Controller → Holidays** in the HA sidebar
(administrators only). The same persistent calendar is used by routine conditions,
the dashboard card and the current-holiday sensor.

## Visual editor

Holiday and routine IDs are matched case-insensitively; imported duplicates retain
the first definition and are reported for repair. Saving an existing ID preserves
its original spelling. Palette IDs remain case-sensitive.

Relative dates use adjacent anchor years, including the full ±366-day offset range,
so New-Year occurrences agree between runtime gates, previews and calendar queries.
A nonexistent **fifth weekday has no occurrence that year**; it is not moved to
month-end or to the fourth weekday. The runtime searches up to 40 future anchor years
for rare leap-February fifth weekdays. Preview/calendar queries remain bounded to
their requested date horizons and may show no occurrence inside that range.

Entity fields use native HA pickers, and the holiday preview shows the unsaved
draft's dates, countdown, readable hours/offsets and enabled state. Undo/redo,
inline errors and unsaved-change safeguards are described in the [editor guide](editor.md).

Select **New holiday**, enter a name, choose a date-rule type and **Save holiday**.
The calendar updates immediately, without a restart. Existing IDs are read-only in
the guided editor: renaming the display name must not accidentally create a second
holiday or break conditions that reference its ID. Prefer IDs over display names in
routine conditions if you expect to rename holidays.

- **Fixed:** month/day, every year.
- **Nth weekday:** month, occurrence 1–5, weekday (Monday–Sunday). The existing
  calendar clamps a nonexistent fifth occurrence to the month's last day (which
  may be a different weekday); use occurrences 1–4 for exact weekday matching.
- **Span:** inclusive start/end month/day; an end before the start wraps New Year.
- **Relative:** a fixed month/day plus an offset of −366 to 366 days.
- **Enabled:** disable a holiday without deleting its definition.
- **Hours:** optional `HH:MM-HH:MM` (or with seconds); overnight windows work.
  An empty value means all day. Solar endpoints and presets are described below.
- **Weekdays:** optional comma-separated `mon,tue,wed,thu,fri,sat,sun`; blank
  means every day. Date, time and weekday constraints must all match.
- **Palette:** no palette, a global palette ID, or an explicit color list.
- **Scene:** optional scene entity stored as metadata; saving does not activate it.

**Edit as JSON** exposes the whole holiday. Save uses the text currently shown,
even without **Apply JSON**; malformed JSON blocks saving. Unknown metadata fields
survive ordinary edits. Invalid imported entries remain visible for repair.

Interactive saves reject missing/invalid dates and invalid windows, rather than
silently dropping the restriction. Malformed imported windows are marked invalid
and stay closed (with a log warning), not silently unrestricted.
Fixed February 29 dates use February 28 in non-leap years; span endpoints must
exist every year (February 29 is therefore not accepted as a span endpoint).

## Solar windows

Use **Window preset → Dark** for sunset to the following sunrise, or **Dusk** for
sunset to civil dusk (sun 6° below the horizon). **Custom** exposes start/end types
(`clock`, `sunrise`, `sunset`, `dawn`, `dusk`) and offset fields in minutes. The Hours
field and JSON editor also accept expressions directly:

```yaml
active_hours: "sunset-30 to sunrise+15"  # 30 min before sunset → 15 min after sunrise
# Or mix solar and clock endpoints:
active_hours: {start: "sunset-30", end: "23:00"}
# Presets:
active_hours: dark
active_hours: dusk
```

These are alternative values, not duplicate keys to put in the same holiday.
The existing `17:00-22:00` and compact `sunset-23:00` forms remain supported;
prefer **`to`** or a mapping when offsets make hyphens hard to read.

- Solar offsets are signed **minutes**, limited to ±1440 (24 hours).
  `sunset-00:30:15` also works for a 30-minute, 15-second offset.
- Calculations use HA's configured **latitude, longitude, elevation and timezone**;
  no `sun.sun` entity is needed. Changing HA's location/timezone recalculates the
  window and its next boundary. No coordinates are stored in holiday definitions.
- Solar offsets are elapsed durations, so DST changes do not add/subtract an
  unexpected hour. Overnight ends are calculated on their actual following date,
  not approximated as today's solar event plus 24 hours.
- The window is inclusive at both endpoints; a refresh immediately after the end
  closes it. The coordinator also refreshes at local midnight for date/weekday changes.
- Weekdays and holiday dates still mean the **current local day**, including after
  midnight. A Friday-only holiday will not run on Saturday morning just because its
  Friday-night window crossed midnight.
- If a required solar event does not occur (polar day/night), that interval stays
  **closed**. The normal **Force on** override can still bypass a holiday's own window.
- Solar definitions persist as a start/end mapping; clock-only saves retain the
  existing clock-string form. The sensor/card show readable solar tokens and offsets.

This feature applies to **holiday `active_hours`** (and its `active_window` alias).
Separate routine `time_window` conditions still accept clock times only; to gate a
routine on a solar holiday window, use its `holiday` condition.

## Services

All four services are administrator-only and optionally return a response.

| Service | Input | Response |
|---|---|---|
| `holiday_controller.list_holidays` | none | `holidays` (id, name, enabled, valid, definition), `palettes` |
| `holiday_controller.save_holiday` | `holiday` mapping | `holiday` (validated saved definition) |
| `holiday_controller.delete_holiday` | `holiday_id` | `deleted` (ID); error if absent |
| `holiday_controller.preview_holiday` | `holiday` mapping | `preview` (read-only validated draft dates/status) |

`preview_holiday` does not store the definition or change runtime controls. Its
`preview` response contains `enabled`, local `today`, `timezone`, inclusive `start`
and `end` ISO dates, `date_active`, `days_until` (0 while date-active), and
`window_open` for the current time/weekday gates. Disabled drafts still have dates;
`window_open` does not include the enabled flag or override. Invalid drafts fail
with a validation error. This uses the same date evaluator as the native HA calendar.

Save creates or replaces by ID (case-insensitive), retaining its position and existing
ID spelling. Omit `id` to derive one from the name. Supply the **whole definition**;
this is a replacement, not a partial patch. Other holidays, routines and palettes
are preserved. Concurrent holiday/routine writes share a storage lock.

```yaml
action: holiday_controller.save_holiday
data:
  holiday:
    id: halloween
    name: Halloween
    enabled: true
    date: "10-31"
    active_hours: "17:00-22:00"
    weekdays: [fri, sat, sun]
    palette: [orange, purple]
```

Date mappings are also accepted:

```yaml
date: {type: nth_weekday, month: 11, nth: 4, weekday: thu}
# or:
date: {type: span, from_month: 12, from_day: 24, to_month: 1, to_day: 2}
# or:
date: {type: relative, month: 12, day: 25, offset_days: -1}
```

## Deletion, overrides and YAML

Deletion never rewrites/deletes routines. Conditions naming a missing holiday fail
closed (normal `not`/`or` semantics still apply). Existing running routines are not
cancelled by a calendar edit; the next invocation uses the updated calendar.

If a deleted or disabled holiday was selected for **Force on**, the selection is
retained but inactive. Choose a different enabled holiday explicitly, or select
**Auto**. Another holiday is never silently forced on in its place.

YAML remains an optional **one-time import** before the first setup. Afterwards use
the editor/services, including for integrations originally added through the UI.
No storage deletion or re-import is required. Data lives in
`.storage/holiday_controller` and is retained when the integration is removed.

See also: [Getting started](getting-started.md), [Routines](routines.md),
[Fades and palettes](fades.md), [HA calendar](calendar.md).
