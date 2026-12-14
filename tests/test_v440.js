// v4.4.0 regression tests for the v4.2.2 UI audit (index.html)
// (a) BALANCED-only portfolio in Tab 2  (b) 65/25/10 rebalance band  (c) rankMode reset by presets
// (d) SINGLE_AMC follows the hedge-cost what-if  (e) user text is escaped (toast / feeds / sentinel)
// + E-type classes in the E cap, cost basis, bundle cost denominators, tax quotas, notices
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");

function load() {
  const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => ({ id, value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } }, setAttribute() {}, addEventListener() {},
    scrollIntoView() {}, focus() {}, select() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } });
  const listeners = {};
  const store = {};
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
  const api = sandbox.window.__TF12G_TEST__;
  const target = (classes, dataset = {}, extra = {}) => ({ id: "", classList: { contains: c => classes.includes(c) }, dataset, textContent: extra.text || "",
    closest(sel) { return sel.split(",").map(x => x.trim()).some(x => x.startsWith(".") && classes.includes(x.slice(1))) ? this : null; } });
  const fire = (type, t) => (listeners[type] || []).forEach(fn => fn({ target: t, key: "", preventDefault() {}, stopPropagation() {} }));
  return { html, api, els, store, target, fire };
}

const fund = (o) => ({
  eligibility: "ELIGIBLE", verdict: "PASS", peer_bucket: "EQUITY", asset_type: "EQUITY", invest_country_flag: "1",
  data_confidence_pct: 100, share_class: "A-Class", gates: [], aum_thb_m: 5000,
  quality_breakdown: { cost: { score: 74, raw: 0.5, weight: 40 }, td: { score: 90, weight: 25 }, mdd: { score: 80, weight: 15 }, peer_ret: { score: 80, weight: 10 }, aum: { score: 100, weight: 10 } },
  ...o
});

// ------------------------------------------------------------------ (a) BALANCED-only portfolio
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [fund({ code: "KKP BL30", amc: "KKPAM", category: "BALANCED", asset_type: "MIXED", peer_bucket: "BALANCED" })], last_sync: "-" };
  st.builder = null;
  st.holdings = [{ code: "KKP BL30", bucket: "BALANCED", amount: 100000, dca: 100 }];
  st.dcaBudget = 10000;
  const m = api.computePortfolioMetrics();
  assert.strictEqual(Math.round(m.eqPct), 30);
  const plan = api.monthlyDcaPlan(m);
  assert.strictEqual(plan.mode, "bond_over");
  assert.strictEqual(plan.cannotRebalance, true, "a balanced fund cannot lift equity to 70%");
  assert.strictEqual(plan.per["KKP BL30"], 10000, "the DCA budget is not dropped to 0 baht");
  try { api.updatePortfolioCalculations(); } catch (e) { /* charts / later panels are not needed here */ }
  const adv = els.rebalanceAdviceBox.innerHTML;
  assert(!adv.includes("อยู่ในกรอบ"), "must not say the portfolio is inside the band");
  assert(adv.includes("นอกกรอบ") && adv.includes("10,000"), adv.slice(0, 300));
  api.renderKPIs();
  assert(els.kpiPortAction.textContent.includes("ต้องเพิ่มกองหุ้น"), els.kpiPortAction.textContent);

  // budget set but no fund has a usable asset type -> explicit message, never "อยู่ในกรอบ" with 0 baht
  st.holdings = [{ code: "XYZ", bucket: "OTHER", amount: 0, dca: 100 }];
  const p2 = api.monthlyDcaPlan(api.computePortfolioMetrics());
  assert.strictEqual(p2.allocated, 0);
  try { api.updatePortfolioCalculations(); } catch (e) { /* ignore */ }
  assert(!els.rebalanceAdviceBox.innerHTML.includes("อยู่ในกรอบ"));
  assert(els.rebalanceAdviceBox.innerHTML.includes("ยังจัดสรรเงิน DCA ไม่ได้"));

  // balanced + separate equity / bond funds: the balanced fund is shown as not receiving DCA, budget fully used
  st.holdings = [
    { code: "EQ-A", bucket: "EQUITY", amount: 70000, dca: 100 },
    { code: "BD-A", bucket: "BOND", amount: 20000, dca: 100 },
    { code: "KKP BL30", bucket: "BALANCED", amount: 10000, dca: 100 }];
  const p3 = api.monthlyDcaPlan(api.computePortfolioMetrics());
  assert.strictEqual(p3.mode, "normal");
  assert.strictEqual(p3.per["EQ-A"] + p3.per["BD-A"], 10000);
}

