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

// v4.0.8 — custom combination ("ชุดของฉันเอง")
const codes = new Set(api.state.universe.funds.map(f => f.code));
const need = ["SCBWORLD(E)", "KKP INRMF"];
need.forEach(c => assert(codes.has(c), `fixture fund missing: ${c}`));

// 1. parser: table, bullet, % before name, no % sign, odd separators, unknown names, several funds per line
const txt = [
  "| **SCBWORLD(E)** | 40% |",
  "- KKP  INRMF : 30%",
  "* 20% SCBWORLD (E)",          // same fund again -> merged
  "FOOBARFUND 5%",
  "รวม 100%",
  "SCBWORLD-E 0%",                // zero is fine, keeps the row merged
].join("\n");
const parsed = api.parseComboText(txt);
const got = Object.fromEntries(parsed.rows.map(r => [r.code, r.weight]));
assert.deepStrictEqual(got, { "SCBWORLD(E)": 60, "KKP INRMF": 30 }, `parse result ${JSON.stringify(got)}`);
assert(parsed.unknown.includes("FOOBARFUND"), `unknown fund should be reported: ${JSON.stringify(parsed.unknown)}`);

const two = api.parseComboText("SCBWORLD(E) 70%, KKP INRMF 30%");
assert.deepStrictEqual(plain(two.rows.map(r => [r.code, r.weight])), [["SCBWORLD(E)", 70], ["KKP INRMF", 30]], "two funds on one line");

const noPct = api.parseComboText("SCBWORLD(E) 65\nKKP INRMF 35");
assert.deepStrictEqual(plain(noPct.rows.map(r => r.weight)), [65, 35], "weights without % sign");

// token boundaries: a short code must not match inside a longer word
const shortCode = api.state.universe.funds.map(f => f.code).find(c => /^[A-Z]{3}$/.test(c));
if (shortCode) {
  const fake = api.parseComboText(`${shortCode}XYZQ 50%`);
  assert(!fake.rows.some(r => r.code === shortCode), `short code ${shortCode} matched inside a longer word`);
}

// 2. res shape works with the Combiner summary / spillover / snapshot
api.state.customCombo = [{ code: "SCBWORLD(E)", weight: 70 }, { code: "KKP INRMF", weight: 30 }, { code: "NOPE", weight: 10 }];
const res = api.customRes();
assert.strictEqual(res.length, 2, "unknown code is skipped");
const rmf = res.find(r => r.pick.code === "KKP INRMF");
assert.strictEqual(rmf.slot.bucket, "BOND");
assert.strictEqual(rmf.slot.taxType, "RMF");
const prefs = api.normalizeBuilderPrefs({});
const sum = api.computeBundleSummary(res, prefs, 20000);
assert.strictEqual(sum.eqPct, 70);
assert.strictEqual(sum.bondPct, 30);
assert(sum.qualityScore > 0 && sum.allInCostPct > 0, "weighted quality / cost computed");
const snap = api.snapshotBundle("ชุดของฉัน (A)", prefs, res, 20000);
assert.deepStrictEqual(plain(snap.slots.map(s => s.code)), ["SCBWORLD(E)", "KKP INRMF"]);

// 3. text for AI: weights only, unknown code listed, paste-back format requested
const ai = api.buildCustomAiText();
assert(ai.includes("SCBWORLD(E) 70%") && ai.includes("NOPE 10%") && ai.includes("รหัสกอง  xx%"), "AI text content");
assert(!/บาท/.test(ai), "AI text must not contain baht amounts");

