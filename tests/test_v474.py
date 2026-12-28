"""v4.7.4: shadow formula v5, score evaluation, tracked portfolio, master-fund fees, roadmap."""
import copy
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import discover_and_sync as ds  # noqa: E402
import evaluate_scores as ev  # noqa: E402
import score_v5 as v5  # noqa: E402

RULES = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
MONTHS = [f"{y}-{m:02d}" for y in (2024, 2025, 2026) for m in range(1, 13)]
TODAY = datetime.date(2027, 1, 5)


def nav_series(swing, dip):
    """Zig-zag of +-swing % with one dip of `dip` %."""
    out, v = {}, 10.0
    for i, m in enumerate(MONTHS):
        v *= 1 + (swing if i % 2 else -swing) / 100
        if i == 20:
            v *= 1 + dip / 100
        out[m] = v
    return out


def bond(code, mdd_score=5.0, **kw):
    p = lambda s, w, raw=None: {"score": s, "weight": w, "raw": raw}
    f = {"code": code, "uid": f"{code}|main", "proj_id": code, "peer_bucket": "BOND", "overlap_profile": "TH_GOV_BOND", "category": "THAI_ESG_ESGX",
         "verdict": "PASS", "quality_score": 70.0, "data_confidence_pct": 100, "td_pct": 0.1, "td_period": "3y",
         "quality_breakdown": {"cost": p(80, 40), "td": p(80, 25, 0.1), "mdd": p(mdd_score, 15, -9.0), "peer_ret": p(50, 10), "aum": p(100, 10)}}
    f.update(kw)
    return f


class TestShadowFormula(unittest.TestCase):
    def setUp(self):
        self.funds = [bond(f"S{i}") for i in range(6)] + [bond(f"L{i}") for i in range(6)]
        self.cache = {"projects": {**{f"S{i}": {"classes": {"main": nav_series(0.05, -0.1 * i)}} for i in range(6)},
                                   **{f"L{i}": {"classes": {"main": nav_series(1.8, -2.0 * i)}} for i in range(6)}}}

    def test_long_bonds_compare_with_long_bonds_only(self):
        self.assertEqual(v5.attach_v5(self.funds, [], RULES, self.cache, TODAY), "shadow")
        by = {f["code"]: f for f in self.funds}
        self.assertEqual((by["S0"]["v5"]["bucket"], by["L0"]["v5"]["bucket"]), ("SHORT", "LONG"))
        self.assertEqual(by["L0"]["v5"]["mdd_n"], 6)
        self.assertGreater(by["L0"]["v5"]["parts"]["mdd"], 80)
        self.assertLess(by["L5"]["v5"]["parts"]["mdd"], 20)

    def test_shadow_never_touches_the_shown_score(self):
        before = copy.deepcopy(self.funds)
        v5.attach_v5(self.funds, [], RULES, self.cache, TODAY)
        for a, b in zip(before, self.funds):
            b = {k: x for k, x in b.items() if k != "v5"}
            self.assertEqual(a, b)

    def test_live_is_refused_before_the_freeze_ends(self):
        r = copy.deepcopy(RULES)
        r["quality_score_v5"]["mode"] = "live"
        self.assertEqual(v5.attach_v5(self.funds, [], r, self.cache, datetime.date(2027, 6, 30)), "shadow")
        self.assertEqual(self.funds[0]["quality_score"], 70.0)
        self.assertEqual(v5.attach_v5(self.funds, [], r, self.cache, datetime.date(2027, 7, 1)), "live")
        f = self.funds[6]
        self.assertEqual((f["quality_score"], f["verdict"], f["quality_score_v4"]), (f["v5"]["score"], f["v5"]["verdict"], 70.0))
        w = RULES["quality_score_v4"]["weights"]
        self.assertAlmostEqual(sum(f["quality_breakdown"][d]["score"] * w[d] for d in w) / 100, f["quality_score"], places=1)

    def test_fund_that_missed_the_window_keeps_its_v4_mdd(self):
        self.cache["projects"]["L0"]["classes"]["main"] = {m: x for m, x in nav_series(1.8, 0).items() if m >= "2025-06"}
        v5.attach_v5(self.funds, [], RULES, self.cache, TODAY)
        x = [f for f in self.funds if f["code"] == "L0"][0]["v5"]
        self.assertNotIn("mdd_group", x)
        self.assertEqual(x["parts"]["mdd"], 5.0)

    def test_common_td_period(self):
        f = bond("A", td_by_period={"1y": -1.0, "3y": 0.1})
        v5.attach_v5([f], [], RULES, {}, TODAY)
        self.assertEqual((f["v5"]["td"], f["v5"]["td_period"], f["v5"]["parts"]["td"]), (-1.0, "1y", 60.0))

    def test_pass_buffer(self):
        c = RULES["quality_score_v5"]
        self.assertEqual(v5.verdict_v5(69.3, 100, "CAUTION", "PASS", c, 60), "PASS")
        self.assertEqual(v5.verdict_v5(69.3, 100, "CAUTION", "CAUTION", c, 60), "CAUTION")
        self.assertEqual(v5.verdict_v5(67.9, 100, "CAUTION", "PASS", c, 60), "CAUTION")
        self.assertEqual(v5.verdict_v5(90, 100, "HARD_FAIL", "PASS", c, 60), "HARD_FAIL")
        self.assertEqual(v5.verdict_v5(90, 50, "INCOMPLETE", None, c, 60), "INCOMPLETE")

    def test_perf_metrics_keeps_every_period(self):
        perf = {"fund": {"1y": 5.0, "3y": 6.0, "5y": 0.0}, "bench": {"1y": 6.0, "3y": 6.5, "5y": 7.0}, "peer": {}, "pctl": {}}
        r = ds.perf_metrics(perf)
        self.assertEqual((r["td_pct"], r["td_period"], r["td_by_period"]), (-0.5, "3y", {"1y": -1.0, "3y": -0.5}))


