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
