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
                # v4.0.1: young funds no longer count as MDD peers, so a 5th mature peer keeps the percentile method
                "code": "EQ-P6", "category": "GLOBAL_US_INDEX", "peer_bucket": "EQUITY",
                "ter_pct": 0.6, "max_dd_5y_pct": -25.0, "aum_thb_m": 400.0, "regis_date": "2018-01-01",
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
        # v4.3.0: the missing TD (w=25) counts as neutral 50 — not 0 (would be 67.0) and no longer dropped (was 89.3)
        # cost=87.41 (w=40), mdd=80.0 (w=15), peer_ret=100.0 (w=10), aum=100.0 (w=10), td=50 (w=25) -> 7946.4/100 = 79.5
        self.assertAlmostEqual(by_code["EQ-NO-TD"]["quality_score"], 79.5, places=1)

        # Young fund with 0% TER must treat cost as NO_DATA (confidence drops by 40)
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["quality_breakdown"]["cost"]["status"], "NO_DATA_YOUNG_ZERO_TER")
        # v4.0.1: a fund younger than 3 years has not lived through a full drawdown -> MDD is not scored either (-15)
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["quality_breakdown"]["mdd"]["status"], "NO_DATA_SHORT_HISTORY")
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["data_confidence_pct"], 45)
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["verdict"], "INCOMPLETE")   # < 60% data -> never ranked as PASS
        self.assertEqual(by_code["EQ-YOUNG-ZERO"]["quality_breakdown"]["aum"]["score"], 0.0)

        # Gold group has < 5 peers -> anchor fallback
        self.assertEqual(by_code["GOLD-ONE"]["quality_breakdown"]["mdd"]["method"], "anchor_fallback")
        self.assertEqual(by_code["GOLD-ONE"]["all_in_cost_pct"], 0.414)

    def test_universe_rescore_integrity(self):
        doc = ds.load_json(ROOT / "data" / "universe.json")
        self.assertTrue(str(doc["schema_version"]).startswith("4."), doc["schema_version"])
        funds = doc["funds"]
        self.assertGreaterEqual(len(funds), 300)   # grows with every discover run
        # size follows config/portfolio.json from the next bot run (exact match is checked in test_v474.py)
        self.assertGreaterEqual(sum(1 for f in funds if f.get("in_portfolio")), 1)

        for f in funds:
            self.assertIn(f["peer_bucket"], ("EQUITY", "BOND", "BALANCED", "GOLD"))
            self.assertIn(f["eligibility"], ("ELIGIBLE", "HARD_FAIL"))
            self.assertTrue(str(f["official_url"]).startswith("http"), f"Bad URL on {f['code']}: {f['official_url']}")

        by_code = {f["code"]: f for f in funds}
        self.assertEqual(by_code["PRINCIPAL iGOLD-E"]["category"], "GOLD_SATELLITE")
        self.assertEqual(by_code["PRINCIPAL iGOLD-E"]["eligibility"], "ELIGIBLE")
        self.assertEqual(by_code["PRINCIPAL iGOLD-A"]["category"], "GOLD_SATELLITE")
        self.assertIn(by_code["A-RING"]["category"], ("GLOBAL_US_INDEX", "REGIONAL_INDEX"))  # gold miners = equity, never gold
        self.assertGreater(by_code["SCBS&P500E"]["quality_score"], 70.0)
        self.assertGreater(by_code["SCBWORLD(E)"]["quality_score"], 75.0)

    def test_v401_bond_fx_rule(self):
        base = {"peer_bucket": "BOND", "asset_type": "BOND", "invest_country_flag": "1", "code": "X-BOND",
                "aum_thb_m": 1000.0, "dividend_policy": "N", "fund_status": "Registered", "proj_term_flag": "N", "proj_retail_type": "R"}
        el = lambda **kw: ds.evaluate_eligibility({**base, **kw}, self.rules)["eligibility"]
        self.assertEqual(el(fx_hedging_pct=60.0, fx_policy_sec="ดุลยพินิจ (dynamic hedging)"), "HARD_FAIL")   # real partial hedge
        self.assertEqual(el(fx_hedging_pct=0.0, fx_policy_sec="ป้องกันความเสี่ยงทั้งหมด (fully hedged)"), "ELIGIBLE")  # policy wins
        self.assertEqual(el(fx_hedging_pct=0.0, fx_policy_sec="ดุลยพินิจ (dynamic hedging)"), "ELIGIBLE")     # 0.0 = not reported
        self.assertEqual(el(fx_hedging_pct=None, fx_policy_sec="ไม่ป้องกัน (unhedged)"), "HARD_FAIL")
        self.assertEqual(el(code="X-BOND-USD", fx_hedging_pct=0.0, fx_policy_sec="ป้องกันความเสี่ยงทั้งหมด"), "HARD_FAIL")
        self.assertEqual(el(invest_country_flag="4", fx_hedging_pct=30.0, fx_policy_sec="ดุลยพินิจ"), "ELIGIBLE")  # Thai fund, part abroad
        self.assertEqual(el(invest_country_flag="3", fx_hedging_pct=0.0), "ELIGIBLE")

    def test_v401_index_split_and_keywords(self):
        model = self.rules["overlap_model"]
        self.assertFalse(ds.kw_in("KF-HSHARE-INDX", "^NDX"))
        self.assertTrue(ds.kw_in("ASP-NDX-UH", "^NDX"))
        self.assertFalse(ds.kw_in("BAILLIE GIFFORD WORLDWIDE", "WORLD"))
        self.assertTrue(ds.kw_in("KKP NASDAQ100", "NASDAQ"))
        self.assertFalse(ds.is_gold_commodity_text("GOLDMAN SACHS GLOBAL BOND", self.rules))
        mk = lambda **kw: {"invest_country_flag": "1", "asset_type": "EQUITY", "category": "GLOBAL_US_INDEX", **kw}
        self.assertEqual(ds.index_category(mk(code="SCBWORLD(E)", master_fund_sec="iShares MSCI World ETF"), self.rules), "GLOBAL_US_INDEX")
        self.assertEqual(ds.index_category(mk(code="SCBS&P500E", master_fund_sec="SPDR S&P 500 ETF Trust"), self.rules), "GLOBAL_US_INDEX")
        self.assertEqual(ds.index_category(mk(code="KF-HSHARE-INDX", master_fund_sec="Hang Seng China Enterprises Index ETF"), self.rules), "REGIONAL_INDEX")
        self.assertEqual(ds.index_category(mk(code="SCBGQUAL(E)", master_fund_sec="iShares MSCI World Quality Factor ETF"), self.rules), "REGIONAL_INDEX")
        self.assertEqual(ds.index_category(mk(code="SCBNDQ(E)", master_fund_sec="Invesco QQQ Trust"), self.rules), "REGIONAL_INDEX")
        prof, _ = ds.overlap_profile(mk(code="A-RING", name_en="GLOBAL GOLD MINERS INDEX FUND", master_fund_sec="iShares MSCI Global Gold Miners ETF"), model)
        self.assertNotEqual(prof, "GOLD")
        prof, _ = ds.overlap_profile(mk(code="ONE-UGG-RA", master_fund_sec="Baillie Gifford Worldwide Long Term Global Growth Fund"), model)
        self.assertNotEqual(prof, "MSCI_WORLD")

    def test_v404_money_market_nav_and_usd(self):
        model = self.rules["overlap_model"]
        bond = {"asset_type": "BOND", "invest_country_flag": "3", "category": "RMF", "code": "ES-MRMF",
                "name_th": "กองทุนเปิดอีสท์สปริง ธนบดี เพื่อการเลี้ยงชีพ"}
        self.assertEqual(ds.overlap_profile({**bond, "risk_level": 1}, model)[0], "MONEY_MARKET")   # SEC risk 1-2 = money market
        self.assertNotEqual(ds.overlap_profile({**bond, "risk_level": 4}, model)[0], "MONEY_MARKET")
        self.assertTrue(ds.is_usd_class({"code": "SCBUSDGOLD", "name_th": "กองทุนเปิดไทยพาณิชย์โกลด์ USD"}))
        self.assertTrue(ds.is_usd_class({"code": "KT-GOLDUH-USD-A"}))
        self.assertFalse(ds.is_usd_class({"code": "SCBWORLD(E)", "name_th": "กองทุนเปิดไทยพาณิชย์ ดัชนีหุ้นโลก"}))
        # a class with no NAV of its own is never ranked, whatever its score
        f = {"fund_status": "Registered", "eligibility": "ELIGIBLE", "quality_score": 90.0, "data_confidence_pct": 100,
             "nav_date": None, "diag_nav": {"rows_project": 6}}
        ds.apply_final_verdict(f, self.rules)
        self.assertEqual(f["verdict"], "INCOMPLETE")
        self.assertIn("NAV", f["incomplete_reason"])
        f.update(nav_date="2026-11-25")
        ds.apply_final_verdict(f, self.rules)
        self.assertEqual(f["verdict"], "PASS")
        self.assertNotIn("incomplete_reason", f)
        # SEC sometimes reports a single project-level NAV series ("main") for a project with several classes
        self.assertEqual(ds.nav_for_class({"main": {"nav": 10}}, "UIDPLUS", 2), {"nav": 10})
        self.assertIsNone(ds.nav_for_class({"A": {"nav": 10}, "B": {"nav": 11}}, "UIDPLUS-E", 3))

    def test_v401_single_verdict_on_universe(self):
        doc = ds.load_json(ROOT / "data" / "universe.json")
        ov = ds.Overrides(ds.load_json(ROOT / "config" / "manual_overrides.json", default={}))
        pins = ds.Pins(ds.load_json(ROOT / "config" / "portfolio.json"), ov)
        live = doc["funds"]
        out = ds.finalize([dict(f) for f in live], self.rules, ov, pins, {f["uid"]: f for f in live},
                          {ds.norm_code(f["code"]): f for f in live}, "daily", "2026-11-30", today=self.today)
        self.assertLessEqual(len(out), len(live))   # dividend classes of Thai ESG are hidden since v4.0.2
        for f in out:
            self.assertIn(f["verdict"], ("PASS", "CAUTION", "INCOMPLETE", "HARD_FAIL"))
            self.assertEqual(f["verdict"] == "HARD_FAIL", f["eligibility"] == "HARD_FAIL", f["code"])
            if f["verdict"] in ("PASS", "CAUTION"):
                self.assertGreaterEqual(f["data_confidence_pct"], 60, f["code"])
            for g in f["gates"]:
                if g["gate"] in (1, 2, 9):
                    self.assertNotEqual(g["status"], "HARD_FAIL", f["code"])
            self.assertIs(f["gates"][9].get("scored"), False)
        by = {f["code"]: f for f in out}
        self.assertEqual(by["KF-HSHARE-INDX"]["category"], "REGIONAL_INDEX")
        self.assertEqual(by["SCBWORLD(E)"]["category"], "GLOBAL_US_INDEX")
        self.assertEqual(by["PRINCIPAL iGOLD-E"]["category"], "GOLD_SATELLITE")
        self.assertEqual(by["AIA-ST"]["eligibility"], "ELIGIBLE")
        self.assertFalse(any(f["share_class"] == "D-Class" and not f["in_portfolio"] for f in out))   # v4.0.2: hidden
        est = [f for f in out if f.get("ter_est_pct") is not None]
        self.assertTrue(all(f["ter_pct"] is None for f in est))
        self.assertTrue(all(f["quality_breakdown"]["cost"]["status"]
                            == ("UPPER_BOUND_E" if f.get("ter_est_kind") == "UPPER_BOUND_E" else "ESTIMATED_SIBLING") for f in est))
        for code in ("SCBWORLD(E)", "KKP US500-UH-E", "KKP INRMF", "KKP GB THAI ESG"):
            self.assertEqual(by[code]["verdict"], "PASS", code)

    def test_v402_dividend_classes_and_ter_estimates(self):
        for code in ("KFGBTHAIESG-D", "ES-DIV70THAIESGX-68D", "ES-DIV70THAIESGX-LD", "KFTHAIESGD", "SCBTP(THAIESGD)"):
            self.assertEqual(ds.detect_share_class(code, tax_type="Thai ESG"), "D-Class", code)
        for code in ("KFGBTHAIESG-A", "K-70THAIESGX-68", "SCBTB(THAIESGE)", "KF70-THAIESGX-L"):
            self.assertIn(ds.detect_share_class(code, tax_type="Thai ESG"), ("ThaiESG", "ThaiESGX"), code)
        funds = [
            {"code": "X(E)", "proj_id": "P1", "ter_pct": None},
            {"code": "X(A)", "proj_id": "P1", "ter_pct": 0.85},
            {"code": "Y(E)", "proj_id": "P2", "ter_pct": None, "ter_sibling_pct": 0.40, "ter_sibling_from": "Y(A)"},
            {"code": "Z", "proj_id": "P3", "ter_pct": None},
        ]
        ds.apply_ter_estimates(funds)
        self.assertEqual((funds[0]["ter_est_pct"], funds[0]["ter_est_from"]), (0.85, "X(A)"))
        self.assertNotIn("ter_est_pct", funds[1])               # real SEC TER is never replaced
        self.assertEqual(funds[2]["ter_est_pct"], 0.40)
        self.assertNotIn("ter_est_pct", funds[3])
        latest = {"PGE-UH-E": {"last_val": "10.5", "nav_date": "2026-11-27"}, "PGE-UH-A": {"last_val": "10.1"}}
        self.assertEqual(ds.nav_for_class(latest, "KKP PGE-UH-E", 7)["last_val"], "10.5")

    def test_v406_ter_zero_is_no_data(self):
        """SEC TER 0.00% = no fee table for that class -> sibling estimate or NO_DATA, never a 'free' fund."""
        doc = ds.load_json(ROOT / "data" / "universe.json")
        ov = ds.Overrides(ds.load_json(ROOT / "config" / "manual_overrides.json", default={}))
        pins = ds.Pins(ds.load_json(ROOT / "config" / "portfolio.json"), ov)
        live = [dict(f) for f in doc["funds"]]
        target = next(f for f in live if f.get("ter_pct") not in (None, 0) and not f.get("in_portfolio"))
        target["ter_pct"] = 0.0
        out = ds.finalize(live, self.rules, ov, pins, {}, {}, "daily", "2026-12-02", today=self.today)
        f = next(x for x in out if x["uid"] == target["uid"])
        self.assertIsNone(f["ter_pct"])
        self.assertTrue(f.get("ter_reported_zero"))
        self.assertNotEqual(f["gates"][0]["status"], "PASS" if f.get("ter_est_pct") is None else "__never__")
        self.assertFalse(any(x.get("ter_pct") == 0 for x in out))

    def test_v409_e_class_ter_is_upper_bound(self):
        """E-type class without its own TER: other classes' TER is a ceiling, not an estimate (E is usually far cheaper)."""
        self.assertTrue(ds.is_e_type_class({"code": "KKP PGE-UH-E", "share_class": "E-Class"}))
        self.assertTrue(ds.is_e_type_class({"code": "SCBRMWORLD(E)", "share_class": "RMF"}))
        self.assertTrue(ds.is_e_type_class({"code": "SCBTB(ThaiESGE)", "share_class": "ThaiESG"}))
        self.assertFalse(ds.is_e_type_class({"code": "SCBTB(ThaiESGA)", "share_class": "ThaiESG"}))
        self.assertFalse(ds.is_e_type_class({"code": "KKP PGE-UH", "share_class": "General"}))
        funds = [
            {"code": "P-E", "share_class": "E-Class", "proj_id": "P1", "ter_pct": None},
            {"code": "P", "share_class": "General", "proj_id": "P1", "ter_pct": 0.67},
            {"code": "P-SSF", "share_class": "SSF", "proj_id": "P1", "ter_pct": 0.70},
            {"code": "Q(E)", "share_class": "RMF", "proj_id": "P2", "ter_pct": None},
            {"code": "Q(ThaiESGE)", "share_class": "ThaiESG", "proj_id": "P2", "ter_pct": 0.09},
            {"code": "Q(A)", "share_class": "A-Class", "proj_id": "P2", "ter_pct": 0.50},
            {"code": "R-A", "share_class": "A-Class", "proj_id": "P3", "ter_pct": None},
            {"code": "R", "share_class": "General", "proj_id": "P3", "ter_pct": 0.50},
            {"code": "R-SSF", "share_class": "SSF", "proj_id": "P3", "ter_pct": 0.70},
        ]
        ds.apply_ter_estimates(funds)
        e, q, r = funds[0], funds[3], funds[6]
        self.assertEqual((e["ter_est_pct"], e["ter_est_from"], e["ter_est_kind"]), (0.67, "P", "UPPER_BOUND_E"))   # cheapest, not highest
        self.assertEqual((q["ter_est_pct"], q["ter_est_from"], q["ter_est_kind"]), (0.09, "Q(ThaiESGE)", "SIBLING"))
        self.assertEqual((r["ter_est_pct"], r["ter_est_kind"]), (0.70, "SIBLING"))                                 # normal classes unchanged

        # end-to-end on live data: E-type classes priced from non-E siblings are labelled, never CAUTION on Gate 1
        doc = ds.load_json(ROOT / "data" / "universe.json")
        ov = ds.Overrides(ds.load_json(ROOT / "config" / "manual_overrides.json", default={}))
        pins = ds.Pins(ds.load_json(ROOT / "config" / "portfolio.json"), ov)
        out = ds.finalize([dict(f) for f in doc["funds"]], self.rules, ov, pins, {}, {}, "daily", "2026-12-02", today=self.today)
        bounded = [f for f in out if f.get("ter_est_kind") == "UPPER_BOUND_E"]
        self.assertTrue(bounded, "live data should contain E classes without their own TER")
        for f in bounded:
            self.assertTrue(ds.is_e_type_class(f), f["code"])
            self.assertEqual(f["quality_breakdown"]["cost"]["status"], "UPPER_BOUND_E", f["code"])
            self.assertTrue(f.get("quality_lower_bound"), f["code"])
            self.assertNotEqual(f["gates"][0]["status"], "CAUTION", f["code"])
        for f in out:
            if ds.is_e_type_class(f) and f.get("ter_pct") is None and f.get("ter_est_kind") == "SIBLING":
                sib = next(x for x in out if x["code"] == f["ter_est_from"])
                self.assertTrue(ds.is_e_type_class(sib), f"{f['code']} priced from non-E class {f['ter_est_from']}")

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
        # ~470 bytes per fund; the full radar (~900 funds with NAV history) lands around 420 KB
        self.assertLess(os.path.getsize(qpath), 700 * 1024, "quant_matrix.json should stay < 700 KB")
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


    def test_v4011_mdd_anomaly_only_for_index_funds(self):
        mk = lambda code, dd, **kw: {"code": code, "uid": code, "max_dd_5y_pct": dd, "regis_date": "2015-01-01",
                                     "category": "RMF", "asset_type": "EQUITY", "peer_bucket": "EQUITY",
                                     "risk_level": 6, "management_style": "AM", **kw}
        jp = dict(category="REGIONAL_INDEX", overlap_profile="JAPAN", management_style="PN")
        funds = [mk(f"JP{i}", -20.0 - i, **jp) for i in range(5)] + [mk("JP-BAD", -84.6, **jp)]
        funds += [mk(f"TH{i}", -30.0 - i) for i in range(5)] + [mk("THEME-CRASH", -80.0)]
        cn = dict(category="REGIONAL_INDEX", overlap_profile="CHINA", management_style="PN")
        funds += [mk(f"CN{i}", -50.0 - 3 * i, **cn) for i in range(5)] + [mk("CN-DEEP", -78.0, **cn)]
        ds.compute_mdd_peers(funds, self.rules, self.today)
        by = {f["code"]: f for f in funds}
        self.assertTrue(by["JP-BAD"]["mdd_anomaly"])           # index fund 60 pts below Japan peers = data error
        self.assertFalse(by["THEME-CRASH"]["mdd_anomaly"])     # active thematic fund really fell 80%
        self.assertFalse(by["CN-DEEP"]["mdd_anomaly"])         # China index peers are deep too (gap < 40)
        ds.compute_quality_scores(funds, self.rules, self.today)
        self.assertIsNone(by["JP-BAD"]["quality_breakdown"]["mdd"]["score"])
        self.assertEqual(by["THEME-CRASH"]["quality_breakdown"]["mdd"]["method"], "percentile")
        self.assertLess(by["THEME-CRASH"]["quality_breakdown"]["mdd"]["score"], 10)

    def test_v4011_changelog_alerts_only_for_portfolio(self):
        base = {"category": "REGIONAL_INDEX", "share_class": "A-Class", "verdict": "CAUTION", "quality_score": 50.0,
                "gates": [], "aum_thb_m": 900.0}
        prev = [dict(base, uid="r", code="RADAR-X", master_fund_sec="Old Fund A", in_portfolio=False),
                dict(base, uid="p", code="MINE-Y", master_fund_sec="Old Fund B", in_portfolio=True),
                dict(base, uid="q", code="RADAR-Q", master_fund_sec="Same", in_portfolio=False)]
        new = [dict(prev[0], master_fund_sec="New Fund A"), dict(prev[1], master_fund_sec="New Fund B"),
               dict(prev[2], quality_score=75.0, verdict="PASS")]
        old_log = [{"id": "x1", "type": "WATCH", "code": "RADAR-X", "title": "[HARD-FAIL] ตรวจพบการเปลี่ยน Master Fund: RADAR-X", "detail": ""},
                   {"id": "x2", "type": "WATCH", "code": "RADAR-Q", "title": "คะแนนคุณภาพเปลี่ยน: RADAR-Q", "detail": ""}]
        log = ds.generate_changelog(prev, new, old_log, "daily", "daily")
        by_title = {e["title"]: e for e in log}
        self.assertEqual(by_title["[เปลี่ยน MASTER] RADAR-X"]["type"], "RADAR_INFO")
        self.assertEqual(by_title["[เปลี่ยน MASTER] MINE-Y"]["type"], "WATCH")
        self.assertEqual(by_title["ผลประเมินเปลี่ยน: RADAR-Q"]["type"], "SCORE_UP")       # CAUTION -> PASS flip
        self.assertFalse(any(e["title"].startswith("คะแนนคุณภาพเปลี่ยน: RADAR") and e["type"] != "RADAR_INFO" for e in log))
        self.assertFalse(any(e["title"].startswith("[HARD-FAIL] ตรวจพบการเปลี่ยน Master") for e in log))   # migrated
        legacy = ds.migrate_changelog_entry({"type": "WATCH", "code": "KFGDB-A", "title": "แจ้งเตือนขนาดกองทุน (AUM): KFGDB-A"}, set())
        self.assertEqual(legacy["type"], "RADAR_INFO")    # v4.0.12: old AUM alerts for funds not held

    def test_v4012_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        res = subprocess.run([node, str(ROOT / "tests" / "test_v4012.js")], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"v4.0.12 JS suite failed:\n{res.stdout}\n{res.stderr}")

    def test_v4011_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        res = subprocess.run([node, str(ROOT / "tests" / "test_v4011.js")], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"v4.0.11 JS suite failed:\n{res.stdout}\n{res.stderr}")

if __name__ == "__main__":
    unittest.main()
