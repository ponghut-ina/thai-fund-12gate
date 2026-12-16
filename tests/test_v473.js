// v4.7.3: score moves — Tab 1 list (bot moves / since start of month) + alert for funds in your portfolio (Tab 1 and Tab 2)
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => { const cls = new Set(); return { id, value: "", innerHTML: "", textContent: "", className: "", dataset: {}, style: {}, hidden: false,
    classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => (on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (on ? cls.add(c) : cls.delete(c))), contains: c => cls.has(c) },
    setAttribute() {}, addEventListener() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } }; };
  const listeners = {};
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); }, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  const click = (classes, dataset = {}, id = "") => (listeners.click || []).forEach(fn => { try { fn({ target: { id, dataset, classList: { contains: c => classes.includes(c) },
    closest(sel) { return sel.split(",").map(x => x.trim()).some(x => (x.startsWith(".") && classes.includes(x.slice(1))) || (x.startsWith("#") && x.slice(1) === id)) ? this : null; } } }); } catch (e) { /* other panels */ } });
  return { api: sandbox.window.__TF12G_TEST__, els, click };
}
const part = (score, weight, raw, extra = {}) => ({ score, weight, raw, status: score == null ? "NO_DATA" : "OK", ...extra });
const bd = mdd => ({ cost: part(90.67, 40, 0.248), td: part(100, 25, 0.31), mdd: part(mdd, 15, -9.85, { method: "percentile", peer_median: -1.21 }), peer_ret: part(44.25, 10, -0.23), aum: part(100, 10, 10567) });
const kkp = { code: "KKP GB THAI ESG", category: "THAI_ESG_ESGX", verdict: "PASS", quality_score: 76.4, data_confidence_pct: 100, all_in_cost_pct: 0.248, td_pct: 0.31, max_dd_5y_pct: -9.85, aum_thb_m: 10567, quality_breakdown: bd(4.55) };
const moveKkp = { date: "2026-12-15", from: 83.2, to: 76.4, delta: -6.8, verdict_from: "PASS", verdict_to: "PASS",
  drivers: [{ dim: "mdd", pts: -6.8, score_from: null, score_to: 4.55, raw_from: -9.85, raw_to: -9.85, method: "percentile", peer_median: -1.21 }] };

// ------------------------------------------------------------------ markup
for (const id of ["scoreMoveCard", "scoreMoveList", "scoreMoveAlert", "portScoreAlert", "scoreMoveMore"]) assert(html.includes(`id="${id}"`), id);
for (const r of ["recent", "month"]) assert(html.includes(`data-move-range="${r}"`));
for (const f of ["all", "down", "up", "mine"]) assert(html.includes(`data-move-filter="${f}"`));

