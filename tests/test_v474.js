// v4.7.4: dated follow-ups, score check, notes for young funds and the shadow formula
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

// roadmap: alert window, done flag, skip when the data is already there, .ics
{
  const { api, els } = load();
  const st = api.state;
  st.roadmap = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "config", "roadmap.json"), "utf8"));
  st.holdings = [{ code: "TLWORLD-X" }];
  const td = v => ["TLWORLD-X", "TLWORLDRMF", "KKP PGE RMF-UH"].map(code => ({ code, td_pct: v, td_period: v == null ? null : "1y" }));
  st.universe = { funds: td(null) };
  const at = d => Object.fromEntries(api.roadmapModel(d).map(x => [x.id, x]));
  const A = "one-year-check-2027-03", B = "one-year-check-2027-04";
  assert.strictEqual(at("2027-03-14")[A].alert, false, "8 days before: quiet");
  assert.strictEqual(at("2027-03-15")[A].alert, true, "7 days before: alert");
  assert.strictEqual(at("2027-04-01")[A].alert, true, "overdue keeps alerting");
  assert.strictEqual(at("2027-04-19")[B].alert, true, "backup round while data is missing");
  st.universe = { funds: td(-0.6) };
  assert.strictEqual(at("2027-04-19")[B].alert, false, "backup round is dropped once every fund has a TD");
  st.holdings = [{ code: "OTHER" }];
  assert.strictEqual(at("2027-03-22")[A].alert, false, "visitors who do not hold these funds are not alerted");
  assert.strictEqual(at("2027-07-05")["formula-v5-2027-07"].alert, true);
  api.renderRoadmap();
  assert(els.roadmapList.innerHTML.includes("TD -0.60% (1y)"));
  const ics = api.roadmapIcs(api.roadmapModel("2026-12-26"));
  assert(ics.startsWith("BEGIN:VCALENDAR\r\n") && ics.endsWith("END:VCALENDAR\r\n"));
  assert(ics.includes("DTSTART:20270322T020000Z"), "09:00 Thai time");
  assert(!ics.includes(B), "skipped item is not exported");
  ics.split("\r\n").forEach(l => assert(Buffer.byteLength(l) <= 75, "line folding: " + l));
  assert(!/\n(?!\s|[A-Z])/.test(ics.replace(/\r/g, "").trim()), "no raw newline inside a property");
}
// young fund note, v5 note, buffered verdict when v5 is live
{
  const { api, els } = load();
  const reg = new Date(Date.now() - 100 * 86400e3).toISOString().slice(0, 10), old = new Date(Date.now() - 800 * 86400e3).toISOString().slice(0, 10);
  assert(api.youngFundNote({ verdict: "INCOMPLETE", regis_date: reg }).includes("คาดว่าได้ป้ายจริงราว"));
  assert.strictEqual(api.youngFundNote({ verdict: "INCOMPLETE", regis_date: old }), "");
  assert.strictEqual(api.youngFundNote({ verdict: "PASS", regis_date: reg }), "");
  const f = { verdict: "PASS", quality_score: 76.4, v5: { score: 79.1, verdict: "PASS", mdd_group: "ตราสารหนี้ทุกประเภท อายุยาว", mdd: -7.94, mdd_median: -6.3 } };
  assert(api.v5Note(f).includes("79.1") && api.v5Note(f).includes("ยังไม่มีผลกับป้าย"));
  assert.strictEqual(api.v5Note({ ...f, v5: { score: 76.4, verdict: "PASS" } }), "", "nothing to say when both agree");
  const base = { eligibility: "ELIGIBLE", nav_date: "2027-07-01", data_confidence_pct: 100, quality_score: 69.0, verdict: "PASS" };
  assert.strictEqual(api.normalizeV401(base).verdict, "CAUTION", "v4: hard line at 70");
  assert.strictEqual(api.normalizeV401({ ...base, verdict_v4: "CAUTION" }).verdict, "PASS", "v5 live: the bot's buffered verdict stays");
  // score check: before any month, then with results
  api.state.scoreEval = { summary: { v4_result: "COLLECTING", v5_result: "COLLECTING", months_v4: 0, months_both: 0, months_needed: 5 }, monthly: [] };
  api.renderScoreEval();
  assert(els.scoreEvalBox.innerHTML.includes("ยังเก็บข้อมูล") && els.scoreEvalBox.innerHTML.includes("ก.พ. 2570"));
  api.state.scoreEval = { summary: { v4_result: "WORKS", v5_result: "NO_CLEAR_WINNER", months_v4: 6, months_both: 5, months_needed: 5 },
    monthly: [{ month: "2026-12", end: "2027-01", v4: { rho: 0.21, funds: 180 }, v5: { rho: null } }] };
  api.renderScoreEval();
  assert(els.scoreEvalBox.innerHTML.includes("+0.21") && els.scoreEvalBox.innerHTML.includes("ยังแยกไม่ออก"));
}
assert(/v4\.\d+\.\d+ Hybrid/.test(html));
console.log("test_v474.js OK");
