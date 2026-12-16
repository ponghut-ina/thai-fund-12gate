"""v4.7.3: explain Quality Score moves (reporting only — the formula is unchanged), alert held funds from 3 points."""
import copy
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import discover_and_sync as ds  # noqa: E402

RULES = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))


def part(score, weight, status="OK", raw=None, **kw):
    return {"score": score, "weight": weight, "status": status, "raw": raw, **kw}


def fund(code, q, verdict="PASS", mdd=None, mdd_status="OK", aum=100.0, in_portfolio=False):
    return {"code": code, "uid": code, "quality_score": q, "verdict": verdict, "in_portfolio": in_portfolio,
            "category": "THAI_ESG_ESGX", "share_class": "ThaiESG", "amc": "KKPAM", "aum_thb_m": 10000.0,
            "quality_breakdown": {
                "cost": part(90.67, 40, raw=0.248), "td": part(100.0, 25, raw=0.31),
                "mdd": part(mdd, 15, mdd_status, raw=-9.85, method="percentile", peer_median=-1.21),
                "peer_ret": part(44.25, 10, raw=-0.23), "aum": part(aum, 10, raw=10494.0)}}


class TestExplainMove(unittest.TestCase):
    def test_kkp_case_mdd_starts_counting(self):
        old = fund("KKP GB THAI ESG", 83.2, mdd=None, mdd_status="NO_DATA_SHORT_HISTORY")
        new = fund("KKP GB THAI ESG", 76.4, mdd=4.55)
        mv = ds.explain_score_move(new, old, 50.0, 3.0, "2026-12-15")
        self.assertEqual(mv["delta"], -6.8)
        self.assertEqual(len(mv["drivers"]), 1)
        d = mv["drivers"][0]
        self.assertEqual((d["dim"], d["pts"], d["score_from"], d["score_to"]), ("mdd", -6.8, None, 4.55))
        self.assertAlmostEqual(sum(x["pts"] for x in mv["drivers"]), mv["delta"], places=1)
        txt = ds.move_reason_text(mv)
        self.assertIn("MDD 5 ปี เริ่มนับ", txt)
        self.assertIn("ค่ากลางกลุ่ม -1.21%", txt)
        self.assertIn("-6.8 คะแนน", txt)

    def test_small_moves_and_missing_scores_are_ignored(self):
        self.assertIsNone(ds.explain_score_move(fund("A", 80.0), fund("A", 78.5), 50.0, 3.0))
        self.assertIsNone(ds.explain_score_move(fund("A", None), fund("A", 70.0), 50.0, 3.0))

    def test_attach_keeps_moves_for_keep_days(self):
        rules = copy.deepcopy(RULES)
        rules["quality_score_v4"]["score_move_keep_days"] = 14
        prev = [fund("A", 83.2, mdd=None, mdd_status="NO_DATA_SHORT_HISTORY"), fund("B", 60.0, mdd=50.0)]
        new = [fund("A", 76.4, mdd=4.55), fund("B", 61.0, mdd=50.0)]
        self.assertEqual(ds.attach_score_moves(new, prev, rules, datetime.date(2026, 12, 15)), 1)
        self.assertEqual(new[0]["score_move"]["date"], "2026-12-15")
        self.assertNotIn("score_move", new[1])
        # next run: no new move -> the recent move is carried; 15 days later it expires
        later = [copy.deepcopy(new[0])]
        later[0].pop("score_move")
        ds.attach_score_moves(later, new, rules, datetime.date(2026, 12, 20))
        self.assertEqual(later[0]["score_move"]["delta"], -6.8)
        expired = [copy.deepcopy(later[0])]
        ds.attach_score_moves(expired, later, rules, datetime.date(2026, 12, 30))
        self.assertNotIn("score_move", expired[0])

    def test_formula_unchanged(self):
        q = RULES["quality_score_v4"]
        self.assertEqual(q["weights"], {"cost": 40, "td": 25, "mdd": 15, "peer_ret": 10, "aum": 10})
        self.assertEqual(q["missing_dimension_score"], 50.0)
        self.assertEqual((q["score_move_alert_pts"], q["score_move_keep_days"]), (3.0, 14))


class TestHeldFundAlert(unittest.TestCase):
    def test_held_fund_alert_from_three_points_with_reason(self):
        prev = [fund("KKP GB THAI ESG", 83.2, mdd=None, mdd_status="NO_DATA_SHORT_HISTORY", in_portfolio=True),
                fund("RADAR", 70.0, mdd=50.0)]
        new = [fund("KKP GB THAI ESG", 76.4, mdd=4.55, in_portfolio=True), fund("RADAR", 64.0, mdd=10.0)]
        day = datetime.datetime(2026, 12, 15, 22, 19, tzinfo=datetime.timezone(datetime.timedelta(hours=7)))
        with mock.patch.object(ds, "now_ict", return_value=day), mock.patch.object(ds, "today_ict", return_value=day.date()):
            ds.attach_score_moves(new, prev, RULES, day.date())
            log = ds.generate_changelog(prev, new, [], "daily", "daily")
        held = [e for e in log if e["code"] == "KKP GB THAI ESG"]
        self.assertEqual(len(held), 1, "6.8 points was below the old fixed 10-point rule")
        self.assertEqual(held[0]["type"], "WATCH")
        self.assertIn("83.2 → 76.4 (-6.8, PASS)", held[0]["detail"])
        self.assertIn("MDD 5 ปี เริ่มนับ", held[0]["detail"])
        self.assertFalse([e for e in log if e["code"] == "RADAR"], "radar funds: only PASS<->CAUTION flips go to the changelog")
        self.assertIn("score_move", new[1], "but the move is still stored for the web list")


class TestSnapshotParts(unittest.TestCase):
    def test_snapshot_keeps_dimension_scores(self):
        payload = {"schema_version": ds.SCHEMA_VERSION, "last_sync": "2027-01-04 20:40 ICT", "funds": [fund("A", 76.4, mdd=4.55)]}
        with tempfile.TemporaryDirectory() as d:
            p = ds.write_monthly_snapshot(Path(d), payload, today=datetime.date(2027, 1, 4))
            doc = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(doc["funds"][0]["quality_parts"], {"cost": 90.67, "td": 100.0, "mdd": 4.55, "peer_ret": 44.25, "aum": 100.0})


class TestRealDataIfPresent(unittest.TestCase):
    def test_moves_add_up_on_the_live_universe(self):
        u = json.loads((ROOT / "data" / "universe.json").read_text(encoding="utf-8"))
        for f in u["funds"]:
            mv = f.get("score_move")
            if mv and mv.get("drivers"):
                self.assertAlmostEqual(sum(d["pts"] for d in mv["drivers"]), mv["delta"], delta=0.6, msg=f["code"])


if __name__ == "__main__":
    unittest.main()
