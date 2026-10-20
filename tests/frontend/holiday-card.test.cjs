/* Node built-in tests with a minimal DOM; real shadow DOM is also checked live in HA. */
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
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this.attributes[name] = value; }
  focus() { this.focused = true; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  dispatchEvent(event) { this.lastEvent = event; return this.listeners[event.type]?.(event); }
  attachShadow() { return this.shadowRoot = new Node("shadow-root"); }
  getElementById(id) {
    for (const child of this.children) {
      if (child.id === id) return child;
      const found = child.getElementById(id);
      if (found) return found;
    }
    return null;
  }
}

function load() {
  const registry = new Map();
  const context = vm.createContext({
    HTMLElement: Node,
    document: { createElement: tag => registry.has(tag) ? new (registry.get(tag))() : new Node(tag) },
    customElements: { get: name => registry.get(name), define: (name, ctor) => registry.set(name, ctor) },
    window: {},
    CustomEvent: class { constructor(type, data) { Object.assign(this, { type }, data); } },
  });
  const source = fs.readFileSync(path.join(__dirname, "../../custom_components/holiday_controller/panel/holiday-card.js"), "utf8");
  vm.runInContext(source, context);
  return { Card: registry.get("holiday-card"), Editor: registry.get("holiday-card-editor"), context };
}

function state(attrs = {}) {
  return { state: "Halloween", attributes: {
    domain: "holiday_controller", name: "Halloween", active: true, in_window: true,
    override_mode: "auto", master_volume: .8, holiday_id: "halloween",
    holidays: [{ id: "halloween", name: "Halloween" }],
    routines: [{ id: "scare", name: "Porch scare", busy: false }], ...attrs,
  } };
}

function setup(attrs = {}) {
  const { Card } = load();
  const calls = [];
  const card = new Card();
  card.setConfig({ title: "Holidays" });
  card.hass = { states: { "sensor.renamed_holiday": state(attrs) }, callService: async (...args) => calls.push(args) };
  return { card, calls };
}

test("registers a discoverable card and visual editor", () => {
  const { Card, Editor, context } = load();
  assert.equal(context.window.customCards[0].type, "holiday-card");
  assert.ok(Card.getConfigElement() instanceof Editor);
  assert.equal(Card.getStubConfig({ states: { "sensor.custom": state() } }).entity, "sensor.custom");
  assert.equal(new Card().getCardSize(), 5);
  assert.equal(new Card().getGridOptions().rows, "auto");
});

test("renders state, window and renamed-entity autodiscovery", () => {
  const { card } = setup();
  assert.equal(card._status.textContent, "Halloween");
  assert.ok(card._detail.textContent.includes("Window open"));
  assert.equal(card._volume.value, "80");
  assert.equal(card._holiday.value, "halloween");
});

test("renders upcoming countdown and no-routine state", () => {
  const { card } = setup({ active: false, days_until: 2, routines: [] });
  assert.equal(card._status.textContent, "Upcoming: Halloween");
  assert.ok(card._detail.textContent.includes("In 2 days"));
  assert.equal(card._routines.children[0].textContent, "No routines configured.");
});

test("routine buttons retain identity and focus across busy and pending updates", async () => {
  const {card}=setup();const original=card._routines.children[0];
  card.shadowRoot.activeElement=original;
  card.hass={...card._hass,states:{"sensor.renamed_holiday":state({routines:[{id:"scare",name:"Porch scare",busy:true}]})}};
  assert.equal(card._routines.children[0],original);assert.match(original.textContent,/running/);
  await original.listeners.click();assert.equal(card._routines.children[0],original);
  assert.match(card._feedback.textContent,/Conditions, cooldown/);
});

test("override and routine groups have names and volume has a spoken percentage", () => {
  const {card}=setup();
  assert.equal(card._routines.attributes.role,"group");assert.match(card._routines.attributes["aria-label"],/real devices/);
  assert.equal(card._volume.attributes["aria-valuetext"],"80 percent");
  card._volume.value="42";card._volume.listeners.input();assert.equal(card._volume.attributes["aria-valuetext"],"42 percent");
  assert.equal(card._error.hidden,true);
});