class TestEvaluation(unittest.TestCase):
    def build(self, sign):
        d = Path(tempfile.mkdtemp())
        (d / "snapshots").mkdir()
        funds = [{"code": f"F{i}", "uid": f"P{i}|main", "proj_id": f"P{i}", "overlap_profile": "SP500", "peer_bucket": "EQUITY", "dividend_policy": "N"} for i in range(8)]
        ms = ["2027-01", "2027-02", "2027-03", "2027-04", "2027-05", "2027-06", "2027-07"]
        cache = {"projects": {f"P{i}": {"classes": {"main": {m: 10 * (1 + sign * i / 1000) ** k for k, m in enumerate(ms)}}} for i in range(8)}}
        for m in ms[:-1]:
            snap = {"funds": [{"code": f"F{i}", "proj_id": f"P{i}", "verdict": "PASS", "quality_score": 50 + i, "v5_score": 90 - i, "fx_class": "HEDGED"} for i in range(8)]}
            (d / "snapshots" / f"universe_{m}.json").write_text(json.dumps(snap))
        (d / "universe.json").write_text(json.dumps({"funds": funds}))
        (d / "nav_monthly_cache.json").write_text(json.dumps(cache))
        return d

    def test_ranking_right_and_wrong(self):
        doc = ev.run(self.build(+1), RULES, datetime.date(2027, 8, 3))
        s = doc["summary"]
        self.assertEqual((s["months_v4"], s["mean_rho_v4"], s["v4_result"], s["v5_result"]), (6, 1.0, "WORKS", "V4_BETTER"))
        s = ev.run(self.build(-1), RULES, datetime.date(2027, 8, 3))["summary"]
        self.assertEqual((s["v4_result"], s["v5_result"]), ("NOT_PROVEN", "V5_BETTER"))

    def test_says_collecting_until_enough_months_and_no_partial_month(self):
        doc = ev.run(self.build(+1), RULES, datetime.date(2027, 4, 20))
        self.assertEqual([m["end"] for m in doc["monthly"]], ["2027-02", "2027-03"])
        self.assertEqual(doc["summary"]["v4_result"], "COLLECTING")

    def test_ties(self):
        self.assertAlmostEqual(ev.spearman([1, 2, 2, 3], [1, 2, 2, 3]), 1.0)
        self.assertIsNone(ev.spearman([1, 1, 1], [1, 2, 3]))


class TestConfig(unittest.TestCase):
    def test_tracked_portfolio(self):
        p = json.loads((ROOT / "config" / "portfolio.json").read_text(encoding="utf-8"))
        codes = [x["code"] for x in p["tracked_core_funds"]]       # the owner may change the list later: only check it is usable
        known = {ds.norm_code(f["code"]) for f in json.loads((ROOT / "data" / "universe.json").read_text(encoding="utf-8"))["funds"]}
        self.assertTrue(codes)
        self.assertEqual([c for c in codes if ds.norm_code(c) not in known], [])
        self.assertNotIn("amount", json.dumps(p))

    def test_removed_pin_does_not_stick(self):
        d = ROOT / "data" / "universe.json"
        funds = json.loads(d.read_text(encoding="utf-8"))["funds"]
        ov = ds.Overrides(ds.load_json(ROOT / "config" / "manual_overrides.json"))
        pins = ds.Pins(ds.load_json(ROOT / "config" / "portfolio.json"), ov)
        out = ds.finalize([dict(f) for f in funds], RULES, ov, pins, {}, {}, "daily", "2026-12-26")
        self.assertEqual({f["code"] for f in out if f["in_portfolio"]}, set(pins.codes))

    def test_master_fees(self):
        t = RULES["master_fund_ter_pct"]["table"]
        for name, want in (("กองทุน Hang Seng China Enterprises Index ETF", 0.66), ("SPDR® Bridgewater® All Weather® ETF", 0.85),
                           ("iShares Core MSCI Asia ex Japan ETF", 0.28), ("iShares MSCI World ETF", 0.24), ("JPMorgan Funds - US Growth Fund", None)):
            self.assertEqual(ds.master_fund_ter({"master_fund": name}, t)[0], want, name)
        self.assertEqual(len({r["ticker"] for r in t}), len(t))

    def test_shadow_until_freeze_ends_and_roadmap(self):
        c = RULES["quality_score_v5"]
        self.assertGreater(c["not_before"], RULES["formula_freeze"]["until"])
        items = json.loads((ROOT / "config" / "roadmap.json").read_text(encoding="utf-8"))["items"]
        self.assertEqual(len({x["id"] for x in items}), len(items))
        for x in items:
            datetime.date.fromisoformat(x["due"])
            self.assertTrue(x["title"] and x["steps"])

    def test_workflow_runs_and_commits_the_evaluation(self):
        w = (ROOT / ".github" / "workflows" / "auto_radar.yml").read_text(encoding="utf-8")
        self.assertIn("python scripts/evaluate_scores.py", w)
        self.assertIn("git add data/score_eval.json", w)


if __name__ == "__main__":
    unittest.main()