// ------------------------------------------------------------------ (b) 65/25/10: band is ±5 on both sides
// v4.4.3: the target is the mix chosen in Tab 2 (default = the Tab 3 set), so a 65/25/10 set targets 65/25/10
{
  const { api } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.builder = api.normalizeBuilderPrefs({ eq: 65, gold: 10 });
  st.portTarget = { mode: "SYNC" };
  st.dcaBudget = 10000;
  const set = (eq, bd, gd) => { st.holdings = [
    { code: "EQ", bucket: "EQUITY", amount: eq, dca: 100 }, { code: "BD", bucket: "BOND", amount: bd, dca: 100 }, { code: "GD", bucket: "GOLD", amount: gd, dca: 100 }]; };
  const mode = () => api.monthlyDcaPlan(api.computePortfolioMetrics()).mode;
  const t = api.rebalanceTargets(true);
  assert.deepStrictEqual([t.eqTarget, t.bondTarget, t.goldTargetPct], [65, 25, 10]);
  set(65, 25, 10); assert.strictEqual(mode(), "normal");
  set(71, 19, 10); assert.strictEqual(mode(), "eq_over", "71% > 65 + 5 — before v4.4.0 this waited until 75%");
  set(61, 29, 10); assert.strictEqual(mode(), "normal", "29% bond is inside 25 ± 5 — before v4.4.0 any bond > 30% fired");
  set(59, 31, 10); assert.strictEqual(mode(), "bond_over");
  const plan = (set(65, 25, 10), api.monthlyDcaPlan(api.computePortfolioMetrics()));
  assert.deepStrictEqual([plan.per.EQ, plan.per.BD, plan.per.GD], [6500, 2500, 1000]);
  // no gold: 70/30 with the same ±5 both ways
  st.builder = api.normalizeBuilderPrefs({ eq: 70, gold: 0 });
  const set2 = (eq, bd) => { st.holdings = [{ code: "EQ", bucket: "EQUITY", amount: eq, dca: 100 }, { code: "BD", bucket: "BOND", amount: bd, dca: 100 }]; };
  set2(66, 34); assert.strictEqual(mode(), "normal");
  set2(64, 36); assert.strictEqual(mode(), "bond_over");
  set2(76, 24); assert.strictEqual(mode(), "eq_over");
}

// ------------------------------------------------------------------ (c) rankMode: presets reset it, toggle shows/sets it
{
  const { api, target, fire } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.holdings = [];
  st.builder = api.normalizeBuilderPrefs({ ...api.BUILDER_PRESETS.core70, rankMode: "COST" });   // after "ต้นทุนต่ำสุด"
  try { fire("click", target(["builder-preset"], { preset: "acwiUh65" }, { text: "65/25/10 DCA ACWI-UH" })); } catch (e) { /* render of empty tab */ }
  assert.strictEqual(st.builder.rankMode, "QUALITY", "a preset starts from quality ranking again");
  assert.strictEqual(api.activePresetKey(st.builder), "acwiUh65");
  try { fire("click", target(["rank-mode-btn"], { rankMode: "COST" })); } catch (e) { /* ignore */ }
  assert.strictEqual(st.builder.rankMode, "COST", "the visible toggle switches to cost ranking");
  try { fire("click", target(["builder-preset"], { preset: "core70" }, { text: "70/30 Core" })); } catch (e) { /* ignore */ }
  assert.strictEqual(st.builder.rankMode, "QUALITY");
  assert.strictEqual(api.activePresetKey(api.normalizeBuilderPrefs({ ...api.BUILDER_PRESETS.core70, amcMode: "SINGLE_AMC" })), null);
}

