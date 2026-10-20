# Sidebar editor

Open **Holiday Controller** in the Home Assistant sidebar as an administrator.
**Overview** is the landing dashboard. **Routines**, **Holidays**, **Palettes** and
**Audio** edit the same persistent definitions/catalogs used by
the integration's service API. No separate server or frontend installation is needed.
See [Overview and studio](studio.md) for the palette simulator and audio browser.
The Routines editor now has a numbered draggable timeline, live step/cooldown feedback
and safe guided starters. See [Timeline and templates](timeline.md).
For keyboard shortcuts, focus behavior, narrow layouts and motion preferences, see
[Responsive layout and accessibility](accessibility.md).

Guided action fields preserve valid zero delays and display supported target/sound/
await aliases without rewriting untouched definitions or marking them dirty. Editing
an aliased action normalizes its supported keys while preserving unknown metadata.
Fade actions with RGB triplets use a **Colors (JSON)** field rather than flattening
the triplets into comma-separated strings; current JSON buffers participate in Save,
duplicate and undo/redo as usual.

## Home Assistant controls

Entity fields use HA's searchable entity selector, showing friendly names and
icons. Light, media-player, sensor and scene fields filter to the appropriate
domains. Fields supporting multiple targets let you select several entities;
scene and light-level sensor fields are single selections. An unavailable or
renamed entity is not silently removed from a definition just by opening it.

Switches, dropdowns, number/text fields and buttons use HA's native controls and
theme. Audio assets and saved palettes show their names; their IDs remain the
stored values. Advanced JSON remains available for shapes outside the guided editor.

Existing IDs are read-only in the guided editor. Renaming a display name retains
its ID, references and statistics, including holidays imported without an explicit
ID. To intentionally create another ID, create a new item or use the service API.

## Holiday preview

The holiday editor shows a preview of the **unsaved draft**, updated after a short
pause while editing:

- Enabled/disabled badge.
- Current or next occurrence, including inclusive multi-day/cross-year spans.
- Readable hours, solar offsets and permitted weekdays.
- Countdown/date-active message and HA's configured timezone.

Dates come from the backend's existing calendar evaluator, not the browser's
timezone or a second JavaScript date engine. A disabled draft still previews its
dates. The preview does **not** save, activate a scene, select a forced holiday,
or run a routine. Date-active does not imply that its time/weekday gates are open;
solar expressions are shown as rules, not promised weather/device execution times.

Invalid drafts show an explanation; identifiable field errors also appear beside
the relevant fields. The read-only admin `holiday_controller.preview_holiday`
action exposes the same preview to scripts; see [Holidays](holidays.md).

## Editing safeguards

- **Unsaved changes / All changes saved** reflects the current draft, including
  unapplied and malformed JSON. Viewing a saved item is not an edit.
- Switching items/tabs, creating a new item, Refresh and Revert ask before discarding
  dirty changes. The themed confirmation dialog offers **Cancel** by default;
  Escape also cancels. Clean selections do not prompt.
- **Undo / Redo** restores field, step-order, add/remove and JSON edits. History is
  bounded to 100 snapshots for the current item and resets after save/selection.
  Text fields retain their normal browser keyboard undo. **Ctrl/Cmd+S** saves.
- Required fields, numeric limits and JSON errors appear inline. Backend validation
  remains authoritative for complete rules and action/trigger definitions.
- **Save** and **Save & run now** use the visible JSON even without **Apply JSON**.
  Invalid JSON blocks saving instead of silently submitting older parsed values.
  Moving/removing steps requires valid JSON first, avoiding mismatched step buffers.
- Saving/deleting locks controls until the request finishes, preventing double submits
  or a response replacing a different draft. Failed saves retain edits/history and
  display an accessible error; successful saves display a consistent confirmation.
- Browser reload/close receives a native unsaved-change warning when supported
  (browsers generally require previous interaction). This is **not autosave**.
  Navigating to another HA sidebar panel is SPA navigation and may not trigger the
  browser unload warning; save before leaving this panel.

Deleting always asks for confirmation. Holiday deletion does not rewrite routines,
and saving never bypasses routine conditions, cooldown or overlap policies.

See also: [Getting started](getting-started.md), [Holidays](holidays.md),
[Routines](routines.md).
