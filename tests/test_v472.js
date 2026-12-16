// v4.7.2: Tab 2 says how much new money brings the over-weight side back into the band, and how much reaches the target exactly
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => { const cls = new Set(["hidden"]); return { id, value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {}, style: {},
    classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => (on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (on ? cls.add(c) : cls.delete(c))), contains: c => cls.has(c) },
    setAttribute() {}, addEventListener() {}, scrollIntoView() {}, focus() {}, select() {}, getContext() { return null; },
    querySelector() { return null; }, querySelectorAll() { return []; } }; };
  const store = {};
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener() {}, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  return { api: sandbox.window.__TF12G_TEST__, els };
}
const hold = (eq, bd, gd) => [{ code: "EQ", bucket: "EQUITY", amount: eq, dca: 100 }, { code: "BD", bucket: "BOND", amount: bd, dca: 100 },
  ...(gd == null ? [] : [{ code: "GD", bucket: "GOLD", amount: gd, dca: 100 }])];
const plain = v => JSON.parse(JSON.stringify(v));

// ------------------------------------------------------------------ the user's case: 90k stocks / 210k bonds / gold fund at 0, target 75/15/10, DCA 24,500
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.portTarget = { mode: "PRESET", eq: 75, gold: 10 };
  st.dcaBudget = 24500;
  st.holdings = hold(90000, 210000, 0);
  const m = api.computePortfolioMetrics();
  const plan = api.monthlyDcaPlan(m);
  assert.strictEqual(plan.mode, "bond_over");
  assert.deepStrictEqual([plan.per.EQ, plan.per.BD, plan.per.GD], [22050, 0, 2450], "90% stocks / 10% gold, bonds paused");
  const p = plain(api.rebalancePath(m, plan.targets, plan));
  assert.strictEqual(p.side, "BOND");
  assert.strictEqual(p.edgePct, 20);
  assert.strictEqual(p.toBand, 750000, "210k / 20% − 300k");
  assert.strictEqual(p.monthsToBand, 31, "750k / 24.5k = 30.6");
  assert.deepStrictEqual(p.exact, { total: 1100000, need: { EQUITY: 960000, BOND: 0, GOLD: 140000 } }, "210k / 15% = 1.4M total");
  try { api.updatePortfolioCalculations(); } catch (e) { /* chart */ }
  const box = els.rebalanceAdviceBox.innerHTML;
  for (const txt of ["750,000 บาท", "~31 เดือน", "1,100,000 บาท", "หุ้น +960,000", "ทอง +140,000", "≤ 20%", "75/15/10"]) assert(box.includes(txt), `advice shows ${txt}`);
  assert(!box.includes("~40 เดือน"), "old estimate (960k ÷ full DCA) is gone");

  // simulate the plan month by month: bonds are inside the band after 31 months
  let e = 90000, b = 210000, g = 0, months = 0;
  while (b / (e + b + g) > 0.20 + 1e-9) { e += 22050; g += 2450; months += 1; }
  assert.strictEqual(months, 31);
}

// ------------------------------------------------------------------ no gold in the target; and stocks over the band
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.portTarget = { mode: "PRESET", eq: 70, gold: 0 };
  st.dcaBudget = 10000;
  st.holdings = hold(64000, 36000);
  let m = api.computePortfolioMetrics(), plan = api.monthlyDcaPlan(m);
  let p = plain(api.rebalancePath(m, plan.targets, plan));
  assert.strictEqual(plan.mode, "bond_over");
  assert.strictEqual(p.toBand, Math.round(36000 / 0.35 - 100000));
  assert.deepStrictEqual(p.exact.need, { EQUITY: 20000, BOND: 0, GOLD: 0 }, "36k / 30% = 120k → stocks 84k");

  st.holdings = hold(85000, 15000);
  m = api.computePortfolioMetrics(); plan = api.monthlyDcaPlan(m);
  p = plain(api.rebalancePath(m, plan.targets, plan));
  assert.strictEqual(plan.mode, "eq_over");
  assert.strictEqual(p.side, "EQUITY");
  assert.strictEqual(p.toBand, Math.round(85000 / 0.75 - 100000));
  assert.strictEqual(p.monthsToBand, Math.ceil(p.toBand / 10000));
  assert.deepStrictEqual(p.exact.need, { EQUITY: 0, BOND: Math.round(0.3 * (85000 / 0.7) - 15000), GOLD: 0 });
  try { api.updatePortfolioCalculations(); } catch (e) { /* chart */ }
  assert(els.rebalanceAdviceBox.innerHTML.includes("หุ้นจะกลับเข้ากรอบ (≤ 75%)"));

  // inside the band: no path
  st.holdings = hold(70000, 30000);
  m = api.computePortfolioMetrics(); plan = api.monthlyDcaPlan(m);
  assert.strictEqual(api.rebalancePath(m, plan.targets, plan), null);
  // no DCA budget: amounts still shown, months left out
  st.dcaBudget = 0; st.holdings = hold(64000, 36000);
  m = api.computePortfolioMetrics(); plan = api.monthlyDcaPlan(m);
  assert.strictEqual(api.rebalancePath(m, plan.targets, plan).monthsToBand, null);
}
console.log("test_v472.js OK");
