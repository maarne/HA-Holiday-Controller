# Overview, palettes and audio studio

Open **Holiday Controller** in HA's sidebar as an administrator. Everything runs
inside HA; there is no external server, CDN or frontend build to install.

## Overview

The landing page shows the effective current holiday/window, next enabled calendar
event, running/queued named routine jobs, master volume, library counts and latest
routine activity. Calendar dates remain independent of overrides: Force off can
hide the effective holiday while Halloween remains the next calendar event.

Status refreshes from HA entity changes (including renamed controller sensors).
**Refresh overview** reloads all library counts and definitions too. Active jobs
are capped at 50 displayed entries; the total count remains accurate. Recent
activity shows the **latest transition per routine**, capped at 20 routines and
restored from aggregate statistics. It is not a full event/history log. Direct
ad-hoc sequences/fades are not named routine jobs and are not included.

**Master controls affect real devices/controller behavior.** Select an override
and explicitly apply it. Force on requires an enabled holiday; Force off stops
managed effects/audio and blocks new actions. Auto restores normal gates. Master
volume is a 0–1 multiplier. Live status cards reflect actual controls; unapplied
control-field selections remain local until applied. These controls are entirely
separate from browser audio preview volume and the simulated light.

## Palette designer

In **Palettes**, choose **New palette**, enter a name and edit the ordered color
stops. Use a color picker or enter an integration color name / `#rgb` / `#rrggbb`.
Move, add or remove stops; RGB triplets from existing definitions are also supported.
Normalized swatches and a gradient come from the backend's actual color parser,
not the browser's potentially different interpretation of color names.

**Save palette** persists to the existing holiday/routine store. A palette has:

- `id`: a stable, **case-sensitive** reference (matching existing fade semantics).
- `name`: display name.
- `colors`: 1–64 ordered stops.
- `default`: fallback when no explicit/holiday palette is selected. Saving a new
  default clears other default flags atomically; having no default is allowed.

Palette edits share the same transaction lock as holiday/routine edits and survive
reload/restart. Unknown metadata is preserved. Existing palette IDs are read-only
in the editor. Deletion warns but does not rewrite references: update dependent
holidays/routines first, or future fades may fail. In-flight fades keep their
already-snapshotted colors.

### Safe fade simulation

Below the designer, choose fade-in, fade-out or cycle; curve; duration (0.1–30s);
and cycles (1–10). **Play simulation** animates only the on-screen light. The progress
slider provides a static, scrubbable preview. Pause or leaving the editor cancels
animation. Reduced-motion preferences disable animation but retain scrubbing.
Pulse/strobe modes are deliberately excluded.

The preview uses the **real Python frame planner** (0.25s interval, at most 121
frames), but never calls the light engine or starts a job. Physical bulbs, device
transitions, gamut and brightness perception can differ from the browser display.
Simulation settings are temporary and are not part of the saved palette.

### Palette service API

All four actions are admin-only and optionally return a response:

| Action | Input | Response |
|---|---|---|
| `holiday_controller.list_palettes` | none | `palettes`: raw definitions, validity and normalized `rgb_colors` |
| `holiday_controller.save_palette` | `palette` object | canonical `palette` |
| `holiday_controller.delete_palette` | `palette_id` | `deleted` ID |
| `holiday_controller.preview_palette` | `palette`, optional `simulation` | `rgb_colors`, `duration`, bounded `frames` |

```yaml
action: holiday_controller.save_palette
data:
  palette:
    id: porch_colors
    name: Porch colors
    colors: [orange, purple, "#00ff80"]
    default: false
```

`preview_palette.simulation` accepts `mode`, `curve`, `duration` and `cycles` only.
It does not accept actual target entities. Each returned frame has relative `time`,
`brightness` (0–255) and `rgb_color`. Save/preview reject invalid colors or unbounded
inputs; invalid imported definitions stay listed for repair.

## Audio browser

In **Audio**, search names, IDs or tags. Sound cards show duration, MIME format,
size and tags, alongside native browser audio controls.

### Upload

Choose **Upload audio**, or drop files on the upload area. Up to 10 files are
processed sequentially per batch, using HA's native staging endpoint followed by
`upload_audio`. The configured per-file size limit is shown in the library. Real
file contents are validated server-side; extensions/MIME declarations alone are
not trusted. Each failure is reported without discarding successful files.
Identical content is deduplicated and retains the existing asset metadata.

URL import remains available through the existing `import_audio` action with its
SSRF protections; the browser upload UI does not relax URL/file validation.

### Preview and edit

**Listen in browser** fetches the authenticated private audio file only on demand.
It plays on this browser, **never HA media players**. Local preview volume starts
at 25%; native controls can adjust it. Browser autoplay restrictions may require
pressing Play a second time in the native audio controls. Unsupported browser
codecs show an error even if HA/media-player playback supports the file.

Only one local preview is active. Starting another, filtering/reloading the list,
leaving the Audio tab or closing the panel stops it, cancels pending fetches and
revokes its blob URL. Access tokens are not embedded in audio element URLs, and
private files are not copied into `/local/`.

Choose a sound's name to edit its name, searchable tags and **default playback
volume**. Save uses `update_audio`, keeping its asset ID/routine references stable.
Default volume affects future routine playback, not the browser preview or master
volume. Deleting asks for confirmation and removes the private file and metadata;
routine references are not rewritten.

The existing editor safeguards (dirty-state warnings, undo/redo and single-flight
saves/deletes) also apply to palette/audio metadata. See [Sidebar editor](editor.md).

`list_routines` now additionally returns an `overview` snapshot, full public audio
card metadata (`tags`, `duration_s`, `size_bytes`, `content_type`) and
`audio_max_bytes`, alongside its existing routine/holiday/palette references.

See also: [Audio formats/security](audio.md), [Fade/palette resolution](fades.md),
[Events and statistics](observability.md).
