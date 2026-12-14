// v4.4.1 polish: dark-theme chips, screener ThaiESGX, Hard-Fail sentinel, Sharpe, custom set weights,
// backup / restore, HTML balance, version labels, playbook text, Tab 5 group count
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");

function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => ({ id, value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } }, setAttribute() {}, addEventListener() {},
    scrollIntoView() {}, focus() {}, select() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } });
  const store = {};
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener: () => {}, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  return { api: sandbox.window.__TF12G_TEST__, els, store };
}
const plain = v => JSON.parse(JSON.stringify(v));
const fund = o => ({ eligibility: "ELIGIBLE", verdict: "PASS", peer_bucket: "EQUITY", asset_type: "EQUITY", invest_country_flag: "1",
  data_confidence_pct: 100, share_class: "A-Class", gates: [], aum_thb_m: 5000, quality_score: 80, ...o });

// ------------------------------------------------------------------ 5. static HTML: no stray / unclosed tags
{
  let body = html.replace(/<script[^>]*>[\s\S]*?<\/script>/g, "").replace(/<style[^>]*>[\s\S]*?<\/style>/g, "").replace(/<!--[\s\S]*?-->/g, "");
  const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "path", "circle", "rect", "line", "polyline", "stop"]);
  const stack = [], problems = [];
  for (const m of body.matchAll(/<(\/?)([a-zA-Z][a-zA-Z0-9-]*)\b[^>]*?(\/?)>/g)) {
    const [, close, tag0, self] = m; const tag = tag0.toLowerCase();
    if (VOID.has(tag) || self) continue;
    if (!close) { stack.push(tag); continue; }
    if (stack[stack.length - 1] === tag) stack.pop();
    else problems.push(`</${tag}> does not close <${stack[stack.length - 1]}>`);
  }
  assert.deepStrictEqual(problems, [], problems.slice(0, 3).join(" | "));
  assert.deepStrictEqual(stack, [], `left open: ${stack.join(",")}`);
}

// ------------------------------------------------------------------ 1. chip / preset colours come from one theme (v4.5.0: light theme)
{
  const m = html.match(/\/\*TW-THEME\*\/([\s\S]*?)\/\*END-TW-THEME\*\//);
  assert(m, "Tailwind theme block");
  const theme = Function(`return (${m[1]});`)();
  for (const scale of ["slate", "emerald", "amber", "rose", "orange", "sky", "violet", "indigo", "cyan"]) {
    for (const k of [50, 100, 200, 700, 800]) assert(/^#[0-9A-F]{6}$/i.test(theme.colors[scale]?.[k] || ""), `${scale}-${k} defined`);
  }
  const css = html.match(/<style>([\s\S]*?)<\/style>/)[1];
  assert(!/backdrop-filter: blur\(14px\)|neon-bar|radarScanBeam|AI GLOBE/.test(html + css), "old HUD effects are gone");
}

// ------------------------------------------------------------------ 5. labels / versions
{
  assert(/v4\.\d+\.\d+ Hybrid/.test(html) && !html.includes("ปี 2027") && !html.includes("12-Gate v2.8"));
  assert(!html.includes("policy_changed"), "dead field removed from the sentinel");
  assert(!/SCBWORLD\(E\) ครบ 1 ล้านบาท|K-FIXEDPLUS-A หรือ KKP ACT FIXED/.test(html), "playbooks are not hard-coded to fund codes");
  const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));
  const ds = fs.readFileSync(path.join(ROOT, "scripts", "discover_and_sync.py"), "utf8");
  const sv = ds.match(/SCHEMA_VERSION = "([^"]+)"/)[1];
  assert.strictEqual(rules.version, sv, "config and pipeline carry the same version");
  assert(rules.framework.startsWith("v" + sv.replace(/-hybrid$/, "")));
  assert(ds.includes(`"${sv}": (`), "pipeline has an upgrade note for its version");
}

// ------------------------------------------------------------------ 2. screener: ThaiESGX and "both"
{
  assert(/<option value="ThaiESGX">ThaiESGX<\/option>/.test(html) && /<option value="ESG_ANY">/.test(html));
  const { api, els } = load();
  const st = api.state;
  st.goldEnabled = true;
  st.universe = { funds: [
    fund({ code: "ESG-A", share_class: "ThaiESG", category: "THAI_ESG_ESGX" }),
    fund({ code: "ESGX-B", share_class: "ThaiESGX", category: "THAI_ESG_ESGX" }),
    fund({ code: "WORLD-C", share_class: "A-Class", category: "GLOBAL_US_INDEX" })], last_sync: "-" };
  const run = cls => {
    els.screenerSearch = { value: "" }; els.screenerCategory = { value: "ALL" }; els.screenerVerdict = { value: "ALL" };
    els.screenerSort = { value: "quality_desc" }; els.screenerClass = { value: cls };
    st.screenerSig = null;
    try { api.renderScreener ? api.renderScreener() : null; } catch (e) { /* table helpers not needed */ }
    return els.screenerTableBody?.innerHTML || "";
  };
  assert(api.renderScreener, "renderScreener exported");
  {
    const x = run("ThaiESGX");
    assert(x.includes("ESGX-B") && !x.includes("ESG-A<") && !x.includes("WORLD-C"));
    const both = run("ESG_ANY");
    assert(both.includes("ESGX-B") && both.includes("ESG-A") && !both.includes("WORLD-C"));
  }
}

