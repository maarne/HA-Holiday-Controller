/* Holiday Controller card. No runtime dependencies, build step, or external CDN. */
const SENSOR = "sensor.holiday_automation_controller_current_holiday";
const DOMAIN = "holiday_controller";
const element = (tag, text, id) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (id) node.id = id;
  return node;
};

class HolidayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._pending = false;
    const style = element("style", `
      :host { display: block; }
      ha-card { padding: 20px; color: var(--primary-text-color); }
      h2 { margin: 0 0 12px; font-size: 1.2rem; font-weight: 500; }
      p { margin: 8px 0; }
      .subtle { color: var(--secondary-text-color); }
      .controls { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 12px 0; }
      button, select { font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; padding: 10px; }
      button { cursor: pointer; }
      button:focus-visible, select:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
      button[aria-pressed="true"] { background: var(--primary-color); color: var(--text-primary-color, white); }
      button:disabled { cursor: default; opacity: .5; }
      label { display: block; margin-top: 12px; }
      select, input { width: 100%; box-sizing: border-box; margin: 8px 0; }
      input { accent-color: var(--primary-color); }
      #routines { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
      #error { color: var(--error-color, #db4437); overflow-wrap: anywhere; }
      #stop { width: 100%; }
      .links { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 14px; }
      a { color: var(--primary-color); }
      [hidden] { display: none !important; }
      @media (max-width: 360px) { .controls { grid-template-columns: 1fr; } }
    `);
    this._card = element("ha-card");
    this.shadowRoot.append(style, this._card);
    this._title = element("h2", "Holiday Controller");
    this._status = element("p", "Waiting for Home Assistant…", "status");
    this._status.setAttribute("role", "status");
    this._detail = element("p", "", "detail");
    this._detail.className = "subtle";
    const label = element("label", "Holiday to force on");
    label.htmlFor = "holiday";
    this._holiday = element("select", undefined, "holiday");
    this._holiday.setAttribute("aria-label", "Holiday to force on");
    const modes = element("div");
    modes.className = "controls";
    this._modes = {};
    for (const [mode, name] of [["auto", "Auto"], ["force_on", "Force on"], ["force_off", "Force off"]]) {
      const button = element("button", name, mode);
      button.type = "button";
      button.addEventListener("click", () => this._call("set_override", {
        mode, ...(mode === "force_on" ? { holiday_id: this._holiday.value } : {}),
      }));
      this._modes[mode] = button;
      modes.append(button);
    }
    this._volumeLabel = element("label", "Master volume: 100%");
    this._volumeLabel.htmlFor = "volume";
    this._volume = element("input", undefined, "volume");
    this._volume.type = "range";
    this._volume.min = "0";
    this._volume.max = "100";
    this._volume.step = "1";
    this._volume.setAttribute("aria-label", "Master volume");
    this._volume.addEventListener("input", () => {
      this._volumeLabel.textContent = `Master volume: ${this._volume.value}%`;
    });
    this._volume.addEventListener("change", () => this._call("set_master_volume", {
      volume_level: Number(this._volume.value) / 100,
    }));
    this._routines = element("div", undefined, "routines");
    this._stop = element("button", "Stop routines & fades", "stop");
    this._stop.type = "button";
    this._stop.addEventListener("click", () => this._call("stop", {}));
    this._error = element("p", "", "error");
    this._error.setAttribute("role", "alert");
    const links = element("div");
    links.className = "links";
    const audio = element("a", "Browse audio");
    audio.href = "/media-browser/browser";
    const upload = element("a", "Upload / manage audio");
    upload.href = "/developer-tools/action";
    links.append(audio, upload);
    this._card.append(this._title, this._status, this._detail, label, this._holiday,
      modes, this._volumeLabel, this._volume, this._routines, this._stop, this._error, links);
  }

  setConfig(config) {
    if (!config || (config.entity !== undefined && typeof config.entity !== "string")) {
      throw new Error("entity must be a sensor entity ID");
    }
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _state() {
    const states = this._hass?.states || {};
    const id = this._config.entity || Object.keys(states).find(id =>
      id.startsWith("sensor.") && states[id].attributes?.domain === DOMAIN);
    return states[id || SENSOR];
  }

  _render() {
    const state = this._state();
    const ready = state && !["unknown", "unavailable"].includes(state.state);
    const attrs = ready ? state.attributes : {};
    this._title.textContent = this._config.title || "Holiday Controller";
    const mode = attrs.override_mode || "auto";
    if (!ready) {
      this._status.textContent = "Holiday Controller unavailable — check the integration and sensor entity.";
      this._detail.textContent = "";
    } else if (mode === "force_off") {
      this._status.textContent = "Forced off — new runs are blocked";
      this._detail.textContent = "Select Auto to resume normal scheduling.";
    } else {
      this._status.textContent = attrs.active ? `${attrs.name || state.state}${mode === "force_on" ? " (forced on)" : ""}` :
        attrs.name ? `Upcoming: ${attrs.name}` : "No holiday configured";
      const countdown = !attrs.active && Number.isFinite(attrs.days_until) ? `In ${attrs.days_until} day${attrs.days_until === 1 ? "" : "s"}` : "";
      this._detail.textContent = [countdown, attrs.active_window || "", attrs.active ? (attrs.in_window ? "Window open" : "Outside window") : ""].filter(Boolean).join(" · ");
    }
    const holidays = Array.isArray(attrs.holidays) ? attrs.holidays : [];
    const holidayKey = JSON.stringify(holidays);
    if (this._holidayKey !== holidayKey) {
      const selected = this._holiday.value;
      this._holiday.replaceChildren(...holidays.map(h => {
        const option = element("option", h.name);
        option.value = h.id;
        return option;
      }));
      this._holiday.value = holidays.some(h => h.id === selected) ? selected : (attrs.forced_holiday_id || attrs.holiday_id || holidays[0]?.id || "");
      this._holidayKey = holidayKey;
    }
    this._holiday.disabled = !ready || this._pending || !holidays.length;
    for (const [key, button] of Object.entries(this._modes)) {
      button.disabled = !ready || this._pending || (key === "force_on" && !holidays.length);
      button.setAttribute("aria-pressed", String(key === mode));
    }
    const percent = Math.round((attrs.master_volume ?? 1) * 100);
    if (this.shadowRoot.activeElement !== this._volume) {
      this._volume.value = String(percent);
      this._volumeLabel.textContent = `Master volume: ${percent}%`;
    }
    this._volume.disabled = !ready || this._pending;
    const routines = Array.isArray(attrs.routines) ? attrs.routines : [];
    const routineKey = JSON.stringify([routines, ready, mode, this._pending]);
    if (routineKey !== this._routineKey) {
      this._routines.replaceChildren(...routines.map(r => {
        const button = element("button", `${r.name || r.id}${r.busy ? " — running" : ""}`);
        button.type = "button";
        button.disabled = !ready || this._pending || mode === "force_off";
        button.addEventListener("click", () => this._call("run_routine", { routine_id: r.id }));
        return button;
      }));
      if (ready && !routines.length) this._routines.append(element("p", "No routines configured."));
      this._routineKey = routineKey;
    }
    this._stop.disabled = !ready || this._pending;
  }

  async _call(service, data) {
    if (!this._hass || this._pending) return;
    this._pending = true;
    this._error.textContent = "";
    this._render();
    try {
      // No skip_conditions shortcut: dashboard runs use the same safety gates.
      await this._hass.callService(DOMAIN, service, data);
    } catch (error) {
      this._error.textContent = error?.message || String(error);
    } finally {
      this._pending = false;
      this._render();
    }
  }

  getCardSize() { return 5; }
  getGridOptions() { return { columns: 12, rows: "auto", min_columns: 6 }; }
  static getConfigElement() { return document.createElement("holiday-card-editor"); }
  static getStubConfig(hass) {
    return { entity: Object.keys(hass?.states || {}).find(id => id.startsWith("sensor.") && hass.states[id].attributes?.domain === DOMAIN) || SENSOR };
  }
}

class HolidayCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    for (const [key, title] of [["entity", "Current holiday sensor"], ["title", "Card title"]]) {
      const label = element("label", title);
      label.style.display = "block";
      label.style.margin = "12px 0";
      const input = element("input", undefined, key);
      input.style.cssText = "display:block; box-sizing:border-box; width:100%; padding:10px; font:inherit";
      input.addEventListener("change", () => {
        this._config = { ...this._config, [key]: input.value };
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
      });
      label.append(input);
      this.shadowRoot.append(label);
    }
  }
  setConfig(config) {
    this._config = { ...config };
    for (const key of ["entity", "title"]) this.shadowRoot.getElementById(key).value = config[key] || "";
  }
  set hass(_hass) { /* No backend calls or polling from the editor. */ }
}

if (!customElements.get("holiday-card")) customElements.define("holiday-card", HolidayCard);
if (!customElements.get("holiday-card-editor")) customElements.define("holiday-card-editor", HolidayCardEditor);
window.customCards = window.customCards || [];
if (!window.customCards.some(card => card.type === "holiday-card")) {
  window.customCards.push({ type: "holiday-card", name: "Holiday Controller", description: "Holiday status, routines, overrides and master volume", preview: true });
}
