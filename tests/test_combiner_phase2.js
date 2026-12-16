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
assert(api, "window.__TF12G_TEST__ not exported");

const universe = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "universe.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));

api.state.universe = { ...universe, funds: universe.funds.map(api.scoreFundClient) };
api.state.overlapModel = rules.overlap_model;
Object.assign(api.E_CLASS_CAPS_BY_AMC, rules.gates_v2_8.e_class_caps_thb || {});

// 1. Test 70/25/5 (+ Gold) Hybrid Combiner
const prefsGold = api.normalizeBuilderPrefs({
  eq: 70, gold: 5, world: 60, fx: "ANY", preferE: true,
  bondWrap: "RMF", esg: "BOND", amcMode: "ANY_BEST", lumpSum: 0, rmfQuota: 0, esgQuota: 0
});
const resGold = api.runBuilder(prefsGold, {});
const byKeyGold = Object.fromEntries(resGold.map(r => [r.slot.key, r.pick]));

// Data grows with every discover run, so assert properties instead of fixed fund codes.
assert(byKeyGold.GOLD && byKeyGold.GOLD.category === "GOLD_SATELLITE" && byKeyGold.GOLD.eligibility === "ELIGIBLE", "GOLD slot should pick an eligible gold fund");
assert.notStrictEqual(byKeyGold.GOLD.verdict, "INCOMPLETE", "GOLD pick must have enough data");
assert(byKeyGold.GLOBAL && byKeyGold.GLOBAL.eligibility === "ELIGIBLE" && byKeyGold.GLOBAL.share_class === "E-Class", "GLOBAL slot should pick an ELIGIBLE E-Class fund");
assert(["MSCI_WORLD", "MSCI_ACWI"].includes(byKeyGold.GLOBAL.overlap_profile), "GLOBAL slot must be MSCI_WORLD or MSCI_ACWI");
// v4.3.0: master-ETF expense is part of All-in now (SCBWORLD(E) 0.55% -> 0.79%), so the bar is the PASS line
assert(byKeyGold.GLOBAL.quality_score >= 70 && byKeyGold.GLOBAL.verdict === "PASS", "GLOBAL pick should be a PASS fund (Q >= 70)");
assert(byKeyGold.US && byKeyGold.US.eligibility === "ELIGIBLE", "US slot must pick an ELIGIBLE fund");
assert(byKeyGold.BUFFER && byKeyGold.BUFFER.category === "RMF" && byKeyGold.BUFFER.peer_bucket === "BOND" && byKeyGold.BUFFER.verdict === "PASS", "BUFFER must be a PASS RMF bond fund");
// v4.0.2 regression: bond slots may overlap each other (RMF gov-bond buffer + Thai ESG gov bond) — ESG must not fall to a weak fund
// v4.7.2: compare with the best Thai ESG bond fund in today's data instead of a fixed Q bar (scores move with every sync —
// e.g. a fund's 5-year MDD starts counting once it has enough history)
const esgBest = Math.max(...api.state.universe.funds.filter(f => f.category === "THAI_ESG_ESGX" && f.peer_bucket === "BOND"
  && f.eligibility === "ELIGIBLE" && f.verdict === "PASS").map(f => f.quality_score));
assert(byKeyGold.ESG && byKeyGold.ESG.verdict === "PASS" && byKeyGold.ESG.quality_score >= esgBest - 3,
  `ESG BOND pick too weak: ${byKeyGold.ESG?.code} Q${byKeyGold.ESG?.quality_score} (best Thai ESG bond Q${esgBest})`);

const sumGold = api.computeBundleSummary(resGold, prefsGold, 20000);
assert.strictEqual(sumGold.eqPct + sumGold.bondPct + sumGold.goldPct, 100, "Asset weights must sum to 100%");
assert.strictEqual(sumGold.goldPct, 5);
assert(sumGold.maxOverlapPct < 80, `Overlap ${sumGold.maxOverlapPct}% must stay below 80%`);

