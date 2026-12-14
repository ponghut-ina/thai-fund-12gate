// v4.5.0: light "passbook" theme — readable sizes, no HUD effects, header / update cards still wired to the data
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const css = html.match(/<style>([\s\S]*?)<\/style>/)[1];
const theme = Function(`return (${html.match(/\/\*TW-THEME\*\/([\s\S]*?)\/\*END-TW-THEME\*\//)[1]});`)();

// ------------------------------------------------------------------ sizes: nothing readable below 13px
{
  const px = v => parseFloat(Array.isArray(v) ? v[0] : v);
  assert(px(theme.fontSize.xs) >= 14 && px(theme.fontSize.sm) >= 15, "text-xs / text-sm are larger than before (12.75 / 14.9px)");
  const small = [...css.matchAll(/\.text-\\\[(10|11)px\\\] \{ font-size: ([\d.]+)px/g)].map(m => Number(m[2]));
  assert.strictEqual(small.length, 2, "both fixed small sizes are overridden");
  assert(small.every(v => v >= 13), `fixed small sizes ≥ 13px (${small})`);
  assert(/line-height: 1\.5/.test(css), "Thai line height");
  assert(theme.fontFamily.sans[0] === "IBM Plex Sans Thai" && theme.fontFamily.display[0] === "Bai Jamjuree");
  assert(html.includes("family=IBM+Plex+Sans+Thai") && html.includes("family=Bai+Jamjuree"), "fonts are loaded");
}

// ------------------------------------------------------------------ no HUD leftovers; tabs and ids the scripts use are still there
{
  for (const bad of ["quantumOrbitCanvas", "radarScanBeam", "pulseScanBtn", "AI GLOBE", "animate-ping", "neon-bar", "hud-card", "backdrop-blur-xl", "LIVE •"]) {
    assert(!html.includes(bad), `removed: ${bad}`);
  }
  for (const id of ["hudClock", "syncStatusBadge", "todaySpotlightList", "todayUpdateBadge", "kpiTotalFunds", "kpiPortAction"]) {
    assert(html.includes(`id="${id}"`), `kept: ${id}`);
  }
  for (const t of ["radar", "portfolio", "combiner", "screener", "compare", "news"]) assert(html.includes(`data-tab="${t}" class="tab-btn`), t);
  assert(/<nav class="tab-rail sticky top-0/.test(html), "tab rail stays on screen");
  assert(/prefers-reduced-motion/.test(css) && /:focus-visible/.test(css), "reduced motion + keyboard focus");
}

// ------------------------------------------------------------------ behaviour: update cards, stale chip, clock text
function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => { const cls = new Set(); return { id, value: "", innerHTML: "", textContent: "", dataset: {}, style: {},
    classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => (on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (on ? cls.add(c) : cls.delete(c))), contains: c => cls.has(c) },
    setAttribute() {}, addEventListener() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } }; };
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener() {}, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  return { api: sandbox.window.__TF12G_TEST__, els };
}
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { last_sync: "2026-12-09 22:34 ICT", funds: [{ code: "AAA", nav_date: "2026-11-26" }] };
  st.changelog = [{ type: "SCORE_UP", code: "AAA", title: "ผลประเมินเปลี่ยน: AAA", detail: "CAUTION → PASS", timestamp: "2026-12-06 10:18 ICT" },
    { type: "SYSTEM_SYNC", title: "<b>x</b>", detail: "d", timestamp: "t" }];
  api.renderTodaySpotlight();
  const box = els.todaySpotlightList.innerHTML;
  assert(box.includes("ตรวจกองนี้") && box.includes('data-inspect="AAA"'), "inspect link on fund updates");
  assert(!box.includes("<b>x</b>") && box.includes("&lt;b&gt;"), "titles stay escaped");
  assert.strictEqual(els.todayUpdateBadge.textContent, "2 รายการล่าสุด");
  api.renderNavFreshness();
  assert(els.syncStatusBadge.classList.contains("is-stale"), "13-day NAV gap marks the sync line");
  st.universe.funds[0].nav_date = "2026-12-09";
  api.renderNavFreshness();
  assert(!els.syncStatusBadge.classList.contains("is-stale"));
}

console.log("test_v450.js OK");
