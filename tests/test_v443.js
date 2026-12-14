// v4.4.3: Tab 2 target mix — follow Tab 3 (default), presets, custom; used by the band, the DCA split and the chart
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");

function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => { const cls = new Set(["hidden"]); return { id, value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {}, style: {},
    classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => (on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (on ? cls.add(c) : cls.delete(c))), contains: c => cls.has(c) },
    setAttribute() {}, addEventListener() {}, scrollIntoView() {}, focus() {}, select() {}, getContext() { return null; },
    querySelector() { return null; }, querySelectorAll() { return []; } }; };
  const listeners = {}, store = {};
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); }, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  const target = (classes, dataset = {}) => ({ id: "", classList: { contains: c => classes.includes(c) }, dataset,
    closest(sel) { return sel.split(",").map(x => x.trim()).some(x => x.startsWith(".") && classes.includes(x.slice(1))) ? this : null; } });
  const fire = (type, t) => (listeners[type] || []).forEach(fn => { try { fn({ target: t, key: "", preventDefault() {}, stopPropagation() {} }); } catch (e) { /* later panels */ } });
  return { api: sandbox.window.__TF12G_TEST__, els, store, target, fire };
}
const plain = v => JSON.parse(JSON.stringify(v));
const hold = (eq, bd, gd) => [{ code: "EQ", bucket: "EQUITY", amount: eq, dca: 100 }, { code: "BD", bucket: "BOND", amount: bd, dca: 100 },
  ...(gd == null ? [] : [{ code: "GD", bucket: "GOLD", amount: gd, dca: 100 }])];

assert(/v4\.\d+\.\d+ Hybrid/.test(html));
for (const v of ["SYNC", "70/30/0", "80/20/0", "60/40/0", "65/25/10", "75/15/10", "CUSTOM"]) assert(html.includes(`data-port-target="${v}"`), v);
assert(!html.includes("เป้าหมาย 70/30</h3>") && !html.includes("Portfolio &amp; 70/30 DCA"), "no fixed 70/30 labels left");

// ------------------------------------------------------------------ default = follow the Tab 3 set
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.builder = api.normalizeBuilderPrefs({ eq: 75, gold: 10 });      // 75/15/10 DCA ACWI-UH (Long)
  assert.deepStrictEqual(plain(st.portTarget), { mode: "SYNC" });
  let t = api.rebalanceTargets(true);
  assert.deepStrictEqual([t.eqTarget, t.bondTarget, t.goldTargetPct], [75, 15, 10], "before v4.4.3 this showed 63/27/10");
  st.builder = api.normalizeBuilderPrefs({ eq: 70, gold: 0 });
  t = api.rebalanceTargets(true);
  assert.deepStrictEqual([t.eqTarget, t.bondTarget, t.goldTargetPct], [70, 30, 0], "follows a Tab 3 change");

  // the screenshot portfolio: bonds 210k, stocks 90k, gold 0, target 75/15/10
  st.builder = api.normalizeBuilderPrefs({ eq: 75, gold: 10 });
  st.dcaBudget = 24500;
  st.holdings = hold(90000, 210000, 0);
  const plan = api.monthlyDcaPlan(api.computePortfolioMetrics());
  assert.strictEqual(plan.mode, "bond_over");
  assert.deepStrictEqual([plan.per.EQ, plan.per.BD, plan.per.GD], [22050, 0, 2450], "90% to stocks, 10% kept for gold");
  try { api.updatePortfolioCalculations(); } catch (e) { /* charts */ }
  assert(els.rebalanceAdviceBox.innerHTML.includes("960,000"), "stocks needed = 210k × 75/15 − 90k (was 400,000 with a fixed 70/30 ratio)");
  assert(els.rebalanceAdviceBox.innerHTML.includes("75/15/10"));
  assert.strictEqual(els.allocChartTitle.textContent, "สัดส่วนสินทรัพย์จริง vs เป้าหมาย 75/15/10");
  assert.strictEqual(els.portTargetSyncLabel.textContent, "(75/15/10)");
  assert(els.portTargetNote.textContent.includes("ใช้ชุดในแท็บ 3"));
}