// ------------------------------------------------------------------ bot moves (latest 14 days)
{
  const { api, els, click } = load();
  const st = api.state;
  st.rules = { quality_score_v4: { score_move_alert_pts: 3, score_move_keep_days: 14, missing_dimension_score: 50, weights: { cost: 40, td: 25, mdd: 15, peer_ret: 10, aum: 10 } } };
  st.universe = { last_sync: "2026-12-16 22:19 ICT", funds: [
    { ...kkp, score_move: moveKkp },
    { code: "UOBSG-N", category: "REGIONAL_INDEX", verdict: "CAUTION", quality_score: 53.4, score_move: { date: "2026-12-15", from: 45.6, to: 53.4, delta: 7.8, verdict_from: "CAUTION", verdict_to: "CAUTION", drivers: [{ dim: "aum", pts: 7.7, score_from: 40, score_to: 92, raw_from: 99, raw_to: 1409 }] } },
    { code: "ES-GF-A", category: "REGIONAL_INDEX", verdict: "CAUTION", quality_score: 29.7, score_move: { date: "2026-12-15", from: 19.7, to: 29.7, delta: 10, verdict_from: "HARD_FAIL", verdict_to: "CAUTION", drivers: [] } },
    { code: "DEAD", category: "RMF", verdict: "HARD_FAIL", quality_score: 38, score_move: { date: "2026-12-15", from: 48, to: 38, delta: -10, verdict_from: "HARD_FAIL", verdict_to: "HARD_FAIL", drivers: [] } },
    { code: "OLD", category: "RMF", verdict: "PASS", quality_score: 80, score_move: { date: "2026-11-20", from: 70, to: 80, delta: 10, verdict_from: "CAUTION", verdict_to: "PASS", drivers: [] } },
    { code: "<b>X</b>", category: "RMF", verdict: "PASS", quality_score: 80, score_move: { date: "2026-12-16", from: 76, to: 80, delta: 4, verdict_from: "PASS", verdict_to: "PASS", drivers: [{ dim: "td", pts: 4, score_from: 60, score_to: 76, raw_from: -1.2, raw_to: -0.4 }] } }
  ] };
  st.holdings = [{ code: "KKP GB THAI ESG", bucket: "BOND", amount: 210000 }];
  const r = api.renderScoreMoves();
  const codes = r.shown.map(m => m.code);
  assert.strictEqual(codes[0], "KKP GB THAI ESG", "funds you hold come first");
  assert(!codes.includes("DEAD"), "HARD_FAIL before and after is left out");
  assert(!codes.includes("OLD"), "older than 14 days");
  assert.strictEqual(codes.length, 4);
  const list = els.scoreMoveList.innerHTML;
  assert(list.includes("MDD 5 ปี เริ่มนับ: -9.85% (ค่ากลางกลุ่ม -1.21%) (-6.8 คะแนน)"));
  assert(list.includes("AUM: 99 ลบ. → 1,409 ลบ. (+7.7 คะแนน)"));
  assert(list.includes("HARD_FAIL → CAUTION"), "verdict change chip");
  assert(list.includes("−6.8") && list.includes("+7.8"));
  assert(!list.includes("<b>X</b>") && list.includes("&lt;b&gt;X&lt;/b&gt;"));
  assert.strictEqual(els.scoreMoveBadge.textContent, "4 กอง");
  // held-fund alert in Tab 1 and Tab 2
  for (const id of ["scoreMoveAlert", "portScoreAlert"]) {
    assert.strictEqual(els[id].hidden, false, id);
    assert(els[id].innerHTML.includes("กองในพอร์ตของคุณมีคะแนนลด") && els[id].innerHTML.includes("83.2 → 76.4 (-6.8)") && els[id].innerHTML.includes("ยัง PASS"), id);
  }
  // filters
  click(["move-filter-btn", "seg-btn"], { moveFilter: "up" });
  assert.deepStrictEqual(api.renderScoreMoves().shown.map(m => m.code).join(","), "ES-GF-A,UOBSG-N,<b>X</b>");
  click(["move-filter-btn", "seg-btn"], { moveFilter: "mine" });
  assert.strictEqual(api.renderScoreMoves().shown.map(m => m.code).join(","), "KKP GB THAI ESG");
  // no holdings: no alert
  st.holdings = [];
  api.renderScoreMoves();
  assert.strictEqual(els.portScoreAlert.hidden, true);
}

// ------------------------------------------------------------------ since start of month (snapshot), with and without per-dimension scores
{
  const { api, els, click } = load();
  const st = api.state;
  st.rules = { quality_score_v4: { score_move_alert_pts: 3, missing_dimension_score: 50, weights: { cost: 40, td: 25, mdd: 15, peer_ret: 10, aum: 10 } } };
  st.universe = { last_sync: "2026-12-16 22:19 ICT", funds: [kkp] };         // the bot has not stored any move yet
  st.holdings = [{ code: "KKP GB THAI ESG", bucket: "BOND", amount: 210000 }];
  const snapOld = { code: "KKP GB THAI ESG", verdict: "PASS", quality_score: 83.2, data_confidence_pct: 85, all_in_cost_pct: 0.248, td_pct: 0.31, max_dd_5y_pct: -9.85, aum_thb_m: 10494 };
  st.monthSnap = { month: "2026-12", created_at: "2026-12-14 17:07 ICT", byCode: { KKPGBTHAIESG: snapOld } };
  let r = api.renderScoreMoves();
  assert.strictEqual(r.range, "month", "opens on the month view when the bot has no moves yet");
  assert.strictEqual(r.shown.length, 1);
  assert.strictEqual(r.shown[0].delta, -6.8);
  const txt = els.scoreMoveList.innerHTML;
  assert(txt.includes("ข้อมูลครบขึ้น 85% → 100%") && txt.includes("MDD 5 ปี 5/100"), "no per-dimension scores: raw changes + today's dimension scores");
  assert(txt.includes("ตั้งแต่ 2026-12-14"));
  assert(els.portScoreAlert.innerHTML.includes("83.2 → 76.4"), "alert also works from the month view");
  // next month's snapshot keeps quality_parts -> exact drivers
  st.monthSnap.byCode.KKPGBTHAIESG = { ...snapOld, quality_parts: { cost: 90.67, td: 100, mdd: null, peer_ret: 44.25, aum: 100 } };
  r = api.renderScoreMoves();
  assert.strictEqual(JSON.stringify(r.shown[0].drivers.map(d => [d.dim, d.pts])), JSON.stringify([["mdd", -6.8]]));
  assert(els.scoreMoveList.innerHTML.includes("MDD 5 ปี เริ่มนับ: -9.85% (ค่ากลางกลุ่ม -1.21%) (-6.8 คะแนน)"));
  // recent view with no bot data explains when it starts
  click(["move-range-btn", "seg-btn"], { moveRange: "recent" });
  assert(els.scoreMoveList.innerHTML.includes("บอทจะเริ่มบันทึก"));
}
console.log("test_v473.js OK");