// ------------------------------------------------------------------ 3. Hard-Fail sentinel
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { funds: [
    fund({ code: "HF-1", amc: "X", in_portfolio: true, verdict: "HARD_FAIL", eligibility: "HARD_FAIL", hard_fail_reasons: ["ค่าเงิน: ตราสารหนี้ต่างประเทศไม่ป้องกันความเสี่ยงค่าเงิน | ไม่ป้องกัน"], category: "THAI_GLOBAL_BOND", ter_pct: 0.5 }),
    fund({ code: "E-HI", amc: "Y", in_portfolio: true, share_class: "E-Class", category: "GLOBAL_US_INDEX", ter_pct: 0.30 }),
    fund({ code: "A-OK", amc: "Y", in_portfolio: true, share_class: "A-Class", category: "GLOBAL_US_INDEX", ter_pct: 0.30 }),
    fund({ code: "REG-HI", amc: "Z", in_portfolio: true, category: "REGIONAL_INDEX", ter_pct: 0.65 }),
    fund({ code: "AUM-LOW", amc: "Z", in_portfolio: true, category: "RMF", ter_pct: 0.5, aum_thb_m: 20, verdict: "HARD_FAIL" }),
    fund({ code: "NOT-MINE", amc: "Z", in_portfolio: false, verdict: "HARD_FAIL", hard_fail_reasons: ["x"] })], last_sync: "-" };
  assert.deepStrictEqual(plain(api.TER_MAX_PCT), { GLOBAL_US_INDEX_E: 0.25, GLOBAL_US_INDEX: 0.40, REGIONAL_INDEX: 0.60, THAI_GLOBAL_BOND: 0.80, BALANCED: 0.80, RMF: 0.80, THAI_ESG_ESGX: 0.80 });
  const al = api.getHardFailAlerts();
  const by = Object.fromEntries(al.map(a => [a.fund.code, a]));
  assert.deepStrictEqual(Object.keys(by).sort(), ["AUM-LOW", "E-HI", "HF-1", "REG-HI"]);
  assert.strictEqual(by["HF-1"].severity, "HARD");
  assert.deepStrictEqual(plain(by["HF-1"].hard), ["ค่าเงิน: ตราสารหนี้ต่างประเทศไม่ป้องกันความเสี่ยงค่าเงิน | ไม่ป้องกัน"], "shows the pipeline's own reason");
  assert.strictEqual(by["AUM-LOW"].severity, "HARD");
  assert(by["AUM-LOW"].hard[0].includes("AUM 20"));
  assert.strictEqual(by["E-HI"].severity, "WATCH", "E-Class 0.30% > 0.25% ceiling");
  assert(by["E-HI"].watch[0].includes("0.25"));
  assert.strictEqual(by["REG-HI"].severity, "WATCH");
  assert.deepStrictEqual(plain(al.map(a => a.severity).slice(0, 2)), ["HARD", "HARD"], "hard alerts first");
  api.renderHardFailSentinel();
  assert(els.hardFailOverallBadge.textContent.includes("2 กอง"), els.hardFailOverallBadge.textContent);
  assert(els.hardFailStatusBody.innerHTML.includes("ไม่ป้องกันความเสี่ยงค่าเงิน"));
  // only TER watches -> amber "เฝ้าระวัง", no emergency badge
  st.universe.funds = st.universe.funds.filter(f => ["E-HI", "A-OK"].includes(f.code));
  api.renderHardFailSentinel();
  assert(els.hardFailOverallBadge.textContent.startsWith("เฝ้าระวัง TER"), els.hardFailOverallBadge.textContent);
  assert(!els.hardFailStatusBody.innerHTML.includes("data-open-playbook"));
}

// ------------------------------------------------------------------ 4. Sharpe: arithmetic annualised excess return
{
  const { api } = load();
  const months = Array.from({ length: 24 }, (_, i) => `20${24 + Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, "0")}`);
  const rets = months.map((_, i) => (i % 2 ? 3 : -1));            // mean 1%/month, sample sd = 2.0434
  const qm = { risk_free_rate_pct: 2, months, funds: { "A|A": { code: "A", n_months: 24, m_ret: rets } } };
  const xr = api.computePortfolioXray([{ code: "A", uid: "A|A", weight: 100 }], qm, { riskFreeRate: 2 });
  const mean = 1, sd = Math.sqrt(rets.reduce((s, v) => s + (v - mean) ** 2, 0) / 23);
  const expect = Math.round((((mean - 2 / 12) * 12) / (sd * Math.sqrt(12))) * 100) / 100;
  assert.strictEqual(xr.sharpe, expect, `Sharpe ${xr.sharpe} vs ${expect}`);
}

