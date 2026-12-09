"""v4.1.0 (Phase 1 Lean MVP): FX policy classes, -UH/-H share classes, strict sibling proxy, performance carry-over."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import discover_and_sync as ds          # noqa: E402
import build_quant_matrix as bq         # noqa: E402


class TestFxClass(unittest.TestCase):
    def fx(self, **kw):
        return ds.fx_class_of(kw)

    def test_code_and_name_tags(self):
        self.assertEqual(self.fx(code="KKP PGE-UH-E"), "UNHEDGED")
        self.assertEqual(self.fx(code="TWORLD-UH"), "UNHEDGED")
        self.assertEqual(self.fx(code="K-US500XUH"), "UNHEDGED")
        self.assertEqual(self.fx(code="KT-S&P500-UHA"), "UNHEDGED")
        self.assertEqual(self.fx(code="ABC", name_th="กองทุนเปิด อันเฮดจ์"), "UNHEDGED")
        self.assertEqual(self.fx(code="KKP US500-H-E"), "HEDGED")
        self.assertIsNone(self.fx(code="HSBC GLOBAL"), "an H inside a word is not a hedge tag")

    def test_sec_policy_text(self):
        self.assertEqual(self.fx(code="X", fx_policy_sec="ไม่ป้องกันความเสี่ยงอัตราแลกเปลี่ยน"), "UNHEDGED")
        self.assertEqual(self.fx(code="X", fx_policy_sec="ป้องกันความเสี่ยงทั้งหมด/เกือบทั้งหมด"), "HEDGED")
        self.assertEqual(self.fx(code="X", fx_policy_sec="ป้องกันความเสี่ยงตามดุลยพินิจของผู้จัดการกองทุน"), "DYNAMIC")
        # the -UH tag beats a project-level "discretionary" text (class-level policy)
        self.assertEqual(self.fx(code="X-UH", fx_policy_sec="ดุลยพินิจ"), "UNHEDGED")

    def test_statistics_fallback_and_thai_only(self):
        self.assertEqual(self.fx(code="X", fx_hedging_pct=97), "HEDGED")
        self.assertEqual(self.fx(code="X", fx_hedging_pct=40), "DYNAMIC")
        self.assertIsNone(self.fx(code="X", fx_hedging_pct=0))
        self.assertIsNone(self.fx(code="X-UH", invest_country_flag="3"), "Thai-only funds have no FX class")

    def test_currency_classes_are_not_dropped(self):
        self.assertEqual(ds.detect_share_class("KKP PGE-UH"), "General")
        self.assertEqual(ds.detect_share_class("XYZ-H"), "General")
        self.assertEqual(ds.detect_share_class("ABC(UH)"), "General")
        self.assertEqual(ds.detect_share_class("FOO-UH-D"), "D-Class")

    def test_universe_core_unhedged_funds(self):
        doc = json.loads((ROOT / "data" / "universe.json").read_text(encoding="utf-8"))
        if not all("fx_class" in f for f in doc["funds"]):
            self.skipTest("universe.json not yet rescored by v4.1.0+")
        by = {f["code"]: f for f in doc["funds"]}
        self.assertTrue(all(f.get("fx_class") in ("UNHEDGED", "DYNAMIC", "HEDGED", None) for f in doc["funds"]))
        for c in ("KKP PGE-UH", "KKP US500-UH-E", "TLUS500-UH-A", "K-US500XUH", "TWORLD-UH"):
            if c in by:
                self.assertEqual(by[c]["fx_class"], "UNHEDGED", c)


class TestSiblingProxyStrict(unittest.TestCase):
    MONTHS = [f"2024-{m:02d}" for m in range(1, 13)] + [f"2025-{m:02d}" for m in range(1, 13)] + [f"2026-{m:02d}" for m in range(1, 13)]

    def nav(self, start_idx):
        out, v = {}, 10.0
        for i, ym in enumerate(self.MONTHS):
            if i >= start_idx:
                v *= 1.01
                out[ym] = round(v, 4)
        return out

    def run_proxy(self, own_ck, classes, proj_abbr="ABC", fx_by_class=None):
        fund = {"sec_fund_class_name": own_ck, "proj_abbr_name": proj_abbr}
        return bq.apply_sibling_proxy(fund, classes, self.MONTHS, fx_by_class=fx_by_class)

    def test_tokens(self):
        self.assertEqual(bq._fx_token("KKP PGE-UH-E"), "UH")
        self.assertEqual(bq._fx_token("K-US500XUH"), "UH")
        self.assertEqual(bq._fx_token("KKP US500-H-E"), "H")
        self.assertEqual(bq._fx_token("SCBWORLD(E)"), "")
        self.assertEqual(bq._ccy_token("KT-GEQ-USD-A"), "USD")

    def test_unhedged_never_borrows_hedged_history(self):
        classes = {"ABC-UH-A": self.nav(30), "ABC-A": self.nav(0)}
        _, used = self.run_proxy("ABC-UH-A", classes)
        self.assertIsNone(used)

    def test_same_fx_sibling_is_used(self):
        classes = {"ABC-UH-E": self.nav(30), "ABC-UH": self.nav(0)}
        m_ret, used = self.run_proxy("ABC-UH-E", classes)
        self.assertEqual(used["class_key"], "ABC-UH")
        self.assertEqual(used["reason"], "sibling_class_same_proj_same_fx")
        self.assertGreater(sum(1 for x in m_ret if x is not None), 6)

    def test_known_fx_mismatch_blocks_even_without_tags(self):
        classes = {"ABC-E": self.nav(30), "ABC-A": self.nav(0)}
        _, used = self.run_proxy("ABC-E", classes, fx_by_class={"ABC-E": "UNHEDGED", "ABC-A": "HEDGED"})
        self.assertIsNone(used)

    def test_project_level_series_inherits_project_tag(self):
        classes = {"TLUS500-UH-A": self.nav(30), "main": self.nav(0)}
        _, used = self.run_proxy("TLUS500-UH-A", classes, proj_abbr="TLUS500-UH")
        self.assertEqual(used["class_key"], "main")

    def test_usd_class_never_mixed_with_baht_class(self):
        classes = {"KT-GEQ-USD-A": self.nav(30), "KT-GEQ-A": self.nav(0)}
        _, used = self.run_proxy("KT-GEQ-USD-A", classes)
        self.assertIsNone(used)


class TestPerfCarryOver(unittest.TestCase):
    PREV = {"td_pct": -0.4, "td_period": "3y", "peer_diff_pct": 2.1, "peer_period": "3y", "dividend_policy": "N"}

    def test_fresh_values_win(self):
        f = {"td_pct": -0.2, "td_period": "3y", "dividend_policy": "N"}
        self.assertFalse(ds.carry_perf(f, self.PREV, None, "2026-12-09"))
        self.assertEqual(f["td_pct"], -0.2)
        self.assertNotIn("perf_carried_since", f)

    def test_missing_values_are_carried_and_marked(self):
        f = {}
        self.assertTrue(ds.carry_perf(f, dict(self.PREV), None, "2026-12-09"))
        self.assertEqual((f["td_pct"], f["peer_diff_pct"], f["dividend_policy"]), (-0.4, 2.1, "N"))
        self.assertEqual(f["perf_carried_since"], "2026-12-09")

    def test_carry_keeps_first_missing_date_and_expires(self):
        prev = {**self.PREV, "perf_carried_since": "2026-12-06"}
        f = {}
        ds.carry_perf(f, prev, None, "2027-01-10")
        self.assertEqual(f["perf_carried_since"], "2026-12-06")
        old = {**self.PREV, "perf_carried_since": "2026-01-01"}
        g = {}
        self.assertFalse(ds.carry_perf(g, old, None, "2026-12-09"))
        self.assertIsNone(g.get("td_pct"))
        h = {**old}                       # a carried record being rescored after the limit
        ds.carry_perf(h, None, None, "2026-12-09")
        self.assertIsNone(h.get("td_pct"))
        self.assertNotIn("perf_carried_since", h)

    def test_seed_fills_records_blanked_before_carry_existed(self):
        seed = ds.load_perf_seed(ROOT / "config")
        self.assertTrue(seed, "config/perf_seed_*.json missing")
        uid, row = next(iter(seed.items()))
        f = {}
        ds.carry_perf(f, None, row, "2026-12-09")
        self.assertEqual(f.get("dividend_policy"), row.get("dividend_policy"))
        if row.get("td_pct") is not None:
            self.assertEqual(f["td_pct"], row["td_pct"])
            self.assertEqual(f["perf_carried_since"], "2026-12-06")


class TestV410Js(unittest.TestCase):
    def test_v410_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        res = subprocess.run([node, str(ROOT / "tests" / "test_v410.js")], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"v4.1.0 JS suite failed:\n{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
