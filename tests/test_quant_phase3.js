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
  console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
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
assert(api, "window.__TF12G_TEST__ missing");

// 1. Test computePairwiseCorrelation
const c1 = api.computePairwiseCorrelation([1, 2, 3, 4, 5, 6], [2, 4, 6, 8, 10, 12]);
assert.strictEqual(c1.r, 1.0);
assert.strictEqual(c1.n, 6);

const c2 = api.computePairwiseCorrelation([1, 2, 3, 4, 5, 6], [-2, -4, -6, -8, -10, -12]);
assert.strictEqual(c2.r, -1.0);

const cShort = api.computePairwiseCorrelation([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]);
assert.strictEqual(cShort.r, null, "< 6 overlap months must return null r");

// 2. Test synthetic anti-correlated 50/50 portfolio (Diversification Benefit > 0, lower vol)
const synQM = {
  risk_free_rate_pct: 2.0,
  months: ["2025-01","2025-02","2025-03","2025-04","2025-05","2025-06","2025-07","2025-08","2025-09","2025-10","2025-11","2025-12"],
  funds: {
    "A|A": { code: "FUND_A", n_months: 12, m_ret: [4, -6, 5, -5, 4, -4, 3, -5, 6, -3, 4, -2] },
    "B|B": { code: "FUND_B", n_months: 12, m_ret: [-2.2, 6.4, -3.5, 5.8, -2.4, 4.9, -1.5, 5.6, -4.4, 4.1, -2.3, 3.4] }
  }
};
const synItems = [{ code: "FUND_A", uid: "A|A", weight: 50 }, { code: "FUND_B", uid: "B|B", weight: 50 }];
const xrSyn2 = api.computePortfolioXray(synItems, synQM, { riskFreeRate: 2.0, rebalMode: "MONTHLY", dcaMonthly: 10000 });
const xrSyn4 = api.computePortfolioXray(synItems, synQM, { riskFreeRate: 4.0, rebalMode: "MONTHLY", dcaMonthly: 10000 });
assert.strictEqual(xrSyn2.insufficientData, false);
assert.strictEqual(xrSyn2.overlapMonths, 12);
assert(xrSyn2.corrMatrix[0][1].r < -0.9, `Expected strong negative correlation, got ${xrSyn2.corrMatrix[0][1].r}`);
assert(xrSyn2.divBenefitPct > 0, `Expected positive diversification benefit, got ${xrSyn2.divBenefitPct}`);
assert(xrSyn2.annVolPct < 5.0, `Expected low combined volatility, got ${xrSyn2.annVolPct}`);
assert(xrSyn2.sharpe > xrSyn4.sharpe, "Higher Risk-Free Rate must reduce Sharpe Ratio");

// 3. Test < 6 overlap months safe handling
const shortQM = {
  months: ["2026-07","2026-08","2026-09","2026-10","2026-11"],
  funds: {
    "A|A": { code: "FUND_A", n_months: 5, m_ret: [1, 2, 1, 2, 1] },
    "B|B": { code: "FUND_B", n_months: 5, m_ret: [0.5, 0.4, 0.5, 0.3, 0.4] }
  }
};
const xrShort = api.computePortfolioXray(synItems, shortQM, {});
assert.strictEqual(xrShort.insufficientData, true);
assert.strictEqual(xrShort.overlapMonths, 5);

// 4. Test real universe.json + quant_matrix.json (Core 70/30 vs Gold 65/25/10)
const universe = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "universe.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));
const qm = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "quant_matrix.json"), "utf8"));

api.state.universe = { ...universe, funds: universe.funds.map(api.scoreFundClient) };
api.state.overlapModel = rules.overlap_model;

const pCore = api.normalizeBuilderPrefs({ eq: 70, gold: 0, world: 60, bondWrap: "RMF", esg: "BOND" });
const pGold = api.normalizeBuilderPrefs({ eq: 65, gold: 10, world: 60, bondWrap: "RMF", esg: "BOND" });
const resCore = api.runBuilder(pCore, {});
const resGold = api.runBuilder(pGold, {});
const xrCore = api.computePortfolioXray(api.itemsFromBuilderResult(resCore), qm, { riskFreeRate: 2.0, rebalMode: "SEMI_ANNUAL", dcaMonthly: 20000 });
const xrGold = api.computePortfolioXray(api.itemsFromBuilderResult(resGold), qm, { riskFreeRate: 2.0, rebalMode: "SEMI_ANNUAL", dcaMonthly: 20000 });

// Real data depends on how far the bot's monthly-NAV backfill has got, so only check what the matrix can support.
for (const [name, xr] of [["Core", xrCore], ["Gold", xrGold]]) {
  assert.strictEqual(typeof xr.insufficientData, "boolean");
  if (xr.insufficientData) {
    assert(xr.overlapMonths < 6, `${name}: insufficientData must mean < 6 overlap months (got ${xr.overlapMonths})`);
    console.log(`  [SKIP] ${name}: quant matrix has only ${xr.overlapMonths} shared months for the builder picks (backfill still running)`);
    continue;
  }
  assert(xr.overlapMonths >= 6 && xr.overlapMonths <= 60, `${name}: overlapMonths ${xr.overlapMonths}`);
  assert(Number.isFinite(xr.sharpe), `${name}: Sharpe must be finite`);
  assert.strictEqual(xr.dcaSeries.totalInvested, xr.overlapMonths * 20000, `${name}: DCA invested = months x 20,000`);
}

console.log("[PASS] Phase 3 Quant X-Ray JS Suite OK");
if (!xrCore.insufficientData) console.log(`  Core 70/30 (${xrCore.overlapMonths}M): CAGR=${xrCore.cagrPct}%, Vol=${xrCore.annVolPct}%, Sharpe=${xrCore.sharpe}, MDD=${xrCore.trueMddPct}%, DivBenefit=${xrCore.divBenefitPct}%, DCA Final=${xrCore.dcaSeries.finalValue.toLocaleString()}`);
if (!xrGold.insufficientData) console.log(`  Gold 65/25/10 (${xrGold.overlapMonths}M): CAGR=${xrGold.cagrPct}%, Vol=${xrGold.annVolPct}%, Sharpe=${xrGold.sharpe}, MDD=${xrGold.trueMddPct}%, DivBenefit=${xrGold.divBenefitPct}%, DCA Final=${xrGold.dcaSeries.finalValue.toLocaleString()}`);
