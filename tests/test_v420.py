"""v4.2.0 (Phase 2): same-FX peer re-basing of TD / peer return for UNHEDGED index funds."""
import datetime
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import discover_and_sync as ds  # noqa: E402


def fund(pid, fx, td=None, peer=None, period="3y", prof="SP500", cat="GLOBAL_US_INDEX", code=None):
    return {"uid": f"{pid}|{code or pid}", "proj_id": pid, "code": code or f"{pid}-{fx[:2]}", "fx_class": fx,
            "overlap_profile": prof, "category": cat, "management_style": "PN",
            "td_pct": td, "td_period": period if td is not None else None,
            "peer_diff_pct": peer, "peer_period": period if peer is not None else None}


class TestFxPeerOffsets(unittest.TestCase):
    def base_set(self, uh_td=(-3.0, -3.2, -2.8), other_td=(-0.5, -0.6, -0.4, -0.7)):
        out = [fund(f"U{i}", "UNHEDGED", td=v) for i, v in enumerate(uh_td)]
        out += [fund(f"H{i}", "HEDGED" if i % 2 else "DYNAMIC", td=v) for i, v in enumerate(other_td)]
        return out

    def test_offset_is_uh_median_minus_other_fx_median(self):
        off = ds.compute_fx_peer_offsets(self.base_set())
        info = off[("td", "SP500", "3y", "UNHEDGED")]
        # v4.3.0: reference = the other FX classes only: UH median -3.0 vs median(-0.5, -0.6, -0.4, -0.7) = -0.55
        self.assertEqual((info["n"], info["ref_n"], info["median"], info["ref_median"]), (3, 4, -3.0, -0.55))
        self.assertEqual(info["offset"], -2.45)
        self.assertNotIn(("td", "SP500", "3y", "HEDGED"), off, "only UNHEDGED is re-based by default")

    def test_crowded_uh_group_still_gets_its_offset(self):
        # 7 UH projects vs 3 others: with the old 'all funds' reference the UH group pulled the median to itself
        funds = self.base_set(uh_td=(-3.0, -3.1, -2.9, -3.2, -2.8, -3.05, -2.95), other_td=(-0.5, -0.6, -0.4))
        info = ds.compute_fx_peer_offsets(funds)[("td", "SP500", "3y", "UNHEDGED")]
        self.assertEqual(info["offset"], -2.5)

    def test_needs_three_projects_on_both_sides(self):
        self.assertEqual(ds.compute_fx_peer_offsets(self.base_set(uh_td=(-3.0, -3.2))), {})
        self.assertEqual(ds.compute_fx_peer_offsets(self.base_set(other_td=(-0.5, -0.6))), {})

    def test_classes_of_one_project_count_once(self):
        funds = self.base_set(uh_td=(-3.0, -3.2))
        funds.append(fund("U0", "UNHEDGED", td=-3.1, code="U0-UH-E"))          # second class, same project
        self.assertEqual(ds.compute_fx_peer_offsets(funds), {}, "2 projects only, even with 3 classes")

    def test_small_gap_is_real_tracking_not_fx(self):
        funds = self.base_set(uh_td=(-0.4, -0.5, -0.3))
        self.assertEqual(ds.compute_fx_peer_offsets(funds, min_offset=1.0), {})

    def test_periods_and_indices_are_separate(self):
        funds = self.base_set()
        funds += [fund(f"X{i}", "HEDGED", td=-0.5, period="1y") for i in range(5)]
        funds += [fund(f"N{i}", "DYNAMIC", td=-0.5, prof="NASDAQ100") for i in range(5)]
        info = ds.compute_fx_peer_offsets(funds)[("td", "SP500", "3y", "UNHEDGED")]
        self.assertEqual(info["ref_n"], 4)

    def test_active_funds_are_not_peers(self):
        funds = self.base_set()
        funds += [dict(fund(f"A{i}", "DYNAMIC", td=-9.0), category="RMF", management_style="AM") for i in range(10)]
        info = ds.compute_fx_peer_offsets(funds)[("td", "SP500", "3y", "UNHEDGED")]
        self.assertEqual(info["ref_n"], 4, "active funds' TD is alpha, not tracking — excluded")


