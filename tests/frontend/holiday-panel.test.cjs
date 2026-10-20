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
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  replaceChild(newChild, oldChild) {
    const index = this.children.indexOf(oldChild);
    if (index >= 0) this.children[index] = newChild;
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  attachShadow() { return this.shadowRoot = new Node("shadow-root"); }
  querySelectorAll(selector) { return descendants(this).slice(1).filter(node => selector.split(",").map(s => s.trim()).includes(node.tagName)); }
  focus() { this.focused = true; }
}

function load({ dialogs = false } = {}) {
  const registry = new Map();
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
    window: { confirm: () => true },
    setTimeout: () => 1,
    clearTimeout: () => {},
  });
  const source = fs.readFileSync(
    path.join(__dirname, "../../custom_components/holiday_controller/panel/holiday-panel.js"),
    "utf8",
  );
  vm.runInContext(source, context);
  return { Panel: registry.get("holiday-panel"), window: context.window };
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
  const { Panel, window } = load(options);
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
      if (service === "save_holiday") return { response: { holiday: data.holiday } };
      if (service === "delete_holiday") return { response: { deleted: data.holiday_id } };
      if (service === "save_routine") return { response: { routine: data.routine } };
      if (service === "delete_routine") return { response: { deleted: data.routine_id } };
      return { response: {} };
    },
    ...overrides,
  };
  panel.hass = hass;
  await flush();
  return { panel, calls, window };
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

test("save & run also triggers run_routine", async () => {
  const { panel, calls } = await setup();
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
  const run = calls.find(([service]) => service === "run_routine");
  assert.ok(run);
  // run_routine does not support a response, so it must be requested without one.
  assert.equal(run[2], false);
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
  assert.ok(summary.textContent.includes("Refresh to update"));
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
  panel._draft.actions = [null];
  assert.doesNotThrow(() => panel._renderEditor());
  assert.ok(descendants(panel._editor).filter(node => node.tagName === "textarea").length >= 2);
});
