# Home Assistant calendar

The integration provides a **read-only calendar**, normally
`calendar.holiday_automation_controller`. It appears in HA's Calendar panel and
works with calendar cards, `calendar.get_events` and native calendar triggers.
Use HA's entity picker if you have renamed the entity.

## What the calendar means

- Each **enabled holiday** becomes an all-day event, recurring from its configured
  date rule (fixed, nth weekday, span or relative).
- Multi-day spans are one event. A December 24–January 2 holiday ends on **January 3**
  in HA's calendar API: all-day event ends are exclusive.
- The calendar returns every overlapping holiday in a queried range. The entity's
  summary can show only one active/upcoming event, as with other HA calendars.
- Holiday hours, weekdays, solar windows and controller overrides **do not alter
  calendar dates**. For example, a Halloween event covers October 31 even if its
  routine is only allowed after sunset. Force off does not hide the calendar;
  Force on does not invent a holiday occurrence on today's date.
- Dates use HA's configured local timezone and the same date-rule evaluator as
  the controller, including leap-day clamping and spans crossing New Year.

Calendar events have stable occurrence UIDs (`holiday-id:start-date`). There is
no writable calendar-event API or separate event database: edit holidays through
**Holiday Controller → Holidays** or its management services. Changes update the
calendar without restarting HA.

## Add a calendar card

Add a **Manual** card to a dashboard:

```yaml
type: calendar
entities:
  - calendar.holiday_automation_controller
```

This is HA's native card; no custom JavaScript resource is needed.

## Query events

In Developer Tools → Actions:

```yaml
action: calendar.get_events
target:
  entity_id: calendar.holiday_automation_controller
data:
  start_date_time: "2026-10-01T00:00:00"
  end_date_time: "2027-01-10T00:00:00"
```

The response contains all occurrences overlapping that half-open range. Disabled
holidays and definitions without a date rule are omitted.

## Trigger an automation

Using HA 2026.10's native calendar trigger syntax:

```yaml
alias: Holiday begins
triggers:
  - trigger: calendar.event_started
    target:
      entity_id: calendar.holiday_automation_controller
actions:
  - action: holiday_controller.run_routine
    data:
      routine_id: porch_scare
```

All-day events start at **local midnight**, not at the holiday's active-hours
boundary. Routine conditions, cooldown and Force off still apply. For sunset
effects, use a [sun trigger](triggers.md) with a holiday condition instead.

HA's calendar trigger polls for upcoming events (normally every 15 minutes).
Very last-minute calendar edits may not change an already scheduled trigger.

Advanced routine trigger JSON can also reference this calendar directly:

```yaml
trigger:
  - platform: calendar.event_started
    target:
      entity_id: calendar.holiday_automation_controller
```

The integration loads its calendar before attaching routine triggers, so this
also works when the definition is restored during HA startup.

See also: [Holidays](holidays.md), [Routines](routines.md),
[Lifecycle events and statistics](observability.md).