class TestQualityScoreIntegration(unittest.TestCase):
    def setUp(self):
        self.rules = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
        self.today = datetime.date(2026, 12, 9)

    def score(self, funds):
        for f in funds:
            f.update({"ter_pct": 0.5, "frontend_fee_pct": 0.0, "aum_thb_m": 2000.0, "peer_bucket": "EQUITY",
                      "max_dd_5y_pct": None, "regis_date": "2015-01-01"})
        ds.compute_quality_scores(funds, self.rules, self.today)
        return {f["code"]: f for f in funds}

    def test_uh_fund_scored_on_adjusted_value_raw_kept(self):
        funds = [fund(f"U{i}", "UNHEDGED", td=v, peer=p) for i, (v, p) in enumerate([(-3.0, -2.0), (-3.2, -2.5), (-2.8, -1.5)])]
        funds += [fund(f"H{i}", "HEDGED", td=v, peer=p) for i, (v, p) in enumerate([(-0.5, 1.0), (-0.6, 1.5), (-0.4, 0.5), (-0.7, 2.0)])]
        by = self.score(funds)
        td = by["U0-UN"]["quality_breakdown"]["td"]
        # v4.4.2: TD is scored on the raw SEC number (benchmarks of -UH funds are already in baht);
        # only the AIMC peer return is re-based on same-FX peers
        self.assertEqual(td["method"], "absolute")
        self.assertEqual(td["raw"], -3.0, "raw SEC number unchanged")
        self.assertNotIn("adj", td)
        self.assertEqual(td["score"], ds._lin_score(-3.0, 0.0, -2.5))
        peer = by["U0-UN"]["quality_breakdown"]["peer_ret"]
        self.assertEqual(peer["method"], "fx_peer")
        self.assertEqual(by["H0-HE"]["quality_breakdown"]["td"]["method"], "absolute")
        self.assertEqual(by["H0-HE"]["quality_breakdown"]["td"]["score"], ds._lin_score(-0.5, 0.0, -2.5))

    def test_without_enough_peers_nothing_changes(self):
        funds = [fund("U0", "UNHEDGED", td=-3.0), fund("H0", "HEDGED", td=-0.5)]
        by = self.score(funds)
        td = by["U0-UN"]["quality_breakdown"]["td"]
        self.assertEqual((td["method"], td["score"]), ("absolute", ds._lin_score(-3.0, 0.0, -2.5)))
        self.assertNotIn("adj", td)

    def test_universe_breakdown_is_consistent(self):
        doc = json.loads((ROOT / "data" / "universe.json").read_text(encoding="utf-8"))
        rows = [(f, k) for f in doc["funds"] for k in ("td", "peer_ret")
                if (f.get("quality_breakdown") or {}).get(k, {}).get("method") == "fx_peer"]
        if not rows:
            self.skipTest("universe.json not yet rescored by v4.2.0 (or no group qualifies)")
        for f, k in rows:
            e = f["quality_breakdown"][k]
            self.assertEqual(f["fx_class"], "UNHEDGED")
            self.assertAlmostEqual(e["adj"], round(e["raw"] - e["fx_peer"]["offset"], 2), places=2)
            self.assertGreaterEqual(e["fx_peer"]["n"], 3)
            self.assertGreaterEqual(abs(e["fx_peer"]["offset"]), 1.0)


