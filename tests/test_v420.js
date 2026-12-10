// v4.2.0 (Phase 2): Est. FX Hedge Cost what-if (Tab 3 only) + same-FX peer note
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
assert(api && api.effCost && api.hedgeCostShare, "v4.2.0 hooks missing");

// 1. share of the assumed hedge cost: FX policy x foreign exposure
const share = (fx, flag = "1") => api.hedgeCostShare({ fx_class: fx, invest_country_flag: flag });
assert.strictEqual(share("HEDGED"), 1);
assert.strictEqual(share("DYNAMIC"), 0.5);
assert.strictEqual(share("UNHEDGED"), 0);
assert.strictEqual(share(null), 0, "unknown FX policy adds nothing");
assert.strictEqual(share("HEDGED", "4"), 0.5, "Thai+foreign mixed fund hedges only its foreign part");
assert.strictEqual(share("HEDGED", "3"), 0, "Thai-only fund has no FX hedge cost");

// 2. prefs: off by default, editable assumption, clamped
const d = api.normalizeBuilderPrefs({});
assert.strictEqual(d.hedgeCostOn, false, "what-if must be OFF by default");
assert.strictEqual(d.hedgeCostPct, 2.75);
assert.strictEqual(api.normalizeBuilderPrefs({ hedgeCostPct: 25 }).hedgeCostPct, 10);
assert.strictEqual(api.normalizeBuilderPrefs({ hedgeCostPct: -1 }).hedgeCostPct, 0);
assert.strictEqual(api.normalizeBuilderPrefs({ hedgeCostPct: "abc" }).hedgeCostPct, 2.75);

// 3. Effective cost = real All-in + share x assumption; the fund object is never touched
const fH = { code: "H", fx_class: "HEDGED", invest_country_flag: "1", all_in_cost_pct: 0.55 };
const on = api.normalizeBuilderPrefs({ hedgeCostOn: true, hedgeCostPct: 2.5 });
const off = api.normalizeBuilderPrefs({ hedgeCostOn: false, hedgeCostPct: 2.5 });
assert.strictEqual(api.effCost(fH, off), 0.55);
assert.strictEqual(api.effCost(fH, on), 3.05);
assert.strictEqual(api.effCost({ ...fH, fx_class: "DYNAMIC" }, on), 1.8);
assert.strictEqual(api.effCost({ ...fH, fx_class: "UNHEDGED" }, on), 0.55);
assert.strictEqual(fH.all_in_cost_pct, 0.55);

// 4. Real data: Combiner ranking reacts, Tab 4 / Audit numbers do not
const universe = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "universe.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));
api.state.universe = { ...universe, funds: universe.funds.map(api.scoreFundClient) };
api.state.overlapModel = rules.overlap_model;
Object.assign(api.E_CLASS_CAPS_BY_AMC, rules.gates_v2_8.e_class_caps_thb || {});
api.applyCombinerProxies(api.state.universe.funds);
const snapshot = () => api.state.universe.funds.map(f => `${f.code}|${f.all_in_cost_pct}|${f.quality_score}|${f.verdict}|${JSON.stringify(f.gates || [])}`).join("\n");
const before = snapshot();

const base = { eq: 65, gold: 10, world: 60, fx: "ANY", bondWrap: "RMF", esg: "BOND", amcMode: "ANY_BEST", bufferType: "BOND", hedgeCostPct: 2.75 };
const run = (extra) => {
  const p = api.normalizeBuilderPrefs({ ...base, ...extra });
  api.state.builder = p;
  const res = api.runBuilder(p, {});
  return { p, res, sum: api.computeBundleSummary(res, p, 20000), picks: res.filter(r => r.pick).map(r => `${r.slot.key}:${r.pick.code}`).join("|") };
};
const qOff = run({ hedgeCostOn: false }), qOn = run({ hedgeCostOn: true });
const cOff = run({ hedgeCostOn: false, rankMode: "COST" }), cOn = run({ hedgeCostOn: true, rankMode: "COST" });

