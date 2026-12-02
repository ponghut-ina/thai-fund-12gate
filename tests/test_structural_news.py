"""Structural News: SEC-data signals from the pipeline + SEC website parser (offline fixtures, no network)."""
import datetime
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import discover_and_sync as ds  # noqa: E402

spec = importlib.util.spec_from_file_location("fsn", ROOT / "scripts" / "fetch_structural_news.py")
fsn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fsn)

TODAY = datetime.date(2026, 12, 2)


def fund(code, **kw):
    base = {"uid": f"P|{code}", "code": code, "amc": "XAM", "category": "GLOBAL_US_INDEX", "share_class": "A-Class",
            "fund_status": "Registered", "proj_term_flag": "N", "dividend_policy": "N", "master_fund_sec": "iShares Core S&P 500",
            "fx_policy_sec": "ไม่ป้องกันความเสี่ยง", "policy_desc": "ตราสารทุน", "ter_pct": 0.50, "frontend_fee_pct": 0.0,
            "aum_thb_m": 900.0, "overlap_profile": "SP500", "in_portfolio": False, "official_url": "https://example.com/f"}
    base.update(kw)
    return base


class SignalTests(unittest.TestCase):
    def test_detects_structural_changes_only_when_known_on_both_sides(self):
        prev = [fund("MINE", in_portfolio=True), fund("PEER"), fund("OTHER", overlap_profile="JAPAN"),
                fund("NODATA", ter_pct=None, master_fund_sec=None)]
        new = [
            fund("MINE", in_portfolio=True, master_fund_sec="Vanguard S&P 500 UCITS", ter_pct=0.75),
            fund("PEER", fund_status="Liquidated", dividend_policy="Y"),
            fund("OTHER", overlap_profile="JAPAN", fx_policy_sec="ป้องกันความเสี่ยงทั้งหมด", aum_thb_m=40.0, ter_pct=0.55),
            fund("NODATA", ter_pct=0.9, master_fund_sec="Something"),          # was unknown -> no fake change
            fund("BRANDNEW", regis_date="2026-11-20"),
            fund("OLDNEW", regis_date="2019-01-01"),                           # just entered the radar, not a new fund
        ]
        sig = ds.detect_structural_signals(prev, new, TODAY)
        got = {(x["code"], x["type"]) for x in sig}
        self.assertIn(("MINE", "MASTER_CHANGE"), got)
        self.assertIn(("MINE", "FEE_UP"), got)
        self.assertIn(("PEER", "STATUS_CHANGE"), got)
        self.assertIn(("PEER", "DIVIDEND_CHANGE"), got)
        self.assertIn(("OTHER", "FX_POLICY_CHANGE"), got)
        self.assertIn(("OTHER", "AUM_FLOOR"), got)
        self.assertIn(("BRANDNEW", "NEW_FUND"), got)
        self.assertNotIn(("OTHER", "FEE_UP"), got)                            # +0.05 is below the 0.10 threshold
        self.assertFalse(any(c in ("NODATA", "OLDNEW") for c, _ in got))
        rel = {x["code"]: x["relevance"] for x in sig}
        self.assertEqual(rel["MINE"], "PORTFOLIO")
        self.assertEqual(rel["PEER"], "RELATED")                              # same index as a portfolio fund
        self.assertEqual(rel["OTHER"], "RADAR")
        self.assertTrue(all(x["category"] == "SEC_DATA" and x["date"] == "2026-12-02" for x in sig))

    def test_merge_keeps_history_dedupes_and_ages_out(self):
        old = {"items": [{"id": "a", "date": "2026-11-01"}, {"id": "b", "date": "2026-01-01"}]}
        merged = ds.merge_signals([{"id": "a", "date": "2026-11-01"}, {"id": "c", "date": "2026-12-02", "relevance": "PORTFOLIO"}], old, TODAY)
        self.assertEqual([x["id"] for x in merged], ["c", "a"])               # 'b' is older than 180 days


FIXTURE = """
<html><body><div class="news-list">
 <div class="item"><span class="date">27/11/2569</span>
   <a href="/TH/Pages/News_Detail.aspx?SECID=13607&lang=th"><span>ก.ล.ต. เปิดรับฟังความคิดเห็นหลักเกณฑ์กองทุนรวมรูปแบบโทเคน</span></a></div>
 <div class="item"><em>28 พ.ย. 2569</em> <a href='News_Detail.aspx?SECID=13610'>ก.ล.ต. กล่าวโทษผู้บริหารบริษัทจดทะเบียน กรณีสร้างราคาหุ้น</a></div>
 <div class="item"><a href="https://www.sec.or.th/TH/Pages/News_Detail.aspx?SECID=13612">ปรับปรุงเกณฑ์ค่าธรรมเนียมหน่วยลงทุน Thai ESG &amp; RMF</a></div>
 <div class="item"><a href="/TH/Pages/News_Detail.aspx?SECID=13607">ซ้ำ</a></div>
</div></body></html>
"""

