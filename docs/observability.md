# Routine lifecycle events and statistics

The integration reports **actual execution**, not merely successful service
requests. Conditions, cooldown, overlap skips, Force off and invalid requests
never inflate run counts. Ad-hoc `run_sequence`, direct fades and direct sound
calls are not named routine runs and do not produce these events/statistics.

## Native sensors and editor

Each valid routine gets:

- A **run count** sensor: how many executions actually started.
- A **last run** timestamp sensor: the most recent execution's start time, or
  `unknown` before the first execution.
- The existing **busy** binary sensor: pending or running jobs.

For a routine named Porch Scare, default IDs are normally:

```
sensor.holiday_automation_controller_porch_scare_run_count
sensor.holiday_automation_controller_porch_scare_last_run
binary_sensor.holiday_automation_controller_porch_scare_busy
```

HA generates entity IDs from display names; use the entity picker if a routine
has another name or you renamed its entities. Each has a `routine_id` attribute.
Entities appear on live routine creation, and are removed on deletion. Renaming
a routine keeps its existing entity IDs and history; changing its ID creates a
different routine.

The **Routines** editor now refreshes count/last-run/status, cooldown and action progress
live, without replacing unsaved edits. See [Timeline and templates](timeline.md).
Admin `list_routines` returns aggregate data in
each routine's `statistics` field, separately from the editable `definition`.

## Statistics fields

| Field | Meaning |
|---|---|
| `run_count` | Executions that reached the running stage |
| `last_run` | Last actual start, UTC ISO timestamp |
| `completed_count` | Jobs whose action sequence completed (`done`) |
| `cancelled_count` | Cancelled accepted jobs, including queued jobs that never started |
| `failed_count` | Jobs that failed while executing |
| `last_finished` | Most recent terminal outcome, UTC ISO timestamp |
| `last_status` | Most recent lifecycle transition: `running`, `done`, `cancelled`, `failed`, or restored `interrupted` |
| `last_source` | Source of the most recent execution start: `service` or `trigger` |
| `last_run_id` | ID of the most recently started execution |
| `last_finished_run_id` | ID of the most recently finished job |
| `last_error_type` | Exception class when the latest transition failed, otherwise null |
| `last_reason` | Latest terminal cancellation reason, otherwise null; reset on a new start |

These fields are also attributes on the statistics sensors. The native timestamp
state is rendered at second precision by HA; event/API timestamps retain full
precision. `service` includes Developer Tools, scripts, dashboard and editor calls;
`trigger` means the integration's own stored triggers.

**Queueing is not execution.** An admitted queued job does not increase `run_count`
until its turn actually begins. Cancelling it first increases `cancelled_count`
but not `run_count`. Therefore terminal totals need not sum to run count. Queued
cancellation does not cancel its predecessor.

With concurrent/queued work, `last_status` is the latest transition, not a complete
view of all active jobs. Use the busy sensor and correlated events for that.
Completion means the sequence runner completed its calls, not proof that a physical
device successfully produced light or audio.

## Event bus API

Listen in **Developer Tools → Events** or use an event-triggered HA automation:

- `holiday_controller_routine_started`: emitted when execution starts (after any queue wait).
- `holiday_controller_routine_finished`: emitted exactly once for every admitted job,
  with status `done`, `cancelled` or `failed`.
- `holiday_controller_routine_failed`: additional failure notification, followed by
  `routine_finished` with the same terminal payload. Listen to one or the other if
  you do not want two failure notifications.

Skipped requests emit none of these events. Cancellation before task entry or
before leaving the queue emits `finished` with no preceding `started` event.

Every event contains:

```json
{
  "routine_id": "porch_scare",
  "routine_name": "Porch Scare",
  "run_id": "unique-per-invocation",
  "source": "service",
  "status": "done",
  "accepted_at": "2026-10-20T18:00:00+00:00",
  "started_at": "2026-10-20T18:00:00+00:00",
  "finished_at": "2026-10-20T18:00:04+00:00",
  "duration_seconds": 4.0,
  "reason": null,
  "error_type": null
}
```

`run_id` correlates events even if the routine is retriggered or renamed. Names and
sources are captured when the request is admitted. Standard HA event context is
propagated from service/trigger calls. `finished_at` is null on start events;
`started_at` is null for jobs cancelled before execution. Duration excludes queue
wait and uses a monotonic clock; it is zero for start events/unstarted cancellations.

Cancellation reasons include `stop_service`, `interrupted`, `force_off`, `shutdown`,
and external fade cancellation reasons. Failure events include an exception class,
**not** raw action parameters, exception messages, audio URLs or authentication data;
consult HA's logs for the detailed error.

Example failure notification:

```yaml
alias: Holiday routine failed
triggers:
  - trigger: event
    event_type: holiday_controller_routine_failed
actions:
  - action: persistent_notification.create
    data:
      title: Holiday routine failed
      message: >-
        {{ trigger.event.data.routine_name }} failed
        ({{ trigger.event.data.error_type }}, run {{ trigger.event.data.run_id }}).
```

## Persistence and deletion

Aggregate totals and latest timestamps persist in
`.storage/holiday_controller_statistics` and survive reload/restart. There is no
unbounded run-history log. Writes are batched in roughly five-second windows;
an orderly unload flushes terminal cancellations and totals before closing.
Abrupt power loss can lose unflushed updates.

If stored state says a run was still running after an unclean stop, its restored
status becomes `interrupted`. No completion/failure event is fabricated on startup.

Deleting a routine clears its statistics and native entities. Already-running jobs
are not cancelled by definition deletion: they still emit terminal events, but cannot
resurrect deleted statistics or modify a newly created routine with the same ID.
Removing the integration retains its stored definitions/audio/statistics for re-add.

See also: [Calendar](calendar.md), [Routines and cooldown](routines.md),
[Getting started](getting-started.md).