test("unchanged status is not repeatedly written to its live region", () => {
  const {card}=setup();let writes=0;let text=card._status.textContent;
  Object.defineProperty(card._status,"textContent",{get:()=>text,set:value=>{writes++;text=value;}});
  card._render();card._render();assert.equal(writes,0);
  card.hass={...card._hass,states:{"sensor.renamed_holiday":state({override_mode:"force_off"})}};
  assert.equal(writes,1);assert.match(text,/Forced off/);
});

test("card layout responds to the card container rather than the browser viewport", () => {
  const {card}=setup();const css=card.shadowRoot.children[0].textContent;
  assert.match(css,/container:holiday-card \/ inline-size/);assert.match(css,/@container holiday-card \(max-width:360px\)/);
  assert.match(css,/min-height:44px/);assert.match(css,/prefers-reduced-motion:reduce/);
});

test("calls public APIs without bypassing routine conditions", async () => {
  const { card, calls } = setup();
  await card._modes.force_on.listeners.click();
  await card._routines.children[0].listeners.click();
  card._volume.value = "25";
  await card._volume.listeners.change();
  await card._stop.listeners.click();
  const json = JSON.parse(JSON.stringify(calls));
  assert.deepEqual(json, [
    ["holiday_controller", "set_override", { mode: "force_on", holiday_id: "halloween" }],
    ["holiday_controller", "run_routine", { routine_id: "scare" }],
    ["holiday_controller", "set_master_volume", { volume_level: .25 }],
    ["holiday_controller", "stop", {}],
  ]);
});

test("forced-off and unavailable states disable runs", () => {
  const { card } = setup({ override_mode: "force_off" });
  assert.equal(card._routines.children[0].disabled, true);
  assert.ok(card._status.textContent.includes("Forced off"));
  card.hass = { states: {} };
  assert.equal(card._modes.auto.disabled, true);
  assert.equal(card._volume.disabled, true);
  assert.ok(card._status.textContent.includes("unavailable"));
});

test("busy state is visible without locking out retriggers", () => {
  const { card } = setup({ routines: [{ id: "scare", name: "Show", busy: true }] });
  assert.equal(card._routines.children[0].textContent, "Show — running");
  assert.equal(card._routines.children[0].disabled, false);
});

test("errors use text, pending calls cannot be double submitted", async () => {
  const { card, calls } = setup();
  let release;
  card._hass.callService = async () => {
    calls.push("called");
    await new Promise(resolve => { release = resolve; });
    throw new Error("<img src=x onerror=alert(1)>");
  };
  const pending = card._call("stop", {});
  await card._call("stop", {});
  assert.equal(calls.length, 1);
  assert.equal(card._stop.disabled, true);
  release();
  await pending;
  assert.equal(card._error.textContent, "<img src=x onerror=alert(1)>");
  assert.equal(card._stop.disabled, false);
});

test("holiday and routine names are never inserted as HTML", () => {
  const name = '<img src="x" onerror="alert(1)">';
  const { card } = setup({ name, holidays: [{ id: "x", name }], routines: [{ id: "r", name }] });
  assert.equal(card._status.textContent, name);
  assert.equal(card._holiday.children[0].textContent, name);
  assert.equal(card._routines.children[0].textContent, name);
});

test("visual editor emits config-changed and retains type", () => {
  const { Editor } = load();
  const editor = new Editor();
  editor.setConfig({ type: "custom:holiday-card", entity: "sensor.example" });
  const input = editor.shadowRoot.getElementById("title");
  input.value = "New title";
  input.listeners.change();
  assert.equal(editor.lastEvent.type, "config-changed");
  assert.equal(editor.lastEvent.detail.config.type, "custom:holiday-card");
  assert.equal(editor.lastEvent.detail.config.title, "New title");
});

test("invalid config is rejected", () => {
  const { Card } = load();
  assert.throws(() => new Card().setConfig({ entity: 123 }), /entity/);
});