// v4.0.9 — E-type class priced from another class = ceiling, not estimate
const eOld = api.normalizeV401({
  code: "KKP PGE-UH-E", share_class: "E-Class", proj_id: "P", ter_pct: null, ter_est_pct: 0.673, ter_est_from: "KKP PGE-UH",
  quality_score: 42.3, data_confidence_pct: 50, eligibility: "ELIGIBLE", fund_status: "Registered", nav_date: null,
  diag_nav: { rows_project: 15 }, all_in_cost_pct: 1.123,
  quality_breakdown: { cost: { raw: 1.123, score: 27.9, weight: 40, status: "ESTIMATED_SIBLING" } },
  gates: [{ gate: 1, status: "CAUTION", detail: "~0.67% (ประมาณการ...)" }, { gate: 2, status: "PASS", detail: "" }]
});
assert.strictEqual(eOld.ter_est_kind, "UPPER_BOUND_E", "old data upgraded on the client");
assert.strictEqual(eOld.gates[0].status, "NO_DATA");
assert.strictEqual(eOld.quality_breakdown.cost.status, "UPPER_BOUND_E");
assert(api.terText(eOld).startsWith("TER ≤0.67%"), api.terText(eOld));
assert.strictEqual(api.qText(eOld), "≥42.3");
const fm = api.fundMetrics(eOld, { withProfile: true, withVerdict: true }).join(" · ");
assert(fm.includes("ผล ข้อมูลไม่พอ (SEC ไม่มี NAV ของคลาสนี้") && fm.includes("Q ≥42.3/100") && fm.includes("All-in ≤1.12%"), fm);
const aOld = api.normalizeV401({ code: "X-A", share_class: "A-Class", ter_pct: null, ter_est_pct: 0.5, ter_est_from: "X", quality_score: 70, data_confidence_pct: 100, eligibility: "ELIGIBLE" });
assert(api.terText(aOld).startsWith("TER ~0.50%") && api.qText(aOld) === "70.0", "non-E estimate unchanged");
assert(api.isETypeClass({ code: "SCBRMWORLD(E)", share_class: "RMF" }) && !api.isETypeClass({ code: "SCBTB(ThaiESGA)", share_class: "ThaiESG" }));

// v4.0.10 — custom set rendered like the Combiner: per-group DCA, rank among same-index peers, swap suggestions
api.state.holdings = [];
api.state.customCombo = [{ code: "SCBWORLD(E)", weight: 42 }, { code: "SCBS&P500E", weight: 28 }, { code: "KKP INRMF", weight: 30 }];
const view = api.customRes();
const byCode = Object.fromEntries(view.map(r => [r.pick.code, r]));
assert.strictEqual(byCode["SCBWORLD(E)"].slot.dca, 60, "DCA inside the equity group");
assert.strictEqual(byCode["SCBS&P500E"].slot.dca, 40);
assert.strictEqual(byCode["KKP INRMF"].slot.dca, 100);
assert(/MSCI World/.test(byCode["SCBWORLD(E)"].slot.label), byCode["SCBWORLD(E)"].slot.label);
assert(/RMF/.test(byCode["KKP INRMF"].slot.label), byCode["KKP INRMF"].slot.label);
view.forEach(r => {
  assert(r.count >= 1 && (r.rank == null || (r.rank >= 1 && r.rank <= r.count)), `${r.pick.code} rank ${r.rank}/${r.count}`);
  r.alts.forEach(a => {
    assert(!["SCBWORLD(E)", "SCBS&P500E", "KKP INRMF"].includes(a.code), `alt ${a.code} already in the set`);
    assert.strictEqual(a.overlap_profile, r.pick.overlap_profile, `alt ${a.code} must track the same index`);
    assert.strictEqual(a.category, r.pick.category, `alt ${a.code} must be the same category (no factor tilt)`);
    assert.notStrictEqual(a.verdict, "HARD_FAIL");
    assert(!api.isUsdClass(a), `alt ${a.code} is a USD class`);
  });
});
assert(api.customPeers(byCode["KKP INRMF"].pick).every(x => x.share_class === "RMF" || x.category === "RMF"), "RMF only swaps with RMF");
const fxW = api.fxClass(byCode["SCBWORLD(E)"].pick);
assert(api.customPeers(byCode["SCBWORLD(E)"].pick).every(x => api.fxClass(x) == null || api.fxClass(x) === fxW), "same FX policy");

console.log("custom combination tests passed");
