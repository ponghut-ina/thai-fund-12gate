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

// v4.0.11 — category rank, changelog migration, X-Ray on the same months
const funds = api.state.universe.funds;
api.computeCategoryRanks(funds);
const ranked = funds.filter(f => f.cat_rank);
assert(ranked.length > 100, "category ranks computed");
ranked.forEach(f => {
  assert(["PASS", "CAUTION"].includes(f.verdict), `${f.code}: only rankable verdicts get a rank`);
  assert(f.cat_rank >= 1 && f.cat_rank <= f.cat_rank_n && f.cat_top_pct >= 1 && f.cat_top_pct <= 100);
});
funds.filter(f => ["INCOMPLETE", "HARD_FAIL"].includes(f.verdict)).forEach(f => assert(!f.cat_rank, `${f.code} must not be ranked`));
const groups = {};
ranked.forEach(f => (groups[f.cat_rank_label] = groups[f.cat_rank_label] || []).push(f));
Object.entries(groups).forEach(([label, list]) => {
  const top = list.find(f => f.cat_rank === 1);
  assert(top && list.every(f => f.quality_score <= top.quality_score), `${label}: #1 has the highest quality`);
});
assert(Object.keys(groups).some(l => l.includes("RMF") && l.includes("ตราสารหนี้")), "RMF split by asset type");
console.log(`  ranks: ${ranked.length} funds in ${Object.keys(groups).length} groups`);

const mine = new Set(["MINE"]);
const m1 = api.migrateChangelogEntry({ type: "WATCH", code: "RADAR", title: "[HARD-FAIL] ตรวจพบการเปลี่ยน Master Fund: RADAR" }, mine);
assert.strictEqual(m1.type, "RADAR_INFO"); assert.strictEqual(m1.title, "[เปลี่ยน MASTER] RADAR");
const m2 = api.migrateChangelogEntry({ type: "WATCH", code: "MINE", title: "[HARD-FAIL] ตรวจพบการเปลี่ยน Master Fund: MINE" }, mine);
assert.strictEqual(m2.type, "WATCH");
const m3 = api.migrateChangelogEntry({ type: "WATCH", code: "RADAR", title: "คะแนนคุณภาพเปลี่ยน: RADAR" }, mine);
assert.strictEqual(m3.type, "RADAR_INFO");

// X-Ray alignment: fund B only has the last 12 of 24 months -> aligned runs must use the same 12 months
const months = Array.from({ length: 24 }, (_, i) => `20${24 + Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, "0")}`);
const ret = k => months.map((_, i) => Math.round(1000 * Math.sin(i * k)) / 100);
const qm = { risk_free_rate_pct: 2, months, funds: {
  "A|A": { code: "A", n_months: 24, m_ret: ret(1.1) },
  "C|C": { code: "C", n_months: 24, m_ret: ret(0.7) },
  "B|B": { code: "B", n_months: 12, m_ret: ret(0.5).map((x, i) => (i < 12 ? null : x)) } } };
const bundle1 = [{ code: "A", uid: "A|A", weight: 70 }, { code: "C", uid: "C|C", weight: 30 }];
const bundle2 = [{ code: "B", uid: "B|B", weight: 70 }, { code: "C", uid: "C|C", weight: 30 }];
const own = api.computePortfolioXray(bundle1, qm, {});
const al1 = api.computePortfolioXray(bundle1, qm, { alignItems: [...bundle1, ...bundle2] });
const al2 = api.computePortfolioXray(bundle2, qm, { alignItems: [...bundle1, ...bundle2] });
assert.strictEqual(own.overlapMonths, 24);
assert.strictEqual(al1.overlapMonths, 12); assert.strictEqual(al2.overlapMonths, 12);
assert.strictEqual(al1.startMonth, al2.startMonth); assert.strictEqual(al1.ownMonths, 24);
assert(al1.aligned && al2.aligned);
console.log("v4.0.11 tests passed");
