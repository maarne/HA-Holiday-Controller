/* Node built-in tests with a minimal DOM; real shadow DOM is checked live in HA. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

class Node {
  constructor(tag = "element") {
    this.tagName = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.style = {};
    this.value = "";
    this.checked = false;
    this.disabled = false;
    this.hidden = false;
    this.textContent = "";
    this.className = "";
  }
  append(...children) {
    for (const child of children) {
      if (child.parentNode) child.parentNode.children = child.parentNode.children.filter(node => node !== child);
      child.parentNode = this;
      this.children.push(child);
    }
  }
  replaceChildren(...children) { for (const child of this.children) child.parentNode = null; this.children = []; this.append(...children); }
  replaceChild(newChild, oldChild) {
    const index = this.children.indexOf(oldChild);
    if (index >= 0) this.children[index] = newChild;
    oldChild.parentNode = null; newChild.parentNode = this;
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  pause() { this.paused = true; }
  load() {}
  play() { this.paused = false; return Promise.resolve(); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  attachShadow() { this.shadowRoot = new Node("shadow-root"); this.shadowRoot.host = this; return this.shadowRoot; }
  querySelectorAll(selector) { return descendants(this).slice(1).filter(node => selector === "*" || selector.split(",").map(s => s.trim()).includes(node.tagName)); }
  focus() { this.focused = true; }
}

function load({ dialogs = false } = {}) {
  const registry = new Map();
  const objectURLs = { created: [], revoked: [] };
  const frames = new Map();
  const context = vm.createContext({
    HTMLElement: Node,
    document: { createElement: tag => {
      const node = new Node(tag);
      if (dialogs && tag === "dialog") {
        node.showModal = () => { node.open = true; };
        node.close = () => { node.open = false; node.listeners.close?.(); };
        node.remove = () => {};
      }
      if (dialogs && tag === "ha-button") {
        let ready = false;
        node.updateComplete = Promise.resolve().then(() => { ready = true; });
        node.focus = () => { assert.ok(ready, "HA buttons cannot be focused before rendering"); node.focused = true; };
      }
      return node;
    } },
    customElements: {
      get: name => registry.get(name),
      define: (name, ctor) => registry.set(name, ctor),
    },
    window: { confirm: () => true, addEventListener: () => {}, removeEventListener: () => {}, matchMedia: () => ({matches:false}),
      requestAnimationFrame: callback => { const id=frames.size+1;frames.set(id,callback);return id; },
      cancelAnimationFrame: id => frames.delete(id) },
    setTimeout: () => 1,
    clearTimeout: () => {},
    AbortController,
    FormData,
    URL: {createObjectURL: blob => {const url=`blob:qa-${objectURLs.created.length}`;objectURLs.created.push(url);return url;},revokeObjectURL: url=>objectURLs.revoked.push(url)},
    performance: { now: () => 0 },
  });
  const source = fs.readFileSync(
    path.join(__dirname, "../../custom_components/holiday_controller/panel/holiday-panel.js"),
    "utf8",
  );
  vm.runInContext(source, context);
  return { Panel: registry.get("holiday-panel"), window: context.window, objectURLs, frames, document: context.document };
}

const RESPONSE = {
  routines: [{
    id: "motion",
    name: "Motion",
    valid: true,
    busy: false,
    definition: {
      id: "motion",
      name: "Motion",
      trigger: [{ platform: "state", entity_id: "binary_sensor.porch", to: "on" }],
      condition: [{ holiday: "Halloween" }],
      actions: [{ turn_on: { entity_id: "light.porch" } }],
      policy: "interrupt",
    },
  }],
  holidays: [{ id: "halloween", name: "Halloween", enabled: true }],
  palettes: [{ id: "spooky", name: "Spooky", colors: ["#ff6600"] }],
  audio: [{ id: "boo", name: "Boo", default_volume: 0.5 }],
  policies: ["interrupt", "skip", "queue"],
};
const HOLIDAY_RESPONSE = {
  holidays: [{ id: "halloween", name: "Halloween", enabled: true, valid: true,
    definition: { id: "halloween", name: "Halloween", date: "10-31", enabled: true, palette: "spooky" } }],
  palettes: RESPONSE.palettes,
};

async function flush() {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
}

// Objects built inside the VM realm have a different prototype, so normalize
// before strict structural comparison.
const plain = (value) => JSON.parse(JSON.stringify(value));

async function setup(overrides = {}, options = {}) {
  const { Panel, window, objectURLs, frames, document } = load(options);
  const calls = [];
  const panel = new Panel();
  const hass = {
    states: {
      "binary_sensor.porch": { state: "off" },
      "light.porch": { state: "on" },
      "media_player.speaker": { state: "idle" },
    },
    async callService(domain, service, data, target, notify, returnResponse) {
      calls.push([service, data, returnResponse]);
      if (service === "list_routines") return { response: RESPONSE };
      if (service === "list_holidays") return { response: HOLIDAY_RESPONSE };
      if (service === "list_palettes") return { response: { palettes: [{ id:"spooky", name:"Spooky", valid:true, definition:{id:"spooky",name:"Spooky",colors:["orange","purple"],default:false},rgb_colors:[[255,128,0],[128,0,255]] }] } };
      if (service === "save_holiday") return { response: { holiday: data.holiday } };
      if (service === "save_palette") return { response: { palette: data.palette } };
      if (service === "update_audio") return { response: { asset: {id:data.asset_id,...data} } };
      if (service === "delete_holiday") return { response: { deleted: data.holiday_id } };
      if (service === "save_routine") return { response: { routine: data.routine } };
      if (service === "request_routine") return { response: { accepted: true, status: "accepted", run_id: "qa-run" } };
      if (service === "delete_routine") return { response: { deleted: data.routine_id } };
      return { response: {} };
    },
    ...overrides,
  };
  panel.hass = hass;
  await flush();
  await panel._switchView("routines");
  return { panel, calls, window, objectURLs, frames, document };
}

test("registers a discoverable panel web component", () => {
  const { Panel } = load();
  assert.equal(typeof Panel, "function");
  assert.equal(new Panel()._draft, null);
});

test("lists routines and reference data from list_routines", async () => {
  const { panel, calls } = await setup();
  assert.equal(calls[0][0], "list_routines");
  assert.equal(panel._list.children.length, 1);
  assert.equal(panel._list.children[0].textContent, "Motion");
  assert.deepEqual(panel._data.palettes.map(p => p.id), ["spooky"]);
  assert.deepEqual(panel._data.audio.map(a => a.id), ["boo"]);
});

test("selecting a routine loads its raw definition for editing", async () => {
  const { panel } = await setup();
  await panel._list.children[0].listeners.click();
  assert.equal(panel._draft.id, "motion");
  assert.equal(panel._draft.trigger[0].platform, "state");
  // editor renders the three sections plus the toolbar
  assert.ok(panel._editor.children.length >= 4);
});

test("new routines get a slugged id and blank sections", async () => {
  const { panel } = await setup();
  await panel._newRoutine();
  panel._draft.name = "Porch Scare!";
  assert.deepEqual(plain(panel._payload()), {
    id: "porch_scare",
    name: "Porch Scare!",
    trigger: [],
    condition: [],
    actions: [],
    policy: "interrupt",
    cooldown: 0,
  });
});

test("condition codec round-trips guided and raw conditions", async () => {
  const { panel } = await setup();
  assert.deepEqual(plain(panel._writeCondition("holiday", { name: "Halloween" })), { holiday: "Halloween" });
  assert.deepEqual(plain(panel._writeCondition("holiday", { name: "" })), { holiday: true });
  assert.deepEqual(plain(panel._readCondition({ holiday: "Halloween" })), { name: "Halloween" });
  assert.deepEqual(plain(panel._readCondition({ weekdays: ["fri", "sat"] })), { days: ["fri", "sat"] });
  assert.deepEqual(plain(panel._readCondition({ time_window: "17:00-22:00" })), { window: "17:00-22:00" });
  const light = panel._writeCondition("light_level", { entity: "sensor.lux", mode: "above", value: 12 });
  assert.deepEqual(plain(light), { light_level: { entity: "sensor.lux", above: 12 } });
});

test("unsupported conditions fall back to raw JSON editing", async () => {
  const { panel } = await setup();
  panel._draft = {
    id: "x",
    name: "X",
    trigger: [],
    condition: [{ not: { or: [{ holiday: "Halloween" }] } }],
    actions: [],
    policy: "interrupt",
  };
  panel._renderEditor();
  assert.equal(panel._conditionKind(panel._draft.condition[0]), "not");
});

test("saving sends the routine through the admin save_routine action", async () => {
  const { panel, calls } = await setup();
  panel._draft = {
    id: "ghost",
    name: "Ghost",
    trigger: [],
    condition: [],
    actions: [{ play_sound: { asset: "boo" } }],
    policy: "skip",
  };
  const id = await panel._save();
  await flush();
  assert.equal(id, "ghost");
  const save = calls.find(([service]) => service === "save_routine");
  assert.equal(save[1].routine.id, "ghost");
  assert.equal(save[1].routine.policy, "skip");
  assert.equal(save[2], true);
});

test("save failures surface as text, never as HTML", async () => {
  const { panel } = await setup();
  panel._draft = {
    id: "ghost",
    name: "Ghost",
    trigger: [],
    condition: [],
    actions: [],
    policy: "interrupt",
  };
  panel._hass.callService = async () => {
    throw new Error("<img src=x onerror=alert(1)>");
  };
  await panel._save();
  assert.equal(panel._msg.textContent, "<img src=x onerror=alert(1)>");
  assert.ok(panel._msg.className.includes("error"));
});

test("deleting asks for confirmation then calls delete_routine", async () => {
  const { panel, calls } = await setup();
  panel._selectRoutine("motion");
  await panel._delete();
  await flush();
  assert.ok(calls.some(([service, data]) => service === "delete_routine" && data.routine_id === "motion"));
  assert.equal(panel._selected, null);
});

test("save & run uses the response-capable admission API", async () => {
  const { panel, calls } = await setup();
  panel._selected = "motion";
  panel._draft = {
    id: "motion",
    name: "Motion",
    trigger: [],
    condition: [],
    actions: [{ turn_on: { entity_id: "light.porch" } }],
    policy: "interrupt",
  };
  await panel._saveAndRun();
  await flush();
  const run = calls.find(([service]) => service === "request_routine");
  assert.ok(run);
  assert.equal(run[2], true);
});

test("holidays tab lists holidays and loads guided dates from imported strings", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  assert.equal(panel._tabs.holidays.attributes["aria-selected"], "true");
  assert.equal(panel._newBtn.textContent, "＋ New holiday");
  await panel._list.children[0].listeners.click();
  assert.deepEqual(plain(panel._draft.date), { type: "fixed", month: 10, day: 31 });
  assert.equal(panel._draft.palette, "spooky");
});

test("holiday codec preserves metadata and normalizes nth weekdays and windows", async () => {
  const { panel } = await setup();
  const draft = panel._holidayDefinition({ name: "Test", date: "11 fourth-thu", active_window: { start: "17:00:10", end: "02:00" }, weekdays: [0, "fri"], metadata: { extra: true } });
  assert.deepEqual(plain(draft.date), { type: "nth_weekday", month: 11, nth: 4, weekday: "thu" });
  assert.equal(draft.active_hours, "17:00:10-02:00");
  assert.equal(draft.active_window, undefined);
  assert.deepEqual(plain(draft.weekdays), ["mon", "fri"]);
  assert.deepEqual(plain(draft.metadata), { extra: true });
  assert.equal(panel._holidayDefinition({ date: { type: "nth_weekday", weekday: 0 } }).date.weekday, "mon");
});

function descendants(node) {
  return [node, ...(node.children || []).flatMap(descendants)];
}

function fieldInput(panel, label) {
  return descendants(panel._editor).find(node => node.children?.[0]?.tagName === "label" && node.children[0].textContent.startsWith(label)).children[1];
}

test("all four holiday rule builders persist their fields", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  for (const type of ["fixed", "nth_weekday", "span", "relative"]) {
    await panel._newHoliday();
    const name = fieldInput(panel, "Name");
    name.value = "New holiday";
    change(name, name.value);
    const selector = fieldInput(panel, "Rule type");
    selector.value = type;
    change(selector, selector.value);
    assert.equal(panel._draft.date.type, type);
    assert.ok(await panel._save());
    const save = calls.filter(([service]) => service === "save_holiday").at(-1);
    assert.equal(save[1].holiday.date.type, type);
    assert.equal(save[1].holiday.id, "new_holiday");
    assert.equal(save[2], true);
  }
});

test("holiday palette mode and enabled checkbox survive re-render and save", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._newHoliday();
  panel._draft.name = "Colors";
  let input = fieldInput(panel, "Palette mode");
  input.value = "colors";
  change(input, input.value);
  assert.equal(fieldInput(panel, "Palette mode").value, "colors");
  input = fieldInput(panel, "Colors");
  input.value = "orange, purple";
  change(input, input.value);
  input = fieldInput(panel, "Enabled");
  input.checked = false;
  change(input, input.checked);
  await panel._save();
  const saved = calls.find(([service]) => service === "save_holiday")[1].holiday;
  assert.deepEqual(plain(saved.palette), ["orange", "purple"]);
  assert.equal(saved.enabled, false);
});

test("holiday raw JSON is saved directly and malformed JSON blocks save", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._newHoliday();
  descendants(panel._editor).find(node => node.textContent === "Edit as JSON").listeners.click();
  panel._holidayRawArea.value = JSON.stringify({ name: "Raw holiday", date: "12-25", metadata: { test: true } });
  assert.equal(await panel._save(), "raw_holiday");
  assert.deepEqual(plain(calls.find(([service]) => service === "save_holiday")[1].holiday.metadata), { test: true });
  await panel._newHoliday();
  descendants(panel._editor).find(node => node.textContent === "Edit as JSON").listeners.click();
  panel._holidayRawArea.value = "{broken";
  const count = calls.length;
  assert.equal(await panel._save(), null);
  assert.equal(calls.length, count);
  assert.ok(panel._msg.className.includes("error"));
});

test("existing holiday IDs are stable and deletion uses holiday service", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  assert.equal(fieldInput(panel, "ID").disabled, true);
  panel._draft.id = "renamed";
  assert.equal(await panel._save(), null);
  assert.ok(panel._msg.textContent.includes("existing holiday ID"));
  await panel._delete();
  assert.ok(calls.some(([service, data]) => service === "delete_holiday" && data.holiday_id === "halloween"));
  assert.equal(panel._selected, null);
});

test("switching tabs does not carry a holiday draft into routine services", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._newHoliday();
  await panel._switchView("routines");
  assert.equal(panel._draft, null);
  assert.equal(panel._newBtn.textContent, "＋ New routine");
  assert.equal(panel._list.children[0].textContent, "Motion");
});

test("holiday name markup and disabled status are rendered as text", async () => {
  const { panel } = await setup();
  panel._holidayEntries = [{ id: "x", name: "<img src=x onerror=alert(1)>", valid: true, enabled: false }];
  await panel._switchView("holidays");
  const button = panel._list.children[0];
  assert.equal(button.textContent, "<img src=x onerror=alert(1)> — disabled");
  assert.equal(button.children.length, 0);
});

test("refresh fetches holidays again without losing the selected holiday", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  panel._draft.name = "Unsaved name";
  const button = descendants(panel.shadowRoot).find(node => node.textContent === "Refresh");
  await button.listeners.click();
  await flush();
  assert.equal(panel._selected, "halloween");
  assert.equal(panel._draft.name, "Halloween");
  assert.equal(calls.filter(([service]) => service === "list_holidays").length, 2);
});

test("holiday service rejection preserves draft and shows the error safely", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._newHoliday();
  panel._draft.name = "Bad window";
  panel._draft.active_hours = "sunset-22:00";
  panel._renderEditor();
  panel._hass.callService = async () => { throw new Error("Invalid holiday window"); };
  assert.equal(await panel._save(), null);
  assert.equal(panel._draft.active_hours, "sunset-22:00");
  assert.equal(panel._msg.textContent, "Invalid holiday window");
});

test("solar holiday controls build presets, offsets and mixed clock endpoints", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._newHoliday();
  panel._draft.name = "Night";
  let input = fieldInput(panel, "Window preset");
  input.value = "dark";
  change(input, input.value);
  assert.equal(panel._draft.active_hours, "dark");
  input = fieldInput(panel, "Start offset");
  input.value = "-30";
  change(input, input.value);
  input = fieldInput(panel, "End offset");
  input.value = "15";
  change(input, input.value);
  assert.equal(panel._draft.active_hours, "sunset-30 to sunrise+15");
  await panel._save();
  assert.equal(calls.find(([service]) => service === "save_holiday")[1].holiday.active_hours, "sunset-30 to sunrise+15");
  await panel._newHoliday();
  input = fieldInput(panel, "Window preset");
  input.value = "dusk";
  change(input, input.value);
  assert.equal(fieldInput(panel, "End type").value, "dusk");
  input = fieldInput(panel, "End type");
  input.value = "clock";
  change(input, input.value);
  input = fieldInput(panel, "End time");
  input.value = "23:00";
  change(input, input.value);
  assert.equal(panel._draft.active_hours, "sunset to 23:00");
});

test("solar mappings round-trip and clearing the window keeps weekdays", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  panel._draft = panel._holidayDefinition({ name: "X", date: "10-31", active_window: { start: "sunset-00:30:15", end: "sunrise+15" }, weekdays: ["fri"] });
  panel._renderEditor();
  assert.equal(panel._draft.active_hours, "sunset-00:30:15 to sunrise+15");
  assert.equal(Number(fieldInput(panel, "Start offset").value), -30.25);
  let input = fieldInput(panel, "Window preset");
  input.value = "all_day";
  change(input, input.value);
  assert.equal(panel._draft.active_hours, undefined);
  assert.deepEqual(plain(panel._draft.weekdays), ["fri"]);
});

test("routine cooldown field defaults to zero and saves fractional seconds", async () => {
  const { panel, calls } = await setup();
  panel._selectRoutine("motion");
  let input = fieldInput(panel, "Cooldown (seconds)");
  assert.equal(input.value, 0);
  assert.equal(input.selector.number.min, 0);
  assert.equal(input.selector.number.max, 86400);
  input.value = "30.5";
  change(input, input.value);
  await panel._save();
  const saved = calls.find(([service]) => service === "save_routine")[1].routine;
  assert.equal(saved.cooldown, 30.5);
  await panel._newRoutine();
  input = fieldInput(panel, "Cooldown (seconds)");
  input.value = "";
  change(input, input.value);
  assert.equal(panel._payload().cooldown, 0);
});

test("save-and-run reports a request rather than promising cooldown bypass", async () => {
  const { panel } = await setup();
  panel._selectRoutine("motion");
  panel._draft.cooldown = 60;
  await panel._saveAndRun();
  assert.ok(panel._msg.textContent.includes("Run requested"));
  assert.ok(panel._msg.textContent.includes("cooldown"));
});

test("routine statistics are readable snapshots and never become editable definition fields", async () => {
  const { panel, calls } = await setup();
  panel._data.routines = panel._data.routines.map(routine => ({ ...routine, statistics: { run_count: 4, last_run: "2026-10-20T00:00:00+00:00", last_status: "done" } }));
  panel._selectRoutine("motion");
  const summary = descendants(panel._editor).find(node => node.tagName === "p" && node.textContent.startsWith("Runs:"));
  assert.ok(summary.textContent.includes("Runs: 4"));
  assert.ok(summary.textContent.includes("Last status: done"));
  assert.ok(summary.textContent.includes("Live updates"));
  await panel._save();
  assert.equal(calls.find(([service]) => service === "save_routine")[1].routine.statistics, undefined);
});

function change(input, value) {
  input.listeners["value-changed"]({ detail: { value }, stopPropagation() {} });
}

test("native entity selectors use domain filters, multi-select and current HA context", async () => {
  const { panel } = await setup();
  await panel._selectRoutine("motion");
  let picker = fieldInput(panel, "Lights");
  assert.equal(picker.tagName, "ha-selector");
  assert.deepEqual(plain(picker.selector), { entity: { multiple: true, filter: { domain: ["light"] } } });
  assert.equal(picker.hass, panel._hass);
  change(picker, ["light.porch", "light.kitchen"]);
  assert.deepEqual(plain(panel._payload().actions[0].turn_on.entity_id), ["light.porch", "light.kitchen"]);
  const nextHass = { ...panel._hass, states: {} };
  panel.hass = nextHass;
  assert.equal(picker.hass, nextHass);
  change(picker, []);
  assert.equal(panel._payload().actions[0].turn_on.entity_id, undefined);
  assert.equal(picker.attributes["aria-invalid"], "true");
});

test("native switches use value-changed rather than a stale bubbling change", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  const input = fieldInput(panel, "Enabled");
  assert.deepEqual(plain(input.selector), { boolean: {} });
  change(input, false);
  input.listeners.change?.({ target: input });
  assert.equal(panel._draft.enabled, false);
  assert.ok(panel._dirty());
});

test("clean selection needs no confirmation; dirty selection, tabs, new and refresh can be cancelled", async () => {
  const { panel, window, calls } = await setup();
  let confirmations = 0;
  window.confirm = () => { confirmations++; return false; };
  await panel._selectRoutine("motion");
  await panel._selectRoutine("motion");
  assert.equal(confirmations, 0);
  change(fieldInput(panel, "Name"), "Unsaved");
  assert.equal(panel._editStatus.textContent, "Unsaved changes");
  await panel._selectRoutine("other");
  await panel._switchView("holidays");
  await panel._newRoutine();
  await descendants(panel.shadowRoot).find(node => node.textContent === "Refresh").listeners.click();
  assert.equal(panel._selected, "motion");
  assert.equal(panel._view, "routines");
  assert.equal(panel._draft.name, "Unsaved");
  assert.equal(confirmations, 4);
  assert.equal(calls.filter(([service]) => service === "list_routines").length, 1);
});

test("undo and redo restore field and structural edits; new edits discard redo", async () => {
  const { panel } = await setup();
  await panel._selectRoutine("motion");
  change(fieldInput(panel, "Name"), "Edited");
  panel._historyStep(-1);
  assert.equal(panel._draft.name, "Motion");
  assert.equal(panel._dirty(), false);
  panel._historyStep(1);
  assert.equal(panel._draft.name, "Edited");
  descendants(panel._editor).find(node => node.textContent === "＋ Add actions").listeners.click();
  assert.equal(panel._draft.actions.length, 2);
  panel._historyStep(-1);
  assert.equal(panel._draft.actions.length, 1);
  change(fieldInput(panel, "Name"), "Different");
  assert.equal(panel._redoButton.disabled, true);
  for (let index = 0; index < 120; index++) change(fieldInput(panel, "Name"), `Edit ${index}`);
  assert.equal(panel._history.length, 100);
});

test("invalid and unapplied section JSON is tracked, survives re-render and never saves stale actions", async () => {
  const { panel, calls } = await setup();
  await panel._selectRoutine("motion");
  const toggles = descendants(panel._editor).filter(node => node.textContent === "Edit as JSON");
  toggles.at(-1).listeners.click();
  let area = descendants(panel._raw.actions).find(node => node.tagName === "textarea");
  area.value = "{bad";
  area.listeners.input();
  assert.equal(area.attributes["aria-invalid"], "true");
  assert.equal(await panel._save(), null);
  assert.ok(!calls.some(([service]) => service === "save_routine"));
  panel._renderEditor();
  area = descendants(panel._raw.actions).find(node => node.tagName === "textarea");
  assert.equal(area.value, "{bad");
  area.value = '[{"delay":2}]';
  area.listeners.input();
  await panel._save();
  assert.deepEqual(plain(calls.find(([service]) => service === "save_routine")[1].routine.actions), [{ delay: 2 }]);
});

test("undo restores invalid holiday JSON and parsed holiday changes", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  descendants(panel._editor).find(node => node.textContent === "Edit as JSON").listeners.click();
  panel._holidayRawArea.value = "{broken";
  panel._holidayRawArea.listeners.input();
  panel._historyStep(-1);
  assert.equal(panel._dirty(), false);
  panel._historyStep(1);
  assert.equal(panel._holidayRawArea.value, "{broken");
  assert.equal(panel._holidayRawArea.attributes["aria-invalid"], "true");
  assert.ok(panel._dirty());
});

test("invalid nested JSON fields block save and retain their text", async () => {
  const { panel, calls } = await setup();
  await panel._selectRoutine("motion");
  panel._draft.trigger = [{ platform: "event", event_type: "qa" }];
  panel._renderEditor();
  let area = fieldInput(panel, "Event data");
  area.value = "{oops";
  area.listeners.input();
  panel._renderEditor();
  area = fieldInput(panel, "Event data");
  assert.equal(area.value, "{oops");
  assert.equal(area.attributes["aria-invalid"], "true");
  assert.equal(await panel._save(), null);
  assert.ok(!calls.some(([service]) => service === "save_routine"));
  area.value = '{"safe":true}';
  area.listeners.input();
  await panel._save();
  assert.deepEqual(plain(calls.find(([service]) => service === "save_routine")[1].routine.trigger[0].event_data), { safe: true });
});

test("inline numeric errors block save, focus the field, then clear on correction", async () => {
  const { panel, calls } = await setup();
  await panel._selectRoutine("motion");
  const input = fieldInput(panel, "Cooldown");
  change(input, 90000);
  assert.equal(input.attributes["aria-invalid"], "true");
  assert.equal(await panel._save(), null);
  assert.equal(input.focused, true);
  assert.ok(!calls.some(([service]) => service === "save_routine"));
  change(input, 30.5);
  assert.equal(input.attributes["aria-invalid"], "false");
  assert.ok(await panel._save());
  assert.equal(panel._dirty(), false);
  assert.equal(panel._msg.attributes.role, "status");
});

test("save is single-flight and locks fields/navigation until the request settles", async () => {
  const { panel, calls } = await setup();
  await panel._selectRoutine("motion");
  const original = panel._hass.callService;
  let release;
  panel._hass.callService = async (...args) => {
    if (args[1] === "save_routine") await new Promise(resolve => { release = resolve; });
    return original(...args);
  };
  const first = panel._save();
  assert.equal(panel._pending, true);
  assert.equal(fieldInput(panel, "Name").disabled, true);
  assert.equal(await panel._save(), null);
  await panel._switchView("holidays");
  assert.equal(panel._view, "routines");
  release();
  await first;
  assert.equal(panel._pending, false);
  assert.equal(fieldInput(panel, "Name").disabled, false);
  assert.equal(calls.filter(([service]) => service === "save_routine").length, 1);
});

test("failed saves preserve undo history and dirty state", async () => {
  const { panel } = await setup();
  await panel._selectRoutine("motion");
  change(fieldInput(panel, "Name"), "Keep me");
  panel._hass.callService = async () => { throw new Error("Save failed"); };
  await panel._save();
  assert.ok(panel._dirty());
  assert.equal(panel._draft.name, "Keep me");
  assert.equal(panel._pending, false);
  panel._historyStep(-1);
  assert.equal(panel._draft.name, "Motion");
});

test("revert confirms only dirty edits and restores the saved definition", async () => {
  const { panel, window } = await setup();
  await panel._selectRoutine("motion");
  change(fieldInput(panel, "Name"), "Edited");
  window.confirm = () => false;
  await panel._revert();
  assert.equal(panel._draft.name, "Edited");
  window.confirm = () => true;
  await panel._revert();
  assert.equal(panel._draft.name, "Motion");
  assert.equal(panel._dirty(), false);
});

test("beforeunload protects dirty drafts without prompting on clean definitions", async () => {
  const { panel } = await setup();
  await panel._selectRoutine("motion");
  let prevented = 0;
  const event = { preventDefault() { prevented++; } };
  panel._beforeUnload(event);
  assert.equal(prevented, 0);
  change(fieldInput(panel, "Name"), "Unsaved");
  panel._beforeUnload(event);
  assert.equal(prevented, 1);
  assert.equal(event.returnValue, "");
});

test("holiday previews display timezone dates, solar offsets and disabled state without saving", async () => {
  const { panel, calls } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  panel._draft.enabled = false;
  panel._draft.active_hours = "sunset-30 to sunrise+15";
  const original = panel._hass.callService;
  panel._hass.callService = async (...args) => args[1] === "preview_holiday" ? { response: { preview: {
    start: "2026-10-31", end: "2026-10-31", days_until: 11, enabled: false, date_active: false, timezone: "Europe/Helsinki",
  } } } : original(...args);
  await panel._loadPreview();
  const text = descendants(panel._previewBox).map(node => node.textContent).join(" ");
  assert.match(text, /October 31, 2026/);
  assert.match(text, /Sunset −30 min → Sunrise \+15 min/);
  assert.match(text, /Disabled/);
  assert.match(text, /In 11 days/);
  assert.match(text, /Europe\/Helsinki/);
  assert.ok(!calls.some(([service]) => service.startsWith("save_")));
});

test("stale holiday preview responses cannot overwrite a newer draft", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  let release;
  panel._hass.callService = () => new Promise(resolve => { release = resolve; });
  const first = panel._loadPreview();
  panel._previewGeneration++;
  panel._previewBox.replaceChildren(new Node("new-preview"));
  release({ response: { preview: { start: "2026-10-31" } } });
  await first;
  assert.equal(panel._previewBox.children[0].tagName, "new-preview");
});

test("renaming an imported holiday without an explicit ID preserves its inferred identity", async () => {
  const { panel, calls } = await setup();
  panel._holidayEntries = [{ ...HOLIDAY_RESPONSE.holidays[0], definition: { name: "Halloween", date: "10-31" } }];
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  assert.equal(fieldInput(panel, "ID").value, "halloween");
  change(fieldInput(panel, "Name"), "Spooky season");
  assert.equal(await panel._save(), "halloween");
  assert.equal(calls.find(([service]) => service === "save_holiday")[1].holiday.id, "halloween");
});

test("preview validation errors attach beside date fields and clear after correction", async () => {
  const { panel } = await setup();
  await panel._switchView("holidays");
  await panel._selectRoutine("halloween");
  panel._hass.callService = async () => { throw new Error("Invalid date rule: day out of range"); };
  await panel._loadPreview();
  assert.equal(fieldInput(panel, "Day").attributes["aria-invalid"], "true");
  panel._hass.callService = async () => ({ response: { preview: { enabled: true, start: "2026-10-31", end: "2026-10-31", days_until: 11, timezone: "UTC" } } });
  await panel._loadPreview();
  assert.equal(fieldInput(panel, "Day").attributes["aria-invalid"], "false");
});

test("themed dialogs wait for native button rendering and resolve cancel/discard/escape safely", async () => {
  const { panel } = await setup({}, { dialogs: true });
  await panel._selectRoutine("motion");
  change(fieldInput(panel, "Name"), "Unsaved");
  const first = panel._switchView("holidays");
  const dialog = panel._dialog;
  await flush();
  assert.equal(dialog.open, true);
  const buttons = dialog.children.filter(node => node.tagName === "ha-button");
  assert.equal(buttons[0].focused, true);
  buttons[0].listeners.click();
  await first;
  assert.equal(panel._view, "routines");
  const second = panel._switchView("holidays");
  panel._dialog.children.filter(node => node.tagName === "ha-button")[1].listeners.click();
  await second;
  assert.equal(panel._view, "holidays");
  const escape = panel._confirm("Delete?", "Delete the holiday?", true);
  panel._dialog.close();
  assert.equal(await escape, false);
});

test("committing nested JSON before opening another section rebuilds header field closures", async () => {
  const { panel, calls } = await setup();
  await panel._selectRoutine("motion");
  panel._draft.trigger = [{ platform: "event", event_type: "qa" }];
  panel._renderEditor();
  const area = fieldInput(panel, "Event data");
  area.value = '{"test":true}';
  area.listeners.input();
  descendants(panel._editor).filter(node => node.textContent === "Edit as JSON").at(-1).listeners.click();
  change(fieldInput(panel, "Name"), "Updated after JSON");
  await panel._save();
  const saved = calls.find(([service]) => service === "save_routine")[1].routine;
  assert.equal(saved.name, "Updated after JSON");
  assert.deepEqual(plain(saved.trigger[0].event_data), { test: true });
});

test("malformed raw list items stay repairable rather than crashing the builder", async () => {
  const { panel } = await setup();
  await panel._selectRoutine("motion");
  panel._draft.trigger = [null];
  panel._draft.actions = [null, JSON.parse('{"__proto__":{}}')];
  assert.doesNotThrow(() => panel._renderEditor());
  assert.ok(descendants(panel._editor).filter(node => node.tagName === "textarea").length >= 2);
});

const SIMULATION = {rgb_colors:[[255,128,0],[128,0,255]],duration:3,frames:[
  {time:0,brightness:0,rgb_color:[255,128,0]},
  {time:1.5,brightness:128,rgb_color:[191,64,128]},
  {time:3,brightness:255,rgb_color:[128,0,255]},
]};

test("overview is the landing page and shows status, calendar and bounded latest activity", async () => {
  const { Panel } = load();
  assert.equal(new Panel()._view,"overview");
  const { panel } = await setup();
  await panel._switchView("overview");
  await flush();
  panel._data.overview={current_holiday:{name:"Halloween"},next_event:{name:"Christmas",start:"2026-12-25",days_until:66},in_window:true,job_count:1,jobs:[{name:"Scare",status:"pending"}],activity:[{name:"Scare",status:"done",run_count:3,timestamp:"2026-10-20"}],override_mode:"auto"};
  panel._renderOverviewStatus();
  const content=descendants(panel._overview).map(n=>n.textContent).join(" ");
  assert.match(content,/Halloween/);assert.match(content,/Christmas/);assert.match(content,/Scare · Queued/);assert.match(content,/3 runs/);
  assert.equal(panel._cols.hidden,true);
});

test("overview controls use real public APIs but reject invalid choices before sending", async () => {
  const {panel,calls}=await setup();
  await panel._switchView("overview");await flush();
  await panel._applyControl("set_master_volume",{volume_level:2});
  await panel._applyControl("set_override",{mode:"force_on",holiday_id:""});
  assert.ok(!calls.some(([name])=>name==="set_master_volume"||name==="set_override"));
  await panel._applyControl("set_override",{mode:"auto"});
  assert.ok(calls.some(([name,data,response])=>name==="set_override"&&data.mode==="auto"&&response===false));
});

test("palette studio supports color changes, order, undo and persistent save via API", async () => {
  const {panel,calls}=await setup();
  await panel._switchView("palettes");await panel._selectRoutine("spooky");
  change(fieldInput(panel,"Color 1"),"#ff0000");
  assert.equal(panel._draft.colors[0],"#ff0000");
  panel._historyStep(-1);assert.equal(panel._draft.colors[0],"orange");
  descendants(panel._editor).find(n=>n.attributes["aria-label"]==="Move color 1 down").listeners.click();
  assert.deepEqual(plain(panel._draft.colors),["purple","orange"]);
  await panel._save();
  assert.deepEqual(plain(calls.find(([name])=>name==="save_palette")[1].palette.colors),["purple","orange"]);
});

test("palette preview uses bounded planner frames and never calls a device service", async () => {
  const {panel,calls}=await setup();await panel._switchView("palettes");await panel._selectRoutine("spooky");
  const original=panel._hass.callService;
  panel._hass.callService=async(...args)=>args[1]==="preview_palette"?{response:SIMULATION}:original(...args);
  await panel._loadPalettePreview();panel._drawSimulation(0.5);
  assert.equal(panel._simulationLight.style.backgroundColor,"rgb(191,64,128)");
  assert.match(panel._simulationCaption.textContent,/50%/);
  assert.match(panel._gradient.style.background,/linear-gradient/);
  assert.ok(!calls.some(([name])=>["fade","run_routine","play_sound","run_sequence"].includes(name)));
});

test("simulation respects reduced motion and cancels its animation on navigation", async () => {
  const {panel,window,frames}=await setup();await panel._switchView("palettes");await panel._selectRoutine("spooky");
  panel._paletteResult=SIMULATION;window.matchMedia=()=>({matches:true});panel._playSimulation();
  assert.equal(frames.size,0);assert.match(panel._message.text,/Reduced motion/);
  window.matchMedia=()=>({matches:false});panel._playSimulation();assert.equal(frames.size,1);
  await panel._switchView("routines");assert.equal(frames.size,0);
});

test("old palette preview responses do not replace a changed draft", async () => {
  const {panel}=await setup();await panel._switchView("palettes");await panel._selectRoutine("spooky");
  let release;panel._hass.callService=()=>new Promise(resolve=>{release=resolve;});
  const pending=panel._loadPalettePreview();panel._previewGeneration++;
  release({response:SIMULATION});await pending;assert.equal(panel._paletteResult,null);
});

test("audio cards search names/tags, show metadata and edit through update_audio", async () => {
  const {panel,calls}=await setup();panel._data.audio=[{...RESPONSE.audio[0],tags:["porch"],duration_s:2.5,content_type:"audio/wav",size_bytes:1024}];
  await panel._switchView("audio");
  assert.match(descendants(panel._list).map(n=>n.textContent).join(" "),/2.5s · audio\/wav/);
  panel._audioSearch="nope";panel._renderList();assert.match(panel._list.children[0].textContent,/No matching/);
  panel._audioSearch="porch";panel._renderList();assert.ok(descendants(panel._list).some(n=>n.tagName==="audio"));
  await panel._selectRoutine("boo");change(fieldInput(panel,"Name"),"Renamed");change(fieldInput(panel,"Default playback"),0.4);await panel._save();
  const update=calls.find(([name])=>name==="update_audio")[1];assert.equal(update.asset_id,"boo");assert.equal(update.name,"Renamed");assert.equal(update.default_volume,0.4);
});

test("browser-only audio uses authenticated fetch, one player and revokes blob URLs on leaving", async () => {
  const {panel,objectURLs,calls}=await setup();await panel._switchView("audio");
  let path;panel._hass.fetchWithAuth=async url=>{path=url;return {ok:true,blob:async()=>new Blob(["audio"])};};
  const first=new Node("audio"),second=new Node("audio");
  await panel._previewAudio({id:"boo"},first);assert.equal(first.paused,false);assert.equal(first.volume,0.25);assert.equal(path,"/api/holiday_controller/audio/boo");
  await panel._previewAudio({id:"other"},second);assert.equal(first.paused,true);assert.equal(objectURLs.revoked.length,1);
  await panel._switchView("routines");assert.equal(second.paused,true);assert.equal(objectURLs.revoked.length,2);
  assert.ok(!calls.some(([name])=>name==="play_sound"));
});

test("audio loading races and failures cannot resurrect playback or expose response data", async () => {
  const {panel,objectURLs}=await setup();await panel._switchView("audio");let release;
  panel._hass.fetchWithAuth=()=>new Promise(resolve=>{release=resolve;});
  const pending=panel._previewAudio({id:"boo"},new Node("audio"));await panel._switchView("routines");
  release({ok:true,blob:async()=>new Blob(["audio"])});await pending;assert.equal(objectURLs.created.length,0);
  await panel._switchView("audio");panel._hass.fetchWithAuth=async()=>{throw new Error("secret-token");};
  await panel._previewAudio({id:"boo"},new Node("audio"));assert.ok(!panel._message.text.includes("secret-token"));
});

test("audio uploads use native staging, retain validation, and report partial batch failures", async () => {
  const {panel,calls}=await setup();await panel._switchView("audio");
  let uploads=0;panel._hass.fetchWithAuth=async(url,options)=>{assert.equal(url,"/api/file_upload");assert.equal(options.method,"POST");uploads++;return {ok:true,json:async()=>({file_id:"staged"})};};
  const file=new File(["wav"],"sound.wav");const invalid=new File(["bad"],"bad.exe");
  await panel._uploadAudio([file,invalid]);assert.equal(uploads,1);assert.ok(calls.some(([name,data])=>name==="upload_audio"&&data.file_id==="staged"));
  assert.match(panel._message.text,/1 file\(s\) uploaded/);assert.match(panel._message.text,/bad.exe/);assert.equal(panel._pending,false);
});

test("palette and audio deletions warn before removing referenced library items", async () => {
  const {panel,calls,window}=await setup();let warning="";window.confirm=message=>{warning=message;return true;};
  await panel._switchView("palettes");await panel._selectRoutine("spooky");await panel._delete();
  assert.match(warning,/references are not rewritten/);assert.ok(calls.some(([name,data])=>name==="delete_palette"&&data.palette_id==="spooky"));
  await panel._switchView("audio");await panel._selectRoutine("boo");await panel._delete();assert.ok(calls.some(([name,data])=>name==="delete_audio"&&data.asset_id==="boo"));
});

test("autoplay restrictions retain the authenticated blob for a manual Play click", async () => {
  const {panel,objectURLs}=await setup();await panel._switchView("audio");
  panel._hass.fetchWithAuth=async()=>({ok:true,blob:async()=>new Blob(["audio"])});
  const audio=new Node("audio");audio.play=async()=>{throw Object.assign(new Error("blocked"),{name:"NotAllowedError"});};
  await panel._previewAudio({id:"boo"},audio);
  assert.equal(objectURLs.created.length,1);assert.equal(objectURLs.revoked.length,0);assert.match(panel._message.text,/Press Play/);
  await panel._switchView("routines");assert.equal(objectURLs.revoked.length,1);
});

test("audio batches are bounded and empty default volumes cannot silently retain old values", async () => {
  const {panel,calls}=await setup();await panel._switchView("audio");
  await panel._uploadAudio(Array.from({length:11},()=>new File(["wav"],"sound.wav")));
  assert.match(panel._message.text,/at most 10/);assert.ok(!calls.some(([name])=>name==="upload_audio"));
  await panel._selectRoutine("boo");change(fieldInput(panel,"Default playback"),"");
  assert.equal(await panel._save(),null);assert.ok(!calls.some(([name])=>name==="update_audio"));
});

test("timeline cards are numbered, summarized, collapsible and deep-duplicated with undo", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._draft.actions=[{delay:2},{fade:{entity_id:"light.porch",duration:3,colors:["red","blue"]}}];panel._renderEditor();
  assert.equal(panel._timelineCards.length,2);
  assert.match(descendants(panel._timelineCards[0].card).map(n=>n.textContent).join(" "),/Step 1 · Delay/);
  assert.equal(panel._timelineCards[0].summary.textContent,"Wait 2s");
  const toggle=descendants(panel._timelineCards[0].card).find(n=>n.attributes["aria-label"]==="Toggle fields for step 1");
  toggle.listeners.click();assert.equal(toggle.attributes["aria-expanded"],"false");
  toggle.listeners.click();assert.equal(toggle.attributes["aria-expanded"],"true");
  panel._duplicateStep(1);assert.equal(panel._draft.actions.length,3);
  panel._draft.actions[2].fade.colors[0]="green";
  assert.equal(panel._draft.actions[1].fade.colors[0],"red");
  panel._edited();panel._historyStep(-1);panel._historyStep(-1);
  assert.equal(panel._draft.actions.length,2);
});

function transfer() {
  const values={};return {setData:(key,value)=>{values[key]=value;},getData:key=>values[key]||""};
}

test("drag/drop uses only a matching local drag and preserves the same ordered actions as buttons", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._draft.actions=[{delay:1},{delay:2},{delay:3}];panel._renderEditor();
  const dataTransfer=transfer();let prevented=0;
  const event={dataTransfer,preventDefault(){prevented++;}};
  panel._startStepDrag(event,0);panel._dropStep(event,2);
  assert.deepEqual(plain(panel._draft.actions),[{delay:2},{delay:3},{delay:1}]);
  assert.equal(prevented,1);
  panel._historyStep(-1);assert.deepEqual(plain(panel._draft.actions),[{delay:1},{delay:2},{delay:3}]);
  panel._startStepDrag(event,0);
  panel._dropStep({dataTransfer:transfer(),preventDefault(){}},2);
  assert.equal(panel._draft.actions[0].delay,1);
  panel._startStepDrag(event,0);panel._draft=panel._clone(panel._draft);panel._dropStep(event,2);
  assert.equal(panel._draft.actions[0].delay,1);
});

test("invalid raw buffers block duplicate/drag without losing JSON or changing the saved draft", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  descendants(panel._editor).filter(n=>n.textContent==="Edit as JSON").at(-1).listeners.click();
  const area=descendants(panel._raw.actions).find(n=>n.tagName==="textarea");area.value="{broken";area.listeners.input();
  panel._duplicateStep(0);assert.equal(panel._draft.actions.length,1);
  let blocked=false;panel._startStepDrag({dataTransfer:transfer(),preventDefault(){blocked=true;}},0);
  assert.equal(blocked,true);assert.equal(panel._buffers.actions,"{broken");
});

test("live refresh updates progress and cooldown without replacing an in-progress editor or its history", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  change(fieldInput(panel,"Name"),"Unsaved name");
  const input=fieldInput(panel,"Name");const history=panel._history.length;
  panel._hass.callService=async()=>({response:{routines:[{...RESPONSE.routines[0],id:"MOTION",action_revision:"v1",cooldown_remaining:12.5,statistics:{run_count:2,last_status:"running"},jobs:[{run_id:"run-one",status:"running",step_index:0,step_kind:"turn_on",total_steps:1,completed_steps:0,step_elapsed:0.3,action_revision:"v1"}]}],overview:{}}});
  await panel._refreshOverview();
  assert.equal(fieldInput(panel,"Name"),input);assert.equal(panel._draft.name,"Unsaved name");assert.equal(panel._history.length,history);
  assert.equal(panel._timelineCards[0].card.attributes["data-running"],"true");
  assert.match(descendants(panel._liveBox).map(n=>n.textContent).join(" "),/13s remaining/);
  assert.match(descendants(panel._liveBox).map(n=>n.textContent).join(" "),/Running step 1\/1/);
});

test("editing/reordering actions or an old run revision suppresses misleading timeline highlights", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._data.routines=[{...RESPONSE.routines[0],action_revision:"current",jobs:[{run_id:"old",status:"running",step_index:0,step_kind:"turn_on",total_steps:1,completed_steps:0,action_revision:"old"}]}];
  panel._renderRoutineLive();assert.equal(panel._timelineCards[0].card.attributes["data-running"],"false");
  assert.match(descendants(panel._liveBox).map(n=>n.textContent).join(" "),/different saved action snapshot/);
  panel._data.routines[0].jobs[0].action_revision="current";
  panel._draft.actions=[{delay:2}];panel._renderEditor();
  assert.equal(panel._timelineCards[0].card.attributes["data-running"],"false");
});

test("queued progress is not running and terminal cancellations are reported without refresh", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._data.routines=[{...RESPONSE.routines[0],jobs:[{status:"pending",queued:true,run_id:"queued",step_index:null,total_steps:1,completed_steps:0}],statistics:{run_count:0,last_status:"cancelled",last_reason:"stop_service"}}];
  panel._renderRoutineLive();
  const content=descendants(panel._liveBox).map(n=>n.textContent).join(" ");
  assert.match(content,/Queued — execution has not started/);assert.match(content,/Latest outcome: Cancelled · stop_service/);
  assert.equal(panel._timelineCards[0].card.attributes["data-running"],"false");
});

test("live refresh is visibility-aware and late responses cannot update a disconnected panel", async () => {
  const {panel,calls,document}=await setup();await panel._selectRoutine("motion");
  document.hidden=true;const before=calls.length;await panel._refreshOverview();assert.equal(calls.length,before);document.hidden=false;
  let resolve;panel._hass.callService=()=>new Promise(done=>{resolve=done;});
  const pending=panel._refreshOverview();panel.disconnectedCallback();resolve({response:{routines:[],overview:{job_count:99}}});await pending;
  assert.equal(panel._data.routines.length,1);assert.equal(panel._liveStopped,true);
});

test("admission feedback reports skipped cooldown rather than claiming a successful execution", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  const original=panel._hass.callService;panel._hass.callService=async(...args)=>args[1]==="request_routine"?{response:{accepted:false,status:"skipped",reason:"cooldown",cooldown_remaining:8.2}}:original(...args);
  await panel._saveAndRun();assert.match(panel._message.text,/Skipped.*cooldown \(9s remaining\)/);assert.match(panel._message.text,/No new run/);
});

test("safe template demo creates an unsaved, trigger-free device-free draft and uses collision-free IDs", async () => {
  const {panel,calls}=await setup();
  panel._data.routines=[...panel._data.routines,{id:"safe_timeline_demo",valid:true}];
  await panel._beginTemplate("demo");panel._createTemplateDraft();
  assert.equal(panel._draft.id,"safe_timeline_demo_2");assert.deepEqual(plain(panel._draft.actions),[{delay:2},{delay:1}]);assert.deepEqual(plain(panel._draft.trigger),[]);
  assert.equal(panel._selected,null);assert.equal(panel._dirty(),true);
  assert.ok(!calls.some(([name])=>name.startsWith("save_")||name==="request_routine"||name==="run_routine"));
});

test("porch and ambience templates require explicit lights and keep automatic triggers off by default", async () => {
  const {panel,calls}=await setup();await panel._beginTemplate("porch");
  panel._createTemplateDraft();assert.equal(panel._draft,null);assert.match(panel._message.text,/highlighted setup/);
  assert.equal(fieldInput(panel,"Target lights").selector.entity.multiple,true);
  change(fieldInput(panel,"Target lights"),["light.porch"]);panel._createTemplateDraft();
  assert.deepEqual(plain(panel._draft.trigger),[]);assert.deepEqual(plain(panel._draft.actions.at(-1)),{turn_off:{entity_id:["light.porch"]}});
  await panel._beginTemplate("christmas");change(fieldInput(panel,"Target lights"),["light.porch"]);change(fieldInput(panel,"Enable automatic"),true);panel._createTemplateDraft();
  assert.deepEqual(plain(panel._draft.trigger),[{platform:"sun",event:"sunset"}]);
  assert.ok(!calls.some(([name])=>name==="save_routine"));
});

test("motion sound template requires a catalog sound and explicit speakers and only opts in to triggers", async () => {
  const {panel}=await setup();await panel._beginTemplate("motion");
  change(fieldInput(panel,"Motion sensor"),"binary_sensor.porch");change(fieldInput(panel,"Sound"),"boo");change(fieldInput(panel,"Explicit speakers"),["media_player.speaker"]);
  change(fieldInput(panel,"Enable automatic"),true);change(fieldInput(panel,"Optional holiday"),"halloween");panel._createTemplateDraft();
  assert.deepEqual(plain(panel._draft.trigger),[{platform:"state",entity_id:"binary_sensor.porch",to:"on"}]);
  assert.deepEqual(plain(panel._draft.condition),[{holiday:"halloween"}]);
  assert.equal(panel._draft.actions[0].play_sound.volume,0.25);assert.equal(panel._draft.cooldown,60);
});

test("template setup and dirty editors are never discarded silently and new saves use atomic create-only", async () => {
  const {panel,calls,window}=await setup();await panel._selectRoutine("motion");change(fieldInput(panel,"Name"),"Keep edits");
  window.confirm=()=>false;await panel._beginTemplate("demo");assert.equal(panel._draft.name,"Keep edits");assert.equal(panel._wizard,null);
  window.confirm=()=>true;await panel._beginTemplate("demo");window.confirm=()=>false;await panel._switchView("audio");assert.equal(panel._view,"routines");assert.equal(panel._wizard.type,"demo");
  panel._createTemplateDraft();await panel._save();const save=calls.find(([name])=>name==="save_routine");assert.equal(save[1].create_only,true);
});

test("new draft IDs cannot silently replace an existing known routine", async () => {
  const {panel,calls}=await setup();await panel._newRoutine();
  change(fieldInput(panel,"Name"),"Motion");change(fieldInput(panel,"ID"),"MOTION");
  assert.equal(await panel._save(),null);assert.match(panel._message.text,/already exists/);assert.ok(!calls.some(([name])=>name==="save_routine"));
});

test("saving reveals a collapsed step with invalid required fields", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  change(fieldInput(panel,"Lights"),[]);
  panel._timelineCards[0].collapse.listeners.click();assert.equal(panel._timelineCards[0].body.hidden,true);
  assert.equal(await panel._save(),null);assert.equal(panel._timelineCards[0].body.hidden,false);
  assert.equal(fieldInput(panel,"Lights").focused,true);
});

test("tabs have labelled panels, roving keyboard focus and manual activation", async () => {
  const {panel}=await setup();
  for(const view of Object.keys(panel._tabs)){
    const tab=panel._tabs[view],region=panel._viewPanels[view];
    assert.equal(tab.tagName,"button");assert.equal(tab.attributes["aria-controls"],region.id);
    assert.equal(region.attributes["aria-labelledby"],tab.id);
    assert.equal(region.attributes.role,"tabpanel");assert.equal(region.hidden,view!=="routines");
  }
  let prevented=false;
  panel._tabs.routines.listeners.keydown({key:"ArrowRight",preventDefault(){prevented=true;}});
  assert.equal(prevented,true);assert.equal(panel._tabs.holidays.focused,true);
  assert.equal(panel._tabs.holidays.tabIndex,0);assert.equal(panel._tabs.routines.tabIndex,-1);
  assert.equal(panel._view,"routines");
  panel._tabs.holidays.listeners.keydown({key:"End",preventDefault(){}});assert.equal(panel._tabs.audio.tabIndex,0);
  panel._hass.locale={direction:"rtl"};panel._tabs.audio.listeners.keydown({key:"ArrowRight",preventDefault(){}});
  assert.equal(panel._tabs.palettes.tabIndex,0);
  await panel._tabs.holidays.listeners.click();
  assert.equal(panel._view,"holidays");assert.equal(panel._cols.parentNode,panel._viewPanels.holidays);
  assert.equal(panel._viewPanels.routines.hidden,true);assert.equal(panel._viewPanels.holidays.hidden,false);
});

test("selector helpers carry hints/errors and JSON controls have unique labels", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  const cooldown=panel._fields.find(record=>record.field.key==="cooldown");
  assert.match(cooldown.input.helper,/Minimum interval/);
  panel._fieldError(cooldown,"Enter a finite number.");assert.match(cooldown.input.helper,/Minimum interval.*Enter a finite number/);
  panel._fieldError(cooldown,"");assert.equal(cooldown.input.helper,cooldown.field.hint);
  const ids=panel._fields.map(record=>record.input.id);assert.equal(new Set(ids).size,ids.length);assert.ok(ids.every(id=>id.startsWith(panel._uid)));
  const toggle=descendants(panel._editor).filter(n=>n.textContent==="Edit as JSON").at(-1);
  toggle.listeners.click();const area=descendants(panel._raw.actions).find(n=>n.tagName==="textarea");
  assert.equal(area.attributes["aria-label"],"actions JSON");assert.equal(area._focusKey,"json:actions");
  assert.equal(toggle.attributes["aria-controls"],area.id);assert.equal(area.focused,true);
});

test("timeline mutations restore step focus without stealing later user focus", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._draft.actions=[{delay:1},{delay:2}];panel._renderEditor();await flush();
  panel._move("actions",0,1);await flush();assert.equal(panel._timelineCards[1].heading.focused,true);
  panel._duplicateStep(1);await flush();assert.equal(panel._timelineCards[2].heading.focused,true);
  panel._timelineCards[0].heading.focused=false;panel._focusGeneration=99;let active="before";panel._deepActiveElement=()=>active;
  const pending=panel._restoreEditorFocus({type:"step",index:0},99,"before");active="after";await pending;
  assert.equal(panel._timelineCards[0].heading.focused,false);
});

test("focus capture uses shadow ancestry and stable field keys", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  const original=fieldInput(panel,"Name");const input={parentNode:{host:original},selectionStart:2,selectionEnd:3};
  panel._deepActiveElement=()=>input;
  const intent=panel._captureEditorFocus();assert.equal(intent.key,"field:Name");assert.equal(intent.start,2);
  panel._renderEditor();await flush();assert.equal(fieldInput(panel,"Name").focused,true);
});

test("live announcements describe transitions, not elapsed/cooldown polls", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  const routine=panel._clone(panel._data.routines[0]);panel._data.routines=[routine];routine.jobs=[{run_id:"new",status:"running",step_index:0,step_kind:"turn_on",total_steps:1,completed_steps:0,step_elapsed:1}];
  panel._renderRoutineLive();assert.match(panel._announcer.textContent,/Running step 1 of 1/);
  let announcements=0;const announce=panel._announce.bind(panel);panel._announce=text=>{announcements++;announce(text);};
  routine.jobs[0].step_elapsed=5;routine.cooldown_remaining=8;panel._renderRoutineLive();assert.equal(announcements,0);
  routine.jobs=[];routine.statistics={last_status:"done",last_finished_run_id:"new"};panel._renderRoutineLive();
  assert.equal(announcements,1);assert.match(panel._announcer.textContent,/Latest outcome: completed/);
});

test("swatches have text equivalents and animation pauses on focus or motion/visibility changes", async () => {
  const {panel,window,document}=await setup();let motionListener,removed=false,visibility;
  window.matchMedia=()=>({matches:false,addEventListener(_name,callback){motionListener=callback;},removeEventListener(){removed=true;}});
  document.addEventListener=(_name,callback)=>{visibility=callback;};document.removeEventListener=()=>{};
  panel.connectedCallback();await panel._switchView("palettes");await panel._selectRoutine("spooky");
  assert.match(descendants(panel._swatches([[255,0,0]])).map(n=>n.textContent).join(" "),/#ff0000/);
  assert.equal(panel._scrubber._focusKey,"simulation-progress");
  panel._animationFrame=42;motionListener({matches:true});assert.equal(panel._animationFrame,undefined);assert.match(panel._announcer.textContent,/reduced motion/);
  panel._animationFrame=43;document.hidden=true;visibility();assert.equal(panel._animationFrame,undefined);
  panel.disconnectedCallback();assert.equal(removed,true);
});

test("panel styles retain container reflow, readable targets and motion/forced-color fallbacks", async () => {
  const {panel}=await setup();const css=panel.shadowRoot.children.find(node=>node.tagName==="style").textContent;
  assert.match(css,/@container holiday-panel \(max-width:820px\)/);
  assert.match(css,/minmax\(0, 1fr\)/);assert.match(css,/min-height:44px/);assert.match(css,/min-width:44px/);
  assert.match(css,/prefers-reduced-motion:reduce/);assert.match(css,/forced-colors:active/);
});

test("guided zero delays remain visible and can be saved without editing the action", async () => {
  const {panel,calls}=await setup();await panel._selectRoutine("motion");
  panel._draft.actions=[{delay:0}];panel._renderEditor();panel._resetHistory(true);
  assert.equal(fieldInput(panel,"Seconds").value,0);assert.equal(panel._dirty(),false);
  await panel._save();assert.deepEqual(plain(calls.find(([name])=>name==="save_routine")[1].routine.actions),[{delay:0}]);
});

test("action aliases display effective values without dirtying or rewriting untouched JSON", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  const actions=[{turn_on:{targets:["light.porch"],extra:{preserve:true}}},{play_sound:{players:["media_player.speaker"],sound:"boo",await_playback:true}}];
  panel._draft.actions=panel._clone(actions);panel._resetHistory(true);panel._renderEditor();
  assert.deepEqual(plain(fieldInput(panel,"Lights").value),["light.porch"]);
  assert.deepEqual(plain(fieldInput(panel,"Players").value),["media_player.speaker"]);
  assert.equal(fieldInput(panel,"Audio asset").value,"boo");assert.equal(fieldInput(panel,"Wait for playback").value,true);
  assert.equal(panel._dirty(),false);assert.deepEqual(plain(panel._payload().actions),actions);
  change(fieldInput(panel,"Lights"),["light.other"]);
  assert.equal(panel._draft.actions[0].turn_on.entity_id,"light.other");assert.equal(panel._draft.actions[0].turn_on.targets,undefined);
  assert.equal(panel._draft.actions[0].turn_on.extra.preserve,true);
  panel._historyStep(-1);assert.deepEqual(plain(panel._draft.actions),actions);
});

test("RGB action stops use lossless JSON buffers through field edits and duplication", async () => {
  const {panel}=await setup();await panel._selectRoutine("motion");
  panel._draft.actions=[{fade:{entity_id:"light.porch",colors:[[255,0,0],[0,0,255]],duration:1}}];panel._resetHistory(true);panel._renderEditor();
  const area=fieldInput(panel,"Colors (JSON)");assert.equal(area.tagName,"textarea");
  assert.deepEqual(JSON.parse(area.value),[[255,0,0],[0,0,255]]);
  area.value='[[1,2,3],"red"]';area.listeners.input();
  assert.deepEqual(plain(panel._payload().actions[0].fade.colors),[[1,2,3],"red"]);
  panel._duplicateStep(0);assert.deepEqual(plain(panel._draft.actions[1].fade.colors),[[1,2,3],"red"]);
});
