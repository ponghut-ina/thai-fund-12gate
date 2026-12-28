"""v4.4.2 — last formula fixes before the Formula Freeze.

1. TD is no longer re-based on same-FX peers (AIMC peer return still is, both ways)
2. The +1.5% TD penalty (TD_SUSPECT) applies to index-like and gold funds only
3. Monthly point-in-time snapshots
4. Frozen formula settings + CI workflow
"""
import datetime
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import discover_and_sync as ds  # noqa: E402

RULES = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
TODAY = datetime.date(2026, 12, 10)


def fund(code, fx, td=None, peer=None, profile="NASDAQ100", period="1y", **kw):
    f = {"code": code, "uid": f"{code}|{code}", "proj_id": code, "fx_class": fx, "overlap_profile": profile,
         "category": "GLOBAL_US_INDEX", "management_style": "PN", "td_pct": td, "td_period": period,
         "peer_diff_pct": peer, "peer_period": period, "ter_pct": 0.5, "frontend_fee_pct": 0.0, "aum_thb_m": 2000.0,
         "peer_bucket": "EQUITY", "max_dd_5y_pct": None, "regis_date": "2015-01-01", "invest_country_flag": "1"}
    f.update(kw)
    return f


def score(funds):
    ds.compute_quality_scores(funds, RULES, TODAY)
    return {f["code"]: f for f in funds}


class TestTdNotFxRebased(unittest.TestCase):
    def nasdaq_like(self):
        # the NASDAQ100 1y group of Dec 2026: 3 unhedged projects vs 4 dynamic ones (one outlier at -8.72%)
        funds = [fund(f"UH{i}", "UNHEDGED", td=v, peer=p) for i, (v, p) in enumerate([(-0.37, 9.0), (-0.73, 8.8), (-1.37, 8.5)])]
        funds += [fund(f"DY{i}", "DYNAMIC", td=v, peer=p) for i, (v, p) in enumerate([(-8.72, 1.0), (-2.14, 1.5), (-1.68, 2.0), (-1.11, 1.2)])]
        return funds

    def test_config_reb_ases_peer_return_only(self):
        self.assertEqual(RULES["quality_score_v4"]["fx_peer_metrics"], ["peer_ret"])
        self.assertEqual(ds.DEFAULT_QUALITY_V4["fx_peer_metrics"], ["peer_ret"])

    def test_td_scored_on_raw_value(self):
        by = score(self.nasdaq_like())
        td = by["UH0"]["quality_breakdown"]["td"]
        self.assertEqual(td["method"], "absolute")
        self.assertNotIn("adj", td)
        self.assertEqual(td["score"], ds._lin_score(-0.37, 0.0, -2.5), "before v4.4.2: re-based to -1.55 (score 38)")

    def test_peer_return_still_rebased_both_ways(self):
        by = score(self.nasdaq_like())
        peer = by["UH0"]["quality_breakdown"]["peer_ret"]
        self.assertEqual(peer["method"], "fx_peer")
        self.assertLess(peer["adj"], peer["raw"], "an FX tailwind is taken out")

    def test_offsets_function_still_supports_td_when_asked(self):
        off = ds.compute_fx_peer_offsets(self.nasdaq_like(), metrics=("td",))
        self.assertIn(("td", "NASDAQ100", "1y", "UNHEDGED"), off)
        off = ds.compute_fx_peer_offsets(self.nasdaq_like(), metrics=("peer_ret",))
        self.assertFalse(any(k[0] == "td" for k in off))

    def test_kkp_ndq100_uh_e_passes_on_current_data(self):
        upath = ROOT / "data" / "universe.json"
        doc = json.loads(upath.read_text(encoding="utf-8")) if upath.exists() else {}
        m = re.match(r"(\d+)\.(\d+)\.(\d+)", str(doc.get("schema_version", "")))
        if not m or tuple(map(int, m.groups())) < (4, 4, 2):
            self.skipTest("data/ not yet rebuilt by the v4.4.2 pipeline")
        f = next((x for x in doc["funds"] if x["code"] == "KKP NDQ100-UH-E"), None)
        if not f:
            self.skipTest("KKP NDQ100-UH-E not in data")
        self.assertNotEqual(f["quality_breakdown"]["td"].get("method"), "fx_peer")
        self.assertEqual(f["verdict"], "PASS", f["quality_score"])
        self.assertFalse(any(x["quality_breakdown"]["td"].get("method") == "fx_peer" for x in doc["funds"]))


