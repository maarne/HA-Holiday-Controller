# Audio library

The integration keeps a small, validated library of sound effects for routines. Files are
stored privately and played back through an authenticated media source, so there is no
public `/local/` directory and no separate server.

## Awaited playback outcomes

With `await: true`, every selected player must report `playing`/`buffering` before
the start grace expires, and all must later report a known non-playing state before
the completion timeout. Missing, `unknown` or `unavailable` states never prove
completion. A start or stop timeout fails the step/routine rather than advancing to
later effects or incrementing successful-completion statistics. Non-awaited playback
retains its existing start-and-return behavior. Grouped dispatch does not guarantee
sample-accurate hardware synchronization or physical playback confirmation.

## Adding sounds

1. **Holiday Controller → Audio → Upload audio**, or drag files onto the upload
   area (administrator required). The library supports search, local browser previews,
   duration/format information and metadata editing; see [Studio](studio.md).
   **Developer Tools → Actions → Upload audio** remains available too.
2. Or import from a URL:

   ```yaml
   action: holiday_controller.import_audio
   data:
     url: "https://example.com/sounds/thunder.wav"
     name: Thunder
     tags: [halloween, outdoors]
     default_volume: 0.6
   response_variable: imported
   ```

3. Browse and preview under **Media → Holiday Audio**.

Upload/import responses include the asset `id` and its `media_content_id`
(`media-source://holiday_controller/audio/<asset>`). Use either in `play_sound.asset` or a
routine step.

> **HA limitation:** the Media panel's native Upload/Delete buttons only apply to
> “My media”, not to custom media sources. That is why upload uses HA's native Actions
> file picker or the integration's own Audio tab. In YAML, `file_id` is the temporary handle returned by HA's
> `POST /api/file_upload`, not a filesystem path — handles are single-use.

## Formats and limits

- Supported: **MP3, WAV, Ogg (Vorbis/Opus), FLAC, M4A**.
- The file extension must match the real format; renaming a non-audio file to `.mp3` will
  not work. Duration and container are validated with HA's own audio tooling.
- Maximum size **20 MiB** by default, configurable 1–100 MiB per entry
  (**Settings → Devices & services → Holiday Automation Controller → Configure**).
- URL imports allow **public HTTP(S) on ports 80/443 only** — no redirects, credentials,
  private-network addresses or localhost — with a 30-second deadline.

## De-duplication and management

- Content is de-duplicated by **SHA-256**: uploading identical bytes reuses the existing
  asset, including its name/tags/default volume.
- `update_audio` renames, retags or changes default volume; the asset `id` stays stable.
- `delete_audio` removes the file and metadata. Deleting does not rewrite your routines.

## Playback and volume

`play_sound` resolves an `asset` to its media URI (or uses a full URI passed as `asset`).
Volume precedence: explicit `play_sound.volume` → the asset's saved `default_volume`
(initially 0.8) → external URIs keep the player's own volume. A persistent **master
volume** multiplier applies on top; see the dashboard card and
`number.holiday_automation_controller_master_volume`.

Multi-player playback is supported in v1: pass multiple players, or rely on the
configured default players, with optional `stop_others`.

## Storage and backups

- Files: `config/holiday_audio/`.
- Metadata: `.storage/holiday_controller_audio`.

Back up both. Removing the integration retains this library, so re-adding it does not
erase uploads.

See also [routines.md](routines.md), [fades.md](fades.md), [triggers.md](triggers.md).
