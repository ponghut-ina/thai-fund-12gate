// v4.7.0: banknote colours — one colour per tab, solid badges / KPI blocks that stay readable (WCAG AA)
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
const css = html.match(/<style>([\s\S]*?)<\/style>/)[1];
const theme = Function(`return (${html.match(/\/\*TW-THEME\*\/([\s\S]*?)\/\*END-TW-THEME\*\//)[1]});`)();
const vars = Object.fromEntries([...css.match(/:root \{([\s\S]*?)\}/)[1].matchAll(/--([a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})/g)].map(m => [m[1], m[2]]));
const lum = h => { const c = [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255).map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const v = x => (x.startsWith("var(--") ? vars[x.slice(6, -1)] : x === "#fff" ? "#FFFFFF" : x);

// every tab has its own colour
const tabs = ["radar", "portfolio", "combiner", "screener", "compare", "news", "system"];
const tabColor = {};
for (const t of tabs) {
  const m = css.match(new RegExp(`#tab-${t}, \\.tab-btn\\[data-tab="${t}"\\] \\{ --tab: (var\\(--[a-z]+\\)); \\}`));
  assert(m, `colour for tab ${t}`);
  tabColor[t] = v(m[1]);
}
assert.strictEqual(new Set(Object.values(tabColor)).size, tabs.length, "no two tabs share a colour");

// solid badges and KPI blocks: text vs fill ≥ 4.5
const pairs = [];
for (const m of css.matchAll(/\.(badge-[a-z]+) \{ background: ([^;]+); color: ([^;]+);/g)) pairs.push([m[1], v(m[2].trim()), v(m[3].trim())]);
for (const k of ["blue", "green", "purple"]) pairs.push([`kpi-${k}`, vars[k], "#FFFFFF"]);
pairs.push(["kpi-gold", vars.gold, vars["gold-ink"]]);
assert(pairs.length >= 9);
for (const [name, bg, fg] of pairs) assert(ratio(bg, fg) >= 4.5, `${name}: ${fg} on ${bg} = ${ratio(bg, fg).toFixed(2)}`);
// body text colours on white
for (const k of ["ink", "ink-2", "ink-3"]) assert(ratio(vars[k], "#FFFFFF") >= 7, `${k} on white`);
assert(ratio(theme.colors.slate[400], "#FFFFFF") >= 4.5, "slate-400 text");
// v4.7.1: every grey used for text is dark grey or black (≥ 9:1 on white, ≥ 8:1 on the grey page) and neutral, not blue-grey
for (const k of [400, 500, 600, 700, 800, 900]) {
  const c = theme.colors.slate[k];
  assert(ratio(c, "#FFFFFF") >= 9 && ratio(c, vars.page) >= 8, `slate-${k} ${c} is dark enough`);
  const rgb = [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
  assert(Math.max(...rgb) - Math.min(...rgb) <= 10, `slate-${k} ${c} is neutral grey`);
}

// the four KPI cards are colour blocks; old green-paper palette is gone
assert.strictEqual((html.match(/class="kpi-block kpi-(blue|green|gold|purple) /g) || []).length, 4);
assert(!/#EDF1EE|#163A2D|#22704F/.test(html), "v4.5 palette removed");
// v4.9.1: folder tabs; no woven pattern; red marks failures only
assert(!/--weave|--hem|--cloth|mask:/.test(css), "no textile pattern left");
assert(/\.tab-btn\.active, \.tab-btn\.active:hover \{ background: var\(--page\); color: var\(--ink\)/.test(css), "the open tab joins the page");
assert.deepStrictEqual([...html.matchAll(/class="ez-choice f(\d)" data-tab-label="([^"]+)"/g)].map(m => m[1] + m[2]), ["1หา", "2เช็ค", "3แบ่งเงิน"], "three folders, each with a label");
assert(!Object.values(tabColor).includes(vars.red), "no tab is red");
for (const k of ["purple", "green", "blue", "orange", "orchid", "teal", "grey"]) assert(ratio(vars[k], "#FFFFFF") >= 4.5, `white text on ${k}`);
assert(!/border-radius: (?:999px|1[0-9]px)/.test(css), "no pills or big rounded corners");
assert(!/linear-gradient/.test(css), "no gradients");
console.log("test_v470.js OK");
