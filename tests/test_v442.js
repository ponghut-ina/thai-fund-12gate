// v4.4.2: stale-NAV banner, "+ไม่ทราบ TER กองหลัก" chip, TD fallback parity, E-Class cap wording
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");

function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => ({ id, value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {}, style: {}, hidden: true,
    classList: { add() {}, remove() {}, toggle(c, on) { if (c === "hidden") els[id].hidden = !!on; }, contains() { return false; } },
    setAttribute() {}, addEventListener() {}, scrollIntoView() {}, focus() {}, select() {}, getContext() { return null; },
    querySelector() { return null; }, querySelectorAll() { return []; } });
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener: () => {}, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  return { api: sandbox.window.__TF12G_TEST__, els };
}
const fund = o => ({ eligibility: "ELIGIBLE", verdict: "PASS", peer_bucket: "EQUITY", asset_type: "EQUITY", data_confidence_pct: 100,
  share_class: "A-Class", gates: [], aum_thb_m: 5000, quality_score: 80, ...o });

assert(/v4\.\d+\.\d+ Hybrid/.test(html), "version label");

// ------------------------------------------------------------------ stale-NAV banner (> 7 days between sync and newest NAV)
{
  const { api, els } = load();
  const u = d => ({ last_sync: "2026-12-09 22:34 ICT", funds: [fund({ code: "A", nav_date: d }), fund({ code: "B", nav_date: "2026-10-30" }), fund({ code: "C" })] });
  let info = api.navFreshness(u("2026-11-26"));
  assert.deepStrictEqual([info.maxNavDate, info.gapDays, info.stale], ["2026-11-26", 13, true], "the Dec-2026 SEC outage");
  info = api.navFreshness(u("2026-12-01"));
  assert.deepStrictEqual([info.gapDays, info.stale], [8, true]);
  info = api.navFreshness(u("2026-12-02"));
  assert.deepStrictEqual([info.gapDays, info.stale], [7, false], "exactly 7 days is still fresh");
  assert.strictEqual(api.navFreshness({ last_sync: null, funds: [] }).stale, false);

  // per fund: older than the newest NAV by more than 14 days
  assert.strictEqual(api.fundNavStaleDays({ nav_date: "2026-10-30" }, "2026-11-26"), 27);
  assert.strictEqual(api.fundNavStaleDays({ nav_date: "2026-11-12" }, "2026-11-26"), null, "14 days is not flagged");
  assert.strictEqual(api.fundNavStaleDays({ nav_date: "2026-11-11" }, "2026-11-26"), 15);
  assert.strictEqual(api.fundNavStaleDays({}, "2026-11-26"), null);

  api.state.universe = u("2026-11-26");
  const r = api.renderNavFreshness();
  assert.strictEqual(r.stale, true);
  assert.strictEqual(els.staleNavNotice.hidden, false, "banner shown");
  assert(els.staleNavNotice.innerHTML.includes("2026-11-26") && els.staleNavNotice.innerHTML.includes("13 วัน"));
  assert(els.staleNavNotice.innerHTML.includes("1 กอง"), "B is 27 days behind");
  assert(els.syncStatusBadge.textContent.includes("NAV ล่าสุด 2026-11-26"));
  assert(api.qualityBadgeHtml(api.state.universe.funds[1]).includes("NAV เก่า (2026-10-30)"));
  assert(!api.qualityBadgeHtml(api.state.universe.funds[0]).includes("NAV เก่า"));
  api.state.universe = u("2026-12-05");
  api.renderNavFreshness();
  assert.strictEqual(els.staleNavNotice.hidden, true, "banner hidden when NAVs are fresh");
}