// 2. Test Overlap Guard (< 80%) on 100% US/Global twins — risk assets only (bond x bond may overlap)
const pickedPicks = resGold.filter(r => r.pick).map(r => r.pick);
for (let i = 0; i < pickedPicks.length; i++) {
  for (let j = i + 1; j < pickedPicks.length; j++) {
    assert(!api.overlapBlocks(pickedPicks[i], pickedPicks[j], rules.overlap_model, 80),
      `Pair ${pickedPicks[i].code} x ${pickedPicks[j].code} overlapped >= 80% on the equity/gold side`);
  }
}
const twinA = { peer_bucket: "EQUITY", overlap_profile: "SP500", master_fund_sec: "SPDR S&P 500 ETF" };
const twinB = { peer_bucket: "EQUITY", overlap_profile: "SP500", master_fund_sec: "iShares Core S&P 500" };
assert(api.overlapBlocks(twinA, twinB, rules.overlap_model, 80), "two S&P 500 funds must block each other");
assert(!api.overlapBlocks({ ...twinA, peer_bucket: "BOND", overlap_profile: "TH_GOV_BOND" }, { ...twinB, peer_bucket: "BOND", overlap_profile: "TH_GOV_BOND" }, rules.overlap_model, 80), "bond x bond never blocks");

// 3. Test AMC Modes (ANY_BEST vs SINGLE_AMC)
const pAny = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, amcMode: "ANY_BEST", bondWrap: "RMF", esg: "BOND" });
const pSingle = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, amcMode: "SINGLE_AMC", bondWrap: "RMF", esg: "BOND" });
const sumAny = api.computeBundleSummary(api.runBuilder(pAny, {}), pAny, 20000);
const resSingle = api.runBuilder(pSingle, {});
const sumSingle = api.computeBundleSummary(resSingle, pSingle, 20000);
assert(sumSingle.amcs.length <= sumAny.amcs.length, "SINGLE_AMC should use <= AMCs than ANY_BEST");

// 4. Test E-Class Cap Auto-Spillover
// SCBAM E-Class cap = 1,000,000. Existing held = 950,000 -> remain = 50,000.
// Monthly DCA = 20,000, eq=70%, world=60% -> SCBWORLD(E) gets 8,400/mo -> ceil(50000 / 8400) = 6 months.
api.state.holdings = [
  { code: "SCBWORLD(E)", bucket: "EQUITY", amount: 950000, dca: 60 },
  { code: "KKP US500-UH-E", bucket: "EQUITY", amount: 100000, dca: 40 },
  { code: "KKP INRMF", bucket: "BOND", amount: 200000, dca: 100 }
];
const pCore = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, preferE: true, bondWrap: "RMF", esg: "BOND" });
// Simulate active holdings below 85% vs above 85% check:
// Note with 950k >= 850k, preferE ranks SCBWORLD(E) lower, so force SCBWORLD(E) pick or test with 800k (<85%):
// Let's test exact 950k by explicitly holding SCBWORLD(E) as pick in builderPicks, plus check <85% auto-pick!
const resSpill = api.runBuilder(pCore, { GLOBAL: "SCBWORLD(E)" });
const spill = api.computeSpilloverPlan(resSpill, pCore, 20000, api.state.holdings);
const scbSpill = spill.find(x => x.amc === "SCBAM");
assert(scbSpill, "SCBAM spillover entry must exist");
assert.strictEqual(scbSpill.remain, 50000);
assert.strictEqual(scbSpill.monthsToCap, 6);
assert(scbSpill.overflowPicks[0].overflow, "Overflow fund must be suggested for SCBWORLD(E)");
assert.notStrictEqual(scbSpill.overflowPicks[0].overflow.share_class, "E-Class", "Overflow fund must not be E-Class");
assert.strictEqual(scbSpill.overflowPicks[0].overflow.eligibility, "ELIGIBLE");
assert(scbSpill.overflowPicks[0].overflow.data_confidence_pct >= 60, "Overflow fund must prioritize >= 60% data confidence");
assert.notStrictEqual(scbSpill.overflowPicks[0].overflow.verdict, "HARD_FAIL");
assert.strictEqual(scbSpill.overflowPicks[0].overflow.category, "GLOBAL_US_INDEX", "Overflow for a core fund must be a core fund");

// 5. Test Bundle A vs Bundle B Comparison (0% gold vs 10% gold)
const pNoGold = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, bondWrap: "RMF", esg: "BOND" });
const pGold10 = api.normalizeBuilderPrefs({ eq: 65, gold: 10, world: 60, bondWrap: "RMF", esg: "BOND" });
const snapA = api.snapshotBundle("Bundle A", pNoGold, api.runBuilder(pNoGold, {}), 20000);
const snapB = api.snapshotBundle("Bundle B", pGold10, api.runBuilder(pGold10, {}), 20000);
assert.strictEqual(snapA.summary.goldPct, 0);
assert.strictEqual(snapB.summary.goldPct, 10);
assert(snapA.summary.qualityScore > 0 && snapB.summary.qualityScore > 0);
assert(snapA.summary.allInCostPct > 0 && snapB.summary.allInCostPct > 0);

