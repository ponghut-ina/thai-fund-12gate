"""v4.3.0 regression tests for the v4.2.2 Critical / High audit.

(a) NAV month gaps (ABMIX70 / PMIX must not flip to a positive CAGR)
(b) Non-retail classes (K-US500X-C(A), M-RMF-P, K-GDBOND-Z(A) ...) never PASS
(c) Sibling proxy never borrows (25D) / -D68 / -R classes; TER gap recorded
(d) Overlap: TLWORLDXUS-X != MSCI_WORLD, TLWORLD-X = MSCI_ACWI, ES-WDEQ = UCITS
plus: TD tolerance, neutral score for missing data, master-ETF TER, FX peer reference, fund links.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_quant_matrix as bq  # noqa: E402
import discover_and_sync as ds  # noqa: E402

RULES = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
DATA = ROOT / "data"


def require_v430_data(tc):
    """Data checks only mean something once the bot has rebuilt data/ with the v4.3+ pipeline."""
    upath = DATA / "universe.json"
    if not upath.exists():
        tc.skipTest("no data/")
    ver = str(json.loads(upath.read_text(encoding="utf-8")).get("schema_version", "0"))
    m = re.match(r"(\d+)\.(\d+)", ver)
    if not m or (int(m.group(1)), int(m.group(2))) < (4, 3):
        tc.skipTest(f"data/ is schema {ver} — run discover + quant-backfill first")


def months(start_y, start_m, n):
    out, y, m = [], start_y, start_m
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


class TestNavGaps(unittest.TestCase):
    """(a) a gap in month-end NAVs must not erase the price change across it."""

    def test_gap_is_bridged_geometrically(self):
        tm = months(2024, 1, 12)
        nav = {"2023-12": 100.0, "2024-01": 101.0, "2024-02": 102.0,
               # 2024-03 .. 2024-08 missing; the fund lost money in between
               "2024-09": 80.0, "2024-10": 81.0, "2024-11": 82.0, "2024-12": 83.0}
        info = {}
        r = bq.compute_monthly_returns(nav, tm, info)
        self.assertEqual(info["gap_months"], 6)
        self.assertTrue(all(x is not None for x in r))
        wealth = 1.0
        for x in r:
            wealth *= 1 + x / 100
        self.assertAlmostEqual(wealth, 83.0 / 100.0, places=3)   # total change = last NAV / first NAV

    def test_old_behaviour_would_have_flipped_the_sign(self):
        # Before v4.3.0 the 7-month move 102 -> 80 vanished: only the small monthly gains were left
        tm = months(2024, 1, 12)
        nav = {"2023-12": 100.0, "2024-01": 101.0, "2024-02": 102.0,
               "2024-09": 80.0, "2024-10": 81.0, "2024-11": 82.0, "2024-12": 83.0}
        s = bq.summarize_return_series(bq.compute_monthly_returns(nav, tm))
        self.assertLess(s["ann_return_pct"], 0)
        self.assertAlmostEqual(s["ann_return_pct"], -17.0, places=1)   # 0.83 ** (12/12) - 1
        self.assertEqual((s["n_months"], s["calendar_months"]), (12, 12))

    def test_too_long_gap_stays_empty_and_cagr_uses_calendar_months(self):
        tm = months(2020, 1, 48)
        nav = {ym: 100.0 * (1.01 ** i) for i, ym in enumerate(tm[:12])}
        nav.update({ym: 50.0 for ym in tm[40:]})          # 28-month hole > MAX_BRIDGED_GAP_MONTHS
        info = {}
        r = bq.compute_monthly_returns(nav, tm, info)
        self.assertEqual(info["gap_months"], 0)
        self.assertTrue(all(x is None for x in r[12:41]))
        s = bq.summarize_return_series(r)
        self.assertEqual(s["calendar_months"], 47)       # first return at index 1, last at 47
        self.assertEqual(s["unbridged_months"], 47 - s["n_months"])

    def test_abmix70_and_pmix_are_negative_in_the_built_matrix(self):
        require_v430_data(self)
        qpath, upath = DATA / "quant_matrix.json", DATA / "universe.json"
        if not qpath.exists() or not upath.exists():
            self.skipTest("no data/")
        q = json.loads(qpath.read_text(encoding="utf-8"))["funds"]
        codes = {f["uid"]: f["code"] for f in json.loads(upath.read_text(encoding="utf-8"))["funds"]}
        seen = 0
        for uid, e in q.items():
            if codes.get(uid) in ("ABMIX70", "PMIX") and e.get("ann_return_pct") is not None:
                seen += 1
                self.assertLess(e["ann_return_pct"], 0, f"{codes[uid]} CAGR {e['ann_return_pct']}")
                self.assertGreater(e.get("gap_months") or 0, 0)
        if not seen:
            self.skipTest("ABMIX70 / PMIX not in this data snapshot")


class TestNonRetailClasses(unittest.TestCase):
    """(b) institutional / PVD / special-investor classes are excluded before A-Class / RMF rules apply."""

    NON_RETAIL = [
        ("K-US500X-C(A)", "K-US500X"), ("K-GDBOND-Z(A)", "K-GDBOND"), ("M-RMF-P", "M-RMF"),
        ("SCBGOFIX(IA)", "SCBGOFIX"), ("LHWORLD-PA", "LHWORLD"), ("TNASDAQRMF-P", "TNASDAQRMF"),
        ("ONE-UGG-IA", "ONE-UGG"), ("LHDEBT-IA", "LHDEBT"),
    ]
    RETAIL = [
        ("K-US500X-A(A)", "K-US500X", "A-Class"), ("SCBS&P500E", "SCBS&P500", "E-Class"),
        ("K-GDBOND-A(A)", "K-GDBOND", "A-Class"), ("TNASDAQRMF-B", "TNASDAQRMF", None),
        ("KKP US500-UH-E", "KKP US500-UH", "E-Class"),
    ]

    def test_non_retail_codes_are_other(self):
        for code, abbr in self.NON_RETAIL:
            self.assertTrue(ds.is_non_retail_class(code, abbr), code)
            self.assertEqual(ds.detect_share_class(code, abbr), "OTHER", code)

    def test_retail_codes_are_untouched(self):
        for code, abbr, expected in self.RETAIL:
            self.assertFalse(ds.is_non_retail_class(code, abbr), code)
            if expected:
                self.assertEqual(ds.detect_share_class(code, abbr), expected, code)

    def test_class_detail_marks_provident_fund_class(self):
        self.assertTrue(ds.is_non_retail_class("XYZ-B", "XYZ", "ชนิดกองทุนสำรองเลี้ยงชีพ"))
        self.assertTrue(ds.is_non_retail_class("XYZ-B", "XYZ", "ชนิดผู้ลงทุนกลุ่มพิเศษ"))
        self.assertFalse(ds.is_non_retail_class("XYZ-A", "XYZ", "ชนิดผู้ลงทุนทั่วไป"))

    def test_universe_has_no_non_retail_pass(self):
        require_v430_data(self)
        upath = DATA / "universe.json"
        if not upath.exists():
            self.skipTest("no data/")
        funds = json.loads(upath.read_text(encoding="utf-8"))["funds"]
        bad = [f["code"] for f in funds if f.get("verdict") == "PASS"
               and ds.is_non_retail_class(f["code"], f.get("proj_abbr_name", ""), f.get("class_detail", ""))]
        self.assertEqual(bad, [])
        for code in ("K-US500X-C(A)", "M-RMF-P", "K-GDBOND-Z(A)"):
            hit = [f for f in funds if f["code"] == code and not f.get("in_portfolio")]
            self.assertFalse(any(f.get("verdict") == "PASS" for f in hit), code)


class TestSiblingProxy(unittest.TestCase):
    """(c) dividend / auto-redemption classes are never used as a proxy history."""

    def test_dividend_and_redemption_keys(self):
        for k in ("SCBTS100X(25D)", "ES-DIV-D68", "XYZ-68D", "SIGNATURE GINCOME-R", "FOO(R)", "ABC(D)", "K-USA-A(D)"):
            self.assertTrue(bq._is_dividend_class_key(k), k)
        for k in ("ABC-A", "ABC-E", "SCBTAX(26A)", "KKP US500-UH", "main", "HEDGED", "ABCD", "TRD"):
            self.assertFalse(bq._is_dividend_class_key(k), k)

    def test_proxy_skips_dividend_siblings(self):
        tm = months(2020, 1, 60)
        own = {ym: 10.0 * (1.005 ** i) for i, ym in enumerate(tm[48:])}           # 12 months of own history
        long_hist = {ym: 10.0 * (1.02 ** i) for i, ym in enumerate(tm)}
        for bad_key in ("FUND(25D)", "FUND-D68", "FUND-R"):
            proj = {"FUND-E": own, bad_key: long_hist}
            ret, used = bq.apply_sibling_proxy({"sec_fund_class_name": "FUND-E", "proj_abbr_name": "FUND"}, proj, tm)
            self.assertIsNone(used, bad_key)
        proj = {"FUND-E": own, "FUND(25D)": long_hist, "FUND-A": long_hist}
        ret, used = bq.apply_sibling_proxy({"sec_fund_class_name": "FUND-E", "proj_abbr_name": "FUND"}, proj, tm)
        self.assertEqual(used["class_key"], "FUND-A")

    def test_ter_gap_is_recorded_and_added(self):
        tm = months(2020, 1, 60)
        own = {ym: 10.0 * (1.005 ** i) for i, ym in enumerate(tm[48:])}
        sib = {ym: 10.0 for ym in tm}                                              # flat sibling: 0% a month
        ret, used = bq.apply_sibling_proxy({"sec_fund_class_name": "FUND-E", "proj_abbr_name": "FUND"},
                                           {"FUND-E": own, "FUND-A": sib}, tm,
                                           ter_by_class={"FUND-E": 0.3, "FUND-A": 1.5})
        self.assertEqual(used["ter_diff_bps"], 120.0)
        self.assertTrue(used["ter_adjusted"])
        self.assertAlmostEqual(ret[10], 0.1, places=4)                             # 0% + 1.2%/12


class TestOverlapAndUcits(unittest.TestCase):
    """(d) ex-US / total-world / ACWI masters are not 'MSCI World'; French UCITS master gets the UCITS WHT."""

    MODEL = RULES["overlap_model"]

    def fund(self, code, master, name_en, abbr=None, country="สหรัฐอเมริกา"):
        return {"code": code, "master_fund_sec": master, "master_fund": master, "name_en": name_en,
                "proj_abbr_name": abbr or code, "benchmark_text": "ผลการดำเนินงานของกองทุนรวมหลัก",
                "invest_country_flag": "1", "asset_type": "EQUITY", "category": "GLOBAL_US_INDEX",
                "master_fund_country": country}

    def test_world_ex_us(self):
        f = self.fund("TLWORLDXUS-X", "Vanguard Total International Stock ETF", "TALIS WORLD EX US FUND")
        key, _ = ds.overlap_profile(f, self.MODEL)
        self.assertNotEqual(key, "MSCI_WORLD")
        self.assertEqual(key, "ACWI_EX_US")
        self.assertNotIn("US", self.MODEL["profiles"]["ACWI_EX_US"])

    def test_total_world_and_global_stock_market_are_acwi(self):
        f = self.fund("TLWORLD-X", "Vanguard Total World Stock ETF", "TALIS WORLD STOCK FUND")
        self.assertEqual(ds.overlap_profile(f, self.MODEL)[0], "MSCI_ACWI")
        f = self.fund("LHWORLD-A", "State Street® SPDR® Portfolio MSCI Global Stock Market ETF", "LH WORLD EQUITY FUND",
                      abbr="LHWORLD")
        self.assertEqual(ds.overlap_profile(f, self.MODEL)[0], "MSCI_ACWI")

    def test_plain_msci_world_unchanged(self):
        f = self.fund("SCBWORLD(E)", "iShares MSCI World ETF", "SCB World Equity Index", abbr="SCBWORLD")
        self.assertEqual(ds.overlap_profile(f, self.MODEL)[0], "MSCI_WORLD")
        f = self.fund("ES-WDEQ", "Amundi MSCI World II UCITS ETF", "Eastspring World Equity Index Fund", country="ฝรั่งเศส")
        self.assertEqual(ds.overlap_profile(f, self.MODEL)[0], "MSCI_WORLD")

    def test_es_wdeq_is_ucits(self):
        wht = RULES["quality_score_v4"]["wht_drag_pct"]
        f = self.fund("ES-WDEQ", "Amundi MSCI World II UCITS ETF", "Eastspring World Equity Index Fund", country="ฝรั่งเศส")
        self.assertEqual(ds.estimate_wht_drag(f, "EQUITY", wht), float(wht.get("ucits", 0.22)))
        us = self.fund("SCBWORLD(E)", "iShares MSCI World ETF", "SCB World Equity Index")
        self.assertGreater(ds.estimate_wht_drag(us, "EQUITY", wht), ds.estimate_wht_drag(f, "EQUITY", wht))


class TestQualityScoreFixes(unittest.TestCase):
    def test_positive_td_beyond_tolerance_is_penalised(self):
        best, worst, tol = 0.0, -2.5, 1.5
        self.assertEqual(ds.score_td(0.8, best, worst, tol), 100.0)
        self.assertEqual(ds.score_td(1.5, best, worst, tol), 100.0)
        self.assertLess(ds.score_td(3.0, best, worst, tol), 100.0)
        self.assertEqual(ds.score_td(3.0, best, worst, tol), ds._lin_score(-1.5, best, worst))
        self.assertEqual(ds.score_td(8.0, best, worst, tol), 0.0)
        self.assertIsNone(ds.score_td(None, best, worst, tol))

    def test_missing_dimensions_count_as_neutral(self):
        # Only cost (40) and aum (10) known and both perfect -> 50% data. Before: Q = 100. Now: shrunk toward 50.
        f = {"code": "NEW-FUND", "category": "THAI_GLOBAL_BOND", "peer_bucket": "BOND", "invest_country_flag": "3",
             "ter_pct": 0.05, "frontend_fee_pct": 0.0, "aum_thb_m": 50000.0, "regis_date": "2025-06-01"}
        out = ds.compute_quality_scores([f], RULES)
        g = out[0] if isinstance(out, list) else f
        self.assertLessEqual(g["data_confidence_pct"], 60)
        self.assertLess(g["quality_score"], 80)
        neutral = RULES["quality_score_v4"]["missing_dimension_score"]
        conf = g["data_confidence_pct"]
        self.assertGreaterEqual(g["quality_score"], neutral * (100 - conf) / 100)

    def test_master_etf_ter_lookup(self):
        table = RULES["master_fund_ter_pct"]["table"]
        cases = {
            "iShares MSCI World ETF": ("URTH", 0.24),
            "Vanguard Total World Stock ETF": ("VT", 0.06),
            "Vanguard Total International Stock ETF": ("VXUS", 0.05),
            "State Street® SPDR® Portfolio MSCI Global Stock Market ETF": ("SPGM", 0.09),
            "iShares Core S&P 500 ETF": ("IVV", 0.03),
            "Invesco QQQ Trust, Series 1": ("QQQ", 0.20),
        }
        for master, (ticker, ter) in cases.items():
            got = ds.master_fund_ter({"master_fund_sec": master}, table)
            self.assertEqual(got, (ter, ticker), master)
        self.assertEqual(ds.master_fund_ter({"master_fund_sec": "Some Active Global Equity Fund"}, table), (None, None))

    def test_all_in_cost_includes_master_ter(self):
        require_v430_data(self)
        upath = DATA / "universe.json"
        if not upath.exists():
            self.skipTest("no data/")
        by = {f["code"]: f for f in json.loads(upath.read_text(encoding="utf-8"))["funds"]}
        f = by.get("SCBWORLD(E)")
        if not f:
            self.skipTest("SCBWORLD(E) not in data")
        c = f["cost_components"]
        self.assertEqual((c["master_ticker"], c["master_ter_pct"]), ("URTH", 0.24))
        parts = c["ter_pct"] + (c.get("frontend_ann_pct") or 0) + (c.get("wht_drag_pct") or 0) + c["master_ter_pct"]
        self.assertAlmostEqual(f["all_in_cost_pct"], parts, places=3)


class TestFxPeerReference(unittest.TestCase):
    def test_reference_excludes_the_unhedged_group_itself(self):
        def fund(pid, fx, td):
            return {"uid": pid, "proj_id": pid, "code": pid, "fx_class": fx, "overlap_profile": "SP500",
                    "category": "GLOBAL_US_INDEX", "management_style": "PN", "td_pct": td, "td_period": "3y"}
        funds = [fund(f"U{i}", "UNHEDGED", v) for i, v in enumerate((-3.0, -3.1, -2.9, -3.2, -2.8))]
        funds += [fund(f"H{i}", "HEDGED", v) for i, v in enumerate((-0.5, -0.6, -0.4))]
        info = ds.compute_fx_peer_offsets(funds)[("td", "SP500", "3y", "UNHEDGED")]
        self.assertEqual((info["ref_n"], info["ref_median"]), (3, -0.5))
        self.assertEqual(info["offset"], -2.5)


class TestFundLinks(unittest.TestCase):
    def test_scbam_prospectus_becomes_summary_prospectus(self):
        f = {"code": "SCBWORLD(E)", "official_url": "https://www.scbam.com/th/page/scbam-fund-click",
             "factsheet_url": "https://www.scbam.com/medias/fund-doc/prospectus/SCBWORLD(E).pdf"}
        ds.fix_fund_links(f)
        self.assertEqual(f["factsheet_url"], "https://www.scbam.com/medias/fund-doc/summary-prospectus/SCBWORLD(E)_SUM.pdf")
        self.assertNotIn("official_url_is_lookup", f)

    def test_sec_homepage_is_replaced_by_a_per_fund_page(self):
        f = {"code": "ABC-A", "official_url": "https://secopendata.sec.or.th/", "factsheet_url": "https://secopendata.sec.or.th"}
        ds.fix_fund_links(f)
        self.assertNotIn("secopendata", f["official_url"])
        self.assertIn("ABC-A", f["official_url"])
        self.assertTrue(f["official_url_is_lookup"])

    def test_universe_has_no_generic_or_dead_links(self):
        require_v430_data(self)
        upath = DATA / "universe.json"
        if not upath.exists():
            self.skipTest("no data/")
        funds = json.loads(upath.read_text(encoding="utf-8"))["funds"]
        for f in funds:
            for k in ("official_url", "factsheet_url"):
                u = str(f.get(k) or "")
                self.assertNotIn("secopendata.sec.or.th", u, f["code"])
                self.assertNotIn("/fund-doc/prospectus/", u, f["code"])


class TestGate6Consistency(unittest.TestCase):
    def test_scb_hedged_index_funds_agree(self):
        require_v430_data(self)
        ov = json.loads((ROOT / "config" / "manual_overrides.json").read_text(encoding="utf-8"))
        flat = json.dumps(ov, ensure_ascii=False)
        self.assertIn("SCBS&P500E", flat)
        upath = DATA / "universe.json"
        if not upath.exists():
            self.skipTest("no data/")
        by = {f["code"]: f for f in json.loads(upath.read_text(encoding="utf-8"))["funds"]}
        g6 = {c: [g for g in by[c]["gates"] if g["gate"] == 6][0]["status"] for c in ("SCBS&P500E", "SCBWORLD(E)") if c in by}
        if len(g6) == 2:
            self.assertEqual(g6["SCBS&P500E"], g6["SCBWORLD(E)"], g6)


if __name__ == "__main__":
    unittest.main()