class TestV420Js(unittest.TestCase):
    def test_v420_js_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        res = subprocess.run([node, str(ROOT / "tests" / "test_v420.js")], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"v4.2.0 JS suite failed:\n{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()


class TestV421Fixes(unittest.TestCase):
    """v4.2.1: factsheet 0.00 placeholders, periods longer than the fund's life, UHCRMF, carry-over only on outage."""

    def perf(self, fund=None, bench=None, peer=None):
        return {"fund": fund or {}, "bench": bench or {}, "peer": peer or {}, "pctl": {}}

    def test_zero_placeholder_is_not_a_return(self):
        m = ds.perf_metrics(self.perf(fund={"3y": 0.0, "1y": 12.4}, bench={"3y": 11.0, "1y": 13.0}, peer={"3y": 11.63, "1y": 9.0}))
        self.assertEqual((m["td_period"], m["td_pct"]), ("1y", -0.6), "falls back to the 1y figure")
        self.assertEqual((m["peer_period"], m["peer_diff_pct"]), ("1y", 3.4))

    def test_period_longer_than_fund_life_is_ignored(self):
        m = ds.perf_metrics(self.perf(fund={"3y": 5.0, "1y": 8.0}, peer={"3y": 4.0, "1y": 7.0}), max_years=1.7)
        self.assertEqual(m["peer_period"], "1y")
        self.assertEqual(ds.perf_metrics(self.perf(fund={"3y": 5.0}, peer={"3y": 4.0}), max_years=2.9), {})

    def test_stored_impossible_period_dropped(self):
        f = {"regis_date": "2025-04-01", "peer_diff_pct": -16.2, "peer_period": "3y", "td_pct": -1.9, "td_period": "1y",
             "perf_carried_since": "2026-12-06"}
        dropped = ds.drop_impossible_periods(f, datetime.date(2026, 12, 9))
        self.assertEqual(dropped, ["peer_diff_pct:3y"])
        self.assertIsNone(f["peer_diff_pct"])
        self.assertEqual(f["td_pct"], -1.9)
        self.assertEqual(f["perf_carried_since"], "2026-12-06", "td still carried")

    def test_uhc_prefix_is_not_unhedged(self):
        self.assertNotEqual(ds.fx_class_of({"code": "UHCRMF", "fx_hedging_pct": 92.5}), "UNHEDGED")
        self.assertEqual(ds.fx_class_of({"code": "KT-S&P500-UHA"}), "UNHEDGED")
        self.assertEqual(ds.fx_class_of({"code": "KT-GOLDUH-A"}), "UNHEDGED")

    def test_carry_only_when_endpoint_was_empty(self):
        prev = {"td_pct": -11.63, "td_period": "3y", "dividend_policy": "N"}
        f = {"_perf_api": True, "_div_api": True}           # SEC answered, no figure for this class
        self.assertFalse(ds.carry_perf(f, prev, None, "2026-12-09"))
        self.assertIsNone(f.get("td_pct"))
        self.assertNotIn("_perf_api", f)
        self.assertNotIn("_div_api", f)
        g = {"_perf_api": False, "_div_api": False}         # outage
        self.assertTrue(ds.carry_perf(g, prev, None, "2026-12-09"))
        self.assertEqual((g["td_pct"], g["dividend_policy"]), (-11.63, "N"))


class TestV422SpecialClasses(unittest.TestCase):
    """v4.2.2: a currency tag must not let institutional / portfolio-service classes in; X = retail special channel."""

    def test_currency_classes(self):
        cases = {
            ("TLUS500-UH-X", "TLUS500-UH"): "General",      # WealthX 'Series X' retail class
            ("ONE-GOLD-X-UH", "ONE-GOLD"): "General",       # ONE 'ชนิดช่องทางพิเศษ'
            ("TLUS500-UH-I", "TLUS500-UH"): "OTHER",
            ("TLUS500-UH-P", "TLUS500-UH"): "OTHER",
            ("ES-GINCOME-UH-S", "ES-GINCOME-UH"): "OTHER",  # portfolio-service only
            ("KKP PGE-UH", "KKP PGE-UH"): "General",
            ("KKP G-UBOND-H", "KKP G-UBOND-H FUND"): "General",
            ("TLUS500-UH-A", "TLUS500-UH"): "A-Class",
            ("KKP US500-UH-E", "KKP US500-UH"): "E-Class",
            ("FOO-UH-D", ""): "D-Class",
        }
        for (code, abbr), want in cases.items():
            self.assertEqual(ds.detect_share_class(code, abbr), want, code)

    def test_class_detail_cannot_admit_special_classes(self):
        self.assertEqual(ds.detect_share_class("PRINCIPAL MYRFIUH-C", "PRINCIPAL MYRFIUH", "ชนิดไม่ป้องกันความเสี่ยงอัตราแลกเปลี่ยน"), "OTHER")
        self.assertEqual(ds.detect_share_class("ABC", "ABC-UH", "ไม่ป้องกันความเสี่ยง สำหรับผู้ลงทุนสถาบัน"), "OTHER")

    def test_special_channel_flag(self):
        self.assertTrue(ds.is_special_channel_class("TLUS500-UH-X", "TLUS500-UH"))
        self.assertTrue(ds.is_special_channel_class("ONE-GOLD-X-H", "ONE-GOLD"))
        self.assertFalse(ds.is_special_channel_class("TLUS500-UH-A", "TLUS500-UH"))
        self.assertFalse(ds.is_special_channel_class("TLUS500-UH-I", "TLUS500-UH"))

    def test_universe_has_no_special_currency_classes(self):
        doc = json.loads((ROOT / "data" / "universe.json").read_text(encoding="utf-8"))
        if not str(doc.get("schema_version", "")).startswith(("4.2.2", "4.3", "4.4", "5.")):
            self.skipTest("universe.json not yet rescored by v4.2.2")
        bad = [f["code"] for f in doc["funds"] if f.get("share_class") == "General" and not f.get("in_portfolio")
               and (f.get("project_class_count") or 1) > 1 and ds.currency_class_rule(f["code"], f.get("proj_abbr_name")) == "OTHER"]
        self.assertEqual(bad, [])

    def test_seed_not_reapplied_after_reenrichment(self):
        seed = {"since": "2026-12-06", "td_pct": 0.82, "td_period": "3y"}
        prev_style = {"last_enriched": "2026-12-09T10:00:00+07:00"}    # enriched after the outage, no TD of its own
        f = dict(prev_style)
        row = seed if (f.get("last_enriched") or "")[:10] <= seed["since"] else None
        ds.carry_perf(f, None, row, "2026-12-09")
        self.assertIsNone(f.get("td_pct"))
        g = {"last_enriched": "2026-12-06T09:00:00+07:00"}               # enriched during the outage
        row = seed if (g.get("last_enriched") or "")[:10] <= seed["since"] else None
        ds.carry_perf(g, None, row, "2026-12-09")
        self.assertEqual(g["td_pct"], 0.82)


class TestV422SeedCleanup(unittest.TestCase):
    """Values a v4.2.1 daily / rescore run put back from the seed on a fund re-enriched after the outage are removed
    by the next run, in live mode too (where the previous record is the same record)."""

    def run_finalize(self, f, mode):
        rules = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
        overrides = ds.Overrides({})
        pins = ds.Pins({"holdings": []}, overrides)
        seed = {f["uid"]: {"since": "2026-12-06", "td_pct": 0.82, "td_period": "1y", "peer_diff_pct": 0.82, "peer_period": "1y"}}
        prev = {f["uid"]: dict(f)}
        out = ds.finalize([dict(f)], rules, overrides, pins, prev, {}, mode, "2026-12-10", today=datetime.date(2026, 12, 10),
                          perf_seed=seed)
        return out[0] if out else None

    def test_stale_seed_values_removed(self):
        base = {"uid": "M0860_2566|main", "proj_id": "M0860_2566", "code": "MGOV-Roll6M", "amc": "X", "category": "THAI_GLOBAL_BOND",
                "share_class": "OTHER", "regis_date": "2023-01-01", "last_enriched": "2026-12-09T12:00:00+07:00",
                "td_pct": 0.82, "td_period": "1y", "peer_diff_pct": 0.82, "peer_period": "1y", "perf_carried_since": "2026-12-06"}
        for mode in ("daily", "discover"):
            g = self.run_finalize(base, mode)
            if g is None:
                self.skipTest("fund filtered by scope rules in this config")
            self.assertIsNone(g.get("td_pct"), mode)
            self.assertNotIn("perf_carried_since", g, mode)

    def test_outage_era_values_kept(self):
        base = {"uid": "M0001_2560|main", "proj_id": "M0001_2560", "code": "ABC", "amc": "X", "category": "THAI_GLOBAL_BOND",
                "share_class": "OTHER", "regis_date": "2015-01-01", "last_enriched": "2026-12-06T09:00:00+07:00",
                "td_pct": 0.82, "td_period": "1y", "peer_diff_pct": 0.82, "peer_period": "1y", "perf_carried_since": "2026-12-06"}
        g = self.run_finalize(base, "daily")
        if g is None:
            self.skipTest("fund filtered by scope rules in this config")
        self.assertEqual(g.get("td_pct"), 0.82)
