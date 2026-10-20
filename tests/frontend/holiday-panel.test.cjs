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
}

function load() {
  const registry = new Map();
  const context = vm.createContext({
    HTMLElement: Node,
    document: { createElement: tag => new Node(tag) },
    customElements: {
      get: name => registry.get(name),
      define: (name, ctor) => registry.set(name, ctor),
    },
    window: { confirm: () => true },
  });
  const source = fs.readFileSync(
    path.join(__dirname, "../../custom_components/holiday_controller/panel/holiday-panel.js"),
    "utf8",
  );
  vm.runInContext(source, context);
  return { Panel: registry.get("holiday-panel") };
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

async function setup(overrides = {}) {
  const { Panel } = load();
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
  return { panel, calls };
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
  panel._list.children[0].listeners.click();
  assert.equal(panel._draft.id, "motion");
  assert.equal(panel._draft.trigger[0].platform, "state");
  // editor renders the three sections plus the toolbar
  assert.ok(panel._editor.children.length >= 4);
});

test("new routines get a slugged id and blank sections", async () => {
  const { panel } = await setup();
  panel._newRoutine();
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
  panel._switchView("holidays");
  assert.equal(panel._tabs.holidays.attributes["aria-selected"], "true");
  assert.equal(panel._newBtn.textContent, "＋ New holiday");
  panel._list.children[0].listeners.click();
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
  panel._switchView("holidays");
  for (const type of ["fixed", "nth_weekday", "span", "relative"]) {
    panel._newHoliday();
    const name = fieldInput(panel, "Name");
    name.value = "New holiday";
    name.listeners.change();
    const selector = fieldInput(panel, "Rule type");
    selector.value = type;
    selector.listeners.change();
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
  panel._switchView("holidays");
  panel._newHoliday();
  panel._draft.name = "Colors";
  let input = fieldInput(panel, "Palette mode");
  input.value = "colors";
  input.listeners.change();
  assert.equal(fieldInput(panel, "Palette mode").value, "colors");
  input = fieldInput(panel, "Colors");
  input.value = "orange, purple";
  input.listeners.change();
  input = fieldInput(panel, "Enabled");
  input.checked = false;
  input.listeners.change();
  await panel._save();
  const saved = calls.find(([service]) => service === "save_holiday")[1].holiday;
  assert.deepEqual(plain(saved.palette), ["orange", "purple"]);
  assert.equal(saved.enabled, false);
});

test("holiday raw JSON is saved directly and malformed JSON blocks save", async () => {
  const { panel, calls } = await setup();
  panel._switchView("holidays");
  panel._newHoliday();
  descendants(panel._editor).find(node => node.textContent === "Edit as JSON").listeners.click();
  panel._holidayRawArea.value = JSON.stringify({ name: "Raw holiday", date: "12-25", metadata: { test: true } });
  assert.equal(await panel._save(), "raw_holiday");
  assert.deepEqual(plain(calls.find(([service]) => service === "save_holiday")[1].holiday.metadata), { test: true });
  panel._newHoliday();
  descendants(panel._editor).find(node => node.textContent === "Edit as JSON").listeners.click();
  panel._holidayRawArea.value = "{broken";
  const count = calls.length;
  assert.equal(await panel._save(), null);
  assert.equal(calls.length, count);
  assert.ok(panel._msg.className.includes("error"));
});

test("existing holiday IDs are stable and deletion uses holiday service", async () => {
  const { panel, calls } = await setup();
  panel._switchView("holidays");
  panel._selectRoutine("halloween");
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
  panel._switchView("holidays");
  panel._newHoliday();
  panel._switchView("routines");
  assert.equal(panel._draft, null);
  assert.equal(panel._newBtn.textContent, "＋ New routine");
  assert.equal(panel._list.children[0].textContent, "Motion");
});

test("holiday name markup and disabled status are rendered as text", async () => {
  const { panel } = await setup();
  panel._holidayEntries = [{ id: "x", name: "<img src=x onerror=alert(1)>", valid: true, enabled: false }];
  panel._switchView("holidays");
  const button = panel._list.children[0];
  assert.equal(button.textContent, "<img src=x onerror=alert(1)> — disabled");
  assert.equal(button.children.length, 0);
});

test("refresh fetches holidays again without losing the selected holiday", async () => {
  const { panel, calls } = await setup();
  panel._switchView("holidays");
  panel._selectRoutine("halloween");
  panel._draft.name = "Unsaved name";
  const button = descendants(panel.shadowRoot).find(node => node.textContent === "Refresh");
  button.listeners.click();
  await flush();
  assert.equal(panel._selected, "halloween");
  assert.equal(panel._draft.name, "Halloween");
  assert.equal(calls.filter(([service]) => service === "list_holidays").length, 2);
});

test("holiday service rejection preserves draft and shows the error safely", async () => {
  const { panel } = await setup();
  panel._switchView("holidays");
  panel._newHoliday();
  panel._draft.name = "Bad window";
  panel._draft.active_hours = "sunset-22:00";
  panel._hass.callService = async () => { throw new Error("Invalid holiday window"); };
  assert.equal(await panel._save(), null);
  assert.equal(panel._draft.active_hours, "sunset-22:00");
  assert.equal(panel._msg.textContent, "Invalid holiday window");
});

test("solar holiday controls build presets, offsets and mixed clock endpoints", async () => {
  const { panel, calls } = await setup();
  panel._switchView("holidays");
  panel._newHoliday();
  panel._draft.name = "Night";
  let input = fieldInput(panel, "Window preset");
  input.value = "dark";
  input.listeners.change();
  assert.equal(panel._draft.active_hours, "dark");
  input = fieldInput(panel, "Start offset");
  input.value = "-30";
  input.listeners.change();
  input = fieldInput(panel, "End offset");
  input.value = "15";
  input.listeners.change();
  assert.equal(panel._draft.active_hours, "sunset-30 to sunrise+15");
  await panel._save();
  assert.equal(calls.find(([service]) => service === "save_holiday")[1].holiday.active_hours, "sunset-30 to sunrise+15");
  panel._newHoliday();
  input = fieldInput(panel, "Window preset");
  input.value = "dusk";
  input.listeners.change();
  assert.equal(fieldInput(panel, "End type").value, "dusk");
  input = fieldInput(panel, "End type");
  input.value = "clock";
  input.listeners.change();
  input = fieldInput(panel, "End time");
  input.value = "23:00";
  input.listeners.change();
  assert.equal(panel._draft.active_hours, "sunset to 23:00");
});

test("solar mappings round-trip and clearing the window keeps weekdays", async () => {
  const { panel } = await setup();
  panel._switchView("holidays");
  panel._draft = panel._holidayDefinition({ name: "X", date: "10-31", active_window: { start: "sunset-00:30:15", end: "sunrise+15" }, weekdays: ["fri"] });
  panel._renderEditor();
  assert.equal(panel._draft.active_hours, "sunset-00:30:15 to sunrise+15");
  assert.equal(Number(fieldInput(panel, "Start offset").value), -30.25);
  let input = fieldInput(panel, "Window preset");
  input.value = "all_day";
  input.listeners.change();
  assert.equal(panel._draft.active_hours, undefined);
  assert.deepEqual(plain(panel._draft.weekdays), ["fri"]);
});

test("routine cooldown field defaults to zero and saves fractional seconds", async () => {
  const { panel, calls } = await setup();
  panel._selectRoutine("motion");
  let input = fieldInput(panel, "Cooldown (seconds)");
  assert.equal(input.value, "0");
  assert.equal(input.min, "0");
  assert.equal(input.max, "86400");
  input.value = "30.5";
  input.listeners.change();
  await panel._save();
  const saved = calls.find(([service]) => service === "save_routine")[1].routine;
  assert.equal(saved.cooldown, 30.5);
  panel._newRoutine();
  input = fieldInput(panel, "Cooldown (seconds)");
  input.value = "";
  input.listeners.change();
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
