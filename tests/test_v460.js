// v4.6.0: Tab 7 — screening flow (live counts, thresholds from config) + Agent HQ (bot schedules and status)
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "radar_rules.json"), "utf8"));

function load() {
  const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  const els = {};
  const mk = id => { const cls = new Set(); return { id, value: "", innerHTML: "", textContent: "", dataset: {}, style: {}, disabled: false,
    classList: { add: c => cls.add(c), remove: c => cls.delete(c), toggle: (c, on) => (on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (on ? cls.add(c) : cls.delete(c))), contains: c => cls.has(c) },
    setAttribute() {}, addEventListener() {}, getContext() { return null; }, querySelector() { return null; }, querySelectorAll() { return []; } }; };
  const sandbox = {
    console, Math, Date, Number, String, Array, Object, Set, Map, JSON, Promise, RegExp, Intl,
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document: { getElementById: id => els[id] || (els[id] = mk(id)), querySelector: () => null, querySelectorAll: () => [],
      addEventListener() {}, activeElement: null, body: mk("body") },
    window: { addEventListener: () => {}, scrollTo() {} }, navigator: {}, performance: { now: () => 0 }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(js, sandbox);
  return { api: sandbox.window.__TF12G_TEST__, els };
}
const iso = d => d && d.toISOString();

// ------------------------------------------------------------------ markup
assert(html.includes('data-tab="system" class="tab-btn">7. '));
for (const id of ["tab-system", "sysFlow", "sysGateRows", "agentHqGrid", "agentHqRuns", "agentHqSource", "agentHqRefresh"]) assert(html.includes(`id="${id}"`), id);
assert(html.includes('data-goto-tab="system"'), "a way in from the data notice");

// ------------------------------------------------------------------ flow: counts from the data, thresholds from config
{
  const { api, els } = load();
  const st = api.state;
  st.rules = JSON.parse(JSON.stringify(rules));
  st.rules.gates_v2_8.aum_thb_million.sec_hard_fail_floor = 60;          // follows config
  st.universe = {
    last_sync: "2026-12-13 11:15 ICT", sync_mode: "discover",
    stats: { profiles_seen: 5061, excluded_by: { "no-category": 1288, class: 1778, keyword: 672, "retail_type=X": 165, "retail_type=N": 5, "term fund": 149 } },
    funds: [
      { code: "A", verdict: "PASS" }, { code: "B", verdict: "CAUTION" }, { code: "C", verdict: "INCOMPLETE" },
      { code: "D", verdict: "HARD_FAIL", hard_fail_reasons: ["AUM 12.0 ลบ. ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต. (60 ลบ.)", "นโยบายจ่ายเงินปันผล (หักภาษี ณ ที่จ่าย 10%)"] },
      { code: "E", verdict: "HARD_FAIL", hard_fail_reasons: ["ค่าเงิน: คลาสสกุลเงิน USD"] }
    ]
  };
  const m = api.renderSystemFlow();
  assert.strictEqual(m.seen, 5061);
  assert.strictEqual(m.inScope, 5);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(m.count)), { PASS: 1, CAUTION: 1, INCOMPLETE: 1, HARD_FAIL: 2 });
  assert.strictEqual(m.eligible, 3);
  const ex = Object.fromEntries(m.excluded);
  assert.strictEqual(ex["ไม่ใช่กองสำหรับผู้ลงทุนทั่วไป"], 170, "retail_type=* grouped");
  assert.strictEqual(m.excluded[0][1], 1778, "largest group first");
  const hf = Object.fromEntries(m.hardFail);
  assert.strictEqual(hf["AUM ต่ำกว่า 60 ลบ."], 1);
  assert.strictEqual(hf["จ่ายเงินปันผล (ภาษี 10%)"], 1);
  assert.strictEqual(hf["ตราสารหนี้ต่างประเทศ: คลาส USD / ไม่ hedge / hedge ต่ำ"], 1);
  const out = els.sysFlow.innerHTML;
  for (const txt of ["5,061 คลาสกองทุน", "เข้าเรดาร์ 5 กอง", "ตก 2 · เหลือ 3 กอง", "AUM ต่ำกว่า 60 ลบ.", `ต่ำกว่า ${rules.gates_v2_8.fx_bond_min_hedge_pct}%`,
    `ตั้งแต่ ${rules.quality_score_v4.verdict_pass_min_quality} ขึ้นไป`, `น้อยกว่า ${rules.quality_score_v4.min_confidence_pct}%`, "ต้นทุนรวม 40", "data-goto-tab=\"screener\""]) {
    assert(out.includes(txt), `flow shows: ${txt}`);
  }
  assert.strictEqual(els.sysFlowStamp.textContent, "ข้อมูลรอบ discover · 2026-12-13 11:15 ICT");
  // daily-mode stats have no market sweep: step 1 count is left out, nothing breaks
  st.universe.stats = {};
  const m2 = api.renderSystemFlow();
  assert.strictEqual(m2.seen, null);
  assert(!els.sysFlow.innerHTML.includes("คลาสกองทุน</div>"));
}

