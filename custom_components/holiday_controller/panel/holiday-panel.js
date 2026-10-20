/* Holiday Controller — visual routine and holiday editor panel.
 * No runtime dependencies, build step, or external CDN. Backed entirely by the
 * integration's holiday/routine management and run_routine actions. Interactive
 * saves validate before persisting to the same store used by YAML import. */
const DOMAIN = "holiday_controller";

const el = (tag, text, className) => {
  const node = document.createElement(tag);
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
const DATE_FIELDS = {
  fixed: [number("month", "Month", { min: 1, max: 12 }), number("day", "Day", { min: 1, max: 31 })],
  nth_weekday: [number("month", "Month", { min: 1, max: 12 }), number("nth", "Occurrence (1–5)", { min: 1, max: 5 }), select("weekday", "Weekday", WEEKDAYS)],
  span: [number("from_month", "Start month", { min: 1, max: 12 }), number("from_day", "Start day", { min: 1, max: 31 }), number("to_month", "End month", { min: 1, max: 12 }), number("to_day", "End day", { min: 1, max: 31 })],
  relative: [number("month", "Base month", { min: 1, max: 12 }), number("day", "Base day", { min: 1, max: 31 }), number("offset_days", "Offset (days)", { min: -366, max: 366 })],
};

class HolidayPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._data = { routines: [], holidays: [], palettes: [], audio: [], policies: ["interrupt", "skip", "queue"] };
    this._draft = null;
    this._selected = null;
    this._loading = false;
    this._message = null;
    this._built = false;
    this._raw = {};
    this._view = "routines";
    this._holidayEntries = [];
    this._holidayRawArea = null;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built && hass) this._build();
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
      :host { display:block; height:100%; overflow:auto; background: var(--primary-background-color, #fafafa); color: var(--primary-text-color); }
      .wrap { max-width: 1100px; margin: 0 auto; padding: 16px; }
      .cols { display:grid; grid-template-columns: 300px 1fr; gap: 16px; align-items:start; }
      @media (max-width: 760px) { .cols { grid-template-columns: 1fr; } }
      .card { background: var(--card-background-color, #fff); border-radius: 12px; padding: 16px; box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.12)); }
      h1 { font-size: 1.4rem; margin: 0 0 12px; font-weight: 600; }
      h2 { font-size: 1rem; margin: 18px 0 8px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color); }
      label { display:block; font-size: .85rem; color: var(--secondary-text-color); margin: 10px 0 4px; }
      input, select, textarea, button { font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color, #f2f2f2); border: 1px solid var(--divider-color, #ddd); border-radius: 8px; padding: 8px; box-sizing: border-box; }
      input, select, textarea { width: 100%; }
      input[type="checkbox"] { width: auto; }
      textarea { min-height: 90px; font-family: ui-monospace, monospace; font-size: .85rem; }
      button { cursor: pointer; }
      button.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      button.danger { color: var(--error-color, #b00020); }
      button:disabled { opacity: .5; cursor: default; }
      button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
      .row { display:flex; gap:8px; flex-wrap:wrap; }
      .row > * { flex: 1 1 140px; }
      .item { border: 1px solid var(--divider-color, #ddd); border-radius: 10px; padding: 12px; margin: 10px 0; }
      .item-head { display:flex; gap:8px; align-items:center; margin-bottom: 4px; }
      .item-head select { flex: 1 1 auto; }
      .routine-btn { display:block; width:100%; text-align:left; margin: 4px 0; }
      .routine-btn[aria-pressed="true"] { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      .muted { color: var(--secondary-text-color); font-size: .85rem; }
      .hint { color: var(--secondary-text-color); font-size: .78rem; margin: 2px 0 0; }
      .msg { margin: 12px 0; padding: 10px; border-radius: 8px; background: var(--secondary-background-color, #eee); }
      .msg.error { background: color-mix(in srgb, var(--error-color, #b00020) 15%, transparent); color: var(--error-color, #b00020); }
      .toolbar { display:flex; gap:8px; flex-wrap:wrap; margin-top: 16px; }
      .spacer { flex: 1 1 auto; }
      .empty { padding: 24px; text-align:center; color: var(--secondary-text-color); }
    `;
    const wrap = el("div", undefined, "wrap");
    this._title = el("h1", "Holiday Controller");
    wrap.append(this._title);
    const tabs = el("div", undefined, "row");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "Controller editors");
    this._tabs = {};
    for (const view of ["routines", "holidays"]) {
      const button = el("button", view === "routines" ? "Routines" : "Holidays");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", String(view === this._view));
      button.className = view === this._view ? "primary" : "";
      button.addEventListener("click", () => this._switchView(view));
      this._tabs[view] = button;
      tabs.append(button);
    }
    wrap.append(tabs);
    this._msg = el("div", undefined, "msg");
    this._msg.hidden = true;
    wrap.append(this._msg);
    const cols = el("div", undefined, "cols");
    const left = el("div", undefined, "card");
    this._newBtn = el("button", "＋ New routine", "primary");
    this._newBtn.type = "button";
    this._newBtn.addEventListener("click", () => this._view === "holidays" ? this._newHoliday() : this._newRoutine());
    const refresh = el("button", "Refresh");
    refresh.type = "button";
    refresh.addEventListener("click", () => {
      if (!this._draft || window.confirm("Refresh and discard unsaved changes?")) {
        this._draft = null;
        this._holidayRawArea = null;
        this._reload();
      }
    });
    this._list = el("div");
    left.append(this._newBtn, refresh, this._list);
    this._editor = el("div", undefined, "card");
    cols.append(left, this._editor);
    wrap.append(cols);
    this.shadowRoot.append(style, wrap);
    this._editor.append(el("div", "Loading…", "empty"));
    this._reload();
  }

  /* ---------------------------------------------------------------- data */

  async _reload() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    try {
      const [result, holidayResult] = await Promise.all([
        this._call("list_routines", {}), this._call("list_holidays", {}),
      ]);
      this._holidayEntries = holidayResult?.holidays || [];
      this._data = {
        routines: result?.routines || [],
        holidays: result?.holidays || [],
        palettes: result?.palettes || [],
        audio: result?.audio || [],
        policies: result?.policies || ["interrupt", "skip", "queue"],
      };
      if (this._selected && !this._entries().some((r) => r.id === this._selected)) {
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
    }
  }

  _applySelected() {
    const entry = this._entries().find((r) => r.id === this._selected);
    if (entry) this._draft = this._view === "holidays"
      ? this._holidayDefinition(entry.definition) : this._clone(entry.definition);
    this._holidayRawArea = null;
    this._paletteMode = null;
  }

  _entries() {
    return this._view === "holidays" ? this._holidayEntries : this._data.routines;
  }

  _switchView(view) {
    if (view === this._view) return;
    if (this._draft && !window.confirm("Switch editor and discard unsaved changes?")) return;
    this._view = view;
    this._selected = null;
    this._draft = null;
    this._raw = {};
    this._holidayRawArea = null;
    for (const [key, button] of Object.entries(this._tabs)) {
      button.setAttribute("aria-selected", String(key === view));
      button.className = key === view ? "primary" : "";
    }
    this._newBtn.textContent = view === "holidays" ? "＋ New holiday" : "＋ New routine";
    this._setMessage(null);
    this._renderList();
    this._renderEditor();
  }

  _newHoliday() {
    this._setMessage(null);
    this._selected = null;
    this._holidayRawArea = null;
    this._paletteMode = null;
    this._draft = { id: "", name: "", enabled: true, date: { type: "fixed", month: 10, day: 31 } };
    this._renderList();
    this._renderEditor();
  }

  _newRoutine() {
    this._selected = null;
    this._raw = {};
    this._draft = { id: "", name: "", trigger: [], condition: [], actions: [], policy: "interrupt", cooldown: 0 };
    this._renderList();
    this._renderEditor();
  }

  _selectRoutine(id) {
    this._setMessage(null);
    this._selected = id;
    this._raw = {};
    this._applySelected();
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
    this._msg.textContent = text || "";
    this._msg.className = error ? "msg error" : "msg";
  }

  /* --------------------------------------------------------------- render */

  _renderList() {
    if (!this._list) return;
    this._list.replaceChildren();
    if (!this._entries().length) {
      this._list.append(el("p", `No ${this._view} yet. Create one to get started.`, "muted"));
      return;
    }
    for (const routine of this._entries()) {
      const button = el("button", undefined, "routine-btn");
      button.type = "button";
      const suffix = !routine.valid ? " (invalid)" : routine.enabled === false ? " — disabled" : routine.busy ? " — running" : "";
      button.textContent = `${routine.name || routine.id}${suffix}`;
      button.setAttribute("aria-pressed", String(routine.id === this._selected));
      button.addEventListener("click", () => this._selectRoutine(routine.id));
      this._list.append(button);
    }
  }

  _renderEditor() {
    if (!this._editor) return;
    this._editor.replaceChildren();
    if (this._view === "holidays") return this._renderHolidayEditor();
    if (!this._draft) {
      this._editor.append(el("div", "Select a routine to edit, or create a new one.", "empty"));
      return;
    }
    const draft = this._draft;
    const head = el("div");
    const nameLabel = el("label", "Name");
    const nameInput = el("input");
    nameInput.value = draft.name || "";
    nameInput.addEventListener("input", () => {
      draft.name = nameInput.value;
    });
    nameInput.addEventListener("change", () => {
      if (!draft.id) this._idInput.value = slug(draft.name);
    });
    const idLabel = el("label", "ID");
    this._idInput = el("input");
    this._idInput.value = draft.id || "";
    this._idInput.placeholder = "auto from name";
    this._idInput.addEventListener("input", () => {
      draft.id = this._idInput.value;
    });
    const policyLabel = el("label", "If a routine is already running");
    const policySelect = el("select");
    for (const policy of this._data.policies) {
      const option = el("option", POLICY_LABELS[policy] || policy);
      option.value = policy;
      policySelect.append(option);
    }
    policySelect.value = draft.policy || "interrupt";
    policySelect.addEventListener("change", () => {
      draft.policy = policySelect.value;
    });
    head.append(nameLabel, nameInput, idLabel, this._idInput, policyLabel, policySelect);
    this._editor.append(head);
    const statistics = this._data.routines.find(routine => routine.id === this._selected)?.statistics || {};
    this._editor.append(el("p", `Runs: ${statistics.run_count || 0} · Last run: ${statistics.last_run || "Never"} · Last status: ${statistics.last_status || "—"}. Refresh to update.`, "muted"));
    this._editor.append(this._field(number("cooldown", "Cooldown (seconds)", {
      min: 0, max: 86400, step: "any",
      hint: "0 disables. Minimum interval between accepted manual/triggered runs (including queued jobs). Skipped attempts do not extend it; reload/restart resets elapsed cooldown.",
    }), { cooldown: draft.cooldown ?? 0 }, value => {
      draft.cooldown = value === undefined ? 0 : value;
    }));

    this._editor.append(this._section("trigger", "Triggers", "state", (config) => config.platform));
    this._editor.append(this._section("condition", "Conditions (all must match)", "holiday", this._conditionKind));
    this._editor.append(this._section("actions", "Actions (run in order)", "turn_on", (config) => Object.keys(config)[0]));

    const toolbar = el("div", undefined, "toolbar");
    const save = el("button", "Save", "primary");
    save.type = "button";
    save.addEventListener("click", () => this._save());
    const test = el("button", "Save & run now");
    test.type = "button";
    test.addEventListener("click", () => this._saveAndRun());
    const reload = el("button", "Revert");
    reload.type = "button";
    reload.addEventListener("click", () => (this._selected ? this._selectRoutine(this._selected) : this._newRoutine()));
    const spacer = el("div", undefined, "spacer");
    const remove = el("button", "Delete", "danger");
    remove.type = "button";
    remove.disabled = !this._selected;
    remove.addEventListener("click", () => this._delete());
    toolbar.append(save, test, reload, spacer, remove);
    this._editor.append(toolbar);
  }

  _section(key, title, defaultType, kindOf) {
    const container = el("div");
    container.append(el("h2", title));
    const cards = el("div");
    const items = Array.isArray(this._draft[key]) ? this._draft[key] : [];
    items.forEach((item, index) => cards.append(this._card(key, item, index, kindOf)));
    container.append(cards);
    const add = el("button", `＋ Add ${title.split(" ")[0].toLowerCase()}`);
    add.type = "button";
    add.addEventListener("click", () => {
      this._draft[key] = items.concat([this._blank(key, defaultType)]);
      this._renderEditor();
    });
    const rawToggle = el("button", "Edit as JSON");
    rawToggle.type = "button";
    rawToggle.addEventListener("click", () => this._toggleRaw(key, container, cards, add, rawToggle));
    const row = el("div", undefined, "row");
    row.append(add, rawToggle);
    container.append(row);
    return container;
  }

  _blank(key, type) {
    if (key === "trigger") return { platform: type };
    if (key === "actions") return { [type]: {} };
    return this._writeCondition(type, {});
  }

  _card(section, item, index, kindOf) {
    const card = el("div", undefined, "item");
    const head = el("div", undefined, "item-head");
    const typeSelect = el("select");
    const options = this._typeOptions(section);
    const current = kindOf(item);
    for (const [value, label] of options) {
      const option = el("option", label);
      option.value = value;
      typeSelect.append(option);
    }
    typeSelect.value = options.some(([v]) => v === current) ? current : "__raw__";
    typeSelect.addEventListener("change", () => {
      const type = typeSelect.value;
      this._draft[section][index] = this._blank(section, type === "__raw__" ? "" : type);
      this._renderEditor();
    });
    const up = el("button", "↑");
    up.type = "button";
    up.disabled = index === 0;
    up.addEventListener("click", () => this._move(section, index, -1));
    const down = el("button", "↓");
    down.type = "button";
    down.disabled = index === this._draft[section].length - 1;
    down.addEventListener("click", () => this._move(section, index, 1));
    const del = el("button", "✕");
    del.type = "button";
    del.addEventListener("click", () => {
      this._draft[section].splice(index, 1);
      this._renderEditor();
    });
    head.append(typeSelect, up, down, del);
    card.append(head);

    if (typeSelect.value === "__raw__") {
      const area = el("textarea");
      area.value = JSON.stringify(item, null, 2);
      area.addEventListener("change", () => {
        try {
          const parsed = JSON.parse(area.value);
          this._draft[section][index] = parsed;
          this._setMessage(null);
        } catch (error) {
          this._setMessage(`Invalid JSON: ${error.message}`, true);
        }
      });
      card.append(el("p", "Advanced condition / trigger — edit the raw mapping.", "hint"), area);
      return card;
    }

    if (section === "condition") {
      const values = this._readCondition(item);
      const spec = CONDITION_SPECS[typeSelect.value];
      for (const field of spec.fields) {
        card.append(this._field(field, values, (value) => {
          values[field.key] = value;
          this._draft[section][index] = this._writeCondition(typeSelect.value, values);
        }));
      }
      return card;
    }

    const spec = section === "trigger" ? TRIGGER_SPECS[typeSelect.value] : ACTION_SPECS[typeSelect.value];
    let params = section === "trigger" ? item : item[typeSelect.value];
    if (section === "actions" && !params) params = {};
    if (section === "actions" && (typeof params !== "object" || Array.isArray(params))) {
      params = { value: params };
    }
    for (const field of spec.fields) {
      card.append(this._field(field, params, (value) => {
        if (isEmpty(value)) delete params[field.key];
        else params[field.key] = value;
        this._draft[section][index] = section === "trigger" ? params : { [typeSelect.value]: params };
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
    const list = this._draft[section];
    const target = index + delta;
    [list[index], list[target]] = [list[target], list[index]];
    this._renderEditor();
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
      const area = el("textarea");
      area.setAttribute("aria-label", "Holiday definition JSON");
      area.value = JSON.stringify(this._draft, null, 2);
      this._holidayRawArea = area;
      const apply = el("button", "Apply JSON");
      apply.type = "button";
      apply.addEventListener("click", () => {
        try {
          this._draft = this._holidayDefinition(JSON.parse(area.value));
          this._paletteMode = null;
          this._renderEditor();
          this._setMessage(null);
        } catch (error) { this._setMessage(`Invalid JSON: ${error.message}`, true); }
      });
      rawBox.replaceChildren(area, apply);
    };
    toggle.addEventListener("click", showRaw);
    this._editor.append(toggle, rawBox);
    if (!guided) showRaw();
    const toolbar = el("div", undefined, "toolbar");
    const save = el("button", "Save holiday", "primary");
    save.type = "button";
    save.addEventListener("click", () => this._save());
    const revert = el("button", "Revert");
    revert.type = "button";
    revert.addEventListener("click", () => this._selected ? this._selectRoutine(this._selected) : this._newHoliday());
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
    const wrap = el("div");
    wrap.append(el("label", field.label + (field.required ? " *" : "")));
    let input;
    const value = params[field.key];
    if (field.kind === "boolean") {
      input = el("input");
      input.type = "checkbox";
      input.checked = Boolean(value);
      input.addEventListener("change", () => onChange(input.checked));
    } else if (field.kind === "select") {
      input = el("select");
      const blank = el("option", "—");
      blank.value = "";
      input.append(blank);
      for (const option of field.options) {
        const node = el("option", option);
        node.value = option;
        input.append(node);
      }
      input.value = value ?? field.options[0] ?? "";
      input.addEventListener("change", () => onChange(input.value));
    } else if (field.kind === "json") {
      input = el("textarea");
      input.value = value === undefined ? "" : JSON.stringify(value, null, 2);
      input.addEventListener("change", () => {
        if (!input.value.trim()) return onChange(undefined);
        try {
          onChange(JSON.parse(input.value));
          this._setMessage(null);
        } catch (error) {
          this._setMessage(`Invalid JSON: ${error.message}`, true);
        }
      });
    } else if (field.kind === "entities") {
      input = el("input");
      input.value = Array.isArray(value) ? value.join(", ") : value || "";
      input.setAttribute("list", `holiday-entities-${field.key}`);
      const datalist = el("datalist");
      datalist.id = `holiday-entities-${field.key}`;
      datalist.replaceChildren(...this._entities(field.domains).map((id) => {
        const option = el("option");
        option.value = id;
        return option;
      }));
      input.addEventListener("change", () => {
        const parts = input.value.split(",").map((p) => p.trim()).filter(Boolean);
        onChange(parts.length > 1 ? parts : parts[0]);
      });
      input.setAttribute("aria-label", field.label);
      wrap.append(input, datalist);
      if (field.hint) wrap.append(el("p", field.hint, "hint"));
      return wrap;
    } else if (field.kind === "asset" || field.kind === "palette") {
      input = el("input");
      input.value = value || "";
      const datalist = el("datalist");
      const options = field.kind === "asset"
        ? this._data.audio.map((a) => a.id)
        : this._data.palettes.map((p) => p.id);
      const id = `holiday-${field.kind}-${field.key}`;
      datalist.id = id;
      datalist.replaceChildren(...options.map((opt) => {
        const option = el("option");
        option.value = opt;
        return option;
      }));
      input.setAttribute("list", id);
      input.addEventListener("change", () => onChange(input.value));
      input.setAttribute("aria-label", field.label);
      wrap.append(input, datalist);
      return wrap;
    } else if (field.kind === "list") {
      input = el("input");
      input.value = Array.isArray(value) ? value.join(", ") : value || "";
      input.addEventListener("change", () => {
        const parts = input.value.split(",").map((p) => p.trim()).filter(Boolean);
        onChange(parts);
      });
    } else if (field.kind === "number") {
      input = el("input");
      input.type = "number";
      if (field.min !== undefined) input.min = String(field.min);
      if (field.max !== undefined) input.max = String(field.max);
      input.step = field.step ?? "any";
      input.value = value === undefined || value === null ? "" : String(value);
      input.addEventListener("change", () => onChange(input.value === "" ? undefined : Number(input.value)));
    } else {
      input = el("input");
      input.value = value === undefined || value === null ? "" : String(value);
      input.addEventListener("change", () => onChange(input.value));
    }
    input.setAttribute("aria-label", field.label);
    wrap.append(input);
    if (field.hint) wrap.append(el("p", field.hint, "hint"));
    return wrap;
  }

  _entities(domains) {
    const states = this._hass?.states || {};
    return Object.keys(states).filter((id) => domains.includes("*") || domains.some((d) => id.startsWith(`${d}.`))).sort();
  }

  _toggleRaw(section, container, cards, add, toggle) {
    const raw = this._raw[section];
    if (raw) {
      container.replaceChild(cards, raw);
      this._raw[section] = null;
      toggle.textContent = "Edit as JSON";
      add.disabled = false;
      return;
    }
    const area = el("textarea");
    area.style.minHeight = "160px";
    area.value = JSON.stringify(this._draft[section] || [], null, 2);
    const apply = el("button", "Apply JSON");
    apply.type = "button";
    apply.addEventListener("click", () => {
      try {
        const parsed = JSON.parse(area.value);
        if (!Array.isArray(parsed)) throw new Error("expected a list");
        this._draft[section] = parsed;
        this._raw[section] = null;
        this._setMessage(null);
        this._renderEditor();
      } catch (error) {
        this._setMessage(`Invalid JSON: ${error.message}`, true);
      }
    });
    const box = el("div");
    box.style.marginTop = "8px";
    box.append(area, apply);
    container.replaceChild(box, cards);
    this._raw[section] = box;
    add.disabled = true;
    toggle.textContent = "Hide JSON";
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

  _payload() {
    const draft = this._view === "holidays" && this._holidayRawArea
      ? JSON.parse(this._holidayRawArea.value) : this._clone(this._draft);
    if (!draft || typeof draft !== "object" || Array.isArray(draft)) throw new Error("Definition must be an object.");
    draft.name = (draft.name || "").trim();
    draft.id = (draft.id || "").trim() || slug(draft.name);
    return draft;
  }

  async _save() {
    if (!this._hass) return null;
    try {
      const payload = this._payload();
      const kind = this._view === "holidays" ? "holiday" : "routine";
      if (!payload.id) throw new Error(`Give the ${kind} a name or an ID.`);
      if (kind === "holiday" && this._selected && payload.id !== this._selected) throw new Error("Keep the existing holiday ID to preserve routine references.");
      const result = await this._call(`save_${kind}`, { [kind]: payload });
      const savedId = result?.[kind]?.id || payload.id;
      this._selected = savedId;
      this._setMessage(`Saved “${payload.name || savedId}”.`);
      await this._reload();
      return savedId;
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
      return null;
    }
  }

  async _saveAndRun() {
    const id = await this._save();
    if (!id) return;
    try {
      await this._call("run_routine", { routine_id: id }, false);
      this._setMessage(`Run requested for “${id}”. Conditions, cooldown and overlap policy still apply.`);
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
    }
    await this._reload();
  }

  async _delete() {
    if (!this._selected) return;
    const kind = this._view === "holidays" ? "holiday" : "routine";
    const warning = kind === "holiday" ? " Routines are not deleted; conditions referencing this holiday will no longer match." : "";
    if (!window.confirm(`Delete ${kind} “${this._selected}”?${warning}`)) return;
    try {
      await this._call(`delete_${kind}`, { [`${kind}_id`]: this._selected });
      this._selected = null;
      this._draft = null;
      this._setMessage(`${kind === "holiday" ? "Holiday" : "Routine"} deleted.`);
      await this._reload();
    } catch (error) {
      this._setMessage(error?.message || String(error), true);
    }
  }
}

if (!customElements.get("holiday-panel")) customElements.define("holiday-panel", HolidayPanel);
