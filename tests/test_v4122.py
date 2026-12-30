"""v4.12.2: partial SEC answers (as on 2026-12-29) must not move prices back or shrink funds."""
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import discover_and_sync as d  # noqa: E402

DAY = datetime.date(2026, 12, 29)
RULES = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
PREV = {"uid": "P|A", "code": "KT-GEQ-A", "proj_id": "P", "sec_fund_class_name": "A", "project_class_count": 2, "nav": 14.0, "nav_date": "2026-12-24",
        "aum_thb_m": 9239.37, "aum_class_thb_m": 30.0, "aum_basis": "sum_of_classes"}


def _row(cls, date, nav, aum):
    return {"proj_id": "P", "fund_class_name": cls, "nav_date": date, "last_val": nav, "net_asset": aum}


class _Api:
    def __init__(self, rows):
        self.rows = rows

    def paginate(self, path, params, max_pages=0):
        return self.rows


def _run(rows, prev=PREV, today=DAY):
    upd = {}
    funds, stats = d.refresh_daily(_Api(rows), RULES, [prev], today, nav_updates=upd)
    return funds[0], stats, upd


def test_missing_big_class_does_not_empty_the_fund():
    f, stats, upd = _run([_row("A", "2026-12-24", 14.0, 1000.0)])
    assert f["aum_thb_m"] == 9239.37 and f["aum_basis"] == "sum_of_classes" and f["aum_pending"]["since"] == "2026-12-29"
    assert stats["held_back"] == 1 and not upd


def test_price_never_goes_back_in_time():
    f, stats, upd = _run([_row("A", "2026-12-21", 13.9, 29e6), _row("X", "2026-12-21", 14.1, 9.1e9)])
    assert (f["nav"], f["nav_date"], f["aum_thb_m"], f["aum_class_thb_m"]) == (14.0, "2026-12-24", 9239.37, 30.0) and stats["held_back"] == 1 and not upd


def test_full_answer_is_used_as_before():
    f, stats, upd = _run([_row("A", "2026-12-28", 14.2, 31e6), _row("X", "2026-12-28", 14.3, 9.2e9)])
    assert f["nav"] == 14.2 and round(f["aum_thb_m"]) == 9231 and "aum_pending" not in f and not stats["held_back"] and upd


def test_real_collapse_is_accepted_after_a_week_and_recovery_clears_the_wait():
    small = [_row("A", "2026-12-24", 14.0, 1e6), _row("X", "2026-12-24", 14.0, 2e6)]
    f, _, _ = _run(small)
    f, _, _ = _run(small, prev=f, today=DAY + datetime.timedelta(days=6))
    assert f["aum_thb_m"] == 9239.37 and f["aum_pending"]["since"] == "2026-12-29"
    done, _, _ = _run(small, prev=f, today=DAY + datetime.timedelta(days=7))
    assert done["aum_thb_m"] == 3.0 and "aum_pending" not in done
    ok, _, _ = _run([_row("A", "2026-12-28", 14.2, 31e6), _row("X", "2026-12-28", 14.3, 9.2e9)], prev=f)
    assert "aum_pending" not in ok


def test_mass_failure_stops_the_run():
    prev = [{"uid": str(i), "code": f"F{i}", "verdict": "CAUTION"} for i in range(900)]
    pins = type("P", (), {"codes": []})()
    def fell(n):
        return d.check_sanity([dict(f, verdict="HARD_FAIL" if i < n else "CAUTION") for i, f in enumerate(prev)], {}, prev, "daily", pins, RULES)
    assert fell(8) == [] and any("ไม่ผ่านเกณฑ์พร้อมกัน" in p for p in fell(63))


def test_restored_values_do_not_count_as_new_prices_in_telegram():
    import notify_telegram as n
    lines, moved = n.portfolio_lines({"u": {"nav": 11.25, "nav_date": "2026-12-24"}}, {"u": {"uid": "u", "code": "X", "in_portfolio": True, "nav": 11.25, "nav_date": "2026-12-24"}},
                                     {"web_url": "https://x.test/"}, DAY)
    assert moved == 0 and "%" not in lines[0].split("</a>")[1]
