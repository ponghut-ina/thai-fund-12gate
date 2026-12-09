// v4.1.0 (Phase 1 Lean MVP): 3-class FX policy, ACWI-UH presets, combiner sibling proxy, DCA staying power
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
const jsCode = scripts[scripts.length - 1][1];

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
assert(api, "window.__TF12G_TEST__ not exported");

// 1. FX class: pipeline value wins; client fallback mirrors fx_class_of()
assert.strictEqual(api.fxClass({ fx_class: "DYNAMIC", code: "X-UH" }), "DYNAMIC");
assert.strictEqual(api.fxClass({ fx_class: null, code: "X-UH" }), null, "explicit null from the pipeline = Thai-only / unknown");
assert.strictEqual(api.fxClass({ code: "KKP PGE-UH-E" }), "UNHEDGED");
assert.strictEqual(api.fxClass({ code: "K-US500XUH" }), "UNHEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", name_th: "กองทุนอันเฮดจ์" }), "UNHEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", fx_policy_sec: "ไม่ป้องกันความเสี่ยงอัตราแลกเปลี่ยน" }), "UNHEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", fx_policy_sec: "ป้องกันความเสี่ยงทั้งหมดหรือเกือบทั้งหมด" }), "HEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", fx_policy_sec: "ป้องกันความเสี่ยงตามดุลยพินิจของผู้จัดการกองทุน" }), "DYNAMIC");
assert.strictEqual(api.fxClass({ code: "KKP US500-H-E" }), "HEDGED");
assert.strictEqual(api.fxClass({ code: "HSBC" }), null, "letters inside a word are not a hedge tag");
assert.strictEqual(api.fxClass({ code: "UHCRMF" }), null, "UH at the start of a word is not a tag (v4.2.1)");
assert.strictEqual(api.fxClass({ code: "KT-S&P500-UHA" }), "UNHEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", fx_hedging_pct: 95 }), "HEDGED");
assert.strictEqual(api.fxClass({ code: "ABC", fx_hedging_pct: 45 }), "DYNAMIC");
assert.strictEqual(api.fxClass({ code: "ABC-UH", invest_country_flag: "3" }), null, "Thai-only fund has no FX class");

// 2. Builder prefs: new FX option survives, junk falls back to ANY
assert.strictEqual(api.normalizeBuilderPrefs({ fx: "UNHEDGED_DYNAMIC" }).fx, "UNHEDGED_DYNAMIC");
assert.strictEqual(api.normalizeBuilderPrefs({ fx: "WHATEVER" }).fx, "ANY");
const w0 = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 0 });
const w100 = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 100 });
assert.strictEqual(w0.world, 0); assert.strictEqual(w100.world, 100);

// 3. Real data
const universe = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "universe.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));
const qm = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "quant_matrix.json"), "utf8"));
api.state.universe = { ...universe, funds: universe.funds.map(api.scoreFundClient) };
api.state.overlapModel = rules.overlap_model;
Object.assign(api.E_CLASS_CAPS_BY_AMC, rules.gates_v2_8.e_class_caps_thb || {});
api.applyCombinerProxies(api.state.universe.funds);
const byCode = Object.fromEntries(api.state.universe.funds.map(f => [f.code, f]));

// core unhedged world / US funds are in the universe with the right FX class
["KKP PGE-UH", "KKP US500-UH-E", "TLUS500-UH-A", "K-US500XUH"].forEach(c => {
  if (byCode[c]) assert.strictEqual(api.fxClass(byCode[c]), "UNHEDGED", `${c} must be UNHEDGED`);
});
if (byCode["SCBWORLD(E)"]) assert.strictEqual(api.fxClass(byCode["SCBWORLD(E)"]), "HEDGED");