// ------------------------------------------------------------------ presets lock the target; custom numbers are clamped
{
  const { api, els, store, target, fire } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.holdings = hold(60000, 40000, 0);
  st.dcaBudget = 10000;
  st.builder = api.normalizeBuilderPrefs({ eq: 75, gold: 10 });
  fire("click", target(["port-target-btn"], { portTarget: "60/40/0" }));
  assert.deepStrictEqual(plain(st.portTarget), { mode: "PRESET", eq: 60, gold: 0 });
  assert.deepStrictEqual(JSON.parse(store.tf12g_port_target_v1), { mode: "PRESET", eq: 60, gold: 0 }, "saved in this browser");
  st.builder = api.normalizeBuilderPrefs({ eq: 80, gold: 0 });
  const t = api.rebalanceTargets(false);
  assert.deepStrictEqual([t.eqTarget, t.bondTarget], [60, 40], "a locked preset ignores Tab 3");
  assert.strictEqual(api.monthlyDcaPlan(api.computePortfolioMetrics()).mode, "normal");

  fire("click", target(["port-target-btn"], { portTarget: "CUSTOM" }));
  assert.deepStrictEqual(plain(st.portTarget), { mode: "CUSTOM", eq: 60, gold: 0 }, "custom starts from the current target");
  assert.strictEqual(els.portTargetCustom.classList.contains("hidden"), false, "custom inputs shown");
  els.portTargetEq.value = "50"; els.portTargetGold.value = "20";
  fire("change", { id: "portTargetEq", classList: { contains: c => c === "port-target-input" } });
  assert.deepStrictEqual(plain(st.portTarget), { mode: "CUSTOM", eq: 50, gold: 20 });
  assert.strictEqual(els.portTargetBondOut.textContent, "ตราสารหนี้ = 30%");
  assert.deepStrictEqual(plain(api.cleanPortTarget({ mode: "CUSTOM", eq: 95, gold: 50 })), { mode: "CUSTOM", eq: 70, gold: 30 });
  assert.deepStrictEqual(plain(api.cleanPortTarget({ mode: "CUSTOM", eq: "x", gold: -3 })), { mode: "CUSTOM", eq: 70, gold: 0 });
  assert.strictEqual(api.cleanPortTarget({ mode: "<b>" }), null);
  assert.strictEqual(api.cleanPortTarget("SYNC"), null);

  fire("click", target(["port-target-btn"], { portTarget: "SYNC" }));
  assert.deepStrictEqual(plain(st.portTarget), { mode: "SYNC" });
}

// ------------------------------------------------------------------ gold: target without a gold fund / gold fund without a target
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.dcaBudget = 10000;
  st.portTarget = { mode: "PRESET", eq: 75, gold: 10 };
  st.holdings = hold(75000, 25000);
  const t = api.rebalanceTargets(false);
  assert.deepStrictEqual([t.eqTarget, t.bondTarget, t.goldTargetPct, t.goldIgnored], [83.3, 16.7, 0, 10], "gold share spread over stocks / bonds");
  try { api.updatePortfolioCalculations(); } catch (e) { /* charts */ }
  assert(els.portTargetNote.textContent.includes("ยังไม่มีกองทอง"));
  st.portTarget = { mode: "PRESET", eq: 70, gold: 0 };
  st.holdings = hold(70000, 30000, 5000);
  const plan = api.monthlyDcaPlan(api.computePortfolioMetrics());
  assert.strictEqual(plan.per.GD, 0);
  try { api.updatePortfolioCalculations(); } catch (e) { /* charts */ }
  assert(els.portTargetNote.textContent.includes("กองทองในพอร์ตจะไม่ได้รับเงิน DCA"));
}

// ------------------------------------------------------------------ backup carries the target
{
  const { api, store } = load();
  store.tf12g_port_target_v1 = JSON.stringify({ mode: "PRESET", eq: 80, gold: 0 });
  const b = api.buildBackup();
  assert.deepStrictEqual(b.data.tf12g_port_target_v1, { mode: "PRESET", eq: 80, gold: 0 });
  const parsed = api.parseBackup({ format: "tf12g-backup", data: { tf12g_port_target_v1: { mode: "CUSTOM", eq: 120, gold: 5 } } });
  assert.deepStrictEqual(plain(parsed.data.tf12g_port_target_v1), { mode: "CUSTOM", eq: 95, gold: 5 });
  const bad = api.parseBackup({ format: "tf12g-backup", data: { tf12g_port_target_v1: { mode: "hack" }, tf12g_dca_v3: 1 } });
  assert.deepStrictEqual(plain(bad.skipped), ["tf12g_port_target_v1"]);
}

console.log("test_v443.js OK");