// ------------------------------------------------------------------ (d) SINGLE_AMC picks the AMC by the same score the slots use
{
  const { api } = load();
  const st = api.state;
  st.overlapModel = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8")).overlap_model;
  st.holdings = [];
  const mkW = (code, amc, fx, q) => fund({ code, amc, uid: `${code}|${code}`, category: "GLOBAL_US_INDEX", overlap_profile: "MSCI_WORLD", fx_class: fx, quality_score: q });
  st.universe = { funds: [mkW("AAM-WORLD-H", "AAM", "HEDGED", 85), mkW("BAM-WORLD-UH", "BAM", "UNHEDGED", 80)], last_sync: "-" };
  const base = { eq: 100, gold: 0, world: 100, esg: "NONE", amcMode: "SINGLE_AMC" };
  const amcOf = p => api.runBuilder(api.normalizeBuilderPrefs(p), {}).filter(r => r.pick).map(r => r.pick.amc).join(",");
  assert.strictEqual(amcOf({ ...base, hedgeCostOn: false }), "AAM");
  assert.strictEqual(amcOf({ ...base, hedgeCostOn: true, hedgeCostPct: 5 }), "BAM",
    "with a 5%/yr hedge cost the hedged AMC's what-if score drops below the unhedged one");
}

// ------------------------------------------------------------------ (e) escaping
{
  const { api, els } = load();
  const st = api.state;
  const evil = '<img src=x onerror="alert(1)">';
  api.showToast(`${evil} อยู่ในพอร์ตแล้ว`);
  assert(!els.toastContainer.innerHTML.includes("<img"), els.toastContainer.innerHTML);
  assert(els.toastContainer.innerHTML.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));

  st.universe = { funds: [fund({ code: evil, amc: "<b>AMC</b>", category: "GLOBAL_US_INDEX", in_portfolio: true, verdict: "HARD_FAIL", policy_changed: evil })], last_sync: "-" };
  st.changelog = [{ type: "WATCH", code: evil, title: evil, detail: evil, timestamp: evil }];
  st.flowFilter = "ALL";
  api.renderFlowFeed();
  assert(!els.flowFeedList.innerHTML.includes("<img"), "flow feed");
  api.renderTodaySpotlight();
  assert(!els.todaySpotlightList.innerHTML.includes("<img"), "today spotlight");
  api.renderHardFailSentinel();
  assert(!els.hardFailStatusBody.innerHTML.includes("<img") && !els.hardFailStatusBody.innerHTML.includes("<b>AMC"), "hard-fail sentinel");

  // the real add-fund path (#addFundInput -> addHolding -> toast)
  st.universe = { funds: [], last_sync: "-" };
  st.holdings = [];
  st.changelogRaw = [];
  try { api.addHolding(evil, "EQUITY"); } catch (e) { /* later panels need the full page */ }
  try { api.addHolding(evil, "EQUITY"); } catch (e) { /* second add -> "อยู่ในพอร์ตแล้ว" toast */ }
  assert(!els.toastContainer.innerHTML.includes("<img"), els.toastContainer.innerHTML);
}