// 6. v4.0.2 recommended bundles: 4 variants, the cost variant is never more expensive than the quality variant
api.state.holdings = [];
const bundles = api.buildRecommendedBundles(pCore);
assert.strictEqual(bundles.length, 4);
const bQ = bundles.find(b => b.key === "QUALITY"), bC = bundles.find(b => b.key === "COST"), bS = bundles.find(b => b.key === "ONE_AMC");
assert(bQ.picks.length >= 3 && bC.picks.length >= 3);
assert(bC.summary.allInCostPct <= bQ.summary.allInCostPct + 1e-9, `COST bundle ${bC.summary.allInCostPct} > QUALITY bundle ${bQ.summary.allInCostPct}`);
assert(bS.summary.amcs.length <= bQ.summary.amcs.length);
bundles.forEach(b => b.picks.forEach(x => assert.notStrictEqual(x.fund.verdict, "HARD_FAIL", `${b.key} picked HARD_FAIL ${x.code}`)));

// 7. v4.0.4: the bond buffer skips money-market funds unless asked; spillover keeps the currency exposure
const funds404 = api.state.universe.funds;
const buf = api.runBuilder(api.normalizeBuilderPrefs({ ...pCore }), {}).find(r => r.slot.key === "BUFFER");
assert(buf && buf.pick, "buffer slot must have a pick");
assert(!api.isMoneyMarket(buf.pick), `default buffer picked a money-market fund ${buf.pick.code} (risk ${buf.pick.risk_level})`);
const bufMM = api.runBuilder(api.normalizeBuilderPrefs({ ...pCore, bufferType: "WITH_MM" }), {}).find(r => r.slot.key === "BUFFER");
assert(bufMM && bufMM.pick, "WITH_MM buffer must still have a pick");
const mmPool = funds404.filter(f => f.category === "RMF" && api.isMoneyMarket(f));
assert(mmPool.length > 0, "universe should contain money-market RMFs");
scbSpill.overflowPicks.forEach(op => {
  if (!op.overflow) return;
  const src = api.fxClass(funds404.find(f => f.code === op.sourceCode));
  if (src && !op.fxMismatch) assert.strictEqual(api.fxClass(op.overflow), src, `${op.sourceCode} -> ${op.overflow.code} changes FX`);
});
assert(!api.isUsdClass({ code: "SCBWORLD(E)", name_th: "กองทุนเปิดไทยพาณิชย์ ดัชนีหุ้นโลก" }));
assert(api.isUsdClass({ code: "SCBUSDGOLD", name_th: "กองทุนเปิดไทยพาณิชย์โกลด์ USD" }));

console.log("[PASS] Phase 2 Combiner JS Suite OK");
console.log("  Bundles:", bundles.map(b => `${b.label}: Q${b.summary.qualityScore} cost ${b.summary.allInCostPct}% [${b.picks.map(x => x.code).join(", ")}]${b.sameAs ? " = " + b.sameAs : ""}`).join(" || "));
console.log("  Core 70/30:", snapA.slots.map(s => `${s.key}=${s.code}(Q${s.quality_score})`).join(" | "), `=> WQ=${snapA.summary.qualityScore}, Cost=${snapA.summary.allInCostPct}%`);
console.log("  Gold 65/25/10:", snapB.slots.map(s => `${s.key}=${s.code}(Q${s.quality_score})`).join(" | "), `=> WQ=${snapB.summary.qualityScore}, Cost=${snapB.summary.allInCostPct}%`);
console.log("  Spillover SCBAM (950k/1M, 8.4k/mo):", `remain=${scbSpill.remain}, months=${scbSpill.monthsToCap}, next=${scbSpill.overflowPicks.map(o => `${o.sourceCode}->${o.overflow?.code}${o.fxMismatch ? "(FX!)" : ""}`).join(", ")}`);
console.log("  Buffer default:", buf.pick.code, `(risk ${buf.pick.risk_level})`, "| with MM:", bufMM.pick.code, `(risk ${bufMM.pick.risk_level})`);
