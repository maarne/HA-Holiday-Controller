/* Holiday Controller — visual routine and holiday editor panel.
 * No runtime dependencies, build step, or external CDN. Backed entirely by the
 * integration's holiday/routine management and run_routine actions. Interactive
 * saves validate before persisting to the same store used by YAML import. */
const DOMAIN = "holiday_controller";
let panelIdentity = 0;

const el = (tag, text, className) => {
  const node = document.createElement(tag === "button" ? "ha-button" : tag);
  if (tag === "button") {
    node.appearance = className === "primary" ? "accent" : "plain";
    if (className === "danger") node.variant = "danger";
  }
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
};

const slug = (text) =>
  String(text || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");

const isEmpty = (value) =>
  value === undefined || value === null || value === "" ||
  (Array.isArray(value) && value.length === 0);

/* Field kinds: text | number | boolean | select | list | entities | json | asset | palette */
const text = (key, label, extra = {}) => ({ key, label, kind: "text", ...extra });
const number = (key, label, extra = {}) => ({ key, label, kind: "number", ...extra });
const boolean = (key, label) => ({ key, label, kind: "boolean" });
const select = (key, label, options, extra = {}) => ({ key, label, kind: "select", options, ...extra });
const list = (key, label, extra = {}) => ({ key, label, kind: "list", ...extra });
const entities = (key, label, domains, extra = {}) => ({ key, label, kind: "entities", domains, ...extra });

const TRIGGER_SPECS = {
  state: {
    fields: [
      entities("entity_id", "Entity", ["*"], { required: true }),
      text("from", "From state"),
      text("to", "To state"),
      text("for", "For (e.g. 00:00:30)"),
      text("attribute", "Attribute"),
    ],
  },
  numeric_state: {
    fields: [
      entities("entity_id", "Entity", ["*"], { required: true }),
      number("above", "Above", { step: "any" }),
      number("below", "Below", { step: "any" }),
    ],
  },
  time: { fields: [text("at", "At (HH:MM:SS)", { required: true })] },
  time_pattern: {
    fields: [text("hours", "Hours"), text("minutes", "Minutes"), text("seconds", "Seconds")],
  },
  sun: {
    fields: [
      select("event", "Event", ["sunrise", "sunset"], { required: true }),
      text("offset", "Offset (e.g. -00:30:00)"),
    ],
  },
  event: {
    fields: [
      text("event_type", "Event type", { required: true }),
      { key: "event_data", label: "Event data (JSON)", kind: "json" },
    ],
  },
  homeassistant: {
    fields: [select("event", "Event", ["start", "shutdown"], { required: true })],
  },
  webhook: {
    fields: [
      text("webhook_id", "Webhook ID", { required: true }),
      boolean("local_only", "Local only"),
    ],
  },
};

const CONDITION_SPECS = {
  holiday: {
    fields: [text("name", "Holiday name / id (blank = any)", { hint: "Leave blank for any holiday" })],
  },
  time_window: {
    fields: [text("window", "Window", { required: true, hint: "HH:MM-HH:MM, supports overnight" })],
  },
  weekdays: {
    fields: [list("days", "Days", { hint: "mon,tue,wed,thu,fri,sat,sun", required: true })],
  },
  light_level: {
    fields: [
      entities("entity", "Sensor", ["sensor", "input_number"], { required: true }),
      select("mode", "Comparison", ["below", "above"]),
      number("value", "Value", { required: true, step: "any" }),
    ],
  },
};

const ACTION_SPECS = {
  turn_on: {
    label: "Turn on",
    fields: [
      entities("entity_id", "Lights", ["light"], { required: true }),
      number("brightness", "Brightness", { min: 0, max: 255, step: 1 }),
      text("color", "Color", { hint: "name or #hex" }),
      number("transition", "Transition (s)", { min: 0, step: 0.1 }),
    ],
  },
  turn_off: {
    label: "Turn off",
    fields: [
      entities("entity_id", "Lights", ["light"], { required: true }),
      number("transition", "Transition (s)", { min: 0, step: 0.1 }),
    ],
  },
  fade: {
    label: "Fade",
    fields: [
      entities("entity_id", "Lights", ["light"], { required: true }),
      select("mode", "Mode", ["fade_in", "fade_out", "cycle", "pulse", "accelerate"]),
      number("duration", "Duration (s)", { min: 0.1, step: 0.1 }),
      list("colors", "Colors", { hint: "names or #hex, comma-separated" }),
      { key: "palette", label: "Palette", kind: "palette" },
      select("curve", "Curve", ["linear", "ease_in", "ease_out", "ease_in_out", "accelerate", "decelerate"]),
      number("cycles", "Cycles", { min: 1, max: 100, step: 1 }),
      number("pulse_period", "Pulse period (s)", { min: 0.1, step: 0.1 }),
      number("rate_acceleration", "Rate acceleration", { min: 0.1, max: 1, step: 0.05 }),
      number("hold", "Hold (s)", { min: 0, step: 0.1 }),
      number("transition", "Transition (s)", { min: 0, step: 0.1 }),
    ],
  },
  play_sound: {
    label: "Play sound",
    fields: [
      entities("entity_id", "Players", ["media_player"], {}),
      { key: "asset", label: "Audio asset", kind: "asset", required: true },
      number("volume", "Volume", { min: 0, max: 1, step: 0.05 }),
      boolean("stop_others", "Stop other players first"),
      boolean("await", "Wait for playback"),
    ],
  },
  stop_sound: {
    label: "Stop sound",
    fields: [entities("entity_id", "Players", ["media_player"], { required: true })],
  },
  delay: {
    label: "Delay",
    fields: [number("value", "Seconds", { min: 0, step: 0.1, required: true })],
  },
};

const POLICY_LABELS = { interrupt: "Interrupt (restart)", skip: "Skip if running", queue: "Queue behind" };
const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const OPTION_LABELS = {
  fixed: "Fixed date", nth_weekday: "Nth weekday", span: "Date range", relative: "Relative date",
  all_day: "All day", custom: "Custom hours", dark: "Dark (sunset → sunrise)", dusk: "Dusk",
  clock: "Clock time", reference: "Saved palette", colors: "Custom colors",
  mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday",
};
const DATE_FIELDS = {
  fixed: [number("month", "Month", { min: 1, max: 12 }), number("day", "Day", { min: 1, max: 31 })],
  nth_weekday: [number("month", "Month", { min: 1, max: 12 }), number("nth", "Occurrence (1–5)", { min: 1, max: 5 }), select("weekday", "Weekday", WEEKDAYS)],
  span: [number("from_month", "Start month", { min: 1, max: 12 }), number("from_day", "Start day", { min: 1, max: 31 }), number("to_month", "End month", { min: 1, max: 12 }), number("to_day", "End day", { min: 1, max: 31 })],
  relative: [number("month", "Base month", { min: 1, max: 12 }), number("day", "Base day", { min: 1, max: 31 }), number("offset_days", "Offset (days)", { min: -366, max: 366 })],
};
const ROUTINE_TEMPLATES = {
  porch: { name: "Porch scare", icon: "mdi:halloween", description: "Fade selected lights through orange/purple, optionally play a chosen sound, wait, then turn those lights off." },
  christmas: { name: "Christmas ambience", icon: "mdi:pine-tree", description: "Cycle selected lights through red, gold and green. Leaves lights on; optional sunset trigger." },
  motion: { name: "Motion-triggered sound", icon: "mdi:motion-sensor", description: "A selected motion sensor and sound, explicit speakers, low playback volume and a cooldown." },
  demo: { name: "Safe timeline demo", icon: "mdi:timer-outline", description: "Two delays only (3 seconds total). No devices, sounds or automatic triggers. Try live progress safely." },
};
const STEP_ICONS = { delay:"mdi:timer-outline", fade:"mdi:palette", turn_on:"mdi:lightbulb-on", turn_off:"mdi:lightbulb-off", play_sound:"mdi:volume-high", stop_sound:"mdi:volume-off" };

class HolidayPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._uid = `holiday-panel-${++panelIdentity}`;
    this._fieldIdentity = 0;
    this._hass = null;
    this._data = { routines: [], holidays: [], palettes: [], audio: [], policies: ["interrupt", "skip", "queue"] };
    this._draft = null;
    this._selected = null;
    this._loading = false;
    this._message = null;
    this._built = false;
    this._raw = {};
    this._view = "overview";
    this._paletteEntries = [];
    this._audioSearch = "";
    this._browserVolume = 0.25;
    this._audioGeneration = 0;
    this._simulationOptions = { mode: "fade_in", duration: 3, curve: "linear", cycles: 1 };
    this._holidayEntries = [];
    this._holidayRawArea = null;
    this._buffers = {};
    this._rawModes = new Set();
    this._history = [];
    this._historyIndex = -1;
    this._baseline = null;
    this._pending = false;
    this._fields = [];
    this._previewGeneration = 0;
    this._liveGeneration = 0;
    this._liveStopped = false;
    this._collapsedActions = new Set();
    this._timelineCards = [];
    this._wizard = null;
    this._motionChanged = event => {
      if (event.matches) {
        this._stopSimulation();
        this._announce("Simulation paused because reduced motion was enabled. Use the progress slider for a static preview.");
      }
    };
    this._visibilityChanged = () => { if (document.hidden) this._stopSimulation(); };
    this._beforeUnload = event => {
      if (this._dirty()) { event.preventDefault(); event.returnValue = ""; }
    };
  }

  connectedCallback() {
    window.addEventListener("beforeunload", this._beforeUnload);
    this._liveStopped = false;
    this._motionQuery = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    this._motionQuery?.addEventListener?.("change", this._motionChanged);
    document.addEventListener?.("visibilitychange", this._visibilityChanged);
    if (this._built) this._scheduleLive();
  }

  disconnectedCallback() {
    window.removeEventListener("beforeunload", this._beforeUnload);
    clearTimeout(this._previewTimer);
    this._previewGeneration++;
    this._dialog?.close();
    this._stopSimulation();
    this._stopAudio();
    clearTimeout(this._overviewTimer);
    clearTimeout(this._liveTimer);
    this._liveStopped = true;
    this._liveGeneration++;
    this._motionQuery?.removeEventListener?.("change", this._motionChanged);
    document.removeEventListener?.("visibilitychange", this._visibilityChanged);
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built && hass) this._build();
    // Keep friendly names, availability and localized selector labels current.
    for (const selector of this.shadowRoot.querySelectorAll?.("ha-selector") || []) selector.hass = hass;
    if (!this._liveStopped && ["overview", "routines"].includes(this._view)) {
      const key = Object.entries(hass?.states || {}).filter(([id, state]) => state.attributes?.domain === DOMAIN || id.includes("holiday_automation_controller") || state.attributes?.routine_id).map(([id, state]) => `${id}:${state.last_updated}`).join("|");
      if (key !== this._overviewKey) {
        this._overviewKey = key;
        clearTimeout(this._overviewTimer);
        this._overviewTimer = setTimeout(() => this._refreshOverview(), 200);
      }
    }
  }

  set panel(panel) {
    this._panel = panel;
  }

  set narrow(narrow) {
    this._narrow = narrow;
  }

  _build() {
    this._built = true;
    const style = el("style");
    style.textContent = `
      :host { display:block; height:100%; overflow:auto; container:holiday-panel / inline-size; background:var(--primary-background-color, #fafafa); color:var(--primary-text-color); font-size:1rem; line-height:1.5; }
      *, *::before, *::after { box-sizing:border-box; }
      .wrap { position:relative; max-width:1100px; margin:0 auto; padding:clamp(12px, 2cqi, 24px); }
      .cols { display:grid; grid-template-columns:minmax(240px, 280px) minmax(0, 1fr); gap:16px; align-items:start; }
      .cols > * { min-width:0; }
      .card { background:var(--card-background-color, #fff); border:1px solid var(--divider-color, #ddd); border-radius:var(--ha-card-border-radius, 12px); padding:16px; box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.12)); }
      h1 { font-size: 1.4rem; margin: 0 0 12px; font-weight: 600; }
      h2, h3, h4 { margin:20px 0 10px; font-size:1.0625rem; font-weight:600; line-height:1.4; overflow-wrap:anywhere; }
      h4 { font-size:1rem; }
      .editor-title { margin-top:0; }
      label { display:block; font-size: .85rem; color: var(--secondary-text-color); margin: 10px 0 4px; }
      input, select, textarea, button { font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color, #f2f2f2); border: 1px solid var(--divider-color, #ddd); border-radius: 8px; padding: 8px; box-sizing: border-box; }
      input, select, textarea { width:100%; max-width:100%; min-width:0; min-height:44px; font-size:max(1rem, 16px); }
      input[type="checkbox"] { width: auto; }
      textarea { min-height:120px; resize:vertical; font-family:ui-monospace, monospace; line-height:1.5; }
      button { cursor: pointer; }
      button.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      button.danger { color: var(--error-color, #b00020); }
      button:disabled { opacity: .5; cursor: default; }
      button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible, summary:focus-visible, [tabindex="-1"]:focus-visible { outline:3px solid var(--primary-text-color); outline-offset:3px; }
      ha-selector:focus-within { outline:2px solid var(--primary-text-color); outline-offset:2px; border-radius:6px; }
      .row { display:flex; gap:8px; flex-wrap:wrap; }
      .row > * { flex: 1 1 140px; }
      .item { border: 1px solid var(--divider-color, #ddd); border-radius: 10px; padding: 12px; margin: 10px 0; }
      .item-head { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom: 4px; }
      .item-head .field { flex:1 1 160px; min-width:0; }
      .routine-btn { display:block; width:100%; text-align:left; margin: 4px 0; }
      .routine-btn::part(base) { width:100%; justify-content:flex-start; }
      .muted { color:var(--secondary-text-color); font-size:.9375rem; }
      .hint { color:var(--secondary-text-color); font-size:.875rem; margin:4px 0 0; }
      .msg { margin: 12px 0; padding: 10px; border-radius: 8px; background: var(--secondary-background-color, #eee); }
      .msg.error { border-inline-start:4px solid var(--error-color, #b00020); color:var(--primary-text-color); }
      .toolbar { display:flex; gap:8px; flex-wrap:wrap; margin-top: 16px; }
      .spacer { flex: 1 1 auto; }
      .empty { padding: 24px; text-align:center; color: var(--secondary-text-color); }
      ha-selector { display:block; width:100%; max-width:100%; min-width:0; --secondary-text-color:var(--primary-text-color); --ha-color-text-secondary:var(--primary-text-color); }
      .field { margin:12px 0; }
      .sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
      ha-button { --ha-button-border-radius:8px; max-width:100%; min-width:44px; min-height:44px; }
      ha-button::part(base) { min-width:44px; min-height:44px; max-width:100%; white-space:normal; overflow-wrap:anywhere; color:var(--primary-text-color); background:var(--card-background-color, #fff); border:1px solid var(--divider-color); }
      ha-button::part(label) { min-width:0; white-space:normal; overflow-wrap:anywhere; }
      ha-button.primary::part(base) { border:2px solid var(--primary-color); font-weight:600; }
      ha-button.danger::part(base) { border-color:var(--error-color, #b00020); color:var(--primary-text-color); }
      ha-button[aria-pressed="true"]::part(base) { background:var(--secondary-background-color); border-inline-start:4px solid var(--primary-color); }
      ha-button:focus-within::part(base) { outline:3px solid var(--primary-text-color); outline-offset:3px; }
      .edit-state { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:16px; }
      .edit-state .status { flex:1; font-size:.85rem; color:var(--secondary-text-color); }
      .edit-state .dirty { color:var(--primary-text-color); font-weight:600; }
      .field-error { color:var(--primary-text-color); border-inline-start:3px solid var(--error-color, #b00020); padding-inline-start:8px; font-size:.9375rem; margin:6px 0; }
      .preview { border:1px solid var(--divider-color); border-radius:12px; padding:16px; margin:12px 0; background:var(--secondary-background-color); }
      .preview h3 { margin:0 0 10px; }
      .badge { display:inline-block; border-radius:20px; padding:4px 10px; background:var(--card-background-color); font-size:.8rem; margin-bottom:8px; }
      dialog { max-width:480px; width:calc(100% - 24px); max-height:calc(100dvh - 24px); overflow:auto; border:1px solid var(--divider-color); border-radius:var(--ha-card-border-radius, 16px); padding:20px; background:var(--card-background-color); color:var(--primary-text-color); }
      dialog::backdrop { background:rgba(0,0,0,.45); }
      dialog h2 { margin-top:0; text-transform:none; color:var(--primary-text-color); }
      .msg { overflow-wrap:anywhere; }
      [hidden] { display:none !important; }
      .dashboard { margin-top:16px; }
      .metrics { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 180px),1fr)); gap:12px; }
      .metric { padding:16px; border:1px solid var(--divider-color); border-radius:12px; overflow-wrap:anywhere; }
      .metric strong { display:block; font-size:1.2rem; margin:8px 0; }
      .activity { list-style:none; padding:0; }
      .activity li { padding:10px 0; border-bottom:1px solid var(--divider-color); }
      .swatches { display:flex; flex-wrap:wrap; gap:8px; margin:8px 0; }
      .swatch { width:32px; height:32px; border:1px solid var(--divider-color); border-radius:8px; }
      .color-chip { display:inline-flex; flex-direction:column; align-items:center; gap:4px; font-size:.875rem; }
      .gradient { height:40px; border-radius:10px; border:1px solid var(--divider-color); margin:12px 0; }
      .simulation { background:#101010; border-radius:12px; padding:20px; text-align:center; }
      .simulation-light { width:100px; height:100px; border-radius:50%; margin:auto; border:1px solid #888; }
      .simulation-caption { color:#fff; }
      .color-row { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
      .color-row .field { flex:1 1 150px; }
      input[type=color] { width:48px; height:48px; padding:2px; }
      audio { width:100%; min-width:0; margin:8px 0; }
      .audio-card { padding:12px 0; border-bottom:1px solid var(--divider-color); overflow-wrap:anywhere; }
      .drop-zone { padding:14px; margin:10px 0; border:2px dashed var(--divider-color); border-radius:12px; }
      .drop-zone:focus-visible { outline:2px solid var(--primary-color); }
      .timeline { list-style:none; padding:0 0 0 18px; border-left:2px solid var(--divider-color); }
      .timeline-card { position:relative; }
      .timeline-card::before { content:""; position:absolute; width:10px; height:10px; border-radius:50%; background:var(--primary-color); left:-25px; top:20px; }
      .step-title { display:flex; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap; }
      .step-title strong { flex:1; }
      .step-summary { color:var(--secondary-text-color); font-size:.85rem; overflow-wrap:anywhere; }
      .timeline-card[data-running="true"] { border:2px solid var(--primary-color); }
      .timeline-card[data-completed="true"] { background:color-mix(in srgb,var(--success-color,#4caf50) 10%,transparent); }
      .live-run { padding:12px; border:1px solid var(--divider-color); border-radius:10px; margin:8px 0; }
      progress { width:100%; height:14px; accent-color:var(--primary-color); }
      .template-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 210px),1fr)); gap:12px; }
      .template { border:1px solid var(--divider-color); border-radius:12px; padding:14px; }
      .template h3 { margin:8px 0; }
      .notice { border-left:3px solid var(--warning-color,#e6a000); padding:10px; margin:12px 0; }
      p, strong, .status, .step-title, .template, .field, .live-run { min-width:0; overflow-wrap:anywhere; }
      .tabs { display:flex; flex-wrap:wrap; gap:8px; margin:12px 0 16px; }
      .tabs button { flex:1 1 120px; min-height:44px; padding:10px 14px; background:var(--card-background-color); color:var(--primary-text-color); border:1px solid var(--divider-color); }
      .tabs button[aria-selected="true"] { border-bottom:4px solid var(--primary-color); font-weight:700; }
      summary { min-height:44px; cursor:pointer; padding:8px 0; }
      .skip-link { position:absolute; inset-inline-start:12px; top:0; padding:12px; background:var(--card-background-color); color:var(--primary-text-color); z-index:5; transform:translateY(-150%); }
      .skip-link:focus { transform:none; }
      .tabpanel:focus-visible { outline:3px solid var(--primary-text-color); outline-offset:-3px; }
      @container holiday-panel (max-width:820px) { .cols { grid-template-columns:minmax(0, 1fr); } .card { padding:12px; } .row > * { flex-basis:120px; } }
      @container holiday-panel (max-width:420px) { .wrap { padding:12px; } .tabs { gap:6px; } .tabs button { flex-basis:90px; } .item { padding:10px; } .timeline { padding-inline-start:14px; } .timeline-card::before { left:-21px; } .toolbar > ha-button { flex:1 1 120px; } }
      @media (prefers-reduced-motion:reduce) { *, *::before, *::after { animation:none !important; transition:none !important; scroll-behavior:auto !important; } ha-button::part(base) { transition:none !important; } }
      @media (forced-colors:active) { .card, .item, .preview, .metric, .template { border:1px solid CanvasText; } .tabs button[aria-selected="true"], .timeline-card[data-running="true"] { border:3px solid Highlight; } .swatch, .gradient, .simulation-light { forced-color-adjust:none; } }
    `;
    const wrap = el("div", undefined, "wrap");
    const skip = el("a", "Skip to current section", "skip-link");
    skip.href = `#${this._uid}-overview`;
    skip.addEventListener("click", event => { event.preventDefault(); this._focusControl(this._viewPanels[this._view]); });
    wrap.append(skip);
    this._title = el("h1", "Holiday Controller");
    wrap.append(this._title);
    const tabs = el("div", undefined, "tabs");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "Controller sections");
    this._tabs = {};
    for (const view of ["overview", "routines", "holidays", "palettes", "audio"]) {
      const button = document.createElement("button");
      button.textContent = view[0].toUpperCase() + view.slice(1);
      button.id = `${this._uid}-tab-${view}`;
      button.type = "button";
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", String(view === this._view));
      button.setAttribute("aria-controls", `${this._uid}-${view}`);
      button.tabIndex = view === this._view ? 0 : -1;
      button.className = view === this._view ? "primary" : "";
      button.appearance = view === this._view ? "accent" : "plain";
      button.addEventListener("click", () => this._switchView(view));
      button.addEventListener("keydown", event => this._tabKeydown(event, view));
      this._tabs[view] = button;
      tabs.append(button);
    }
    wrap.append(tabs);
    this._msg = el("div", undefined, "msg");
    this._msg.hidden = true;
    this._msg.setAttribute("role", "status");
    this._msg.setAttribute("aria-live", "polite");
    wrap.append(this._msg);
    this._announcer = el("div", undefined, "sr-only");
    this._announcer.setAttribute("role", "status");
    this._announcer.setAttribute("aria-live", "polite");
    this._announcer.setAttribute("aria-atomic", "true");
    wrap.append(this._announcer);
    this._viewPanels = {};
    for (const view of Object.keys(this._tabs)) {
      const panel = el("section", undefined, "tabpanel");
      panel.id = `${this._uid}-${view}`;
      panel.tabIndex = -1;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", this._tabs[view].id);
      panel.hidden = view !== this._view;
      this._viewPanels[view] = panel;
      wrap.append(panel);
    }
    const cols = el("div", undefined, "cols");
    const left = el("aside", undefined, "card");
    const listTitle = el("h2", "Saved items", "editor-title");
    listTitle.id = `${this._uid}-list-title`;
    left.setAttribute("aria-labelledby", listTitle.id);
    this._listTitle = listTitle;
    left.append(listTitle);
    this._newBtn = el("button", "＋ New routine", "primary");
    this._newBtn.type = "button";
    this._newBtn.addEventListener("click", () => this._view === "audio" ? this._fileInput.click() : this._view === "palettes" ? this._newPalette() : this._view === "holidays" ? this._newHoliday() : this._newRoutine());
    const refresh = el("button", "Refresh");
    refresh.type = "button";
    refresh.addEventListener("click", async () => {
      if (await this._mayDiscard("Refresh and discard unsaved changes?")) {
        this._draft = null;
        this._wizard = null;
        this._holidayRawArea = null;
        await this._reload();
      }
    });
    this._list = el("div");
    this._audioTools = el("div");
    this._fileInput = el("input");
    this._fileInput.type = "file";
    this._fileInput.multiple = true;
    this._fileInput.accept = ".mp3,.wav,.ogg,.flac,.m4a";
    this._fileInput.hidden = true;
    this._fileInput.addEventListener("change", () => {
      const files = [...this._fileInput.files];
      this._fileInput.value = "";
      this._uploadAudio(files);
    });
    const search = el("ha-selector");
    search.hass = this._hass;
    search.selector = { text: {} };
    search.label = "Search audio names, IDs or tags";
    search.addEventListener("value-changed", event => { this._audioSearch = String(event.detail.value || ""); this._renderList(); });
    const drop = el("div", "Drop audio files here, or choose Upload audio. Files are validated by HA.", "drop-zone");
    drop.addEventListener("dragover", event => { event.preventDefault(); });
    drop.addEventListener("drop", event => { event.preventDefault(); if (this._view === "audio") this._uploadAudio([...event.dataTransfer.files]); });
    this._audioTools.append(search, drop, this._fileInput);
    const jump = el("button", "Jump to editor");
    jump.addEventListener("click", () => this._focusEditor());
    left.append(this._newBtn, refresh, jump, this._audioTools, this._list);
    this._editor = el("section", undefined, "card");
    this._editor.setAttribute("aria-labelledby", `${this._uid}-editor-title`);
    cols.append(left, this._editor);
    this._cols = cols;
    this._overview = el("section", undefined, "dashboard card");
    this._overview.setAttribute("aria-label", "Controller overview");
    this._viewPanels.overview.append(this._overview);
    this._viewPanels.routines.append(cols);
    this.shadowRoot.append(style, wrap);
    this._editor.addEventListener("keydown", event => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === "s") { event.preventDefault(); this._save(); }
      // Preserve the browser's text-field undo; toolbar undo covers whole edits.
    });
    this._editor.append(el("div", "Loading…", "empty"));
    this._reload();
  }

  /* ---------------------------------------------------------------- data */

  async _reload() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    this._setPending(this._pending);
    try {
      const [result, holidayResult, paletteResult] = await Promise.all([
        this._call("list_routines", {}), this._call("list_holidays", {}), this._call("list_palettes", {}),
      ]);
      this._paletteEntries = paletteResult?.palettes || [];
      this._holidayEntries = holidayResult?.holidays || [];
      this._data = {
        routines: result?.routines || [],
        holidays: result?.holidays || [],
        palettes: result?.palettes || [],
        audio: result?.audio || [],
        policies: result?.policies || ["interrupt", "skip", "queue"],
        overview: result?.overview || {}, audio_max_bytes: result?.audio_max_bytes || 20 * 1024 * 1024,
      };
      if (this._selected && !this._entries().some((r) => this._sameEntryId(r.id, this._selected))) {
        this._selected = null;
        this._draft = null;
      }
      if (this._selected) this._applySelected();
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
    } finally {
      this._loading = false;
      this._renderList();
      this._renderEditor();
      this._setPending(this._pending);
      this._scheduleLive();
    }
  }

  _applySelected() {
    const entry = this._entries().find((r) => this._sameEntryId(r.id, this._selected));
    if (entry) this._draft = this._view === "audio" ? this._clone(entry) : this._view === "holidays"
      ? this._holidayDefinition(entry.definition) : this._clone(entry.definition);
    if (entry) this._selected = entry.id;
    else { this._draft = null; this._selected = null; }
    if (entry && this._draft && typeof this._draft === "object" && !Array.isArray(this._draft)) this._draft.id = entry.id;
    if (this._view === "routines" && this._draft && typeof this._draft === "object" && !Array.isArray(this._draft)) {
      for (const [key, alias] of [["trigger", "triggers"], ["condition", "conditions"], ["actions", "steps"]]) {
        if (!(key in this._draft)) this._draft[key] = this._clone(this._draft[alias] || []);
      }
    }
    this._holidayRawArea = null;
    this._paletteMode = null;
    this._resetHistory(true);
  }

  _entries() {
    return this._view === "palettes" ? this._paletteEntries : this._view === "audio" ? this._data.audio : this._view === "holidays" ? this._holidayEntries : this._data.routines;
  }

  _sameEntryId(left, right) {
    return this._view === "palettes" ? left === right : String(left ?? "").toLowerCase() === String(right ?? "").toLowerCase();
  }

  _setText(node, text) {
    if (node && node.textContent !== text) node.textContent = text;
  }

  _announce(text) {
    if (!document.hidden) this._setText(this._announcer, text);
  }

  _tabKeydown(event, view) {
    const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
    if (!keys.includes(event.key) || this._pending || this._loading) return;
    event.preventDefault();
    const views = Object.keys(this._tabs);
    const rtl = this._hass?.locale?.direction === "rtl" || this._hass?.locale?.isRTL;
    let index = views.indexOf(view);
    if (event.key === "Home") index = 0;
    else if (event.key === "End") index = views.length - 1;
    else index = (index + (event.key === "ArrowRight" ? 1 : -1) * (rtl ? -1 : 1) + views.length) % views.length;
    for (const [key, button] of Object.entries(this._tabs)) button.tabIndex = key === views[index] ? 0 : -1;
    this._focusControl(this._tabs[views[index]]);
    // Manual activation: arrows never discard a draft or trigger a modal.
    // Native Enter/Space activates the focused tab.
  }

  _syncPanels() {
    for (const [view, panel] of Object.entries(this._viewPanels)) panel.hidden = view !== this._view;
    if (this._view !== "overview" && this._cols.parentNode !== this._viewPanels[this._view]) this._viewPanels[this._view].append(this._cols);
  }

  _deepActiveElement() {
    let node = document.activeElement;
    while (node?.shadowRoot?.activeElement) node = node.shadowRoot.activeElement;
    return node;
  }

  _parent(node) { return node?.parentNode || node?.host || null; }

  _captureEditorFocus() {
    const active = this._deepActiveElement();
    let node = active;
    let key = null;
    while (node && node !== this._editor) {
      key = node._focusKey || key;
      if (!key && (node.tagName?.toLowerCase() === "ha-button" || node.tagName?.toLowerCase() === "button")) key = `button:${node.getAttribute?.("aria-label") || node.textContent}`;
      node = this._parent(node);
    }
    if (!node) return null;
    return { type: "key", key, start: active?.selectionStart, end: active?.selectionEnd };
  }

  async _restoreEditorFocus(intent, generation, anchor) {
    await Promise.resolve();
    if (generation !== this._focusGeneration || this._liveStopped) return;
    let target;
    if (intent.type === "step") target = this._timelineCards.find(step => step.index === intent.index)?.heading;
    else if (intent.type === "field") target = this._fields.find(record => record.field.label === intent.label)?.input;
    else if (intent.type === "key" && intent.key) target = [...this._editor.querySelectorAll("*")].find(node => node._focusKey === intent.key || (`button:${node.getAttribute?.("aria-label") || node.textContent}` === intent.key && ["ha-button", "button"].includes(node.tagName?.toLowerCase())));
    target = target && !target.disabled ? target : this._editorHeading;
    await target?.updateComplete;
    if (generation !== this._focusGeneration || target?.isConnected === false) return;
    if (this._deepActiveElement() !== anchor) return; // Never steal focus moved by the user.
    const focused = this._focusControl(target);
    if (intent.type === "key" && Number.isInteger(intent.start)) {
      try { focused?.setSelectionRange?.(intent.start, intent.end); } catch (error) { /* Number/color fields do not have text selection. */ }
    }
  }

  _focusEditor() {
    this._focusControl(this._editorHeading);
    this._editorHeading?.scrollIntoView?.({ block: "start", behavior: "instant" });
  }

  async _switchView(view) {
    if (view === this._view) return;
    if (this._pending || this._loading) return;
    if (this._dirty() && !await this._confirm("Unsaved changes", "Switch editor and discard unsaved changes?")) return;
    this._stopAudio();
    this._stopSimulation();
    clearTimeout(this._liveTimer);
    this._liveGeneration++;
    this._view = view;
    this._selected = null;
    this._draft = null;
    this._wizard = null;
    this._raw = {};
    this._holidayRawArea = null;
    this._resetHistory(true);
    for (const [key, button] of Object.entries(this._tabs)) {
      button.setAttribute("aria-selected", String(key === view));
      button.tabIndex = key === view ? 0 : -1;
      button.className = key === view ? "primary" : "";
      button.appearance = key === view ? "accent" : "plain";
    }
    this._newBtn.textContent = view === "audio" ? "Upload audio" : view === "palettes" ? "＋ New palette" : view === "holidays" ? "＋ New holiday" : "＋ New routine";
    this._listTitle.textContent = `Saved ${view}`;
    this._setMessage(null);
    this._renderList();
    this._renderEditor();
    if (view === "overview") this._refreshOverview();
    this._scheduleLive();
  }

  async _newHoliday() {
    if (this._pending || this._loading || (this._dirty() && !await this._confirm("Unsaved changes", "Create a new holiday and discard unsaved changes?"))) return;
    this._setMessage(null);
    this._wizard = null;
    this._selected = null;
    this._holidayRawArea = null;
    this._paletteMode = null;
    this._draft = { id: "", name: "", enabled: true, date: { type: "fixed", month: 10, day: 31 } };
    this._focusIntent = { type: "heading" };
    this._resetHistory(false);
    this._renderList();
    this._renderEditor();
  }

  async _newRoutine() {
    if (this._pending || this._loading || (this._dirty() && !await this._confirm("Unsaved changes", "Create a new routine and discard unsaved changes?"))) return;
    this._selected = null;
    this._wizard = null;
    this._raw = {};
    this._draft = { id: "", name: "", trigger: [], condition: [], actions: [], policy: "interrupt", cooldown: 0 };
    this._focusIntent = { type: "heading" };
    this._resetHistory(false);
    this._renderList();
    this._renderEditor();
  }

  async _selectRoutine(id, force = false) {
    if (this._pending || this._loading || (!force && this._dirty() && !await this._confirm("Unsaved changes", "Select another item and discard unsaved changes?"))) return;
    this._setMessage(null);
    this._wizard = null;
    this._selected = id;
    this._raw = {};
    this._applySelected();
    this._focusIntent = { type: "heading" };
    this._renderList();
    this._renderEditor();
  }

  _clone(value) {
    return JSON.parse(JSON.stringify(value ?? {}));
  }

  _setMessage(text, error = false) {
    this._message = text ? { text, error } : null;
    if (!this._msg) return;
    this._msg.hidden = !text;
    this._setText(this._msg, text || "");
    this._msg.className = error ? "msg error" : "msg";
    this._msg.setAttribute("role", error ? "alert" : "status");
    this._msg.setAttribute("aria-live", error ? "assertive" : "polite");
  }

  /* Bounded whole-editor history includes unapplied/invalid JSON, not just the
   * last successfully parsed draft. Opening a JSON view is not itself an edit. */
  _snapshot() { return JSON.stringify({ draft: this._draft, buffers: this._buffers }); }

  _resetHistory(saved) {
    this._buffers = {};
    this._rawModes = new Set();
    this._collapsedActions.clear();
    this._history = [this._snapshot()];
    this._historyIndex = 0;
    this._baseline = saved ? this._snapshot() : null;
    this._previewGeneration++;
    clearTimeout(this._previewTimer);
  }

  _dirty() { return Boolean(this._wizard) || (this._draft !== null && this._snapshot() !== this._baseline); }

  _edited() {
    if (this._draft === null) return;
    const current = this._snapshot();
    if (this._history[this._historyIndex] !== current) {
      this._history = this._history.slice(0, this._historyIndex + 1);
      this._history.push(current);
      if (this._history.length > 100) this._history.shift();
      this._historyIndex = this._history.length - 1;
    }
    this._updateEditState();
    if (this._view === "routines") this._renderRoutineLive();
    if (this._view === "holidays") this._schedulePreview();
    if (this._view === "palettes") this._schedulePalettePreview();
  }

  _updateEditState() {
    if (!this._editStatus) return;
    this._setText(this._editStatus, this._pending ? "Saving…" : this._dirty() ? "Unsaved changes" : "All changes saved");
    this._editStatus.className = this._dirty() ? "status dirty" : "status";
    this._undoButton.disabled = this._pending || this._historyIndex <= 0;
    this._redoButton.disabled = this._pending || this._historyIndex >= this._history.length - 1;
  }

  _historyStep(delta) {
    if (this._pending) return;
    this._edited();
    const index = this._historyIndex + delta;
    if (index < 0 || index >= this._history.length) return;
    this._historyIndex = index;
    const state = JSON.parse(this._history[index]);
    this._draft = state.draft;
    this._buffers = state.buffers;
    this._paletteMode = null;
    this._collapsedActions.clear();
    for (const key of Object.keys(this._buffers)) this._rawModes.add(key);
    this._setMessage(null);
    this._renderEditor();
  }

  _editBar() {
    const bar = el("div", undefined, "edit-state");
    this._editStatus = el("span");
    this._editStatus.setAttribute("role", "status");
    this._undoButton = el("button", "Undo");
    this._redoButton = el("button", "Redo");
    this._undoButton.addEventListener("click", () => this._historyStep(-1));
    this._redoButton.addEventListener("click", () => this._historyStep(1));
    bar.append(this._editStatus, this._undoButton, this._redoButton);
    this._updateEditState();
    return bar;
  }

  async _mayDiscard(message) {
    return !this._pending && !this._loading && (!this._dirty() || await this._confirm("Unsaved changes", message));
  }

  _confirm(title, message, destructive = false) {
    if (this._dialog) return Promise.resolve(false);
    const dialog = el("dialog");
    // Node tests/older embedded browsers retain the synchronous native fallback.
    if (!dialog.showModal) return Promise.resolve(window.confirm(message));
    return new Promise(resolve => {
      const previous = this._deepActiveElement();
      this._dialog = dialog;
      const heading = el("h2", title);
      heading.id = `${this._uid}-confirmation-title`;
      dialog.setAttribute("aria-labelledby", heading.id);
      const cancel = el("button", "Cancel");
      const accept = el("button", destructive ? "Delete" : "Discard changes", destructive ? "danger" : "primary");
      let confirmed = false;
      cancel.addEventListener("click", () => dialog.close());
      accept.addEventListener("click", () => { confirmed = true; dialog.close(); });
      dialog.addEventListener("close", () => {
        dialog.remove(); this._dialog = null;
        if (previous?.isConnected !== false && !previous?.disabled) this._focusControl(previous);
        resolve(confirmed);
      });
      const description = el("p", message);
      description.id = `${this._uid}-confirmation-description`;
      dialog.setAttribute("aria-describedby", description.id);
      dialog.append(heading, description, cancel, accept);
      this.shadowRoot.append(dialog);
      dialog.showModal();
      // HA buttons render asynchronously; calling focus before updateComplete
      // dereferences a not-yet-created internal button.
      Promise.resolve(cancel.updateComplete).then(() => {
        if (dialog.open) this._focusControl(cancel);
      });
    });
  }

  _focusControl(control) {
    if (!control || control.disabled || control.isConnected === false) return null;
    const focus = node => {
      if (node.shadowRoot) for (const child of node.shadowRoot.querySelectorAll("*")) { const found = focus(child); if (found) return found; }
      if (node.matches?.("input, textarea, button, select, [tabindex='0'], [tabindex='-1']") && !node.disabled && !node.hidden && node.type !== "hidden") { node.focus(); return node; }
      return null;
    };
    const focused = focus(control);
    if (focused) return focused;
    control.focus?.();
    return control;
  }

  /* --------------------------------------------------------------- render */

  _renderList() {
    if (!this._list) return;
    this._list.replaceChildren();
    this._routineListButtons = new Map();
    this._audioTools.hidden = this._view !== "audio";
    if (this._view === "audio") return this._renderAudioList();
    if (!this._entries().length) {
      this._list.append(el("p", `No ${this._view} yet. Create one to get started.`, "muted"));
      return;
    }
    for (const routine of this._entries()) {
      const button = el("button", undefined, "routine-btn");
      button.type = "button";
      const suffix = routine.valid === false ? " (invalid)" : routine.enabled === false ? " — disabled" : routine.busy ? " — running" : "";
      button.textContent = `${routine.name || routine.id}${suffix}`;
      button.setAttribute("aria-pressed", String(routine.id === this._selected));
      button.appearance = routine.id === this._selected ? "accent" : "plain";
      button.addEventListener("click", () => this._selectRoutine(routine.id));
      this._list.append(button);
      if (this._view === "routines") this._routineListButtons.set(String(routine.id).toLowerCase(), button);
      if (this._view === "palettes") this._list.append(this._swatches(routine.rgb_colors || []));
    }
    this._updateRoutineList();
  }

  _renderEditor() {
    const focus = this._captureEditorFocus();
    this._renderEditorBody();
    const intent = this._focusIntent || focus;
    this._focusIntent = null;
    const generation = this._focusGeneration = (this._focusGeneration || 0) + 1;
    if (intent) this._restoreEditorFocus(intent, generation, this._deepActiveElement());
  }

  _renderEditorBody() {
    if (!this._editor) return;
    this._edited();
    this._fields = [];
    this._raw = {};
    this._timelineCards = [];
    this._liveBox = null;
    this._editor.replaceChildren();
    this._stopSimulation();
    this._syncPanels();
    this._overview.hidden = this._view !== "overview";
    this._cols.hidden = this._view === "overview";
    if (this._view === "overview") return this._renderOverview();
    this._editorHeading = el("h2", `${this._view[0].toUpperCase() + this._view.slice(1)} editor${this._draft?.name ? `: ${this._draft.name}` : ""}`, "editor-title");
    this._editorHeading.id = `${this._uid}-editor-title`;
    this._editorHeading.tabIndex = -1;
    this._editor.append(this._editorHeading);
    if (this._draft !== null) this._editor.append(this._editBar());
    if (this._view === "palettes") return this._renderPaletteEditor();
    if (this._view === "audio") return this._renderAudioEditor();
    if (this._view === "holidays") return this._renderHolidayEditor();
    if (this._wizard) return this._renderTemplateWizard();
    if (!this._draft) {
      this._editor.append(el("h2", "Build a routine"), el("p", "Choose a template, review the unsaved draft, then Save. No template runs or saves itself.", "muted"), this._templateGallery());
      return;
    }
    const draft = this._draft;
    const head = el("div");
    head.append(this._field(text("name", "Name"), draft, value => { draft.name = value; }));
    head.append(this._field(text("id", "ID", { disabled: Boolean(this._selected), hint: "Auto from name. Existing IDs stay stable to preserve references and statistics." }), draft, value => { draft.id = value; }));
    head.append(this._field(select("policy", "If a routine is already running", this._data.policies.map(value => ({ value, label: POLICY_LABELS[value] || value }))), { policy: draft.policy || "interrupt" }, value => { draft.policy = value; }));
    this._editor.append(head);
    this._liveBox = el("section", undefined, "preview");
    this._liveBox.setAttribute("aria-label", "Live routine status");
    this._editor.append(this._liveBox);
    this._editor.append(this._field(number("cooldown", "Cooldown (seconds)", {
      min: 0, max: 86400, step: "any",
      hint: "0 disables. Minimum interval between accepted manual/triggered runs (including queued jobs). Skipped attempts do not extend it; reload/restart resets elapsed cooldown.",
    }), { cooldown: draft.cooldown ?? 0 }, value => {
      draft.cooldown = value === undefined ? 0 : value;
    }));

    this._editor.append(this._section("trigger", "Triggers", "state", (config) => config?.platform));
    this._editor.append(this._section("condition", "Conditions (all must match)", "holiday", this._conditionKind));
    this._editor.append(this._section("actions", "Actions (run in order)", "turn_on", (config) => Object.keys(config || {})[0]));
    this._editor.append(el("p", "Save attaches configured automatic triggers immediately. Save & run now can control real devices; it is not a simulation.", "notice"));

    const toolbar = el("div", undefined, "toolbar");
    const save = el("button", "Save", "primary");
    save.type = "button";
    save.addEventListener("click", () => this._save());
    const test = el("button", "Save & run now");
    test.type = "button";
    test.addEventListener("click", () => this._saveAndRun());
    const reload = el("button", "Revert");
    reload.type = "button";
    reload.addEventListener("click", () => this._revert());
    const spacer = el("div", undefined, "spacer");
    const remove = el("button", "Delete", "danger");
    remove.type = "button";
    remove.disabled = !this._selected;
    remove.addEventListener("click", () => this._delete());
    toolbar.append(save, test, reload, spacer, remove);
    this._editor.append(toolbar);
    this._renderRoutineLive();
  }

  _section(key, title, defaultType, kindOf) {
    const container = el("div");
    container.append(el("h3", title));
    const cards = el(key === "actions" ? "ol" : "div", undefined, key === "actions" ? "timeline" : "");
    if (key === "actions") cards.setAttribute("aria-label", "Routine action timeline");
    const items = Array.isArray(this._draft[key]) ? this._draft[key] : [];
    const firstField = this._fields.length;
    items.forEach((item, index) => {
      const first = this._fields.length;
      cards.append(this._card(key, item, index, kindOf));
      if (key === "actions") for (const record of this._fields.slice(first)) record.stepIndex = index;
    });
    for (const record of this._fields.slice(firstField)) record.section = key;
    container.append(cards);
    const add = el("button", `＋ Add ${title.split(" ")[0].toLowerCase()}`);
    add.type = "button";
    add.addEventListener("click", () => {
      if (!this._commitBuffers()) return;
      this._collapsedActions.clear();
      this._draft[key] = (this._draft[key] || []).concat([this._blank(key, defaultType)]);
      this._focusIntent = key === "actions" ? { type: "step", index: this._draft[key].length - 1 } : { type: "heading" };
      this._renderEditor();
    });
    const rawToggle = el("button", "Edit as JSON");
    rawToggle._focusKey = `json-toggle:${key}`;
    rawToggle.setAttribute("aria-expanded", "false");
    rawToggle.type = "button";
    rawToggle.addEventListener("click", () => this._toggleRaw(key, container, cards, add, rawToggle, true));
    const row = el("div", undefined, "row");
    row.append(add, rawToggle);
    container.append(row);
    if (this._rawModes.has(key)) this._toggleRaw(key, container, cards, add, rawToggle);
    return container;
  }

  _blank(key, type) {
    if (key === "trigger") return { platform: type };
    if (key === "actions") return { [type]: {} };
    return this._writeCondition(type, {});
  }

  _card(section, item, index, kindOf) {
    const action = section === "actions";
    const card = el(action ? "li" : "div", undefined, action ? "item timeline-card" : "item");
    const body = el("div");
    const head = el("div", undefined, "item-head");
    const options = this._typeOptions(section);
    const current = kindOf(item);
    const type = options.some(([v]) => v === current) ? current : "__raw__";
    const typeField = this._field(select("type", "Step type", options.map(([value, label]) => ({ value, label }))), { type }, value => {
      if (!this._commitBuffers()) return false;
      this._collapsedActions.clear();
      delete this._buffers[`${section}.${index}`];
      this._rawModes.delete(`${section}.${index}`);
      this._draft[section][index] = this._blank(section, value === "__raw__" ? "" : value);
      this._renderEditor();
    });
    const up = el("button", "↑");
    up.type = "button";
    up.disabled = index === 0;
    up.setAttribute("aria-label", `Move ${action ? "step" : section} ${index + 1} up`);
    up.addEventListener("click", () => this._move(section, index, -1));
    const down = el("button", "↓");
    down.type = "button";
    down.disabled = index === this._draft[section].length - 1;
    down.setAttribute("aria-label", `Move ${action ? "step" : section} ${index + 1} down`);
    down.addEventListener("click", () => this._move(section, index, 1));
    const del = el("button", "✕");
    del.type = "button";
    del.addEventListener("click", () => {
      if (!this._commitBuffers()) return;
      this._collapsedActions.clear();
      this._draft[section].splice(index, 1);
      this._focusIntent = action && this._draft[section].length ? { type: "step", index: Math.min(index, this._draft[section].length - 1) } : { type: "heading" };
      this._renderEditor();
    });
    del.setAttribute("aria-label", `Remove ${action ? "step" : section} ${index + 1}`);
    if (action) {
      const title = el("div", undefined, "step-title");
      const icon = el("ha-icon"); icon.icon = type === "__raw__" ? "mdi:code-json" : STEP_ICONS[current] || "mdi:code-json";
      icon.setAttribute("aria-hidden", "true");
      const marker = el("span", undefined, "badge");
      const heading = el("h4", `Step ${index + 1} · ${ACTION_SPECS[current]?.label || "Advanced action"}`);
      heading.tabIndex = -1;
      heading.id = `${this._uid}-step-${index}`;
      title.append(icon, heading, marker);
      const summary = el("p", this._stepSummary(item), "step-summary");
      const collapse = el("button", this._collapsedActions.has(index) ? "Expand" : "Collapse");
      body.hidden = this._collapsedActions.has(index);
      body.id = `${this._uid}-step-fields-${index}`;
      collapse.setAttribute("aria-controls", body.id);
      collapse.setAttribute("aria-expanded", String(!body.hidden));
      collapse.setAttribute("aria-label", `Toggle fields for step ${index + 1}`);
      collapse.addEventListener("click", () => {
        body.hidden = !body.hidden;
        if (body.hidden) this._collapsedActions.add(index); else this._collapsedActions.delete(index);
        collapse.textContent = body.hidden ? "Expand" : "Collapse";
        collapse.setAttribute("aria-expanded", String(!body.hidden));
      });
      const duplicate = el("button", "Duplicate");
      duplicate.setAttribute("aria-label", `Duplicate step ${index + 1}`);
      duplicate.addEventListener("click", () => this._duplicateStep(index));
      const handle = el("button", "↕ Drag");
      handle.draggable = true;
      handle.setAttribute("aria-label", `Drag step ${index + 1}; up/down buttons also reorder`);
      handle.addEventListener("dragstart", event => this._startStepDrag(event, index));
      handle.addEventListener("dragend", () => { this._stepDrag = null; });
      card.addEventListener("dragover", event => { if (this._stepDrag) { event.preventDefault(); event.dataTransfer.dropEffect = "move"; } });
      card.addEventListener("drop", event => this._dropStep(event, index));
      head.append(handle, collapse, duplicate);
      card.append(title, summary);
      this._timelineCards.push({ card, marker, summary, index, body, collapse, heading });
    }
    head.append(typeField, up, down, del);
    card.append(head);
    card.append(body);

    if (type === "__raw__") {
      const area = el("textarea");
      this._bindJSON(area, `${section}.${index}`, item, parsed => {
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Expected an object");
      });
      body.append(el("p", "Advanced item — edit the raw mapping.", "hint"), area, area._jsonError);
      return card;
    }

    if (section === "condition") {
      const values = this._readCondition(item);
      const spec = CONDITION_SPECS[type];
      for (const field of spec.fields) {
        body.append(this._field(field, values, (value) => {
          values[field.key] = value;
          this._draft[section][index] = this._writeCondition(type, values);
        }));
      }
      return card;
    }

    const spec = section === "trigger" ? TRIGGER_SPECS[type] : ACTION_SPECS[type];
    let params = section === "trigger" ? item : item[type];
    if (section === "actions" && params == null) params = {};
    if (section === "actions" && (typeof params !== "object" || Array.isArray(params))) {
      params = { value: params };
    }
    if (section === "actions") {
      // Presentation normalization must not dirty or rewrite an untouched draft.
      params = { ...params };
      for (const [key, aliases] of [["entity_id", ["targets", "players"]], ["asset", ["sound"]], ["await", ["await_playback"]]]) {
        if (params[key] == null) for (const alias of aliases) if (params[alias] != null) { params[key] = params[alias]; break; }
        for (const alias of aliases) delete params[alias];
      }
    }
    for (const field of spec.fields) {
      const effective = field.key === "colors" && Array.isArray(params.colors) && params.colors.some(color => typeof color !== "string") ? { ...field, kind: "json", label: "Colors (JSON)", hint: "Color names, hex strings or RGB triplets as a JSON list" } : field;
      body.append(this._field({ ...effective, bufferKey: section === "actions" ? `${section}.${index}.${type}.${field.key}` : `${section}.${index}.${field.key}` }, params, (value) => {
        if (isEmpty(value)) delete params[field.key];
        else params[field.key] = value;
        this._draft[section][index] = section === "trigger" ? params : { [type]: params };
      }));
    }
    return card;
  }

  _typeOptions(section) {
    if (section === "trigger") {
      return Object.keys(TRIGGER_SPECS).map((type) => [type, `Trigger: ${type}`]).concat([["__raw__", "Advanced (JSON)"]]);
    }
    if (section === "actions") {
      return Object.keys(ACTION_SPECS).map((type) => [type, ACTION_SPECS[type].label]).concat([["__raw__", "Advanced (JSON)"]]);
    }
    return Object.keys(CONDITION_SPECS)
      .map((type) => [type, type === "holiday" ? "Holiday active" : type.replace("_", " ")])
      .concat([["__raw__", "Advanced (JSON)"]]);
  }

  _move(section, index, delta) {
    if (!this._commitBuffers()) return;
    const list = this._draft[section];
    const target = index + delta;
    if (target < 0 || target >= list.length) return;
    this._collapsedActions.clear();
    [list[index], list[target]] = [list[target], list[index]];
    this._focusIntent = section === "actions" ? { type: "step", index: target } : { type: "heading" };
    this._renderEditor();
  }

  _stableJSON(value) {
    if (Array.isArray(value)) return `[${value.map(item => this._stableJSON(item)).join(",")}]`;
    if (value && typeof value === "object") return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${this._stableJSON(value[key])}`).join(",")}}`;
    return JSON.stringify(value);
  }

  _stepSummary(item) {
    if (!item || typeof item !== "object") return "Advanced action · edit JSON to repair";
    const kind = Object.keys(item)[0];
    const raw = item[kind];
    const params = raw && typeof raw === "object" ? raw : { value: raw };
    const seconds = value => Number.isFinite(Number(value)) && Number(value) >= 0 ? `${Number(value)}s` : "duration required";
    const targets = params.entity_id || params.players || params.targets || [];
    const names = (Array.isArray(targets) ? targets : [targets]).map(id => this._hass?.states?.[id]?.attributes?.friendly_name || id).join(", ");
    if (kind === "delay") return `Wait ${seconds(params.value ?? 0)}`;
    if (kind === "fade") return `${names || "Choose lights"} · ${params.mode || "fade_in"} · ${seconds(params.duration ?? 3)}${params.hold ? ` + ${seconds(params.hold)} hold` : ""}`;
    if (kind === "play_sound") {
      const id = params.asset ?? params.sound;
      const asset = this._data.audio.find(asset => asset.id === id);
      return `${names || "Configured default players"} · ${asset?.name || (String(id || "").includes("://") ? "External media" : "Choose sound")} · ${(params.await ?? params.await_playback) ? "Wait for playback (duration unknown)" : "Start playback, not awaited"}`;
    }
    if (kind === "turn_on" || kind === "turn_off") return `${names || "Choose lights"} · Device call${params.transition ? ` · ${seconds(params.transition)} device transition (not an explicit wait)` : ""}`;
    if (kind === "stop_sound") return `${names || "Choose players"} · Stop playback`;
    return "Advanced action · preserved as JSON";
  }

  _duplicateStep(index) {
    if (this._pending || !this._commitBuffers()) return;
    const actions = this._draft.actions;
    if (!Array.isArray(actions) || !Number.isInteger(index) || index < 0 || index >= actions.length) return;
    actions.splice(index + 1, 0, this._clone(actions[index]));
    this._collapsedActions.clear();
    this._focusIntent = { type: "step", index: index + 1 };
    this._renderEditor();
  }

  _startStepDrag(event, index) {
    if (this._pending || this._view !== "routines") return event.preventDefault();
    try {
      const actions = this._payload(false).actions;
      this._stepDrag = { index, owner: this._draft, token: `hc-step-${Date.now()}-${Math.random()}`, actions: this._stableJSON(actions) };
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("application/x-holiday-controller-step", this._stepDrag.token);
    } catch (error) {
      event.preventDefault();
      this._setMessage("Fix JSON before reordering steps.", true);
    }
  }

  _dropStep(event, target) {
    event.preventDefault();
    const drag = this._stepDrag;
    this._stepDrag = null;
    if (!drag || drag.owner !== this._draft || this._pending || this._view !== "routines" || event.dataTransfer.getData("application/x-holiday-controller-step") !== drag.token) return;
    try { if (drag.actions !== this._stableJSON(this._payload(false).actions)) return; }
    catch (error) { return; }
    if (!this._commitBuffers()) return;
    const actions = this._draft.actions;
    if (!Array.isArray(actions) || !Number.isInteger(target) || target < 0 || target >= actions.length || drag.index < 0 || drag.index >= actions.length) return;
    actions.splice(target, 0, actions.splice(drag.index, 1)[0]);
    this._collapsedActions.clear();
    this._focusIntent = { type: "step", index: target };
    this._renderEditor();
  }

  _updateRoutineList() {
    if (this._view !== "routines") return;
    for (const routine of this._data.routines) {
      const button = this._routineListButtons?.get(String(routine.id).toLowerCase());
      if (!button) continue;
      const jobs = routine.jobs || [];
      const running = jobs.filter(job => job.status === "running").length;
      const pending = jobs.filter(job => job.status === "pending").length;
      const status = routine.valid === false ? " (invalid)" : routine.job_count > jobs.length ? ` — ${routine.job_count} active/pending (first ${jobs.length} shown)` : running || pending ? ` — ${running} running / ${pending} pending` : routine.busy ? " — running" : "";
      button.textContent = `${routine.name || routine.id}${status}${routine.cooldown_remaining > 0 ? ` — cooldown ${Math.ceil(routine.cooldown_remaining)}s` : ""}`;
    }
  }

  _renderRoutineLive() {
    if (this._view !== "routines" || !this._liveBox || !this._draft) return;
    const routine = this._data.routines.find(r => String(r.id).toLowerCase() === String(this._selected || "").toLowerCase());
    const stats = routine?.statistics || {};
    const jobs = routine?.jobs || [];
    this._liveBox.replaceChildren(el("h3", "Live execution"), el("p", `Runs: ${stats.run_count || 0} · Last run: ${stats.last_run || "Never"} · Last status: ${stats.last_status || "—"}. Live updates; no Refresh needed.`, "muted"));
    this._liveBox.append(el("p", routine?.cooldown_remaining > 0 ? `Cooldown: ${Math.ceil(routine.cooldown_remaining)}s remaining. Rejected requests do not extend it.` : "Cooldown ready (conditions and overlap policy still apply).", "hint"));
    if (stats.last_status && stats.last_status !== "running") this._liveBox.append(el("p", `Latest outcome: ${{done:"Completed",cancelled:"Cancelled",failed:"Failed",interrupted:"Interrupted on restart"}[stats.last_status] || stats.last_status}${stats.last_reason ? ` · ${stats.last_reason}` : ""}${stats.last_error_type ? ` · ${stats.last_error_type}` : ""}`));
    if (this._liveError) this._liveBox.append(el("p", "Live updates temporarily unavailable; retrying. Your edits are retained.", "field-error"));
    if (!this._selected) this._liveBox.append(el("p", "Save this draft before requesting a run.", "hint"));
    let draftMatches = false;
    try {
      const draft = this._payload(false);
      draftMatches = Boolean(routine) && this._stableJSON(draft.actions || draft.steps || []) === this._stableJSON(routine.definition?.actions || routine.definition?.steps || []);
    } catch (error) { /* Invalid/unapplied JSON must not be highlighted as a saved run. */ }
    const matching = jobs.filter(job => draftMatches && job.action_revision && job.action_revision === routine?.action_revision);
    if (routine?.job_count > jobs.length) this._liveBox.append(el("p", `Showing the first ${jobs.length} of ${routine.job_count} active/pending jobs. Timeline markers refer to displayed matching jobs only.`, "notice"));
    if (jobs.length !== matching.length) this._liveBox.append(el("p", "Execution uses a different saved action snapshot. Timeline highlights are hidden for those runs; editing never changes in-flight steps.", "notice"));
    for (const job of jobs) {
      const row = el("div", undefined, "live-run");
      const queued = job.status === "pending";
      const total = Math.max(0, Number(job.total_steps) || 0);
      const completed = Math.max(0, Math.min(total, Number(job.completed_steps) || 0));
      const label = queued ? job.queued ? "Queued — execution has not started" : "Accepted — starting" : job.step_index === null ? "Running — no action entered" : `Running step ${job.step_index + 1}/${total}: ${job.step_kind}`;
      row.append(el("strong", label), el("p", `Run ${String(job.run_id || "").slice(0, 8)} · ${completed}/${total} steps completed${!queued && job.step_index !== null ? ` · Current step elapsed ${Number(job.step_elapsed || 0).toFixed(1)}s (no ETA)` : ""}`, "muted"));
      const progress = el("progress");
      progress.max = total || 1;
      progress.value = completed;
      progress.setAttribute("aria-label", `Completed steps for run ${job.run_id}`);
      row.append(progress);
      this._liveBox.append(row);
    }
    for (const { card, marker, summary, index } of this._timelineCards) {
      const active = matching.filter(job => job.status === "running" && job.step_index === index).length;
      const complete = matching.length > 0 && matching.every(job => job.completed_steps > index);
      card.setAttribute("data-running", String(active > 0));
      card.setAttribute("data-completed", String(!active && complete));
      marker.textContent = active ? `Running${active > 1 ? ` (${active} jobs)` : ""}` : complete ? "Completed" : "";
      marker.hidden = !marker.textContent;
      summary.textContent = this._stepSummary(this._draft.actions?.[index]);
    }
    if (routine) {
      const key = JSON.stringify([routine.id, jobs.map(job => [job.run_id, job.status, job.step_index, job.completed_steps]), stats.last_finished_run_id, stats.last_status]);
      if (key !== this._liveAnnouncementKey) {
        this._liveAnnouncementKey = key;
        const summary = jobs.slice(0, 3).map(job => job.status === "pending" ? job.queued ? "Queued, not started" : "Accepted, starting" : `Running step ${job.step_index === null ? "—" : job.step_index + 1} of ${job.total_steps}`);
        if (stats.last_status && stats.last_status !== "running") summary.push(`Latest outcome: ${{done:"completed",cancelled:"cancelled",failed:"failed",interrupted:"interrupted"}[stats.last_status] || stats.last_status}`);
        if (summary.length) this._announce(`${routine.name || routine.id}. ${summary.join(". ")}.`);
      }
    }
  }

  _scheduleLive(delay = 1000) {
    clearTimeout(this._liveTimer);
    if (!this._liveStopped && ["overview", "routines"].includes(this._view)) this._liveTimer = setTimeout(() => this._refreshOverview(), delay);
  }

  /* ---------------------------------------------------- guided starters */

  _templateGallery() {
    const gallery = el("div", undefined, "template-grid");
    for (const [type, template] of Object.entries(ROUTINE_TEMPLATES)) {
      const card = el("div", undefined, "template");
      const icon = el("ha-icon"); icon.icon = template.icon;
      const choose = el("button", `Use ${template.name}`);
      choose.addEventListener("click", () => this._beginTemplate(type));
      card.append(icon, el("h3", template.name), el("p", template.description, "muted"), choose);
      gallery.append(card);
    }
    return gallery;
  }

  async _beginTemplate(type) {
    if (!ROUTINE_TEMPLATES[type] || !await this._mayDiscard("Choose a template and discard unsaved edits?")) return;
    this._wizard = null;
    this._draft = null;
    this._selected = null;
    this._resetHistory(true);
    if (this._view !== "routines") await this._switchView("routines");
    if (this._view !== "routines" || this._pending || this._loading) return;
    this._wizard = { type, lights: [], players: [], sensor: "", asset: "", holiday: "", automatic: false };
    this._focusIntent = { type: "heading" };
    this._setMessage(null);
    this._renderEditor();
  }

  _renderTemplateWizard() {
    const wizard = this._wizard;
    const template = ROUTINE_TEMPLATES[wizard.type];
    this._editor.append(el("h2", `Configure: ${template.name}`), el("p", template.description), el("p", "1. Choose devices and gates → 2. Create an unsaved draft → 3. Review and Save. Run only when ready.", "hint"));
    const put = key => value => { wizard[key] = value; };
    if (["porch", "christmas"].includes(wizard.type)) this._editor.append(this._field(entities("lights", "Target lights", ["light"], { required: true, multiple: true }), wizard, put("lights")));
    if (wizard.type === "motion" || wizard.type === "porch") {
      this._editor.append(this._field(entities("sensor", wizard.type === "motion" ? "Motion sensor" : "Optional motion sensor", ["binary_sensor"], { required: wizard.type === "motion" }), wizard, put("sensor")));
      this._editor.append(this._field({ key: "asset", label: wizard.type === "motion" ? "Sound" : "Optional sound", kind: "asset", required: wizard.type === "motion" }, wizard, put("asset")));
      this._editor.append(this._field(entities("players", "Explicit speakers", ["media_player"], { required: wizard.type === "motion", multiple: true }), wizard, put("players")));
      this._editor.append(el("p", "Porch sound requires both a sound and explicit speakers. No default media players are silently added.", "hint"));
    }
    if (wizard.type !== "demo") {
      this._editor.append(this._field(select("holiday", "Optional holiday gate", this._data.holidays.filter(h => h.enabled).map(h => ({ value: h.id, label: h.name }))), wizard, put("holiday")));
      this._editor.append(this._field(boolean("automatic", "Enable automatic trigger in the generated draft"), wizard, put("automatic")));
      this._editor.append(el("p", "Automatic triggers are OFF by default. If enabled, saving attaches them immediately and can start real effects without pressing Run. Without a holiday gate, the trigger is not holiday-restricted.", "notice"));
    }
    if (wizard.type === "motion" && !this._data.audio.length) this._editor.append(el("p", "Upload a sound in the Audio tab first. This wizard never imports or plays audio automatically.", "notice"));
    const create = el("button", "Create unsaved draft", "primary");
    create.addEventListener("click", () => this._createTemplateDraft());
    const cancel = el("button", "Cancel setup");
    cancel.addEventListener("click", async () => {
      if (!await this._mayDiscard("Cancel this template setup?")) return;
      this._wizard = null;
      this._renderEditor();
    });
    this._editor.append(create, cancel);
  }

  _createTemplateDraft() {
    if (!this._wizard || this._pending || this._loading) return;
    const invalid = this._fields.filter(record => record.field.kind && !this._validateField(record, record.input.value));
    if (invalid.length) {
      this._focusControl(invalid[0].input);
      this._setMessage("Complete the highlighted setup fields before creating a draft.", true);
      return;
    }
    const config = this._wizard;
    const type = config.type;
    const array = value => Array.isArray(value) ? value.filter(Boolean) : value ? [value] : [];
    const lights = array(config.lights);
    const players = array(config.players);
    const sound = this._data.audio.find(asset => asset.id === config.asset);
    const fail = message => { this._setMessage(message, true); return null; };
    if (["porch", "christmas"].includes(type) && (!lights.length || lights.some(id => !String(id).startsWith("light.")))) return fail("Choose at least one target light.");
    if (type === "motion" && (!String(config.sensor || "").startsWith("binary_sensor.") || !sound || !players.length)) return fail("Choose a motion sensor, a catalog sound and explicit speakers.");
    if (players.some(id => !String(id).startsWith("media_player."))) return fail("Choose media-player speakers.");
    if (type === "porch" && (config.asset || players.length) && (!sound || !players.length)) return fail("For optional porch audio, select both a catalog sound and explicit speakers, or clear both.");
    if (config.holiday && !this._data.holidays.some(h => h.enabled && h.id === config.holiday)) return fail("Choose an enabled holiday or clear the holiday gate.");
    if (type === "porch" && config.automatic && !String(config.sensor || "").startsWith("binary_sensor.")) return fail("Choose the motion sensor before enabling the porch trigger.");
    let actions;
    if (type === "demo") actions = [{ delay: 2 }, { delay: 1 }];
    else if (type === "christmas") actions = [{ fade: { entity_id: lights, mode: "cycle", colors: ["red", "gold", "green"], duration: 15, cycles: 3 } }];
    else if (type === "motion") actions = [{ play_sound: { entity_id: players, asset: sound.id, volume: 0.25, await: false } }];
    else {
      actions = [{ fade: { entity_id: lights, colors: ["orange", "purple"], duration: 1.5 } }];
      if (sound) actions.push({ play_sound: { entity_id: players, asset: sound.id, volume: 0.25, await: false } });
      actions.push({ delay: 2 }, { turn_off: { entity_id: lights } });
    }
    const base = slug(ROUTINE_TEMPLATES[type].name);
    const ids = new Set(this._data.routines.map(routine => String(routine.id).toLowerCase()));
    let id = base;
    for (let suffix = 2; ids.has(id.toLowerCase()); suffix++) id = `${base}_${suffix}`;
    const triggers = !config.automatic || type === "demo" ? [] : type === "christmas" ? [{ platform: "sun", event: "sunset" }] : [{ platform: "state", entity_id: config.sensor, to: "on" }];
    this._draft = { id, name: ROUTINE_TEMPLATES[type].name, actions, trigger: triggers, condition: config.holiday ? [{ holiday: config.holiday }] : [], policy: type === "christmas" ? "interrupt" : "skip", cooldown: type === "demo" ? 5 : type === "motion" ? 60 : 30 };
    this._focusIntent = { type: "heading" };
    this._wizard = null;
    this._selected = null;
    this._resetHistory(false);
    this._setMessage(`Created unsaved “${this._draft.name}” (${id}). Review before saving${triggers.length ? "; automatic triggers are enabled in this draft" : "; automatic triggers are off"}.`);
    this._renderList();
    this._renderEditor();
  }

  _quickstart() {
    const box = el("details", undefined, "preview");
    box.open = !this._data.routines.some(r => r.valid);
    box.append(el("summary", "Quickstart and routine templates"), el("p", "Build safely: configure a holiday if needed, optionally add colors/sounds, then choose a routine template. Nothing here saves, uploads or runs itself.", "muted"));
    const steps = el("div", undefined, "template-grid");
    for (const [view, title, done, optional] of [
      ["holidays", "1. Holiday dates", this._data.holidays.some(h => h.enabled), true],
      ["palettes", "2. Reusable colors", this._data.palettes.length > 0, true],
      ["audio", "3. Sounds", this._data.audio.length > 0, true],
      ["routines", "4. Routine", this._data.routines.some(r => r.valid), false],
    ]) {
      const card = el("div", undefined, "template");
      const button = el("button", `Open ${view}`);
      button.addEventListener("click", () => this._switchView(view));
      card.append(el("strong", title), el("p", done ? "Ready" : optional ? "Optional — add when needed" : "Choose a template below", "muted"), button);
      steps.append(card);
    }
    box.append(steps, el("h2", "Start with a template"), this._templateGallery());
    return box;
  }

  /* --------------------------------------------------------- overview */

  async _refreshOverview() {
    if (this._liveStopped || !["overview", "routines"].includes(this._view)) return;
    if (this._loading || this._pending || document.hidden) { this._scheduleLive(); return; }
    if (this._overviewRefreshing) { this._overviewAgain = true; return; }
    const generation = this._liveGeneration;
    this._overviewRefreshing = true;
    try {
      const result = await this._call("list_routines", {});
      if (generation !== this._liveGeneration || this._liveStopped || !["overview", "routines"].includes(this._view)) return;
      this._data.overview = result.overview || {};
      this._data.routines = result.routines || [];
      this._liveError = false;
      if (this._view === "overview") this._renderOverviewStatus();
      else { this._renderRoutineLive(); this._updateRoutineList(); }
    } catch (error) {
      if (generation === this._liveGeneration) {
        this._liveError = true;
        if (this._view === "routines") this._renderRoutineLive();
        else if (this._view === "overview") this._renderOverviewStatus();
      }
    } finally {
      this._overviewRefreshing = false;
      const delay = this._liveError ? 5000 : this._overviewAgain ? 200 : 1000;
      this._overviewAgain = false;
      this._scheduleLive(delay);
    }
  }

  _renderOverview() {
    this._overview.replaceChildren(el("h2", "At a glance"));
    this._overview.append(this._quickstart());
    const refresh=el("button","Refresh overview");refresh.addEventListener("click",()=>this._reload());this._overview.append(refresh);
    this._overviewStatus = el("div");
    this._overview.append(this._overviewStatus);
    this._renderOverviewStatus();
    const state = this._data.overview || {};
    this._controlDraft = { mode: state.override_mode || "auto", holiday: state.forced_holiday_id || "", volume: state.master_volume ?? 1 };
    this._overview.append(el("h2", "Master controls"), el("p", "These controls affect the real controller. Force off stops managed effects and sound; Auto restores normal gates.", "hint"));
    this._overview.append(this._field(select("mode", "Override", ["auto", "force_on", "force_off"]), this._controlDraft, value => { this._controlDraft.mode = value; }));
    this._overview.append(this._field(select("holiday", "Holiday to force on", this._data.holidays.filter(h=>h.enabled).map(h=>({value:h.id,label:h.name}))), this._controlDraft, value => { this._controlDraft.holiday = value; }));
    const apply = el("button", "Apply override");
    apply.disabled = state.available === false;
    apply.addEventListener("click", () => this._applyControl("set_override", {mode:this._controlDraft.mode, ...(this._controlDraft.mode === "force_on" ? {holiday_id:this._controlDraft.holiday} : {})}));
    this._overview.append(apply, this._field(number("volume", "Master volume (0–1)", {min:0,max:1,step:0.05}), this._controlDraft, value => { this._controlDraft.volume = value; }));
    const volume = el("button", "Apply master volume");
    volume.disabled = state.available === false;
    volume.addEventListener("click", () => this._applyControl("set_master_volume", {volume_level:this._controlDraft.volume}));
    this._overview.append(volume, el("p", "Status updates automatically from HA. Recent activity shows only the latest transition per routine, not a full history.", "hint"));
  }

  _renderOverviewStatus() {
    if (!this._overviewStatus) return;
    const state = this._data.overview || {};
    const metrics = el("div", undefined, "metrics");
    const metric = (title, value, detail) => {
      const card = el("div", undefined, "metric");
      card.append(el("span", title, "muted"), el("strong", value), el("span", detail || "", "hint"));
      metrics.append(card);
    };
    metric("Current holiday", state.current_holiday?.name || "No active holiday", state.in_window ? "Holiday gate is open" : "Holiday gate is closed");
    metric("Next calendar event", state.next_event?.name || "No upcoming event", state.next_event ? `${state.next_event.start} · In ${state.next_event.days_until} days` : "Add an enabled holiday");
    metric("Running / queued routines", String(state.job_count || 0), state.override_mode === "force_off" ? "Controller forced off" : state.available === false ? "Controller unavailable" : `Override: ${state.override_mode || "auto"}`);
    metric("Master volume", `${Math.round((state.master_volume ?? 1)*100)}%`, "Controller playback, not browser preview volume");
    const running = el("ul", undefined, "activity");
    for (const job of state.jobs || []) running.append(el("li", `${job.name} · ${job.status === "pending" ? job.queued === false ? "Starting" : "Queued" : job.step_index !== null && job.step_index !== undefined ? `Step ${job.step_index + 1}/${job.total_steps}: ${job.step_kind}` : "Running"}`));
    if (!running.children.length) running.append(el("li", "No routine jobs running or queued.", "muted"));
    const activity = el("ul", undefined, "activity");
    for (const entry of state.activity || []) activity.append(el("li", `${entry.name} · ${entry.status} · ${entry.run_count} runs · ${entry.timestamp}`, "muted"));
    if (!activity.children.length) activity.append(el("li", "No routine activity yet. Accepted executions will appear here.", "muted"));
    this._overviewStatus.replaceChildren(metrics, el("p", `${this._data.palettes.length} palettes · ${this._data.audio.length} sounds · ${this._data.routines.length} stored routines`, "muted"), el("h2", "Active routines"), running, el("h2", "Latest routine activity"), activity);
    if (this._liveError) this._overviewStatus.append(el("p", "Live updates unavailable; retrying. The displayed status is the last successful snapshot.", "field-error"));
  }

  async _applyControl(service, data) {
    if (this._pending || this._loading) return;
    if (service === "set_master_volume" && (!Number.isFinite(data.volume_level) || data.volume_level < 0 || data.volume_level > 1)) return this._setMessage("Master volume must be between 0 and 1.", true);
    if (service === "set_override" && (!data.mode || (data.mode === "force_on" && !data.holiday_id))) return this._setMessage("Choose an enabled holiday before forcing on.", true);
    this._setPending(true);
    try { await this._call(service, data, false); this._setMessage("Controller updated."); await this._reload(); }
    catch (error) { this._setMessage(error.message || String(error), true); }
    finally { this._setPending(false); }
  }

  /* ---------------------------------------------------- palette studio */

  async _newPalette() {
    if (!await this._mayDiscard("Create a palette and discard unsaved changes?")) return;
    this._selected = null;
    this._draft = {id:"",name:"",colors:["#ff8000","#8000ff"],default:false};
    this._focusIntent = { type: "heading" };
    this._resetHistory(false);
    this._renderList();
    this._renderEditor();
  }

  _swatches(colors) {
    const row = el("div", undefined, "swatches");
    row.setAttribute("role", "list");
    row.setAttribute("aria-label", "Color stops");
    for (const rgb of colors) {
      const swatch = el("span", undefined, "swatch");
      swatch.style.backgroundColor = this._rgbCSS(rgb);
      swatch.title = this._rgbHex(rgb);
      swatch.setAttribute("aria-hidden", "true");
      const chip = el("span", undefined, "color-chip");
      chip.setAttribute("role", "listitem");
      chip.append(swatch, el("code", swatch.title));
      row.append(chip);
    }
    return row;
  }

  _rgbCSS(rgb) { return `rgb(${rgb.map(c=>Math.max(0,Math.min(255,Number(c)||0))).join(",")})`; }
  _rgbHex(rgb) { return "#" + rgb.map(c=>Math.max(0,Math.min(255,Number(c)||0)).toString(16).padStart(2,"0")).join(""); }

  _renderPaletteEditor() {
    if (!this._draft) return this._editor.append(el("p", "Select a palette, or create a new one.", "empty"));
    const draft = this._draft;
    if (typeof draft !== "object" || Array.isArray(draft)) {
      const area = el("textarea");
      this._bindJSON(area, "definition", draft, value=>{ if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Expected a palette object"); });
      this._editor.append(area, area._jsonError);
    } else {
      this._editor.append(this._field(text("name", "Name", {required:true}), draft, value=>{draft.name=value;}), this._field(text("id", "ID", {disabled:Boolean(this._selected),hint:"Case-sensitive, stable palette reference."}), draft, value=>{draft.id=value;}), this._field(boolean("default", "Use as default when no holiday/explicit palette is selected"), draft, value=>{draft.default=value;}));
      this._editor.append(el("h2", "Color stops"));
      const colors = Array.isArray(draft.colors) ? draft.colors : [];
      this._colorInputs = [];
      colors.forEach((color,index)=>{
        const row = el("div",undefined,"color-row");
        const picker = el("input");
        picker.type = "color";
        picker.value = "#000000";
        picker.setAttribute("aria-label", `Pick color ${index+1}`);
        picker._focusKey = `color-picker:${index}`;
        picker.addEventListener("change",()=>{draft.colors[index]=picker.value;this._renderEditor();});
        this._colorInputs.push(picker);
        const value = Array.isArray(color) ? this._rgbHex(color) : color;
        row.append(picker,this._field(text("color",`Color ${index+1}`,{required:true,hint:"Integration color name or #hex"}),{color:value},value=>{draft.colors[index]=value;}));
        for (const [label,delta] of [["↑",-1],["↓",1]]) {
          const button=el("button",label);button.disabled=index+delta<0||index+delta>=colors.length;
          button.setAttribute("aria-label",`Move color ${index+1} ${delta<0?"up":"down"}`);
          button.addEventListener("click",()=>{[colors[index],colors[index+delta]]=[colors[index+delta],colors[index]];this._renderEditor();});row.append(button);
        }
        const remove=el("button","Remove");remove.addEventListener("click",()=>{colors.splice(index,1);this._renderEditor();});row.append(remove);
        this._editor.append(row);
      });
      const add=el("button","＋ Add color");add.disabled=colors.length>=64;add.addEventListener("click",()=>{draft.colors=[...colors,"#ffffff"];this._renderEditor();});this._editor.append(add);
    }
    this._palettePreview = el("section",undefined,"preview");
    this._palettePreview.setAttribute("aria-label","Palette preview");
    this._gradient = el("div",undefined,"gradient");
    this._paletteSwatches = el("div");
    this._palettePreviewStatus=el("p","Checking palette…","muted");
    this._palettePreview.append(this._gradient,this._paletteSwatches,this._palettePreviewStatus);
    this._editor.append(this._palettePreview,el("h2","Browser-only fade simulator"),el("p","No lights or speakers are controlled. This uses the real frame planner; physical bulbs can look different. Pulse/strobe modes are intentionally excluded.","hint"));
    for (const field of [select("mode","Simulation mode",["fade_in","fade_out","cycle"]),select("curve","Simulation curve",["linear","ease_in","ease_out","ease_in_out","accelerate","decelerate"]),number("duration","Simulation duration (seconds)",{min:0.1,max:30,step:0.1}),number("cycles","Simulation cycles",{min:1,max:10,step:1})]) this._editor.append(this._field(field,this._simulationOptions,value=>{this._simulationOptions[field.key]=value;this._schedulePalettePreview();}));
    const stage=el("div",undefined,"simulation");
    this._simulationLight=el("div",undefined,"simulation-light");
    this._simulationLight.setAttribute("aria-hidden", "true");
    this._simulationCaption=el("p","Load a valid palette to simulate.","simulation-caption");
    stage.append(this._simulationLight,this._simulationCaption);
    this._scrubber=el("input");this._scrubber.type="range";this._scrubber.min="0";this._scrubber.max="100";this._scrubber.step="0.1";this._scrubber.value="0";this._scrubber.setAttribute("aria-label","Simulation progress");
    this._scrubber._focusKey = "simulation-progress";
    this._scrubber.addEventListener("focus", () => this._stopSimulation());
    this._scrubber.addEventListener("input",()=>{this._stopSimulation();this._drawSimulation(Number(this._scrubber.value)/100);});
    const play=el("button","Play simulation");play.addEventListener("click",()=>this._playSimulation());
    const pause=el("button","Pause");pause.addEventListener("click",()=>this._stopSimulation());
    this._editor.append(stage,this._scrubber,play,pause);
    this._libraryToolbar("palette");
    this._schedulePalettePreview();
  }

  _schedulePalettePreview() {
    clearTimeout(this._previewTimer);this._stopSimulation();this._paletteResult=null;
    if(this._paletteSwatches)this._paletteSwatches.replaceChildren();
    if(this._gradient)this._gradient.style.background="none";
    if(this._simulationLight)this._simulationLight.style.filter="brightness(0)";
    if(this._simulationCaption)this._simulationCaption.textContent="Waiting for a valid preview…";
    const generation=++this._previewGeneration;
    if (this._palettePreviewStatus) this._palettePreviewStatus.textContent="Checking palette…";
    this._previewTimer=setTimeout(()=>this._loadPalettePreview(generation),350);
  }

  async _loadPalettePreview(generation=this._previewGeneration) {
    if (this._view!=="palettes" || !this._draft) return;
    try {
      const palette=this._payload();
      if (!palette.id) {this._palettePreviewStatus.textContent="Enter a name to preview your palette.";return;}
      const result=await this._call("preview_palette",{palette,simulation:this._simulationOptions});
      if (generation!==this._previewGeneration || this._view!=="palettes") return;
      this._clearServiceErrors();this._paletteResult=result;
      this._paletteSwatches.replaceChildren(this._swatches(result.rgb_colors));
      const colors=result.rgb_colors.map(rgb=>this._rgbCSS(rgb));
      this._gradient.style.background=colors.length===1?colors[0]:`linear-gradient(to right,${colors.join(",")})`;
      result.rgb_colors.forEach((rgb,index)=>{if(this._colorInputs?.[index])this._colorInputs[index].value=this._rgbHex(rgb);});
      this._palettePreviewStatus.textContent=`${colors.length} color stops · ${result.duration}s simulation · Nothing has been activated.`;
      this._drawSimulation(0);
    } catch (error) {
      if (generation!==this._previewGeneration || this._view!=="palettes") return;
      this._palettePreviewStatus.textContent=error.message||String(error);this._serviceError(error.message||String(error));
    }
  }

  _drawSimulation(progress) {
    if (!this._paletteResult?.frames?.length) return;
    const time=Math.max(0,Math.min(1,progress))*this._paletteResult.duration;
    const frame=[...this._paletteResult.frames].reverse().find(frame=>frame.time<=time)||this._paletteResult.frames[0];
    this._simulationLight.style.backgroundColor=this._rgbCSS(frame.rgb_color);
    this._simulationLight.style.filter=`brightness(${frame.brightness/255})`;
    this._simulationCaption.textContent=`${time.toFixed(1)}s · Brightness ${Math.round(frame.brightness/255*100)}% · ${this._rgbHex(frame.rgb_color)}`;
    this._scrubber.value=String(progress*100);
    this._scrubber.setAttribute("aria-valuetext", this._simulationCaption.textContent);
  }

  _stopSimulation() {
    if (this._animationFrame !== undefined) window.cancelAnimationFrame?.(this._animationFrame);
    this._animationFrame = undefined;
  }

  _playSimulation() {
    this._stopSimulation();
    if (!this._paletteResult) return;
    if (this._motionQuery?.matches || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      this._setMessage("Reduced motion is enabled. Use the progress slider for a static preview.");
      return;
    }
    const start = performance.now();
    const duration = this._paletteResult.duration * 1000;
    const tick = now => {
      const progress = Math.min(1, (now - start) / duration);
      this._drawSimulation(progress);
      if (progress < 1) this._animationFrame = window.requestAnimationFrame(tick);
      else this._animationFrame = undefined;
    };
    this._animationFrame = window.requestAnimationFrame(tick);
  }

  _libraryToolbar(kind) {
    const toolbar=el("div",undefined,"toolbar");
    const save=el("button",`Save ${kind}`,"primary");save.addEventListener("click",()=>this._save());
    const revert=el("button","Revert");revert.addEventListener("click",()=>this._revert());
    const remove=el("button",`Delete ${kind}`,"danger");remove.disabled=!this._selected;remove.addEventListener("click",()=>this._delete());
    toolbar.append(save,revert,remove);this._editor.append(toolbar);
  }

  /* ------------------------------------------------------- audio library */

  _renderAudioList() {
    this._stopAudio();
    const query=this._audioSearch.toLowerCase().trim();
    const assets=this._data.audio.filter(asset=>[asset.name,asset.id,...(asset.tags||[])].some(value=>String(value).toLowerCase().includes(query)));
    for(const asset of assets){
      const card=el("div",undefined,"audio-card");
      const edit=el("button",asset.name);edit.setAttribute("aria-label", `Edit sound: ${asset.name}`);edit.setAttribute("aria-pressed", String(asset.id === this._selected));edit.addEventListener("click",()=>this._selectRoutine(asset.id));
      const audio=el("audio");audio.controls=true;audio.preload="none";audio.setAttribute("aria-label",`Browser preview: ${asset.name}`);audio.volume=this._browserVolume;
      audio.addEventListener("volumechange",()=>{this._browserVolume=audio.volume;});
      audio.addEventListener("error",()=>{if(this._audioNode===audio)this._setMessage("This browser could not decode the audio preview.",true);});
      const preview=el("button","Listen in browser");preview.setAttribute("aria-label", `Listen in browser: ${asset.name}`);preview.addEventListener("click",()=>this._previewAudio(asset,audio));
      card.append(edit,el("p",`${Number(asset.duration_s||0).toFixed(1)}s · ${asset.content_type||"Audio"} · ${(Number(asset.size_bytes||0)/1024).toFixed(1)} KB`,"muted"),el("p",(asset.tags||[]).join(" · "),"hint"),audio,preview);
      this._list.append(card);
    }
    if(!assets.length)this._list.append(el("p",query?"No matching audio.":"No sounds yet. Upload a validated audio file to get started.","empty"));
    this._list.append(el("p",`Browser previews do not use HA media players. Preview volume starts at 25%; asset default volume is separate. Upload limit: ${(this._data.audio_max_bytes/1024/1024).toFixed(0)} MB per file.`,"hint"));
  }

  _renderAudioEditor() {
    if(!this._draft)return this._editor.append(el("p","Choose a sound to edit its name, tags and default volume. Use Listen in browser for a local preview; it never calls a media player.","empty"));
    const draft=this._draft;
    this._editor.append(el("h2","Sound metadata"),el("p",`Stable asset ID: ${draft.id}`,"muted"));
    for(const field of [text("name","Name",{required:true}),list("tags","Tags",{hint:"Comma-separated searchable tags"}),number("default_volume","Default playback volume (0–1)",{required:true,min:0,max:1,step:0.05})])this._editor.append(this._field(field,draft,value=>{draft[field.key]=value;}));
    this._editor.append(el("p","Renaming keeps the asset ID and routine references. Default volume affects future routine playback, not the local browser preview.","hint"));
    this._libraryToolbar("audio");
  }

  _stopAudio() {
    this._audioGeneration++;
    this._audioAbort?.abort();
    this._audioAbort = null;
    if (this._audioNode) {
      this._audioNode.pause();
      this._audioNode.removeAttribute("src");
      this._audioNode.load();
      this._audioNode = null;
    }
    if (this._audioURL) {
      URL.revokeObjectURL(this._audioURL);
      this._audioURL = null;
    }
  }

  async _previewAudio(asset, node) {
    this._stopAudio();
    const generation = this._audioGeneration;
    this._audioNode = node;
    this._audioAbort = new AbortController();
    try {
      const response = await this._hass.fetchWithAuth(
        `/api/${DOMAIN}/audio/${encodeURIComponent(asset.id)}`,
        { signal: this._audioAbort.signal },
      );
      if (!response.ok) throw new Error("Preview unavailable");
      const blob = await response.blob();
      if (generation !== this._audioGeneration || this._view !== "audio") return;
      this._audioURL = URL.createObjectURL(blob);
      node.src = this._audioURL;
      node.volume = this._browserVolume;
      await node.play();
    } catch (error) {
      if (generation !== this._audioGeneration) return;
      if (error.name === "NotAllowedError" && this._audioURL) {
        this._setMessage("Audio loaded. Press Play in the native audio controls to allow playback.");
      } else {
        this._stopAudio();
        this._setMessage("Could not play audio in this browser. Check that the file still exists and the format is supported.", true);
      }
    }
  }

  async _uploadAudio(files) {
    if (this._view !== "audio" || !files.length || !await this._mayDiscard("Upload audio and discard unsaved metadata edits?")) return;
    if (this._pending || this._loading || this._view !== "audio") return;
    if (files.length > 10) return this._setMessage("Upload at most 10 files at a time.", true);
    this._draft = null;
    this._selected = null;
    this._resetHistory(true);
    this._stopAudio();
    this._setPending(true);
    const failures = [];
    let uploaded = 0;
    try {
      for (const [index, file] of files.entries()) {
        this._setMessage(`Uploading ${index + 1}/${files.length}: ${file.name}`);
        try {
          if (!/\.(mp3|wav|ogg|flac|m4a)$/i.test(file.name) || file.size === 0 || file.size > this._data.audio_max_bytes) {
            throw new Error("Unsupported, empty or oversized file");
          }
          const form = new FormData();
          form.append("file", file);
          const response = await this._hass.fetchWithAuth("/api/file_upload", { method: "POST", body: form });
          if (!response.ok) throw new Error("Upload failed");
          const { file_id } = await response.json();
          await this._call("upload_audio", { file_id });
          uploaded++;
        } catch (error) {
          failures.push(file.name);
        }
      }
      await this._reload();
      this._setMessage(`${uploaded} file(s) uploaded or deduplicated.${failures.length ? ` Failed: ${failures.join(", ")}. Check format/content and size limit.` : ""}`, Boolean(failures.length));
    } finally {
      this._fileInput.value = "";
      this._setPending(false);
    }
  }

  /* ------------------------------------------------------- field widgets */

  _holidayDefinition(value) {
    const draft = this._clone(value);
    if (!draft || typeof draft !== "object" || Array.isArray(draft)) return draft;
    if (typeof draft.date === "string") {
      const fixed = /^(\d{1,2})-(\d{1,2})$/.exec(draft.date.trim());
      const nth = /^(\d{1,2}) (first|second|third|fourth|fifth)-(mon|tue|wed|thu|fri|sat|sun)$/i.exec(draft.date.trim());
      if (fixed) draft.date = { type: "fixed", month: Number(fixed[1]), day: Number(fixed[2]) };
      else if (nth) draft.date = { type: "nth_weekday", month: Number(nth[1]), nth: ["first", "second", "third", "fourth", "fifth"].indexOf(nth[2].toLowerCase()) + 1, weekday: nth[3].toLowerCase() };
    }
    if (draft.date && typeof draft.date === "object") {
      draft.date.type ||= "fixed";
      if (draft.date.type === "nth_weekday") draft.date.month ??= 1;
      if (typeof draft.date.weekday === "number") draft.date.weekday = WEEKDAYS[draft.date.weekday];
    }
    const hours = draft.active_window ?? draft.active_hours;
    if (hours && typeof hours === "object" && hours.start && hours.end) {
      const separator = /sunrise|sunset|dawn|dusk/.test(`${hours.start} ${hours.end}`) ? " to " : "-";
      draft.active_hours = `${hours.start}${separator}${hours.end}`;
      delete draft.active_window;
    }
    if (Array.isArray(draft.weekdays)) draft.weekdays = draft.weekdays.map(day => typeof day === "number" ? WEEKDAYS[day] : day);
    return draft;
  }

  _renderHolidayEditor() {
    if (this._draft === null) {
      this._editor.append(el("div", "Select a holiday to edit, or create a new one.", "empty"));
      return;
    }
    const draft = this._draft;
    this._holidayRawArea = null;
    const guided = draft && typeof draft === "object" && !Array.isArray(draft);
    const put = (key, value) => { if (isEmpty(value)) delete draft[key]; else draft[key] = value; };
    const fields = el("div");
    this._previewBox = el("section", undefined, "preview");
    this._previewBox.setAttribute("aria-label", "Holiday preview");
    this._editor.append(this._previewBox);
    this._schedulePreview();
    if (guided) {
      fields.append(this._field(text("name", "Name", { required: true }), draft, value => { draft.name = value; }));
      const idField = this._field(text("id", "ID (auto from name)", { hint: "Stable identifier used by routines. Existing IDs cannot be changed here." }), draft, value => { draft.id = value; });
      idField.children[1].disabled = Boolean(this._selected);
      fields.append(idField);
      fields.append(this._field(boolean("enabled", "Enabled"), { enabled: draft.enabled !== false }, value => { draft.enabled = value; }));
      fields.append(el("h2", "Date rule"));
      const date = draft.date;
      const type = date?.type;
      fields.append(this._field(select("type", "Rule type", Object.keys(DATE_FIELDS)), { type: type || "" }, value => {
        const defaults = { fixed: { month: 10, day: 31 }, nth_weekday: { month: 11, nth: 4, weekday: "thu" }, span: { from_month: 12, from_day: 24, to_month: 1, to_day: 2 }, relative: { month: 12, day: 25, offset_days: 1 } };
        draft.date = { type: value, ...defaults[value] };
        this._renderEditor();
      }));
      if (DATE_FIELDS[type]) {
        for (const field of DATE_FIELDS[type]) fields.append(this._field({ step: 1, required: true, ...field }, date, value => {
          if (isEmpty(value)) delete date[field.key]; else date[field.key] = value;
        }));
      } else fields.append(el("p", "Choose a date-rule type, or repair the definition using JSON below.", "hint"));
      fields.append(el("h2", "Active window (optional)"));
      fields.append(this._holidayWindowFields(draft));
      fields.append(this._field(list("weekdays", "Weekdays", { hint: "mon,tue,wed,thu,fri,sat,sun; leave blank for every day." }), draft, value => put("weekdays", value)));
      fields.append(el("h2", "Appearance (optional)"));
      const paletteMode = this._paletteMode || (Array.isArray(draft.palette) ? "colors" : draft.palette ? "reference" : "none");
      fields.append(this._field(select("palette_mode", "Palette mode", ["none", "reference", "colors"]), { palette_mode: paletteMode }, value => {
        if (value === "none") delete draft.palette;
        else draft.palette = value === "colors" ? [] : "";
        // Keep the chosen empty mode through the re-render.
        this._paletteMode = value;
        this._renderEditor();
      }));
      const mode = paletteMode;
      if (mode !== "none") fields.append(this._field(mode === "colors" ? list("palette", "Colors", { hint: "Color names or #hex, comma-separated." }) : { key: "palette", label: "Palette ID", kind: "palette" }, draft, value => put("palette", value)));
      fields.append(this._field(entities("scene", "Scene", ["scene"]), draft, value => put("scene", value)));
      fields.append(el("p", "Palette is used by routine fades. Scene is stored as metadata; saving does not activate it.", "hint"));
      this._editor.append(fields);
    }
    const rawBox = el("div");
    const toggle = el("button", "Edit as JSON");
    toggle.type = "button";
    const showRaw = () => {
      fields.hidden = true;
      toggle.hidden = true;
      this._rawModes.add("holiday");
      const area = el("textarea");
      area.setAttribute("aria-label", "Holiday definition JSON");
      this._bindJSON(area, "holiday", this._draft, parsed => {
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Definition must be an object");
      });
      this._holidayRawArea = area;
      const apply = el("button", "Apply JSON");
      apply.type = "button";
      apply.addEventListener("click", () => {
        try {
          this._draft = this._holidayDefinition(JSON.parse(area.value));
          delete this._buffers.holiday;
          this._rawModes.delete("holiday");
          this._paletteMode = null;
          this._renderEditor();
          this._setMessage(null);
        } catch (error) { this._setMessage(`Invalid JSON: ${error.message}`, true); }
      });
      rawBox.replaceChildren(area, area._jsonError, apply);
    };
    toggle.addEventListener("click", showRaw);
    this._editor.append(toggle, rawBox);
    if (!guided || this._rawModes.has("holiday")) showRaw();
    const toolbar = el("div", undefined, "toolbar");
    const save = el("button", "Save holiday", "primary");
    save.type = "button";
    save.addEventListener("click", () => this._save());
    const revert = el("button", "Revert");
    revert.type = "button";
    revert.addEventListener("click", () => this._revert());
    const remove = el("button", "Delete holiday", "danger");
    remove.type = "button";
    remove.disabled = !this._selected;
    remove.addEventListener("click", () => this._delete());
    toolbar.append(save, revert, remove);
    this._editor.append(toolbar);
  }

  _holidayWindowFields(draft) {
    const box = el("div");
    const raw = draft.active_hours;
    const source = String(typeof raw === "object" && raw ? `${raw.start} to ${raw.end}` : raw || "").trim().toLowerCase();
    const presets = { dark: ["sunset", "sunrise"], dusk: ["sunset", "dusk"] };
    const presetName = Object.keys(presets).find(key => source === key || source === presets[key].join(" to "));
    const mode = !source ? "all_day" : presetName || "custom";
    box.append(this._field(select("window", "Window preset", ["all_day", "custom", "dark", "dusk"]), { window: mode }, value => {
      delete draft.active_window;
      if (value === "all_day") delete draft.active_hours;
      else draft.active_hours = value === "custom" ? "17:00-22:00" : value;
      this._renderEditor();
    }));
    box.append(this._field(text("hours", "Hours", { hint: "HH:MM-HH:MM or sunset-30 to sunrise+15; offsets are minutes. Dark = sunset→sunrise; dusk = sunset→civil dusk." }), { hours: source }, value => {
      delete draft.active_window;
      if (value.trim()) draft.active_hours = value;
      else delete draft.active_hours;
      this._renderEditor();
    }));
    let pair = presets[source];
    if (!pair && source.includes(" to ")) pair = source.split(" to ");
    if (!pair) {
      const match = /^(\d{1,2}:\d{2}(?::\d{2})?)\s*-\s*(\d{1,2}:\d{2}(?::\d{2})?)$/.exec(source);
      if (match) pair = [match[1], match[2]];
    }
    if (!pair || pair.length !== 2) return box;
    pair = [...pair];
    const update = (index, token) => {
      pair[index] = token;
      delete draft.active_window;
      draft.active_hours = `${pair[0]} to ${pair[1]}`;
      this._renderEditor();
    };
    for (const [index, label] of [[0, "Start"], [1, "End"]]) {
      const token = pair[index].trim();
      const solar = /^(sunrise|sunset|dawn|dusk)(?:([+-])(\d+|\d{1,2}:\d{2}(?::\d{2})?))?$/.exec(token);
      const kind = solar ? solar[1] : "clock";
      box.append(this._field(select("kind", `${label} type`, ["clock", "sunrise", "sunset", "dawn", "dusk"]), { kind }, value => update(index, value === "clock" ? (index === 0 ? "17:00" : "22:00") : value)));
      if (solar) {
        let offset = 0;
        if (solar[3]) {
          const amounts = solar[3].split(":").map(Number);
          offset = amounts.length === 1 ? amounts[0] : amounts[0] * 60 + amounts[1] + (amounts[2] || 0) / 60;
          if (solar[2] === "-") offset = -offset;
        }
        box.append(this._field(number("offset", `${label} offset (minutes)`, { min: -1440, max: 1440, step: "any" }), { offset }, value => {
          const seconds = Math.round(Math.abs(value || 0) * 60);
          const amount = seconds % 60 === 0 ? String(seconds / 60) : `${String(Math.floor(seconds / 3600)).padStart(2, "0")}:${String(Math.floor(seconds / 60) % 60).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
          update(index, seconds ? `${kind}${value < 0 ? "-" : "+"}${amount}` : kind);
        }));
      } else {
        box.append(this._field(text("time", `${label} time`), { time: token }, value => update(index, value)));
      }
    }
    return box;
  }

  _field(field, params, onChange) {
    const wrap = el("div", undefined, "field");
    const label = el("label", field.label + (field.required ? " *" : ""), field.kind === "json" ? "" : "sr-only");
    if (field.kind !== "json") label.setAttribute("aria-hidden", "true");
    wrap.append(label);
    const input = el(field.kind === "json" ? "textarea" : "ha-selector");
    input.id = `${this._uid}-field-${++this._fieldIdentity}`;
    input._focusKey = `field:${field.bufferKey || field.label}`;
    label.htmlFor = input.id;
    const value = params[field.key];
    input.hass = this._hass;
    input.label = field.label;
    input.required = Boolean(field.required);
    input.disabled = Boolean(field.disabled);
    input.helper = field.hint || "";
    let decode = value => value;
    if (field.kind === "boolean") {
      input.selector = { boolean: {} };
      input.value = Boolean(value);
    } else if (field.kind === "select") {
      input.selector = { select: { options: field.options.map(option => typeof option === "string" ? { value: option, label: OPTION_LABELS[option] || option.replace(/_/g, " ").replace(/^./, char => char.toUpperCase()) } : option), mode: "dropdown" } };
      input.value = value ?? "";
    } else if (field.kind === "json") {
      input.value = value === undefined ? "" : JSON.stringify(value, null, 2);
      decode = value => value.trim() ? JSON.parse(value) : undefined;
    } else if (field.kind === "entities") {
      const multiple = field.multiple ?? ["entity_id"].includes(field.key);
      input.selector = { entity: { multiple, ...(field.domains.includes("*") ? {} : { filter: { domain: field.domains } }) } };
      input.value = multiple ? (Array.isArray(value) ? [...value] : value ? [value] : []) : value || "";
      decode = value => {
        const parts = Array.isArray(value) ? value : value ? [value] : [];
        return parts.length > 1 ? parts : parts[0];
      };
    } else if (field.kind === "asset" || field.kind === "palette") {
      input.value = value || "";
      const entries = field.kind === "asset" ? this._data.audio : this._data.palettes;
      input.selector = { select: { options: entries.map(entry => ({ value: entry.id, label: entry.name || entry.id })), custom_value: true, mode: "dropdown" } };
    } else if (field.kind === "list") {
      input.selector = { text: {} };
      input.value = Array.isArray(value) ? value.join(", ") : value || "";
      decode = value => value.split(",").map(part => part.trim()).filter(Boolean);
    } else if (field.kind === "number") {
      input.selector = { number: { mode: "box", step: field.step ?? "any", ...(field.min === undefined ? {} : { min: field.min }), ...(field.max === undefined ? {} : { max: field.max }) } };
      input.value = value ?? "";
      decode = value => value === "" || value === undefined || value === null ? undefined : Number(value);
    } else {
      input.selector = { text: {} };
      input.value = value === undefined || value === null ? "" : String(value);
    }
    if (field.kind === "json") input.setAttribute("aria-label", field.label);
    const error = el("p", undefined, "field-error");
    error.id = `${input.id}-error`;
    error.hidden = true;
    error.setAttribute("aria-live", "polite");
    input.setAttribute("aria-describedby", error.id);
    const record = { field, input, error, invalid: false, helper: field.hint || "" };
    this._fields.push(record);
    let lastValue = input.value;
    const update = raw => {
      if (this._pending || this._loading || input.disabled) return;
      input.value = raw;
      if (field.kind === "json") this._buffers[field.bufferKey] = raw;
      try {
        const decoded = decode(raw);
        this._validateField(record, decoded);
        // Keep invalid numbers/empty required values visible and in history;
        // authoritative service validation remains the final gate.
        if (onChange(decoded) === false) { input.value = lastValue; return; }
        lastValue = input.value;
      } catch (err) {
        this._fieldError(record, `Invalid JSON: ${err.message}`);
      }
      this._edited();
    };
    input.addEventListener("value-changed", event => { event.stopPropagation(); update(event.detail.value); });
    if (field.kind === "json") {
      if (field.bufferKey in this._buffers) {
        input.value = this._buffers[field.bufferKey];
        try { decode(input.value); } catch (error) { this._fieldError(record, `Invalid JSON: ${error.message}`); }
      }
      input.addEventListener("input", () => update(input.value));
      input.addEventListener("change", () => update(input.value));
    }
    if (field.kind === "number" && !isEmpty(value)) this._validateField(record, Number(value));
    wrap.append(input);
    if (field.hint && field.kind === "json") {
      const hint = el("p", field.hint, "hint");
      hint.id = `${input.id}-hint`;
      input.setAttribute("aria-describedby", `${hint.id} ${error.id}`);
      wrap.append(hint);
    }
    wrap.append(error);
    return wrap;
  }

  _fieldError(record, message) {
    record.invalid = Boolean(message);
    record.error.hidden = !message;
    this._setText(record.error, message || "");
    record.input.setAttribute("aria-invalid", String(Boolean(message)));
    // HA selectors forward helper text into the native input's own shadow root.
    // Cross-shadow aria-describedby on the selector host alone cannot do that.
    if (record.input.tagName?.toLowerCase() === "ha-selector") record.input.helper = [record.helper, message].filter(Boolean).join(" ");
  }

  _serviceError(message) {
    const rules = [
      [/date|month|day out of range|nth/i, ["month", "day", "from_month", "from_day", "to_month", "to_day", "nth", "offset_days"]],
      [/weekday/i, ["weekdays"]], [/window|hours|sunrise|sunset|dawn|dusk/i, ["hours"]],
      [/palette|color/i, ["palette", "colors", "color"]], [/scene/i, ["scene"]],
      [/cooldown/i, ["cooldown"]], [/name|identifier|\bid\b/i, ["name", "id"]],
    ];
    const keys = rules.find(([pattern]) => pattern.test(message))?.[1] || [];
    for (const record of this._fields) {
      if (this._rawModes.has("holiday") ? record.input === this._holidayRawArea : keys.includes(record.field.key)) {
        this._fieldError(record, message);
        record.serverError = true;
      }
    }
  }

  _clearServiceErrors() {
    for (const record of this._fields) if (record.serverError) {
      record.serverError = false;
      this._fieldError(record, "");
    }
  }

  _validateField(record, value) {
    const { field } = record;
    let message = "";
    if (field.required && isEmpty(value)) message = `${field.label} is required.`;
    else if (field.kind === "number" && value !== undefined) {
      if (!Number.isFinite(value)) message = "Enter a finite number.";
      else if (field.min !== undefined && value < field.min) message = `Minimum: ${field.min}.`;
      else if (field.max !== undefined && value > field.max) message = `Maximum: ${field.max}.`;
      else if (field.step === 1 && !Number.isInteger(value)) message = "Enter a whole number.";
    }
    this._fieldError(record, message);
    return !message;
  }

  _toggleRaw(section, container, cards, add, toggle, focus = false) {
    const raw = this._raw[section];
    if (raw) {
      if (!this._commitBuffers()) return;
      container.replaceChild(cards, raw);
      this._raw[section] = null;
      this._rawModes.delete(section);
      toggle.textContent = "Edit as JSON";
      if (focus) this._focusIntent = { type: "key", key: toggle._focusKey };
      add.disabled = false;
      this._renderEditor();
      return;
    }
    if (!this._rawModes.has(section) && Object.keys(this._buffers).length) {
      if (!this._commitBuffers()) return;
      this._rawModes.add(section);
      if (focus) this._focusIntent = { type: "key", key: `json:${section}` };
      // Committing buffers replaces draft objects; rebuild every field closure.
      this._renderEditor();
      return;
    }
    this._rawModes.add(section);
    const area = el("textarea");
    area.style.minHeight = "160px";
    this._bindJSON(area, section, this._draft[section] || [], parsed => {
      if (!Array.isArray(parsed)) throw new Error("Expected a list");
    });
    const apply = el("button", "Apply JSON");
    apply.type = "button";
    apply.addEventListener("click", () => {
      try {
        this._buffers[section] = area.value;
        if (!this._commitBuffers()) return;
        this._raw[section] = null;
        this._rawModes.delete(section);
        this._setMessage(null);
        this._focusIntent = { type: "key", key: toggle._focusKey };
        this._renderEditor();
      } catch (error) {
        this._setMessage(`Invalid JSON: ${error.message}`, true);
      }
    });
    const box = el("div");
    box.style.marginTop = "8px";
    box.append(area, area._jsonError, apply);
    container.replaceChild(box, cards);
    this._raw[section] = box;
    add.disabled = true;
    toggle.textContent = "Hide JSON";
    toggle.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-controls", area.id);
    if (focus) this._focusControl(area);
  }

  _bindJSON(area, key, value, validate) {
    area.value = this._buffers[key] ?? JSON.stringify(value, null, 2);
    area.id = `${this._uid}-json-${++this._fieldIdentity}`;
    area._focusKey = `json:${key}`;
    area.setAttribute("aria-label", `${key} JSON`);
    const record = { input: area, error: el("p", undefined, "field-error"), field: { label: key }, invalid: false };
    this._fields.push(record);
    area._jsonError = record.error;
    record.error.id = `${area.id}-error`;
    record.error.hidden = true;
    area.setAttribute("aria-describedby", record.error.id);
    const change = () => {
      this._buffers[key] = area.value;
      try { validate(JSON.parse(area.value)); this._fieldError(record, ""); }
      catch (error) { this._fieldError(record, `Invalid JSON: ${error.message}`); }
      this._edited();
    };
    area.addEventListener("input", change);
    area.addEventListener("change", change);
    if (key in this._buffers) {
      try { validate(JSON.parse(area.value)); }
      catch (error) { this._fieldError(record, `Invalid JSON: ${error.message}`); }
    }
  }

  _commitBuffers() {
    try {
      const payload = this._payload(false);
      this._draft = this._view === "holidays" ? this._holidayDefinition(payload) : payload;
      this._buffers = {};
      return true;
    } catch (error) { this._setMessage(`Fix JSON before changing steps: ${error.message}`, true); return false; }
  }

  async _revert() {
    if (!await this._mayDiscard("Revert and discard unsaved changes?")) return;
    if (this._selected) {
      this._applySelected();
      this._setMessage("Changes reverted.");
      this._renderEditor();
    } else {
      this._draft = null;
      this._view === "palettes" ? this._newPalette() : this._view === "holidays" ? this._newHoliday() : this._newRoutine();
    }
  }

  _schedulePreview() {
    clearTimeout(this._previewTimer);
    const generation = ++this._previewGeneration;
    if (!this._previewBox || !this._draft) return;
    this._previewBox.replaceChildren(el("h3", "Holiday preview"), el("p", "Checking draft dates…", "muted"));
    this._previewTimer = setTimeout(() => this._loadPreview(generation), 350);
  }

  async _loadPreview(generation = this._previewGeneration) {
    const box = this._previewBox;
    if (this._view !== "holidays" || !this._draft) return;
    try {
      const draft = this._payload();
      if (!draft.id) {
        if (generation === this._previewGeneration) box.replaceChildren(el("h3", "Holiday preview"), el("p", "Enter a name to preview this holiday's dates.", "muted"));
        return;
      }
      const result = await this._call("preview_holiday", { holiday: draft });
      if (generation !== this._previewGeneration || box !== this._previewBox || this._view !== "holidays") return;
      const preview = result.preview;
      this._clearServiceErrors();
      const format = iso => new Intl.DateTimeFormat(this._hass?.locale?.language || "en", { month: "long", day: "numeric", year: "numeric", timeZone: "UTC" }).format(new Date(`${iso}T12:00:00Z`));
      const dates = preview.start ? preview.start === preview.end ? format(preview.start) : `${format(preview.start)} – ${format(preview.end)}` : "No dated occurrence";
      const countdown = preview.date_active ? "Holiday date is active today" : preview.days_until === null ? "No date rule" : preview.days_until === 1 ? "Tomorrow" : `In ${preview.days_until} days`;
      box.replaceChildren(el("h3", draft.name || "Holiday preview"), el("span", preview.enabled ? "Enabled" : "Disabled", "badge"), el("p", dates), el("p", this._windowSummary(draft)), el("p", countdown, "muted"), el("p", `${preview.timezone} · Date preview ignores overrides. Hours and weekdays still gate routines; saving never runs a scene.`, "hint"));
    } catch (error) {
      if (generation !== this._previewGeneration || box !== this._previewBox) return;
      this._serviceError(error.message || String(error));
      box.replaceChildren(el("h3", "Holiday preview"), el("p", error.message || String(error), "field-error"), el("p", "Complete or repair the draft to preview its dates. Nothing has been saved.", "hint"));
    }
  }

  _windowSummary(draft) {
    let hours = draft.active_hours ?? draft.active_window;
    if (hours && typeof hours === "object") hours = `${hours.start} to ${hours.end}`;
    const presets = { dark: "sunset to sunrise", dusk: "sunset to dusk" };
    hours = presets[hours] || hours || "All day";
    hours = String(hours).replace(/\s+to\s+/g, " → ").replace(/(sunrise|sunset|dawn|dusk)([+-])(\d+(?::\d{2}){0,2})?/g, (_, event, sign, amount) => `${event} ${sign === "-" ? "−" : "+"}${amount}${amount?.includes(":") ? "" : " min"}`).replace(/sunrise|sunset|dawn|dusk/g, word => word[0].toUpperCase() + word.slice(1));
    hours = hours.replace(/^(\d{1,2}:\d{2}(?::\d{2})?)\s*-\s*(\d{1,2}:\d{2}(?::\d{2})?)$/, "$1 → $2");
    const weekdays = draft.weekdays?.length ? draft.weekdays.map(day => OPTION_LABELS[typeof day === "number" ? WEEKDAYS[day] : day] || day).join(", ") : "Every day";
    return `${hours} · ${weekdays}`;
  }

  /* --------------------------------------------------- condition codec */

  _conditionKind(item) {
    if (!item || typeof item !== "object") return "__raw__";
    const key = Object.keys(item)[0];
    return key && CONDITION_SPECS[key] ? key : key || "__raw__";
  }

  _readCondition(item) {
    const kind = this._conditionKind(item);
    const value = item?.[kind];
    if (kind === "holiday") return { name: value === true ? "" : value ?? "" };
    if (kind === "time_window") {
      if (typeof value === "string") return { window: value };
      if (value && typeof value === "object") return { window: `${value.start || ""}-${value.end || ""}` };
      return { window: "" };
    }
    if (kind === "weekdays") return { days: Array.isArray(value) ? value : value ? [value] : [] };
    if (kind === "light_level") {
      const mode = value?.above !== undefined ? "above" : "below";
      return { entity: value?.entity || "", mode, value: value?.[mode] ?? "" };
    }
    return {};
  }

  _writeCondition(kind, values) {
    if (kind === "holiday") return { holiday: values.name ? values.name : true };
    if (kind === "time_window") return { time_window: values.window || "" };
    if (kind === "weekdays") return { weekdays: values.days || [] };
    if (kind === "light_level") {
      const mapping = { entity: values.entity || "" };
      mapping[values.mode === "above" ? "above" : "below"] = values.value;
      return { light_level: mapping };
    }
    return kind ? { [kind]: {} } : {};
  }

  /* ------------------------------------------------------------- actions */

  async _call(service, data, respond = true) {
    const result = await this._hass.callService(
      DOMAIN,
      service,
      data,
      undefined,
      false,
      respond,
    );
    // With returnResponse the frontend resolves to { context, response }.
    return result?.response ?? result;
  }

  _payload(normalize = true) {
    let draft = this._view === "holidays" && this._holidayRawArea && this._rawModes.has("holiday")
      ? JSON.parse(this._holidayRawArea.value) : this._clone(this._draft);
    for (const [path, source] of Object.entries(this._buffers)) {
      if (path === "definition") { draft = JSON.parse(source); continue; }
      if (path === "holiday") { if (!this._holidayRawArea) draft = JSON.parse(source); continue; }
      const parts = path.split(".");
      const key = parts.pop();
      let target = draft;
      for (const part of parts) target = target[part];
      if (!source.trim() && parts.length > 1) delete target[key];
      else target[key] = JSON.parse(source);
      if (parts.length === 0 && !Array.isArray(target[key])) throw new Error(`${key}: expected a list`);
    }
    if (!draft || typeof draft !== "object" || Array.isArray(draft)) throw new Error("Definition must be an object.");
    if (normalize) {
      draft.name = (draft.name || "").trim();
      draft.id = (draft.id || "").trim() || slug(draft.name);
    }
    return draft;
  }

  async _save() {
    if (!this._hass || this._pending || this._loading || this._view === "overview") return null;
    if (this._wizard) { this._setMessage("Create and review the unsaved draft before saving."); return null; }
    try {
      const payload = this._payload();
      const kind = this._view === "audio" ? "audio" : this._view === "palettes" ? "palette" : this._view === "holidays" ? "holiday" : "routine";
      if (!payload.id) throw new Error(`Give the ${kind} a name or an ID.`);
      if (this._selected && payload.id !== this._selected) throw new Error(`Keep the existing ${kind} ID to preserve references and statistics.`);
      if (!this._selected && this._entries().some(entry => kind === "palette" ? entry.id === payload.id : String(entry.id).toLowerCase() === payload.id.toLowerCase())) throw new Error("This ID already exists. Select that item to edit it, or choose a new ID; new drafts never overwrite existing entries silently.");
      const invalid = this._fields.filter(record => {
        // Guided fields are hidden when holiday/section JSON is authoritative.
        if (this._rawModes.has("holiday") && record.input !== this._holidayRawArea) return false;
        if (record.section && this._rawModes.has(record.section)) return false;
        if (record.field.kind && record.field.kind !== "json") this._validateField(record, record.field.kind === "number" ? (isEmpty(record.input.value) ? undefined : Number(record.input.value)) : record.input.value);
        return record.invalid;
      });
      if (invalid.length) {
        const step = this._timelineCards.find(step => step.index === invalid[0].stepIndex);
        if (step) {
          step.body.hidden = false;
          this._collapsedActions.delete(step.index);
          step.collapse.textContent = "Collapse";
          step.collapse.setAttribute("aria-expanded", "true");
        }
        this._focusControl(invalid[0].input);
        throw new Error("Please correct the highlighted fields before saving.");
      }
      this._setPending(true);
      const result = kind === "audio" ? await this._call("update_audio", {asset_id:payload.id,name:payload.name,tags:payload.tags||[],default_volume:payload.default_volume}) : await this._call(`save_${kind}`, { [kind]: payload, ...(kind === "routine" ? { create_only: !this._selected } : {}) });
      const saved = kind === "audio" ? result?.asset : result?.[kind];
      const savedId = saved?.id || payload.id;
      this._selected = savedId;
      this._draft = kind === "holiday" ? this._holidayDefinition(saved || payload) : this._clone(saved || payload);
      this._resetHistory(true);
      this._setMessage(`Saved “${payload.name || savedId}”.`);
      await this._reload();
      return savedId;
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
      this._serviceError(error?.message || String(error));
      return null;
    } finally {
      this._setPending(false);
    }
  }

  _setPending(pending) {
    this._pending = pending;
    const busy = pending || this._loading;
    this._editor?.setAttribute("aria-busy", String(busy));
    for (const control of this.shadowRoot.querySelectorAll?.("ha-button, button, ha-selector, textarea, input") || []) {
      if (busy) { if (control._wasDisabled === undefined) control._wasDisabled = control.disabled; control.disabled = true; }
      else if (control._wasDisabled !== undefined) { control.disabled = control._wasDisabled; delete control._wasDisabled; }
    }
    this._updateEditState();
  }

  async _saveAndRun() {
    if (this._pending || this._view !== "routines") return;
    const id = await this._save();
    if (!id) return;
    this._setPending(true);
    try {
      const result = await this._call("request_routine", { routine_id: id });
      if (result.accepted) this._setMessage(`Run requested for “${id}”: ${result.status === "queued" ? "queued (not started yet)" : "accepted"}. Run ${String(result.run_id || "").slice(0, 8)}. Conditions, cooldown and overlap policy still apply.`);
      else if (result.status === "skipped") {
        const reasons = { conditions: "conditions did not match", cooldown: `cooldown (${Math.ceil(result.cooldown_remaining || 0)}s remaining)`, overlap: "overlap policy skipped the request", force_off: "controller is forced off" };
        this._setMessage(`Skipped “${id}”: ${reasons[result.reason] || result.reason || "not admitted"}. No new run was started.`);
      } else this._setMessage(`Run requested for “${id}”; admission feedback is unavailable. Check live status.`);
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
    }
    try { await this._reload(); } finally { this._setPending(false); }
  }

  async _delete() {
    if (!this._selected || this._pending) return;
    const kind = this._view === "audio" ? "audio" : this._view === "palettes" ? "palette" : this._view === "holidays" ? "holiday" : "routine";
    const warning = kind === "holiday" ? " Routines are not deleted; conditions referencing this holiday will no longer match." : kind === "palette" || kind === "audio" ? " Existing holiday/routine references are not rewritten. Future effects using this ID may fail until you update them." : "";
    if (!await this._confirm(`Delete ${kind}?`, `Delete ${kind} “${this._selected}”?${warning}`, true)) return;
    this._setPending(true);
    try {
      this._stopAudio();
      await this._call(`delete_${kind}`, { [kind === "audio" ? "asset_id" : `${kind}_id`]: this._selected });
      this._selected = null;
      this._draft = null;
      this._resetHistory(true);
      this._setMessage(`${kind[0].toUpperCase()+kind.slice(1)} deleted.`);
      await this._reload();
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
    } finally {
      this._setPending(false);
    }
  }
}

if (!customElements.get("holiday-panel")) customElements.define("holiday-panel", HolidayPanel);
