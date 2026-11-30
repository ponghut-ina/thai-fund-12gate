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

assert.strictEqual(byKeyGold.GOLD?.code, "PRINCIPAL iGOLD-E", "GOLD slot should pick PRINCIPAL iGOLD-E");
assert(byKeyGold.GLOBAL && byKeyGold.GLOBAL.eligibility === "ELIGIBLE" && byKeyGold.GLOBAL.share_class === "E-Class", "GLOBAL slot should pick an ELIGIBLE E-Class fund");
assert(["MSCI_WORLD", "MSCI_ACWI"].includes(byKeyGold.GLOBAL.overlap_profile), "GLOBAL slot must be MSCI_WORLD or MSCI_ACWI");
assert(byKeyGold.GLOBAL.quality_score >= 80, "GLOBAL pick should have Quality Score >= 80");
assert(byKeyGold.US && byKeyGold.US.eligibility === "ELIGIBLE", "US slot must pick an ELIGIBLE fund");
assert.strictEqual(byKeyGold.BUFFER?.code, "KKP INRMF", "BUFFER RMF slot should pick KKP INRMF");
assert.strictEqual(byKeyGold.ESG?.code, "KKP GB THAI ESG", "ESG BOND slot should pick KKP GB THAI ESG");

const sumGold = api.computeBundleSummary(resGold, prefsGold, 20000);
assert.strictEqual(sumGold.eqPct + sumGold.bondPct + sumGold.goldPct, 100, "Asset weights must sum to 100%");
assert.strictEqual(sumGold.goldPct, 5);
assert(sumGold.maxOverlapPct < 80, `Overlap ${sumGold.maxOverlapPct}% must stay below 80%`);

// 2. Test Overlap Guard (< 80%) on 100% US/Global twins
const pickedPicks = resGold.filter(r => r.pick).map(r => r.pick);
for (let i = 0; i < pickedPicks.length; i++) {
  for (let j = i + 1; j < pickedPicks.length; j++) {
    const ov = api.pairOverlapPct(pickedPicks[i], pickedPicks[j], rules.overlap_model);
    assert(ov < 80, `Pair ${pickedPicks[i].code} x ${pickedPicks[j].code} overlapped ${ov}% >= 80%`);
  }
}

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

// 5. Test Bundle A vs Bundle B Comparison (0% gold vs 10% gold)
const pNoGold = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, bondWrap: "RMF", esg: "BOND" });
const pGold10 = api.normalizeBuilderPrefs({ eq: 65, gold: 10, world: 60, bondWrap: "RMF", esg: "BOND" });
const snapA = api.snapshotBundle("Bundle A", pNoGold, api.runBuilder(pNoGold, {}), 20000);
const snapB = api.snapshotBundle("Bundle B", pGold10, api.runBuilder(pGold10, {}), 20000);
assert.strictEqual(snapA.summary.goldPct, 0);
assert.strictEqual(snapB.summary.goldPct, 10);
assert(snapA.summary.qualityScore > 0 && snapB.summary.qualityScore > 0);
assert(snapA.summary.allInCostPct > 0 && snapB.summary.allInCostPct > 0);

console.log("[PASS] Phase 2 Combiner JS Suite OK");
console.log("  Core 70/30:", snapA.slots.map(s => `${s.key}=${s.code}(Q${s.quality_score})`).join(" | "), `=> WQ=${snapA.summary.qualityScore}, Cost=${snapA.summary.allInCostPct}%`);
console.log("  Gold 65/25/10:", snapB.slots.map(s => `${s.key}=${s.code}(Q${s.quality_score})`).join(" | "), `=> WQ=${snapB.summary.qualityScore}, Cost=${snapB.summary.allInCostPct}%`);
console.log("  Spillover SCBAM (950k/1M, 8.4k/mo):", `remain=${scbSpill.remain}, months=${scbSpill.monthsToCap}, next=${scbSpill.overflowPicks[0].overflow.code}`);