// ------------------------------------------------------------------ E-type classes in the E cap + cost basis
{
  const { api } = load();
  const st = api.state;
  st.universe = { funds: [
    fund({ code: "SCBWORLD(E)", amc: "SCBAM", share_class: "E-Class", category: "GLOBAL_US_INDEX", overlap_profile: "MSCI_WORLD" }),
    fund({ code: "SCBRMWORLD(E)", amc: "SCBAM", share_class: "RMF", category: "RMF", overlap_profile: "MSCI_WORLD" }),
    fund({ code: "SCBTB(ThaiESGE)", amc: "SCBAM", share_class: "ThaiESG", category: "THAI_ESG_ESGX", asset_type: "BOND", peer_bucket: "BOND" }),
    fund({ code: "SCBWORLD(A)", amc: "SCBAM", share_class: "A-Class", category: "GLOBAL_US_INDEX", overlap_profile: "MSCI_WORLD" })], last_sync: "-" };
  st.holdings = [
    { code: "SCBWORLD(E)", bucket: "EQUITY", amount: 300000, dca: 100 },
    { code: "SCBRMWORLD(E)", bucket: "EQUITY", amount: 400000, dca: 100 },
    { code: "SCBTB(ThaiESGE)", bucket: "BOND", amount: 200000, dca: 100 },
    { code: "SCBWORLD(A)", bucket: "EQUITY", amount: 500000, dca: 100 }];
  st.eClassCost = {};
  const u = api.eClassUsage();
  assert.strictEqual(u.SCBAM.market, 900000, "RMF (E) and ThaiESGE count toward the SCBAM E cap; the A class does not");
  assert(api.eClassFullAmcs().has("SCBAM"), "900k of 1M = 90% -> near full (was 30% before v4.4.0)");
  st.eClassCost = { SCBAM: 700000 };
  assert.strictEqual(api.eClassUsage().SCBAM.used, 700000);
  assert(!api.eClassFullAmcs().has("SCBAM"), "with a 700k cost basis it is 70% used");
  st.eClassCost = {};
  // spillover: an E-type RMF pick counts, and its overflow fund is never another E-type class
  const res = [{ slot: { key: "BUFFER", weight: 100, bucket: "EQUITY", dca: 100 }, pick: st.universe.funds[1] }];
  const sp = api.computeSpilloverPlan(res, api.normalizeBuilderPrefs({}), 0);
  assert.strictEqual(sp.length, 1);
  assert.strictEqual(sp[0].currentHeld, 900000);
  sp[0].overflowPicks.forEach(op => assert(!op.overflow || !api.isETypeClass(op.overflow)));
}