// ------------------------------------------------------------------ 4. custom set: weight 0 / blank rows do not count
{
  const { api } = load();
  const st = api.state;
  st.holdings = [];
  st.builder = api.normalizeBuilderPrefs({});
  st.universe = { funds: [fund({ code: "AAA", amc: "AM1", category: "GLOBAL_US_INDEX", overlap_profile: "SP500" }),
    fund({ code: "BBB", amc: "AM2", category: "GLOBAL_US_INDEX", overlap_profile: "SP500" })], last_sync: "-" };
  st.customCombo = [{ code: "AAA", weight: 100 }, { code: "BBB", weight: 0 }, { code: "BBB", weight: "abc" }];
  assert.deepStrictEqual(api.customActiveRes().map(r => r.pick.code), ["AAA"]);
  const s = api.computeBundleSummary(api.customActiveRes(), st.builder, 0);
  assert.deepStrictEqual(plain(s.amcs), ["AM1"], "a 0% row no longer adds its AMC / overlap to the summary");
  const txt = api.buildCustomAiText();
  assert(!/BBB 0%/.test(txt), "AI text lists only weighted rows");
}

// ------------------------------------------------------------------ 4. backup / restore
{
  const { api, store } = load();
  store.tf12g_holdings_v31 = JSON.stringify([{ code: "SCBWORLD(E)", role: "core", bucket: "EQUITY", amount: 123456, dca: 60 }]);
  store.tf12g_dca_v3 = "15000";
  store.tf12g_eclass_cost_v1 = JSON.stringify({ SCBAM: 400000 });
  store.tf12g_unrelated = "1";
  const b = api.buildBackup();
  assert.strictEqual(b.format, "tf12g-backup");
  assert.deepStrictEqual(Object.keys(b.data).sort(), ["tf12g_dca_v3", "tf12g_eclass_cost_v1", "tf12g_holdings_v31"]);
  assert.strictEqual(b.data.tf12g_holdings_v31[0].amount, 123456);

  // round trip into a fresh browser
  const fresh = load();
  const r = fresh.api.restoreBackup(JSON.parse(JSON.stringify(b)));
  assert.strictEqual(r.count, 3);
  assert.deepStrictEqual(JSON.parse(fresh.store.tf12g_holdings_v31), b.data.tf12g_holdings_v31);
  assert.strictEqual(JSON.parse(fresh.store.tf12g_dca_v3), 15000);

  // hostile / broken input is cleaned or refused
  const evil = '"><img src=x onerror=alert(1)>';
  const parsed = api.parseBackup({ format: "tf12g-backup", data: {
    tf12g_holdings_v31: [{ code: "X", bucket: "<b>", amount: "1e3", dca: evil }, { code: 5 }, "junk"],
    tf12g_dca_v3: true,
    tf12g_portfolio_mode_v1: "hack",
    tf12g_custom_combo_v1: [{ code: "AAA", weight: 250 }],
    tf12g_bundles_v1: { A: { label: "ok", savedAt: "t", prefs: {}, summary: { qualityScore: evil, eqPct: 70 }, slots: [], spillover: [] }, B: null },
    tf12g_eclass_cost_v1: { SCBAM: 500000, "<x>": 1, KKPAM: -5 },
    not_ours: 1 } });
  assert.deepStrictEqual(plain(parsed.data.tf12g_holdings_v31), [{ code: "X", role: "", bucket: "EQUITY", amount: 1000, dca: 0 }]);
  assert.deepStrictEqual(plain(parsed.data.tf12g_custom_combo_v1), [{ code: "AAA", weight: 100 }]);
  assert.deepStrictEqual(plain(parsed.data.tf12g_bundles_v1), { A: null, B: null }, "a bundle with text in a number field is dropped");
  assert.deepStrictEqual(plain(parsed.data.tf12g_eclass_cost_v1), { SCBAM: 500000 });
  assert.deepStrictEqual(plain(parsed.skipped).sort(), ["not_ours", "tf12g_dca_v3", "tf12g_portfolio_mode_v1"]);
  assert.throws(() => api.parseBackup({ data: {} }), /ไม่ใช่ไฟล์สำรอง/);
  assert.throws(() => api.parseBackup({ format: "tf12g-backup", data: { foo: 1 } }), /ไม่พบข้อมูล/);
}

// ------------------------------------------------------------------ 5. Tab 5 shows how many overlap_profile groups it has
{
  const { api, els } = load();
  const st = api.state;
  st.goldEnabled = true;
  st.universe = { funds: [
    fund({ code: "W1", overlap_profile: "MSCI_WORLD" }), fund({ code: "W2", overlap_profile: "MSCI_WORLD" }),
    fund({ code: "S1", overlap_profile: "SP500" }), fund({ code: "S2", overlap_profile: "SP500" }),
    fund({ code: "J1", overlap_profile: "JAPAN" })], last_sync: "-" };
  try { api.renderCompare(); } catch (e) { /* cards need more fields */ }
  assert.strictEqual(String(els.compareGroupCount.textContent), "2", "groups with at least 2 funds");
}

console.log("test_v441.js OK");
