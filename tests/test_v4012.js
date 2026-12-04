const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert(scripts.length >= 1, "No inline <script> found in index.html");
const jsCode = scripts[scripts.length - 1][1];

const dummyEl = () => ({
  value: "",
  checked: false,
  innerHTML: "",
  textContent: "",
  className: "",
  classList: { add() {}, remove() {}, toggle() {} },
  addEventListener() {},
  scrollIntoView() {},
  getContext() { return null; }
});

const sandbox = {
  console,
  Math,
  Date,
  Number,
  String,
  Array,
  Object,
  Set,
  Map,
  JSON,
  Promise,
  setTimeout: () => 0,
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  localStorage: { getItem: () => null, setItem: () => {} },
  document: {
    getElementById: () => dummyEl(),
    querySelector: () => dummyEl(),
    querySelectorAll: () => [],
    addEventListener: () => {}
  },
  window: { addEventListener: () => {} },
  navigator: {},
  performance: { now: () => 0 }
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(jsCode, sandbox);

const api = sandbox.window.__TF12G_TEST__;
const plain = v => JSON.parse(JSON.stringify(v));   // sandbox arrays come from another realm
assert(api, "window.__TF12G_TEST__ not exported");

const universe = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "universe.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));

api.state.universe = { ...universe, funds: universe.funds.map(api.scoreFundClient) };
api.state.overlapModel = rules.overlap_model;
Object.assign(api.E_CLASS_CAPS_BY_AMC, rules.gates_v2_8.e_class_caps_thb || {});

// v4.0.12 — ALERT follows the portfolio in this browser, not the repo owner's config/portfolio.json
const raw = [
  { id: "1", type: "WATCH", code: "OWNER-A", title: "[HARD-FAIL] OWNER-A", detail: "" },
  { id: "2", type: "SCORE_UP", code: "OWNER-A", title: "คะแนนคุณภาพเปลี่ยน (กองในพอร์ต): OWNER-A", detail: "" },
  { id: "3", type: "RADAR_INFO", code: "VISITOR-B", title: "[เปลี่ยน MASTER] VISITOR-B", detail: "" },
  { id: "4", type: "WATCH", code: "OLD-C", title: "แจ้งเตือนขนาดกองทุน (AUM): OLD-C", detail: "" },
  { id: "5", type: "WATCH", code: "OWNER-A", title: "[HARD-FAIL] AUM ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต.: OWNER-A", detail: "" },
  { id: "6", type: "NEW_FUND", code: "NEW-D", title: "พบกองใหม่", detail: "" },
  { id: "7", type: "SYSTEM_SYNC", title: "sync", detail: "" }
];
const byId = list => Object.fromEntries(list.map(e => [e.id, e]));
const visitor = byId(api.changelogForHoldings(raw, [{ code: "VISITOR-B" }]));
assert.strictEqual(visitor["1"].type, "RADAR_INFO"); assert.strictEqual(visitor["1"].title, "ไม่ผ่านด่านโครงสร้าง: OWNER-A");
assert.strictEqual(visitor["2"].type, "RADAR_INFO"); assert(!visitor["2"].title.includes("กองในพอร์ต"));
assert.strictEqual(visitor["3"].type, "WATCH");                       // the visitor holds it -> alert
assert.strictEqual(visitor["4"].type, "RADAR_INFO");                  // legacy AUM alert for a fund nobody holds
assert.strictEqual(visitor["5"].title, "AUM ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต.: OWNER-A");
assert.strictEqual(visitor["6"].type, "NEW_FUND"); assert.strictEqual(visitor["7"].type, "SYSTEM_SYNC");
const owner = byId(api.changelogForHoldings(raw, [{ code: "OWNER-A" }]));
assert.strictEqual(owner["1"].type, "WATCH"); assert.strictEqual(owner["2"].type, "SCORE_UP"); assert.strictEqual(owner["3"].type, "RADAR_INFO");
const empty = api.changelogForHoldings(raw, []);
assert(!empty.some(e => e.type === "WATCH"), "empty portfolio -> no ALERT at all");
console.log("v4.0.12 tests passed");