// 4. Combiner sibling proxy: strict (same project = same master + same FX + same currency), never touches the fund's own verdict
const proxied = api.state.universe.funds.filter(f => f.proxy_quality);
proxied.forEach(f => {
  const d = byCode[f.proxy_quality.from];
  assert(d, `donor ${f.proxy_quality.from} missing`);
  assert.strictEqual(d.proj_id, f.proj_id, `${f.code}: donor from another project (master fund)`);
  assert.strictEqual(api.fxClass(d), api.fxClass(f), `${f.code}: donor with a different FX policy`);
  assert(f.proxy_quality.conf >= api.V401.minConf && d.data_confidence_pct >= api.V401.minConf);
  assert(!f.proxy_quality.borrowed.includes("cost") && !f.proxy_quality.borrowed.includes("aum"), "cost / AUM are never borrowed");
  assert.notStrictEqual(f.verdict, "PASS", "proxy is only for funds whose own data is short");
});
if (byCode["KKP PGE-UH-E"] && byCode["KKP PGE-UH"] && byCode["KKP PGE-UH-E"].data_confidence_pct < api.V401.minConf) {
  assert.strictEqual(byCode["KKP PGE-UH-E"].proxy_quality?.from, "KKP PGE-UH", "young E-class borrows from its older UH sibling");
  assert.strictEqual(byCode["KKP PGE-UH-E"].verdict, "INCOMPLETE", "its own verdict stays INCOMPLETE");
}
// a hedged / dynamic sibling must never lend to an unhedged class
const fakeUH = { code: "ZZ-UH-E", amc: "ZZAM", proj_id: "M9999_2569", master_fund_sec: "Some Global Index ETF", eligibility: "ELIGIBLE", fx_class: "UNHEDGED",
  data_confidence_pct: 50, quality_score: 40, verdict: "INCOMPLETE",
  quality_breakdown: { cost: { score: 80, weight: 40 }, td: { score: null, weight: 25 }, mdd: { score: null, weight: 15 }, peer_ret: { score: null, weight: 10 }, aum: { score: 100, weight: 10 } } };
const fakeH = { ...fakeUH, code: "ZZ-H", fx_class: "HEDGED", data_confidence_pct: 100, quality_score: 90, verdict: "PASS",
  quality_breakdown: { cost: { score: 80, weight: 40 }, td: { score: 90, weight: 25 }, mdd: { score: 90, weight: 15 }, peer_ret: { score: 90, weight: 10 }, aum: { score: 100, weight: 10 } } };
api.applyCombinerProxies([fakeUH, fakeH]);
assert(!fakeUH.proxy_quality, "hedged sibling must not lend data to an unhedged class");
const fakeUH2 = { ...fakeH, code: "ZZ-UH", fx_class: "UNHEDGED" };
api.applyCombinerProxies([fakeUH, { ...fakeUH2, proj_id: "M8888_2569" }]);
assert(!fakeUH.proxy_quality, "a fund from another project (e.g. the RMF twin) must not lend data");
api.applyCombinerProxies([fakeUH, fakeUH2]);
assert.strictEqual(fakeUH.proxy_quality?.from, "ZZ-UH");
assert.deepStrictEqual([...fakeUH.proxy_quality.borrowed].sort(), ["mdd", "peer_ret", "td"]);
assert.strictEqual(fakeUH.proxy_quality.conf, 100);
assert.strictEqual(fakeUH.proxy_quality.quality, 87, "(40*80 + 25*90 + 15*90 + 10*90 + 10*100) / 100");