// ------------------------------------------------------------------ 12-gate guide follows config
{
  const { api, els } = load();
  api.state.rules = JSON.parse(JSON.stringify(rules));
  api.state.rules.gates_v2_8.ter_max_pct.GLOBAL_US_INDEX_E = 0.2;
  const rows = api.renderGateGuide();
  assert.strictEqual(rows.length, 12);
  assert.deepStrictEqual(rows.map(r => r[0]).join(","), "1,2,3,4,5,6,7,8,9,10,11,12");
  assert(rows[0][2].includes("คลาส E 0.20%"));
  assert(rows[3][4].includes(`${rules.gates_v2_8.aum_thb_million.sec_hard_fail_floor} ลบ.`));
  const fails = rows.filter(r => !r[4].includes("—")).map(r => r[0]);
  assert.strictEqual(fails.join(","), "3,4,6,11", "only structural gates fail outright (same as evaluate_eligibility)");
  assert.strictEqual((els.sysGateRows.innerHTML.match(/<tr /g) || []).length, 12);
}

// ------------------------------------------------------------------ schedules (cron in auto_radar.yml)
{
  const { api } = load();
  const yml = fs.readFileSync(path.join(ROOT, ".github", "workflows", "auto_radar.yml"), "utf8");
  assert(yml.includes("cron: '17 23 * * *'") && yml.includes("cron: '47 0 * * *'"), "schedule in the page matches the workflow");
  const now = new Date("2026-12-14T10:05:00Z");                 // Mon 17:05 ICT
  assert.strictEqual(iso(api.scheduledRun("daily", now, -1)), "2026-12-13T23:17:00.000Z", "this morning, Mon 06:17 ICT");
  assert.strictEqual(iso(api.scheduledRun("daily", now, 1)), "2026-12-14T23:17:00.000Z", "tomorrow morning");
  assert.strictEqual(iso(api.scheduledRun("discover", now, -1)), "2026-12-12T23:17:00.000Z", "Sunday 06:17 ICT");
  assert.strictEqual(iso(api.scheduledRun("discover", now, 1)), "2026-12-19T23:17:00.000Z");
  assert.strictEqual(iso(api.parseIctStamp("2026-12-13 11:15 ICT")), "2026-12-13T04:15:00.000Z");
  assert.strictEqual(api.parseIctStamp("garbage"), null);

  const S = (lastOk, lastRun, t, kind = "daily") => api.agentStatus({ lastOk: lastOk && new Date(lastOk), lastRun, kind, now: new Date(t) });
  // slot: Mon 14 Dec 06:17 ICT = 13 Dec 23:17 UTC
  assert.strictEqual(S("2026-12-14T00:10:00Z", null, "2026-12-14T10:05:00Z"), "ok");
  assert.strictEqual(S("2026-12-11T23:40:00Z", null, "2026-12-14T00:30:00Z"), "pending", "1 h after 06:17 — GitHub is often late");
  assert.strictEqual(S("2026-12-11T23:40:00Z", null, "2026-12-14T04:00:00Z"), "late", "more than 4 h after the slot");
  assert.strictEqual(S("2026-12-11T23:40:00Z", { status: "completed", conclusion: "failure", created_at: "2026-12-14T00:00:00Z" }, "2026-12-14T00:20:00Z"), "fail");
  assert.strictEqual(S("2026-12-14T01:10:00Z", { status: "completed", conclusion: "failure", created_at: "2026-12-14T00:00:00Z" }, "2026-12-14T02:00:00Z"), "ok", "the second try clears the failure");
  assert.strictEqual(S(null, { status: "in_progress", created_at: "2026-12-14T15:00:00Z" }, "2026-12-14T15:10:00Z"), "running");
  assert.strictEqual(S(null, null, "2026-12-14T10:05:00Z"), "unknown");
}