FIXTURE_DATE_AFTER = """
<ul><li><a href="/TH/Pages/News_Detail.aspx?SECID=200">บลจ. แจ้งเลิกกองทุนรวม ABC ตามมติผู้ถือหน่วยลงทุน</a><small>1 ธ.ค. 69</small></li>
<li><a href="/TH/Pages/News_Detail.aspx?SECID=201">ก.ล.ต. ออกเกณฑ์ใหม่เรื่องค่าธรรมเนียมกองทุนรวม</a><small>30/11/2026</small></li></ul>
"""


class WebParserTests(unittest.TestCase):
    def test_parse_fixture(self):
        links, matched = fsn.parse_sec_news_html(FIXTURE)
        self.assertEqual([x["secid"] for x in links], ["13607", "13610", "13612"])
        self.assertEqual([x["secid"] for x in matched], ["13607", "13612"])   # stock-manipulation news is not a fund signal
        by = {x["secid"]: x for x in links}
        self.assertEqual(by["13607"]["date"], "2026-11-27")                  # Buddhist year converted
        self.assertEqual(by["13610"]["date"], "2026-11-28")                  # Thai month abbreviation
        self.assertIsNone(by["13612"]["date"])                               # no neighbour's date borrowed
        self.assertEqual(by["13607"]["url"], "https://www.sec.or.th/TH/Pages/News_Detail.aspx?SECID=13607&lang=th")
        self.assertEqual(by["13610"]["url"], "https://www.sec.or.th/TH/Pages/News_Detail.aspx?SECID=13610")
        self.assertIn("&", by["13612"]["title"])                              # entities decoded

    def test_date_after_title_layout(self):
        links, matched = fsn.parse_sec_news_html(FIXTURE_DATE_AFTER)
        self.assertEqual([(x["secid"], x["date"]) for x in links], [("200", "2026-12-01"), ("201", "2026-11-30")])
        self.assertEqual(len(matched), 2)

    def test_dates(self):
        self.assertEqual(fsn.parse_date_near("ประกาศ 5 ธ.ค. 69 เวลา", 0), "2026-12-05")
        self.assertEqual(fsn.parse_date_near("x 2026-11-30 y", 0), "2026-11-30")
        self.assertIsNone(fsn.parse_date_near("ไม่มีวันที่", 0))

    def test_build_offline_reports_sources_and_keeps_no_examples(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "structural_signals.json").write_text(json.dumps({"last_update": "x", "items": [
                {"id": "sig-1", "date": fsn.now_ict().date().isoformat(), "category": "SEC_DATA", "relevance": "PORTFOLIO",
                 "title": "t", "summary": "s", "url": "https://example.com"}]}), encoding="utf-8")
            (d / "structural_news.json").write_text(json.dumps({"items": [
                {"id": "news-sec-13607", "category": "SEC_RULE", "title": "old hard-coded example", "date": "2026-11-27"}]}), encoding="utf-8")
            out = fsn.build(d, live=False)
            self.assertEqual([x["id"] for x in out["items"]], ["sig-1"])          # old hard-coded examples are gone
            self.assertEqual(out["sources"]["sec_data"]["portfolio_or_related"], 1)
            self.assertIn("offline", out["sources"]["sec_web"]["error"])


    def test_live_path_with_mocked_site(self):
        orig = fsn.fetch
        try:
            fsn.fetch = lambda url, timeout=25: (200, "text/html", FIXTURE)
            with tempfile.TemporaryDirectory() as td:
                out = fsn.build(Path(td), live=True)
            w = out["sources"]["sec_web"]
            self.assertTrue(w["ok"])
            self.assertEqual((w["links_seen"], w["matched"], w["new_items"]), (3, 2, 2))
            web = [x for x in out["items"] if x.get("origin") == "SEC_WEB"]
            self.assertEqual({x["id"] for x in web}, {"sec-web-13607", "sec-web-13612"})
            self.assertTrue(next(x for x in web if x["id"] == "sec-web-13612")["date_is_estimate"])

            fsn.fetch = lambda url, timeout=25: (200, "text/html", "<html><body>Request Rejected. Your support ID is 123</body></html>")
            with tempfile.TemporaryDirectory() as td:
                w = fsn.build(Path(td), live=True)["sources"]["sec_web"]
            self.assertFalse(w["ok"])
            self.assertIn("ปฏิเสธ", w["error"])

            def boom(url, timeout=25):
                raise TimeoutError("timed out")
            fsn.fetch = boom
            with tempfile.TemporaryDirectory() as td:
                w = fsn.build(Path(td), live=True)["sources"]["sec_web"]
            self.assertFalse(w["ok"])
            self.assertIn("TimeoutError", w["error"])
        finally:
            fsn.fetch = orig

if __name__ == "__main__":
    unittest.main()