assert.strictEqual(qOff.sum.effCostPct, null, "no Effective Cost while the what-if is off");
assert.strictEqual(qOff.sum.whatIfQualityScore, null);
assert(qOn.sum.effCostPct != null && qOn.sum.effCostPct >= qOn.sum.allInCostPct, "Effective >= real All-in");
assert.strictEqual(qOn.sum.hedgeCostPct, 2.75);
// the real All-in shown is the plain SEC-based number of the picks
const realAllIn = r => {
  const w = r.res.filter(x => x.pick && x.slot.weight > 0 && x.pick.all_in_cost_pct != null);
  const tw = w.reduce((s, x) => s + x.slot.weight, 0);
  return Math.round(w.reduce((s, x) => s + x.slot.weight * x.pick.all_in_cost_pct, 0) / tw * 1000) / 1000;
};
assert(Math.abs(qOn.sum.allInCostPct - realAllIn(qOn)) < 0.0015, "real All-in must not include the assumption");
// hedged picks become dearer in effective terms, so the cost-ranked bundle's effective cost cannot get worse
const effOf = (r, p) => {
  const w = r.res.filter(x => x.pick && x.slot.weight > 0);
  const tw = w.reduce((s, x) => s + x.slot.weight, 0);
  return w.reduce((s, x) => s + x.slot.weight * (api.effCost(x.pick, p) ?? 0), 0) / tw;
};
assert(effOf(cOn, cOn.p) <= effOf(cOff, cOn.p) + 1e-9, "COST bundle with the what-if on should not cost more (effective) than the one picked without it");
assert(qOn.picks !== qOff.picks || cOn.picks !== cOff.picks, "toggling the what-if should change at least one ranking on real data");
// toggling never rewrites fund data used by Tab 4 / 12-Gate Audit / modal
assert.strictEqual(snapshot(), before, "fund All-in / Quality / verdict / gates changed by the Combiner what-if");

// 5. What-if Q only re-scores the cost part of hedged / dynamic funds
const scb = api.state.universe.funds.find(f => f.code === "SCBWORLD(E)");
const uh = api.state.universe.funds.find(f => f.code === "KKP US500-UH-E");
if (scb && scb.quality_breakdown?.cost?.score != null) {
  const pOn = api.normalizeBuilderPrefs({ hedgeCostOn: true, hedgeCostPct: 2.75 });
  api.state.builder = pOn;
  const res = api.runBuilder(api.normalizeBuilderPrefs({ ...base, hedgeCostOn: true, world: 100 }), {});
  assert(res.find(r => r.slot.key === "GLOBAL")?.pick, "GLOBAL slot still filled with the what-if on");
  if (uh) {
    const q2 = api.computeBundleSummary([{ slot: { key: "US", weight: 100, bucket: "EQUITY", equity: true }, pick: uh }], pOn, 0);
    assert.strictEqual(q2.whatIfQualityScore, q2.qualityScore, "unhedged fund: what-if Q = real Q");
  }
  const q1 = api.computeBundleSummary([{ slot: { key: "GLOBAL", weight: 100, bucket: "EQUITY", equity: true }, pick: scb }], pOn, 0);
  const c = scb.quality_breakdown.cost;
  const [best, worst] = [0.15, 1.5];
  const s2 = Math.max(0, Math.min(1, (c.raw + 2.75 - worst) / (best - worst))) * 100;
  // v4.3.0: missing dimensions count as neutral, so the cost weight moves Q by weight / total weight (100)
  const wAll = Object.values(scb.quality_breakdown).reduce((s, d) => s + (Number(d.weight) || 0), 0);
  const expect = Math.round((scb.quality_score + (s2 - c.score) * c.weight / wAll) * 10) / 10;
  assert.strictEqual(q1.whatIfQualityScore, expect);
  assert.strictEqual(q1.qualityScore, scb.quality_score, "real Q kept in the summary");
}

// 6. same-FX peer note (pipeline breakdown) is explained in the modal
assert.strictEqual(api.fxPeerNote({ method: "absolute" }), "");
if (api.qualityBadgeHtml) {
  assert(api.qualityBadgeHtml({ code: "TLUS500-UH-X", special_channel: true, quality_score: 70, verdict: "PASS", eligibility: "ELIGIBLE", data_confidence_pct: 100 }).includes("ช่องทางพิเศษ"), "special-channel chip");
  assert(!api.qualityBadgeHtml({ code: "X", quality_score: 70, verdict: "PASS", eligibility: "ELIGIBLE", data_confidence_pct: 100 }).includes("ช่องทางพิเศษ"));
}
const note = api.fxPeerNote({ method: "fx_peer", adj: 0.64, fx_peer: { group: "GOLD · ไม่ hedge · 3y", n: 3, ref_n: 16, median: 2.06, ref_median: -0.17, offset: 2.23 } });
assert(note.includes("+2.23%") && note.includes("+0.64%") && note.includes("3 โครงการ"), note);

console.log("v4.2.0 tests passed");