// ------------------------------------------------------------------ "+ไม่ทราบ TER กองหลัก"
{
  const { api } = load();
  const unknown = fund({ code: "ACT-FEEDER", master_fund: "Some Active Fund", cost_components: { ter_pct: 1.2, master_ter_pct: null, master_ticker: null } });
  const known = fund({ code: "IDX-FEEDER", master_fund: "iShares MSCI World ETF", cost_components: { ter_pct: 0.1, master_ter_pct: 0.24, master_ticker: "URTH" } });
  const thai = fund({ code: "THAI", cost_components: { ter_pct: 0.5 } });
  assert.strictEqual(api.unknownMasterTer(unknown), true);
  assert.strictEqual(api.unknownMasterTer(known), false);
  assert.strictEqual(api.unknownMasterTer(thai), false, "no master fund -> no chip");
  assert.strictEqual(api.unknownMasterTer(fund({ code: "OLD" })), false, "older data without cost_components");
  const chip = api.qualityBadgeHtml(unknown);
  assert(chip.includes("+ไม่ทราบ TER กองหลัก") && chip.includes("ยังไม่รวม TER กองหลัก (ตรวจใน Fact Sheet)"));
  assert(!api.qualityBadgeHtml(known).includes("ไม่ทราบ TER"));
  assert(api.costBreakdownNote(unknown).includes("ยังไม่รวม TER กองหลัก"));
}

// ------------------------------------------------------------------ client TD fallback follows the pipeline
{
  const { api } = load();
  const act = api.ensureV4ClientFields({ code: "ACT", category: "BALANCED", asset_type: "MIXED", management_style: "AN", ter_pct: 1.0, aum_thb_m: 2000, td_pct: 5.0 });
  assert.strictEqual(act.quality_breakdown.td.score, 100, "active fund beating its benchmark is not penalised");
  const idx = api.ensureV4ClientFields({ code: "IDX", category: "GLOBAL_US_INDEX", asset_type: "EQUITY", ter_pct: 0.15, aum_thb_m: 2000, td_pct: 3.0 });
  assert.strictEqual(idx.quality_breakdown.td.score, 40);
  const gold = api.ensureV4ClientFields({ code: "GLD", category: "GOLD_SATELLITE", asset_type: "EQUITY", ter_pct: 0.5, aum_thb_m: 2000, td_pct: 3.0 });
  assert.strictEqual(gold.quality_breakdown.td.score, 40);
}

// ------------------------------------------------------------------ E-Class cap wording follows the prospectus
{
  assert(!html.includes("ยอดเงินที่ซื้อสะสม (ต้นทุน)"), "old cost-basis wording removed");
  assert(html.includes("มูลค่าหน่วยลงทุนคงเหลือ + มูลค่าการสั่งซื้อสุทธิ + มูลค่าการสับเปลี่ยนเข้าสุทธิ"));
  assert(html.includes("300,000") && html.includes("ต่อผู้สนับสนุนการขาย") && html.includes("-ES"));
  const { api, els } = load();
  const st = api.state;
  st.universe = { last_sync: "-", funds: [
    fund({ code: "SCBWORLD(E)", amc: "SCBAM", share_class: "E-Class", category: "GLOBAL_US_INDEX" }),
    fund({ code: "SCBTB(ThaiESGE)", amc: "SCBAM", share_class: "ThaiESG", category: "THAI_ESG_ESGX" })] };
  st.holdings = [{ code: "SCBWORLD(E)", bucket: "EQUITY", amount: 500000, dca: 100 }, { code: "SCBTB(ThaiESGE)", bucket: "BOND", amount: 120000, dca: 100 }];
  st.eClassCost = {};
  const u = api.eClassUsage().SCBAM;
  assert.deepStrictEqual([u.market, u.taxMarket, u.used], [620000, 120000, 620000]);
  st.eClassCost = { SCBAM: 650000 };
  assert.strictEqual(api.eClassUsage().SCBAM.used, 650000, "balance typed from the AMC app wins");
  st.eClassCost = {};
  try { api.renderEClassMonitor(); } catch (e) { /* DCA plan helpers */ }
  const out = els.eClassBarsContainer.innerHTML;
  assert(out.includes("กองลดหย่อนภาษี e-Class: 120,000 / 300,000 บาท"), out.slice(0, 200));
  assert(out.includes("มูลค่าคงเหลือคลาส E ที่ SCBAM ตามแอป"));
}

console.log("test_v442.js OK");
