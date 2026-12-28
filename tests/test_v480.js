// v4.8.0: easy mode for beginners — lists, plain-language reasons, money maths, addresses, empty start, owner-only parts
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


const part = score => ({ score, weight: 10, status: score == null ? "NO_DATA" : "OK" });
const fund = (code, o = {}) => ({ code, uid: `${code}|main`, proj_id: code, name_th: `กองทุนเปิด ${code}`, amc: "X", category: "GLOBAL_US_INDEX", share_class: "A-Class", peer_bucket: "EQUITY",
  overlap_profile: "MSCI_ACWI", management_style: "PN", verdict: "CAUTION", quality_score: 50, all_in_cost_pct: 1, aum_thb_m: 5000, fx_class: "UNHEDGED", max_dd_5y_pct: -20, td_pct: -0.5, peer_diff_pct: 0,
  quality_breakdown: { cost: part(50), td: part(60), mdd: part(50), peer_ret: part(50), aum: part(100) }, ...o });
{
  const { api, els } = load();
  const topic = id => api.EASY_TOPICS.find(t => t.id === id), codes = id => api.easyTopicFunds(topic(id)).map(f => f.code).join(",");
  api.state.universe = { last_sync: "x", funds: [
    fund("W1", { quality_score: 55 }), fund("W1-E", { proj_id: "W1", quality_score: 79, verdict: "PASS" }), fund("W2"), fund("WFAIL", { verdict: "HARD_FAIL", hard_fail_reasons: ["AUM 8.0 ลบ. ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต. (50)"] }),
    fund("W-USD", { name_th: "คลาส USD" }), fund("HEALTH", { name_en: "Global Healthcare" }), fund("ACTIVE", { management_style: "AN" }),
    fund("R1", { category: "RMF", share_class: "RMF" }),
    fund("E1", { category: "THAI_ESG_ESGX", share_class: "ThaiESG", overlap_profile: "THAI_EQUITY" }), fund("EX", { category: "THAI_ESG_ESGX", share_class: "A-Class", overlap_profile: "THAI_EQUITY", name_th: "ไทยเพื่อความยั่งยืนแบบพิเศษ" }),
    fund("MM", { category: "THAI_GLOBAL_BOND", peer_bucket: "BOND", overlap_profile: "TH_BOND", risk_level: 1 }), fund("B1", { category: "THAI_GLOBAL_BOND", peer_bucket: "BOND", overlap_profile: "TH_BOND", risk_level: 4 })] };
  assert.strictEqual(codes("world"), "W1-E,W2", "best class per fund; no failed, USD, sector or active fund, no RMF");
  assert.strictEqual(codes("rmf-world"), "R1");
  assert.strictEqual(codes("esg-thai"), "E1", "Thai ESG Extra stays out");
  assert.strictEqual(codes("cash") + "|" + codes("bond"), "MM|B1");
  assert.strictEqual(api.easyTopicDrop(api.easyTopicFunds(topic("world"))), null, "no group figure from fewer than 5 funds");
  assert.strictEqual(api.easyTopicDrop([-10, -30, -20, -40, -15].map(x => ({ max_dd_5y_pct: x }))), -20);

  // reasons
  const r = f => api.easyReasons(f), T = a => a.join("|");
  assert(T(r(api.state.universe.funds[3]).bad).includes("กองเล็กมาก (8.0 ล้านบาท)"));
  assert(T(r(fund("D", { verdict: "HARD_FAIL", hard_fail_reasons: ["นโยบายจ่ายเงินปันผล (หักภาษี ณ ที่จ่าย 10%)"] })).bad).includes("โดนหักภาษี 10%"));
  const unk = fund("U", { cost_components: { master_ter_pct: null }, quality_breakdown: { cost: part(90) } });
  assert(!T(r(unk).good).includes("ค่าใช้จ่ายต่อปีต่ำ") && T(r(unk).watch).includes("ยังไม่รู้ค่าธรรมเนียมของกองหลัก"), "never calls a fund cheap when part of the cost is unknown");
  assert.strictEqual(api.easyCost(unk).prefix, "อย่างน้อย ");
  assert(T(r(fund("G", { peer_bucket: "GOLD", overlap_profile: "GOLD", max_dd_5y_pct: -23, quality_breakdown: { cost: part(90), td: part(100), mdd: part(90), peer_ret: part(90) } })).watch).includes("เคยลงถึง 23%"), "a volatile fund always shows a risk line");
  assert(T(r(api.state.universe.funds[7]).watch).includes("55 ปี"));

  // money
  assert.strictEqual(JSON.stringify(api.easySplit(3000, 80)), JSON.stringify({ equity: 2400, bond: 600, stressPct: 29 }));
  const odd = api.easySplit(1001, 60); assert.strictEqual(odd.equity + odd.bond, 1001);
  assert.strictEqual(api.easySplit(-5, 60).equity, 0);
  assert.strictEqual(api.easyCost(fund("C", { all_in_cost_pct: 0.51 })).per10k, 51);

  // search, better alternatives
  assert.strictEqual(api.easySearch("w1").map(f => f.code).join(","), "W1,W1-E");
  assert.strictEqual(api.easySearch("w").length, 0);
  assert.strictEqual(api.easyAlternatives(api.state.universe.funds[2]).map(f => f.code).join(","), "W1-E");
  assert.strictEqual(api.easyAlternatives(api.state.universe.funds[7]).length, 0, "an RMF is never compared with a non-RMF");

  // addresses and pages
  assert.strictEqual(api.easyPathFromHash("#easy/fund/SCBTP(ThaiESGA)"), "fund/SCBTP(ThaiESGA)");
  assert.strictEqual(api.easyPathFromHash("#easy/fund/KFUS%26X"), "fund/KFUS&X");
  assert.strictEqual(api.easyPathFromHash("#easy"), "");
  assert.strictEqual(api.easyPathFromHash("#other"), null);
  const show = p => { api.easyState.path = p; api.renderEasy(); return els.easyApp.innerHTML; };
  assert((show("").match(/class="ez-choice f\d"/g) || []).length === 3);
  assert(show("find/world").includes("ไม่ใช่คำแนะนำให้ซื้อ") && els.easyApp.innerHTML.includes("ผ่านเกณฑ์คัดกรอง"));
  assert(show("find/rmf-world").includes("กลุ่มนี้ยังไม่มีกองที่ได้ถึง 70 คะแนน"));
  assert(!show("fund/<img src=x onerror=1>").includes("<img"), "address text is escaped");
  ["", "find", "find/world", "check", "plan", "fund/W1"].forEach(p => assert(!/undefined|NaN|\bnull\b/.test(show(p)), `clean text on "${p}"`));
  api.EASY_TOPICS.forEach(t => assert(!/undefined|NaN/.test(show(`find/${t.id}`))));
  // every tappable word has an explanation
  const terms = new Set([...html.matchAll(/term\("(\w+)"/g)].map(m => m[1])); terms.forEach(k => assert(api.GLOSS[k], `glossary: ${k}`));
  Object.values(api.EASY_VERDICT).forEach(v => assert(api.GLOSS[v[2]]));
}
// shell: empty start, owner-only parts, sharing picture
assert(html.includes('safeGetStorage("tf12g_holdings_v31", [])'), "no sample portfolio for new visitors");
["roadmapAlert", "roadmapCard", "copyPortfolioJsonBtn"].forEach(id => assert(new RegExp(`id="${id}"[^>]*class="owner-only`).test(html), `${id} is owner-only`));
assert(html.includes('property="og:image"') && fs.existsSync(path.join(__dirname, "..", "assets", "share.png")));
// v4.8.1 start page: run the pre-paint script with different visitors
{
  const code = html.slice(html.indexOf("(function () {", html.indexOf("<body")), html.indexOf("</script>", html.indexOf("<body")));
  const visit = (store, hash = "", search = "") => { const c = new Set(); vm.runInNewContext(code, { location: { hash, search }, document: { body: { classList: { add: x => c.add(x) } } },
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; } } }); return [...c].sort().join(" "); };
  assert.strictEqual(visit({}), "mode-easy mode-start", "first visit: start page");
  assert.strictEqual(visit({ tf12g_holdings_v31: "[]" }), "mode-easy mode-start", "saved portfolio but no choice yet: asked once");
  assert.strictEqual(visit({ tf12g_view_mode_v1: '"easy"' }), "mode-easy");
  assert.strictEqual(visit({ tf12g_view_mode_v1: '"pro"' }), "");
  assert.strictEqual(visit({}, "#easy/fund/SCBGOLDE"), "mode-easy", "a shared link opens the fund, not the start page");
  assert.strictEqual(visit({ tf12g_view_mode_v1: '"pro"' }, "", "?owner=1"), "is-owner");
  assert(/id="startPage"[\s\S]*data-mode="easy"[\s\S]*data-mode="pro"[\s\S]*<header/.test(html));
}
console.log("test_v480.js OK");