// ------------------------------------------------------------------ bundle summary: one denominator, quotas, notices
{
  const { api } = load();
  const st = api.state;
  st.universe = { funds: [], last_sync: "-" };
  st.holdings = [];
  const A = fund({ code: "A", amc: "X", all_in_cost_pct: 0.5, ter_pct: 0.3, quality_score: 80 });
  const B = fund({ code: "B", amc: "X", all_in_cost_pct: 1.0, ter_pct: null, ter_est_pct: 0.8, quality_score: 70 });
  const res = [{ slot: { key: "A", weight: 50, bucket: "EQUITY" }, pick: A }, { slot: { key: "B", weight: 50, bucket: "EQUITY" }, pick: B }];
  const s = api.computeBundleSummary(res, api.normalizeBuilderPrefs({}), 0);
  assert.strictEqual(s.allInCostPct, 0.75);
  assert.strictEqual(s.terPct, 0.55, "TER uses the same funds as All-in (estimate for B), not only A");
  assert.strictEqual(s.terEstimatedPct, 50);
  assert.strictEqual(s.costCoveragePct, 100);

  // tax quotas: split across the wrapper's slots and reported as the real mix of the lump sum
  const EQ = fund({ code: "EQ", amc: "X", quality_score: 80, all_in_cost_pct: 0.4 });
  const R1 = fund({ code: "R1", amc: "X", quality_score: 60, all_in_cost_pct: 0.6, asset_type: "BOND", peer_bucket: "BOND" });
  const R2 = fund({ code: "R2", amc: "X", quality_score: 60, all_in_cost_pct: 0.6, asset_type: "BOND", peer_bucket: "BOND" });
  const ESG = fund({ code: "ESG", amc: "X", quality_score: 50, all_in_cost_pct: 0.7, asset_type: "BOND", peer_bucket: "BOND" });
  const res2 = [
    { slot: { key: "EQ", weight: 70, bucket: "EQUITY" }, pick: EQ },
    { slot: { key: "R1", weight: 15, bucket: "BOND", taxType: "RMF" }, pick: R1 },
    { slot: { key: "R2", weight: 15, bucket: "BOND", taxType: "RMF" }, pick: R2 },
    { slot: { key: "ESG", weight: null, bucket: "BOND", lumpSum: true, taxType: "THAIESG" }, pick: ESG }];
  const s2 = api.computeBundleSummary(res2, api.normalizeBuilderPrefs({ lumpSum: 100000, rmfQuota: 100000, esgQuota: 50000 }), 0);
  const lump = Object.fromEntries(s2.allocations.map(a => [a.key, a.lumpBaht]));
  assert.deepStrictEqual(lump, { EQ: 70000, R1: 50000, R2: 50000, ESG: 50000 }, "RMF quota split 50/50, not 100k to each RMF slot");
  assert.strictEqual(s2.quotaAdjusted, true);
  assert.deepStrictEqual([s2.eqPct, s2.bondPct], [70, 30], "target mix unchanged");
  assert.deepStrictEqual([s2.actual.lumpTotal, s2.actual.eqPct, s2.actual.bondPct], [220000, 31.8, 68.2]);
  assert.strictEqual(s2.actual.qualityScore, Math.round(((70000 * 80 + 100000 * 60 + 50000 * 50) / 220000) * 10) / 10);
  // single RMF slot keeps the old rule: max(own share, quota)
  const s3 = api.computeBundleSummary(res2.filter(r => r.slot.key !== "R2"), api.normalizeBuilderPrefs({ lumpSum: 1000000, rmfQuota: 100000 }), 0);
  assert.strictEqual(s3.allocations.find(a => a.key === "R1").lumpBaht, Math.round(1000000 * 15 / 85));
  assert.strictEqual(s3.quotaAdjusted, false);

  // not-PASS notice + RMF / Thai ESG lock-in notice
  const P = fund({ code: "PX", amc: "X", verdict: "INCOMPLETE", proxy_quality: { from: "PX-A", quality: 62, conf: 80, borrowed: ["cost"] }, quality_score: 62 });
  const I = fund({ code: "IN", amc: "X", verdict: "INCOMPLETE", quality_score: 55 });
  const s4 = api.computeBundleSummary([{ slot: { key: "P", weight: 60, bucket: "EQUITY" }, pick: P }, { slot: { key: "I", weight: 40, bucket: "BOND", taxType: "RMF" }, pick: I }], api.normalizeBuilderPrefs({}), 0);
  assert.strictEqual(s4.qualityWarn, true);
  assert.deepStrictEqual([s4.belowPass, s4.proxyCodes.join(), s4.incompleteCodes.join(), s4.hasRmf], [true, "PX", "IN", true]);
  const html = api.bundleNoticesHtml(s4);
  assert(html.includes("ไม่ใช่ชุด PASS") && html.includes("PX") && html.includes("IN"));
  assert(html.includes("RMF") && html.includes("55 ปี") && html.includes("Switch"));
  assert.strictEqual(api.bundleNoticesHtml(s), "", "a clean PASS set shows no notice");
  const esgOnly = api.taxLockNoticeHtml({ esg: true });
  assert(esgOnly.includes("2567–2569") && esgOnly.includes("8 ปี") && !esgOnly.includes("55 ปี"));
}

// ------------------------------------------------------------------ Tab 2 tax notice follows the holdings
{
  const { api } = load();
  const st = api.state;
  st.universe = { funds: [fund({ code: "SCBRMWORLD(E)", amc: "SCBAM", share_class: "RMF", category: "RMF" })], last_sync: "-" };
  st.holdings = [{ code: "SCBRMWORLD(E)", bucket: "EQUITY", amount: 0, dca: 100 }];
  assert.deepStrictEqual(JSON.parse(JSON.stringify(api.holdingsTaxFlags())), { rmf: true, esg: false });
  st.holdings = [{ code: "K-USA-A(A)", bucket: "EQUITY", amount: 0, dca: 100 }];
  assert.deepStrictEqual(JSON.parse(JSON.stringify(api.holdingsTaxFlags())), { rmf: false, esg: false });
}

console.log("test_v440.js OK");
