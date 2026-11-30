import datetime
import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import discover_and_sync as ds  # noqa: E402
import build_quant_matrix as bqm  # noqa: E402


class TestPhase1ScoringAndFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = ds.load_json(ROOT / "config" / "radar_rules.json")
        cls.today = datetime.date(2026, 11, 30)

    def test_gold_classification_and_peer_bucket(self):
        gold_info = ds.row_info({
            "proj_id": "M0613_2555",
            "proj_abbr_name": "PRINCIPAL iGOLD",
            "fund_class_name": "PRINCIPAL iGOLD-E",
            "proj_name_en": "PRINCIPAL GOLD INCOME FUND",
            "proj_name_th": "กองทุนเปิดพรินซิเพิล โกลด์ อินคัม",
            "policy_desc": "กองทุนรวมทรัพย์สินทางเลือก",
            "fund_class_detail": "ชนิด E",
            "fund_status": "Registered",
            "proj_term_flag": "N",
            "proj_retail_type": "R",
            "invest_country_flag": "1",
            "management_style": "PN",
        })
        cat, _ = ds.classify(gold_info, self.rules)
        self.assertEqual(cat, "GOLD_SATELLITE")
        self.assertEqual(ds.compute_peer_bucket({"category": cat, "asset_type": "OTHER", "code": "PRINCIPAL iGOLD-E"}, self.rules), "GOLD")

        miner_info = ds.row_info({
            "proj_id": "M0001_2560",
            "proj_abbr_name": "A-RING",
            "fund_class_name": "main",
            "proj_name_en": "GLOBAL GOLD MINERS INDEX FUND",
            "proj_name_th": "กองทุนเปิดหุ้นเหมืองทองคำโลก",
            "policy_desc": "ตราสารทุน",
            "fund_status": "Registered",
            "proj_term_flag": "N",
            "proj_retail_type": "R",
            "invest_country_flag": "1",
            "management_style": "PN",
        })
        miner_cat, _ = ds.classify(miner_info, self.rules)
        self.assertEqual(miner_cat, "GLOBAL_US_INDEX")
        self.assertEqual(ds.compute_peer_bucket({"category": miner_cat, "asset_type": "EQUITY", "code": "A-RING", "master_fund": "iShares MSCI Global Gold Miners ETF"}, self.rules), "EQUITY")

        self.assertEqual(ds.compute_peer_bucket({"category": "RMF", "asset_type": "BOND", "code": "KKP INRMF"}, self.rules), "BOND")
        self.assertEqual(ds.compute_peer_bucket({"category": "THAI_ESG_ESGX", "asset_type": "BOND", "code": "KKP GB THAI ESG"}, self.rules), "BOND")

    def test_sanitize_url(self):
        self.assertEqual(ds.sanitize_url("www.ktam.co.th/th/fund.aspx"), "https://www.ktam.co.th/th/fund.aspx")
        self.assertEqual(ds.sanitize_url("https://am.kkpfg.com/test"), "https://am.kkpfg.com/test")
        self.assertEqual(ds.sanitize_url("http://example.com"), "http://example.com")
        self.assertIsNone(ds.sanitize_url(""))
        self.assertIsNone(ds.sanitize_url("null"))

    def test_eligibility_separation(self):
        base = {
            "aum_thb_m": 1000.0,
            "dividend_policy": "N",
            "share_class": "E-Class",
            "fund_status": "Registered",
            "proj_term_flag": "N",
            "proj_retail_type": "R",
            "peer_bucket": "EQUITY",
            "invest_country_flag": "1",
            "fx_hedging_pct": 0.0,
        }
        self.assertEqual(ds.evaluate_eligibility(dict(base), self.rules)["eligibility"], "ELIGIBLE")
        self.assertEqual(ds.evaluate_eligibility({**base, "aum_thb_m": 42.0}, self.rules)["eligibility"], "HARD_FAIL")
        self.assertEqual(ds.evaluate_eligibility({**base, "dividend_policy": "Y"}, self.rules)["eligibility"], "HARD_FAIL")
        self.assertEqual(ds.evaluate_eligibility({**base, "peer_bucket": "BOND", "fx_hedging_pct": 60.0}, self.rules)["eligibility"], "HARD_FAIL")
        self.assertEqual(ds.evaluate_eligibility({**base, "peer_bucket": "BOND", "fx_hedging_pct": None}, self.rules)["eligibility"], "ELIGIBLE")

    def test_quality_score_math_and_nodata_renormalization(self):
        # 5 equity peers so MDD uses percentile rank, plus 1 missing TD fund, plus 1 young zero-TER fund, plus 1 gold fund (<5 peers fallback)
        funds = [
            {
                "code": "EQ-TOP", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "invest_country_flag": "1", "master_fund_country": "ไอร์แลนด์",
                "ter_pct": 0.10, "frontend_fee_pct": 0.0, "td_pct": 0.0,
                "max_dd_5y_pct": -10.0, "peer_diff_pct": 4.0, "aum_thb_m": 2000.0,
                "regis_date": "2020-01-01",
            },
            {
                "code": "EQ-NO-TD", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "invest_country_flag": "1", "master_fund_country": "ไอร์แลนด์",
                "ter_pct": 0.10, "frontend_fee_pct": 0.0, "td_pct": None,
                "max_dd_5y_pct": -10.0, "peer_diff_pct": 4.0, "aum_thb_m": 2000.0,
                "regis_date": "2020-01-01",
            },
            {
                "code": "EQ-YOUNG-ZERO", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "invest_country_flag": "1", "master_fund_country": "สหรัฐอเมริกา",
                "ter_pct": 0.0, "frontend_fee_pct": 0.0, "td_pct": 0.0,
                "max_dd_5y_pct": -12.0, "peer_diff_pct": 0.0, "aum_thb_m": 50.0,
                "regis_date": "2026-09-01",
            },
            {
                "code": "EQ-P4", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "ter_pct": 0.5, "max_dd_5y_pct": -20.0, "aum_thb_m": 500.0,
            },
            {
                "code": "EQ-P5", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "ter_pct": 0.8, "max_dd_5y_pct": -30.0, "aum_thb_m": 300.0,
            },
            {
                "code": "GOLD-ONE", "category": "GOLD_SATELLITE", "peer_bucket": "GOLD",
                "invest_country_flag": "1", "master_fund_country": "สิงคโปร์",
                "ter_pct": 0.414, "frontend_fee_pct": 0.0, "td_pct": -2.66,
                "max_dd_5y_pct": -29.6, "peer_diff_pct": 0.21, "aum_thb_m": 724.95,
                "regis_date": "2012-11-16",
            },
        ]
        ds.compute_quality_scores(funds, self.rules, self.today)

        by_code = {f["code"]: f for f in funds}
        self.assertEqual(by_code["EQ-TOP"]["data_confidence_pct"], 100)
        self.assertEqual(by_code["EQ-NO-TD"]["data_confidence_pct"], 75)
        self.assertEqual(by_code["EQ-NO-TD"]["quality_breakdown"]["td"]["status"], "NO_DATA")
        # Renormalized over available weight 75 (not penalized with 0/25, which would yield 67.0)
        # cost=87.41 (w=40), mdd=80.0 (w=15), peer_ret=100.0 (w=10), aum=100.0 (w=10) -> 6696.4/75 = 89.3
        self.assertAlmostEqual(by_code["EQ-NO-TD"]["quality_score"], 89.3, places=1)

        # Young fund with 0% TER must treat cost as NO_DATA (confidence drops by 40)
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["quality_breakdown"]["cost"]["status"], "NO_DATA_YOUNG_ZERO_TER")
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["data_confidence_pct"], 60)
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["quality_breakdown"]["aum"]["score"], 0.0)

        # Gold group has < 5 peers -> anchor fallback
        self.assertEqual(by_code["GOLD-ONE"]["quality_breakdown"]["mdd"]["method"], "anchor_fallback")
        self.assertEqual(by_code["GOLD-ONE"]["all_in_cost_pct"], 0.414)

    def test_universe_rescore_integrity(self):
        doc = ds.load_json(ROOT / "data" / "universe.json")
        self.assertEqual(doc["schema_version"], "4.0-hybrid")
        funds = doc["funds"]
        self.assertEqual(len(funds), 304)
        self.assertEqual(sum(1 for f in funds if f.get("in_portfolio")), 4)

        for f in funds:
            self.assertIn(f["peer_bucket"], ("EQUITY", "BOND", "BALANCED", "GOLD"))
            self.assertIn(f["eligibility"], ("ELIGIBLE", "HARD_FAIL"))
            self.assertTrue(str(f["official_url"]).startswith("http"), f"Bad URL on {f['code']}: {f['official_url']}")

        by_code = {f["code"]: f for f in funds}
        self.assertEqual(by_code["PRINCIPAL iGOLD-E"]["category"], "GOLD_SATELLITE")
        self.assertEqual(by_code["PRINCIPAL iGOLD-E"]["eligibility"], "ELIGIBLE")
        self.assertEqual(by_code["PRINCIPAL iGOLD-A"]["category"], "GOLD_SATELLITE")
        self.assertEqual(by_code["A-RING"]["category"], "GLOBAL_US_INDEX")
        self.assertGreater(by_code["SCBS&P500E"]["quality_score"], 70.0)
        self.assertGreater(by_code["SCBWORLD(E)"]["quality_score"], 75.0)

    def test_phase2_combiner_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required to run Phase 2 JS tests")
        res = subprocess.run(
            [node, str(ROOT / "tests" / "test_combiner_phase2.js")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"Phase 2 JS suite failed:\n{res.stdout}\n{res.stderr}")

    def test_quant_monthly_cache_and_returns(self):
        cache = {"projects": {}}
        rows = [
            {"fund_class_name": "SCBWORLD(E)", "nav_date": "2026-09-15", "last_val": 10.0},
            {"fund_class_name": "SCBWORLD(E)", "nav_date": "2026-09-30", "last_val": 10.5},
            {"fund_class_name": "SCBWORLD(E)", "nav_date": "2026-10-30", "last_val": 11.55},
            {"fund_class_name": "SCBWORLD(E)", "nav_date": "2026-11-27", "last_val": 10.395},
        ]
        bqm.ingest_nav_rows_to_cache(cache, "M0465_2564", rows, backfilled_since="2026-09")
        cls_map = cache["projects"]["M0465_2564"]["classes"]["SCBWORLD(E)"]
        self.assertEqual(cls_map["2026-09"], 10.5)
        rets = bqm.compute_monthly_returns(cls_map, ["2026-09", "2026-10", "2026-11"])
        self.assertEqual(rets, [None, 10.0, -10.0])

    def test_quant_sibling_proxy(self):
        target = bqm.build_month_axis("2026-11", 12)
        proj_classes = {
            "TEST-E": {
                "2026-06": 10.0, "2026-07": 10.2, "2026-08": 10.4,
                "2026-09": 10.5, "2026-10": 10.7, "2026-11": 10.8,
            },
            "TEST-A": {
                "2025-11": 9.0, "2025-12": 9.1, "2026-01": 9.2, "2026-02": 9.4,
                "2026-03": 9.5, "2026-04": 9.7, "2026-05": 9.8, "2026-06": 9.9,
                "2026-07": 10.1, "2026-08": 10.3, "2026-09": 10.4, "2026-10": 10.6, "2026-11": 10.7,
            },
            "TEST-D": {
                "2025-11": 8.0, "2025-12": 8.1, "2026-01": 8.2,
            },
        }
        fund = {"sec_fund_class_name": "TEST-E"}
        merged, proxy = bqm.apply_sibling_proxy(fund, proj_classes, target)
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy["class_key"], "TEST-A")
        self.assertEqual(proxy["own_months"], 5)
        self.assertEqual(proxy["proxy_months"], 7)
        self.assertEqual(sum(1 for x in merged if x is not None), 12)

    def test_quant_demo_matrix_integrity(self):
        qpath = ROOT / "data" / "quant_matrix.json"
        self.assertTrue(qpath.exists(), "data/quant_matrix.json must exist")
        self.assertLess(os.path.getsize(qpath), 400 * 1024, "quant_matrix.json should stay < 400 KB")
        q = ds.load_json(qpath)
        self.assertEqual(len(q["months"]), 60)
        codes = {v["code"] for v in q["funds"].values()}
        for required in ("SCBWORLD(E)", "KKP US500-UH-E", "KKP INRMF", "KKP GB THAI ESG", "PRINCIPAL iGOLD-E"):
            self.assertIn(required, codes)
        for v in q["funds"].values():
            for x in v["m_ret"]:
                if x is not None:
                    self.assertTrue(math.isfinite(x))

    def test_phase3_quant_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        res = subprocess.run(
            [node, str(ROOT / "tests" / "test_quant_phase3.js")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"Phase 3 JS suite failed:\n{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