class TestTdSuspectScope(unittest.TestCase):
    def test_active_fund_above_benchmark_keeps_full_td_score(self):
        f = fund("ACT", "HEDGED", td=5.0, category="BALANCED", management_style="AN", overlap_profile="TH_BALANCED",
                 peer_bucket="BALANCED")
        td = score([f])["ACT"]["quality_breakdown"]["td"]
        self.assertEqual((td["score"], td["status"]), (100.0, "OK"))

    def test_index_fund_above_tolerance_is_suspect(self):
        td = score([fund("IDX", "HEDGED", td=3.0, profile="SP500")])["IDX"]["quality_breakdown"]["td"]
        self.assertEqual(td["status"], "TD_SUSPECT")
        self.assertEqual(td["score"], ds._lin_score(-1.5, 0.0, -2.5))

    def test_gold_fund_above_tolerance_is_suspect(self):
        g = fund("GLD-X", "UNHEDGED", td=3.0, category="GOLD_SATELLITE", management_style="AN", overlap_profile="GOLD",
                 peer_bucket="GOLD")
        td = score([g])["GLD-X"]["quality_breakdown"]["td"]
        self.assertEqual(td["status"], "TD_SUSPECT")

    def test_helpers(self):
        self.assertTrue(ds.td_penalises_positive({"category": "GLOBAL_US_INDEX"}))
        self.assertTrue(ds.td_penalises_positive({"category": "RMF", "management_style": "PN"}))
        self.assertTrue(ds.td_penalises_positive({"category": "GOLD_SATELLITE", "management_style": "AN"}))
        self.assertFalse(ds.td_penalises_positive({"category": "BALANCED", "management_style": "AN"}))
        self.assertEqual(ds.score_td(5.0, 0.0, -2.5, None), 100.0)
        self.assertEqual(ds.score_td(-1.0, 0.0, -2.5, None), ds._lin_score(-1.0, 0.0, -2.5))


class TestMonthlySnapshot(unittest.TestCase):
    def test_written_once_per_month_with_the_listed_fields(self):
        payload = {"schema_version": ds.SCHEMA_VERSION, "last_sync": "2026-12-10 20:40 ICT", "funds": [
            {"code": "A", "proj_id": "M1", "category": "GLOBAL_US_INDEX", "share_class": "E-Class", "fx_class": "HEDGED",
             "verdict": "PASS", "quality_score": 80.1, "data_confidence_pct": 100, "all_in_cost_pct": 0.5, "ter_pct": 0.1,
             "master_ter_pct": 0.24, "td_pct": -0.3, "max_dd_5y_pct": -17.0, "aum_thb_m": 1200.0, "nav": 12.3,
             "nav_date": "2026-11-26", "gates": [{"gate": 1}], "quality_breakdown": {"x": 1}}]}
        with tempfile.TemporaryDirectory() as d:
            p = ds.write_monthly_snapshot(Path(d), payload, today=datetime.date(2026, 12, 10))
            self.assertEqual(p.name, "universe_2026-12.json")
            doc = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(doc["month"], "2026-12")
            # v4.7.3: plus the per-dimension scores, so month-to-date score moves can be explained exactly
            self.assertEqual(list(doc["funds"][0].keys()), list(ds.SNAPSHOT_FIELDS) + ["quality_parts", "v5_score", "v5_verdict"])
            self.assertNotIn("gates", doc["funds"][0])
            payload["funds"][0]["quality_score"] = 10.0
            self.assertIsNone(ds.write_monthly_snapshot(Path(d), payload, today=datetime.date(2026, 12, 28)),
                              "the month's first snapshot is never rewritten")
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["funds"][0]["quality_score"], 80.1)
            p2 = ds.write_monthly_snapshot(Path(d), payload, today=datetime.date(2027, 1, 2))
            self.assertEqual(p2.name, "universe_2027-01.json")

    def test_bot_commits_the_snapshots(self):
        wf = (ROOT / ".github" / "workflows" / "auto_radar.yml").read_text(encoding="utf-8")
        self.assertIn("git add data/snapshots", wf)


class TestFormulaFreezeAndCi(unittest.TestCase):
    def test_frozen_settings(self):
        q = RULES["quality_score_v4"]
        self.assertEqual(ds.DEFAULT_QUALITY_V4["missing_dimension_score"], 50.0)
        self.assertEqual(q.get("missing_dimension_score", 50.0), 50.0)
        self.assertTrue(q.get("include_master_fund_ter", True))
        weights = q.get("weights") or ds.DEFAULT_QUALITY_V4.get("weights")
        if weights:
            self.assertEqual([weights[k] for k in ("cost", "td", "mdd", "peer_ret", "aum")], [40, 25, 15, 10, 10])
        fz = RULES["formula_freeze"]
        self.assertEqual((fz["since"], fz["until"]), ("2026-12-10", "2027-06-30"))
        self.assertEqual(ds.SCHEMA_VERSION, "4.4.2-hybrid")
        self.assertIn(ds.SCHEMA_VERSION, ds.UPGRADE_NOTES)
        self.assertIn("Formula Freeze", ds.UPGRADE_NOTES[ds.SCHEMA_VERSION][0])

    def test_ci_workflow(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for needle in ("pull_request", "push", '"data/**"', 'python-version: "3.12"', 'node-version: "20"',
                       "pytest -q tests/", "tests/test_*.js", "config/*.json"):
            self.assertIn(needle, ci)


if __name__ == "__main__":
    unittest.main()
