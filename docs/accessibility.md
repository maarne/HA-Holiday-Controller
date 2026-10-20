# Responsive layout and accessibility

The sidebar and dashboard card use Home Assistant theme colors, readable text,
visible focus indicators and layouts based on **their available container width**.
This accounts for both the HA sidebar and narrow dashboard columns, rather than
assuming the browser viewport is the same width as the component.

## Sidebar

- The saved-item list stacks above the editor in narrow containers. Tab buttons,
  toolbars, timelines, templates and palette swatches wrap instead of overflowing.
  Textareas remain vertically resizable. Long names/IDs wrap; colors have visible
  hexadecimal text equivalents, so color is not the only way to identify a stop.
- Tabs use **manual activation**: Left/Right arrows move focus (reversed for RTL),
  Home/End reach the first/last tab, and Enter/Space activates the focused tab.
  Moving focus alone never opens a discard dialog or changes the view. Only one
  tab is in the normal Tab order; each tab has an associated labelled panel.
- **Skip to current section** appears on keyboard focus. **Jump to editor** bypasses
  a long saved-item list. Selecting/creating an item focuses its editor heading.
- Timeline add/move/duplicate/delete operations focus the resulting step heading
  (or editor heading when no step remains). JSON mode focuses its labelled textarea;
  Apply JSON returns to its toggle. Rebuilt fields use stable focus keys and retain
  text selection where supported. Delayed restoration never steals focus if you
  have moved to another control in the meantime.
- Confirmation dialogs have a title and description, initially focus Cancel, use
  native modal keyboard behavior, and return focus on cancellation/Escape.
- Hints and errors are forwarded through the HA selector's `helper` property so
  they reach its native control, not just an unrelated host `aria-describedby`.
  JSON textareas have explicit accessible names and linked error messages.
- Save/discard messages and errors have status/alert semantics. Routine execution
  announcements describe **state/step transitions**, not each elapsed-time or
  cooldown poll. Live refresh never replaces draft fields or their focus/history.
- Integration-owned buttons, links and inputs have a **44px minimum target height**.
  Native HA selector internals, browser audio controls and third-party themes still
  follow their own component/browser behavior.

## Motion and color

The palette simulator respects `prefers-reduced-motion`: Play shows a static preview
instead of starting an animation. Enabling the preference during playback pauses it;
focusing the scrubber, hiding the document, navigating away or disconnecting the
panel also stops animation. The slider has a spoken time/color/brightness value.
This affects the **local simulator only**, not stored routines or physical lights.

Custom UI transitions/animations are disabled with reduced motion. Selected tabs,
routine selections, errors and progress have text/border cues as well as color.
Forced-colors styles retain boundaries and selected outlines; actual swatches remain
colored and have hexadecimal text alongside them. Native HA selectors use primary
theme text for labels/helpers to avoid low-contrast secondary labels on form fills.

## Dashboard card

Override controls stack in narrow cards even on a wide dashboard. Labels and action
links wrap, volume exposes a spoken percentage, and controls have named groups.
Routine buttons retain DOM identity through running/pending/status updates rather
than being recreated, preserving keyboard position. Unchanged status text is not
rewritten into its live region on every HA update. Action feedback says a request
was sent, not that a routine necessarily ran or a physical device completed.

## Verification and limitations

Frontend regression tests cover tab/panel relationships, keyboard focus, field helper
forwarding, timeline focus restoration, transition-only announcements, motion cleanup,
and dashboard button identity. Run `./scripts/test-frontend.sh`.

Live checks use the actual dev HA frontend in light/dark themes, component widths of
320/375/768/1100 CSS pixels, and normal/200% root text size. These are container and
text-scaling checks, **not** a claim of testing every mobile browser or OS text setting.
Keyboard checks include native tab activation, timeline reordering, JSON mode and
dialog Escape/focus return. No real-device actions are needed for these checks.

A development-only axe-core audit is useful alongside manual checks; it is **not**
shipped or loaded by the integration. In HA 2026.10, audits also flag issues inside
HA's native selector implementation (including combo-box item roles, unnamed internal
icon buttons and switch labelling). These upstream internals are not monkey-patched
here. Review their actual accessibility tree and retest when upgrading HA. Native
picker popovers and browser audio widgets require manual checks too.

This is an accessibility improvement pass, **not WCAG certification**. Real screen-
reader/device testing and custom-theme contrast checks are still recommended.

### Safe manual check list

1. At each width, visit all five tabs and the dashboard card; check for horizontal
   scrolling, clipped labels, toolbar wrapping and readable long names.
2. Use only the keyboard: tabs, saved items, Jump to editor, fields, JSON toggles,
   timeline reorder/duplicate/collapse, and confirmation cancellation. Focus should
   remain visible and follow the operation; no action should run just by focusing it.
3. Use an **unsaved Safe timeline demo draft** for structural edits. Cancel all saves
   and device actions; an accessibility check does not require controlling hardware.
4. Check light/dark themes and increased text size. Enable reduced motion before
   and during a local palette preview; focus/scrub the slider and hide the page.
5. With a screen reader, verify field hints, validation errors, dialog descriptions,
   and one announcement per run transition, without continuous elapsed-time chatter.

See [Editor](editor.md), [Timeline and templates](timeline.md), and
[Overview and studio](studio.md) for safety and editing behavior.
