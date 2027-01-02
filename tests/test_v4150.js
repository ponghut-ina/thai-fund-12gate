// v4.15.0: start-page example card — picked by size, filled from the data, never written as markup
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
const els = {};
const mk = id => ({ id, value: "", innerHTML: "", textContent: "", className: "", dataset: {}, style: {},
  classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, setAttribute() {}, addEventListener() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } });
const sandbox = { console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl, encodeURIComponent, decodeURIComponent,
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame: () => 0, cancelAnimationFrame() {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, activeElement: null, body: mk("body") },
  window: { addEventListener() {} }, navigator: {}, performance: { now: () => 0 } };
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(js, sandbox);
const api = sandbox.window.__TF12G_TEST__;

api.state.universe = { funds: [] };
assert.strictEqual(api.renderStartExample(), null);
assert(els.exName.textContent.includes("ยังโหลดข้อมูลไม่ได้"), "says so when there is no data");

const f = o => ({ overlap_profile: "SP500", verdict: "PASS", quality_score: 80, data_confidence_pct: 100, aum_thb_m: 100, all_in_cost_pct: 0.5, max_dd_5y_pct: -20, gates: [{ gate: 1, status: "PASS" }], ...o });
api.state.universe = { funds: [f({ code: "SMALL-BEST", quality_score: 99 }), f({ code: "BIG <b>", verdict: "CAUTION", quality_score: 41, aum_thb_m: 900, all_in_cost_pct: 1.1 }), f({ code: "HF", verdict: "HARD_FAIL", aum_thb_m: 9999 })] };
assert.strictEqual(api.renderStartExample().code, "BIG <b>", "largest fund, not the best score; failed funds are left out");
assert.strictEqual(els.exCode.textContent, "BIG <b>");
assert.strictEqual(els.exVerdict.textContent, "มีจุดต้องดู");
assert.strictEqual(els.exCost.textContent, "110 บาท");
assert(els.exLink.href.endsWith("#easy/fund/BIG%20%3Cb%3E"));
assert(els.exNote.textContent.includes("ไม่ใช่กองแนะนำ"));
for (const x of ["js", "css"]) assert(html.includes(`./assets/atropos-2.0.2.min.${x}`) && fs.existsSync(path.join(ROOT, "assets", `atropos-2.0.2.min.${x}`)));
console.log("test_v4150.js OK");