// 5. Presets: ACWI-UH 65/25/10 and 75/15/10 keep the user's RMF / Thai ESG choices and pass structure
const userChoice = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, fx: "ANY", bondWrap: "THAI_ESG", esg: "EQUITY", amcMode: "SINGLE_AMC" });
[["acwiUh65", 65, 25], ["acwiUh75", 75, 15]].forEach(([key, eq, bond]) => {
  const pre = api.BUILDER_PRESETS[key];
  assert(pre, `preset ${key} missing`);
  assert(!("bondWrap" in pre) && !("esg" in pre) && !("amcMode" in pre), "preset must not overwrite RMF / Thai ESG / AMC choices");
  const p = api.normalizeBuilderPrefs({ ...userChoice, ...pre });
  assert.strictEqual(p.eq, eq); assert.strictEqual(p.gold, 10); assert.strictEqual(p.world, 100);
  assert.strictEqual(p.fx, "UNHEDGED"); assert.strictEqual(p.bufferType, "BOND");
  assert.strictEqual(p.bondWrap, userChoice.bondWrap); assert.strictEqual(p.esg, userChoice.esg); assert.strictEqual(p.amcMode, userChoice.amcMode);

  const pAny = api.normalizeBuilderPrefs({ ...p, amcMode: "ANY_BEST", bondWrap: "RMF", esg: "BOND" });
  const res = api.runBuilder(pAny, {});
  const byKey = Object.fromEntries(res.map(r => [r.slot.key, r]));
  assert(!byKey.US || !byKey.US.weight, "world 100% -> no separate US slot weight");
  const g = byKey.GLOBAL?.pick;
  assert(g, `${key}: GLOBAL slot empty`);
  assert.strictEqual(g.eligibility, "ELIGIBLE");
  assert(["MSCI_WORLD", "MSCI_ACWI"].includes(g.overlap_profile));
  assert.strictEqual(api.fxClass(g), "UNHEDGED", `${key}: GLOBAL pick ${g.code} should be unhedged`);
  const gold = byKey.GOLD?.pick;
  assert(gold && gold.category === "GOLD_SATELLITE" && gold.eligibility === "ELIGIBLE");
  res.filter(r => r.pick).forEach(r => assert.strictEqual(r.pick.eligibility, "ELIGIBLE", `${r.pick.code} not eligible`));
  const sum = api.computeBundleSummary(res, pAny, 20000);
  assert.strictEqual(sum.eqPct + sum.bondPct + sum.goldPct, 100);
  assert.strictEqual(sum.goldPct, 10);
  assert(sum.unhedgedPct >= eq - 0.5, `${key}: equity side should be unhedged (${sum.unhedgedPct}%)`);
  assert(sum.maxOverlapPct < 80);

  // X-Ray with DCA staying power
  const xr = api.computePortfolioXray(api.itemsFromBuilderResult(res), qm, { riskFreeRate: 2.0, rebalMode: "SEMI_ANNUAL", dcaMonthly: 20000 });
  if (!xr.insufficientData) {
    assert(Number.isInteger(xr.dcaSeries.maxUnderwaterMonths) && xr.dcaSeries.maxUnderwaterMonths >= 0);
    assert(xr.dcaSeries.maxLossVsCostPct <= 0);
  }
});

// UNHEDGED_DYNAMIC accepts both
const pUD = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 100, fx: "UNHEDGED_DYNAMIC", amcMode: "ANY_BEST", bondWrap: "RMF", esg: "BOND" });
const gUD = api.runBuilder(pUD, {}).find(r => r.slot.key === "GLOBAL")?.pick;
assert(gUD && ["UNHEDGED", "DYNAMIC"].includes(api.fxClass(gUD)), `UNHEDGED_DYNAMIC picked ${gUD?.code} (${api.fxClass(gUD)})`);

// 6. DCA staying power on a hand-checkable series
const synQM = {
  months: ["2025-01", "2025-02", "2025-03", "2025-04", "2025-05", "2025-06", "2025-07", "2025-08"],
  funds: { "A|A": { code: "A", n_months: 8, m_ret: [-10, -10, 5, 5, 5, 30, -50, 100] } }
};
const xs = api.computePortfolioXray([{ code: "A", uid: "A|A", weight: 100 }], synQM, { riskFreeRate: 0, rebalMode: "MONTHLY", dcaMonthly: 100 });
// replay: buy 100 at the start of each month, then apply that month's return
let v = 0, inv = 0, run = 0, maxRun = 0, worst = 0;
[-10, -10, 5, 5, 5, 30, -50, 100].forEach(r => {
  v = (v + 100) * (1 + r / 100); inv += 100;
  const vs = v / inv - 1; worst = Math.min(worst, vs); run = vs < 0 ? run + 1 : 0; maxRun = Math.max(maxRun, run);
});
assert.strictEqual(xs.dcaSeries.maxUnderwaterMonths, maxRun, `underwater months ${xs.dcaSeries.maxUnderwaterMonths} vs ${maxRun}`);
assert(Math.abs(xs.dcaSeries.maxLossVsCostPct - Math.round(worst * 10000) / 100) < 0.011, `${xs.dcaSeries.maxLossVsCostPct} vs ${worst * 100}`);
assert(xs.dcaSeries.maxLossVsCostPct < 0 && xs.trueMddPct < 0);
// a portfolio that only goes up is never underwater
const up = api.computePortfolioXray([{ code: "A", uid: "A|A", weight: 100 }],
  { months: synQM.months, funds: { "A|A": { code: "A", n_months: 8, m_ret: [1, 1, 1, 1, 1, 1, 1, 1] } } }, { dcaMonthly: 100 });
assert.strictEqual(up.dcaSeries.maxUnderwaterMonths, 0);
assert.strictEqual(up.dcaSeries.maxLossVsCostPct, 0);

console.log("v4.1.0 tests passed");
