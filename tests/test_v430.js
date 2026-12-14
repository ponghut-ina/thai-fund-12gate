// v4.3.0: UI parity with the pipeline fixes (neutral missing dimensions, master-ETF cost, NAV-gap / TER notes)
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const jsCode = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
const dummyEl = () => ({
  value: "", checked: false, innerHTML: "", textContent: "", className: "",
  classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, scrollIntoView() {}, getContext() { return null; }
});
const sandbox = {
  console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  localStorage: { getItem: () => null, setItem: () => {} },
  document: { getElementById: () => dummyEl(), querySelector: () => dummyEl(), querySelectorAll: () => [], addEventListener: () => {} },
  window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(jsCode, sandbox);
const api = sandbox.window.__TF12G_TEST__;
assert(api && api.costBreakdownNote, "v4.3.0 hooks missing");
assert(/v4\.\d+\.\d+ Hybrid/.test(html), "version label");

// 1. All-in cost note lists the master ETF expense (or says it is unknown)
const note = api.costBreakdownNote({ cost_components: { ter_pct: 0.1, frontend_ann_pct: 0, wht_drag_pct: 0.45, master_ter_pct: 0.24, master_ticker: "URTH" } });
assert(note.includes("URTH") && note.includes("0.24%") && note.includes("0.45%"), note);
const noteUnknown = api.costBreakdownNote({ cost_components: { ter_pct: 0.8, wht_drag_pct: 0.3, master_ter_pct: null, master_ticker: null } });
assert(noteUnknown.includes("ยังไม่รวม TER กองหลัก"), noteUnknown);   // v4.4.2 wording
assert.strictEqual(api.costBreakdownNote({}), "", "older data without cost_components shows nothing extra");

// 2. Client fallback score: a missing dimension counts as neutral 50 (no Q = 100 from half the data)
const bd = { cost: { score: 100, weight: 40 }, td: { score: null, weight: 25 }, mdd: { score: null, weight: 15 }, peer_ret: { score: null, weight: 10 }, aum: { score: 100, weight: 10 } };
const g = api.ensureV4ClientFields({ code: "NEW-A", category: "GLOBAL_US_INDEX", asset_type: "EQUITY", ter_pct: 0.15, aum_thb_m: 2000 });
assert.strictEqual(g.quality_score, 75, "(40*100 + 10*100 + 50*50) / 100");
assert.strictEqual(g.data_confidence_pct, 50);
// positive TD beyond +1.5% is penalised in the client fallback as well
const tdHi = api.ensureV4ClientFields({ code: "TD-HI", category: "GLOBAL_US_INDEX", asset_type: "EQUITY", ter_pct: 0.15, aum_thb_m: 2000, td_pct: 3.0 });
assert.strictEqual(tdHi.quality_breakdown.td.score, 40, "+3.0% scores like -1.5%");
const tdOk = api.ensureV4ClientFields({ code: "TD-OK", category: "GLOBAL_US_INDEX", asset_type: "EQUITY", ter_pct: 0.15, aum_thb_m: 2000, td_pct: 0.8 });
assert.strictEqual(tdOk.quality_breakdown.td.score, 100);

// 3. Combiner proxy quality keeps the neutral rule when the donor also lacks a dimension
const young = { code: "ZZ-E", proj_id: "M7777_2569", eligibility: "ELIGIBLE", fx_class: "UNHEDGED", data_confidence_pct: 50, quality_score: 75, verdict: "INCOMPLETE",
  quality_breakdown: JSON.parse(JSON.stringify(bd)) };
const donor = { ...young, code: "ZZ-A", data_confidence_pct: 90, quality_score: 80, verdict: "PASS",
  quality_breakdown: { cost: { score: 60, weight: 40 }, td: { score: 80, weight: 25 }, mdd: { score: 80, weight: 15 }, peer_ret: { score: null, weight: 10 }, aum: { score: 100, weight: 10 } } };
api.applyCombinerProxies([young, donor]);
assert.strictEqual(young.proxy_quality?.conf, 90);
// cost 40*100 + td 25*80 + mdd 15*80 + peer_ret (missing on both) 10*50 + aum 10*100 = 8700 -> 87 (renormalised would be 96.7)
assert.strictEqual(young.proxy_quality.quality, 87);

// 4. Hedge-cost what-if moves Q by cost weight / total weight (not / data confidence)
const hedged = { code: "HH-E", uid: "HH|HH-E", category: "GLOBAL_US_INDEX", peer_bucket: "EQUITY", invest_country_flag: "1", fx_class: "HEDGED",
  eligibility: "ELIGIBLE", verdict: "PASS", all_in_cost_pct: 0.5, quality_score: 80, data_confidence_pct: 75,
  quality_breakdown: { cost: { score: 74.1, raw: 0.5, weight: 40 }, td: { score: null, weight: 25 }, mdd: { score: 90, weight: 15 }, peer_ret: { score: 90, weight: 10 }, aum: { score: 100, weight: 10 } },
  gates: Array.from({ length: 12 }, (_, i) => ({ gate: i + 1, status: "PASS" })) };
const pOn = api.normalizeBuilderPrefs({ hedgeCostOn: true, hedgeCostPct: 2.75 });
const sum = api.computeBundleSummary([{ slot: { key: "GLOBAL", weight: 100, bucket: "EQUITY", equity: true }, pick: hedged }], pOn, 0);
if (sum.whatIfQualityScore != null) {
  const [best, worst] = [0.15, 1.5];
  const s2 = Math.max(0, Math.min(1, (0.5 + 2.75 - worst) / (best - worst))) * 100;
  assert.strictEqual(sum.whatIfQualityScore, Math.round((80 + (s2 - 74.1) * 40 / 100) * 10) / 10);
}

// 5. X-Ray reports which funds had NAV gaps bridged and the proxy TER adjustment
const months = Array.from({ length: 24 }, (_, i) => `20${24 + Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, "0")}`);
const ret = k => months.map((_, i) => Math.round(1000 * Math.sin(i * k)) / 100);
const qm = { risk_free_rate_pct: 2, months, funds: {
  "A|A": { code: "A", n_months: 24, gap_months: 6, m_ret: ret(1.1) },
  "C|C": { code: "C", n_months: 24, m_ret: ret(0.7), proxy_used: { class_key: "C-A", proxy_months: 10, ter_diff_bps: 120, ter_adjusted: true } } } };
const xr = api.computePortfolioXray([{ code: "A", uid: "A|A", weight: 60 }, { code: "C", uid: "C|C", weight: 40 }], qm, {});
assert.deepStrictEqual(JSON.parse(JSON.stringify(xr.gapFilled)), [{ code: "A", months: 6 }]);
assert.strictEqual(xr.proxies[0].ter_diff_bps, 120);

// 6. index.html knows the new ex-US profile label and the lookup-link label
assert(html.includes('ACWI_EX_US: "หุ้นโลกไม่รวมสหรัฐ (ex-US)"'));
assert(html.includes("official_url_is_lookup"));
console.log("test_v430.js OK");