// ------------------------------------------------------------------ Agent HQ model + rendering
{
  const { api, els } = load();
  const st = api.state;
  st.universe = { last_sync: "2026-12-13 11:15 ICT", sync_mode: "discover", funds: [] };
  st.quantMatrix = { generated_at: "2026-12-14 06:41 ICT" };
  st.newsMeta = { last_sync: "2026-12-01 09:00 ICT" };                    // news step silently failing for 2 weeks
  st.changelogRaw = [{ type: "WATCH", timestamp: "2026-12-10 22:10 ICT" }, { type: "WATCH", timestamp: "2026-10-01 22:10 ICT" }];
  const run = (id, name, p, event, created, concl = "success", status = "completed", url) => ({ id, name, path: p, event, status, conclusion: concl,
    created_at: created, run_started_at: created, updated_at: new Date(new Date(created).getTime() + 600e3).toISOString(), html_url: url || `https://github.com/o/r/actions/runs/${id}` });
  const hq = { at: Date.parse("2026-12-14T10:05:00Z"), slug: "o/r", tracked: ["SCBWORLD(E)", "<x>"], commits: [{ msg: "chore(auto-radar): daily sync 2026-12-14", date: "2026-12-13T23:40:11Z" }],
    runs: [
      run(1, "CI (tests)", ".github/workflows/ci.yml", "push", "2026-12-14T09:26:00Z", "failure"),
      run(2, "Auto-Radar & Daily 12-Gate Sync", ".github/workflows/auto_radar.yml", "schedule", "2026-12-13T03:58:00Z"),
      run(3, "Auto-Radar & Daily 12-Gate Sync", ".github/workflows/auto_radar.yml", "schedule", "2026-12-13T23:25:00Z"),
      run(4, "pages build and deployment", "dynamic/pages/pages-build-deployment", "dynamic", "2026-12-14T09:26:10Z", null, "in_progress", "javascript:alert(1)"),
      run(5, "<img src=x onerror=1>", ".github/workflows/other.yml", "push", "2026-12-14T08:00:00Z")
    ] };
  const agents = api.renderAgentHq(hq, new Date("2026-12-14T10:05:00Z"));
  const by = Object.fromEntries(agents.map(a => [a.id, a]));
  assert.strictEqual(by.sync.status, "ok");
  assert.strictEqual(iso(by.sync.last), "2026-12-13T23:40:11.000Z", "last daily success from the bot commit");
  assert.strictEqual(by.discover.status, "ok");
  assert.strictEqual(by.quant.status, "ok");
  assert.strictEqual(by.news.status, "late", "news file not refreshed by the last sync");
  assert.strictEqual(by.ci.status, "fail");
  assert.strictEqual(by.pages.status, "running");
  assert(!by.manual, "no manual run card without a manual run");
  assert(by.sentinel.does.includes("2 กอง") && by.sentinel.does.includes("&lt;x&gt;") && by.sentinel.does.includes("แจ้งเตือน 1 ครั้ง"));
  const grid = els.agentHqGrid.innerHTML, runsHtml = els.agentHqRuns.innerHTML;
  assert(grid.includes('data-agent="ci"') && grid.includes("ล้มเหลว") && grid.includes("SEC_API_KEY"));
  assert(!runsHtml.includes("javascript:") && !runsHtml.includes("<img"), "API text is escaped and only github.com links are used");
  assert(runsHtml.includes("Auto-Radar · discover") && runsHtml.includes("Auto-Radar · daily") && runsHtml.includes("กำลังทำงาน"));
  assert(els.agentHqSource.innerHTML.includes('href="https://github.com/o/r/actions"'));
  // GitHub unreachable: still shows the data-file times
  const off = api.renderAgentHq({ error: "GitHub จำกัดจำนวนครั้งต่อชั่วโมง" }, new Date("2026-12-13T10:05:00Z"));
  assert.strictEqual(off.find(a => a.id === "sync").status, "ok", "falls back to universe.last_sync");
  assert(els.agentHqSource.innerHTML.includes("อ่านสถานะจาก GitHub ไม่ได้") && els.agentHqSource.innerHTML.includes("จำกัดจำนวนครั้ง"));
}

// ------------------------------------------------------------------ repo detection + tab switching
{
  const { api, els } = load();
  assert.strictEqual(api.repoSlug({ hostname: "ponghut-ina.github.io", pathname: "/thai-fund-12gate/" }), "ponghut-ina/thai-fund-12gate");
  assert.strictEqual(api.repoSlug({ hostname: "friend.github.io", pathname: "/thai-fund-12gate/index.html" }), "friend/thai-fund-12gate", "a fork reads its own Actions");
  assert.strictEqual(api.repoSlug({ hostname: "me.github.io", pathname: "/" }), "me/me.github.io");
  assert.strictEqual(api.repoSlug({ hostname: "localhost", pathname: "/" }), "ponghut-ina/thai-fund-12gate");
  api.state.universe = { funds: [], stats: {} };
  try { api.switchTab("system"); } catch (e) { /* other tabs' renderers in the fake DOM */ }
  assert.strictEqual(els["tab-system"].classList.contains("hidden"), false);
  assert.strictEqual(els["tab-radar"].classList.contains("hidden"), true);
}

console.log("test_v460.js OK");
