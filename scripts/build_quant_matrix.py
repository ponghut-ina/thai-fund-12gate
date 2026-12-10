#!/usr/bin/env python3
"""
Quantitative Monthly NAV Pipeline for Thai Fund 12-Gate v4.0
Builds data/quant_matrix.json (compact monthly returns & summary stats) from:
  --mode live       : incremental SEC API v2 NAV backfill -> data/nav_monthly_cache.json -> quant_matrix.json
  --mode cache-only : rebuild quant_matrix.json from existing nav_monthly_cache.json (0 API calls)
  --mode demo       : deterministic synthetic multi-factor 60M series for offline/demo preview
"""

import argparse
import datetime
import json
import math
import os
import random
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover_and_sync as ds  # noqa: E402
from sec_api import SecApi, SecApiError, SecAuthError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
QUANT_SCHEMA_VERSION = "1.0-quant"
CACHE_SCHEMA_VERSION = "1.0-nav-cache"


def save_json_compact(path: Path, payload):
    """Atomic compact JSON write to keep GitHub Pages assets lightweight."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(raw + "\n", encoding="utf-8")
    os.replace(tmp, path)


def prev_month_ym(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y - 1:04d}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


def build_month_axis(end_ym: str, lookback_months: int) -> list:
    """Return ordered list of `lookback_months` YYYY-MM strings ending at `end_ym`."""
    y, m = int(end_ym[:4]), int(end_ym[5:7])
    out = []
    for _ in range(lookback_months):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y -= 1
            m = 12
    out.reverse()
    return out


def ingest_nav_rows_to_cache(cache_doc: dict, proj_id: str, nav_rows: list, backfilled_since: str = None) -> int:
    """Extract end-of-month NAV per class from SEC nav rows into nav_monthly_cache structure."""
    if not proj_id or not nav_rows:
        return 0
    projects = cache_doc.setdefault("projects", {})
    p_entry = projects.setdefault(proj_id, {"backfilled_since": None, "classes": {}})
    classes = p_entry.setdefault("classes", {})

    # Track best (latest nav_date, nav_val) per (cls_key, ym)
    best_dates = p_entry.setdefault("_latest_dates", {})
    updated = 0
    for r in nav_rows:
        nd = str(r.get("nav_date") or "").strip()[:10]
        if len(nd) != 10 or nd[4] != "-" or nd[7] != "-":
            continue
        val = ds.to_float(r.get("last_val"))
        if val is None or val <= 0:
            continue
        ck = ds.class_key(r.get("fund_class_name"))
        ym = nd[:7]
        cls_map = classes.setdefault(ck, {})
        d_map = best_dates.setdefault(ck, {})
        prev_d = d_map.get(ym, "")
        if nd >= prev_d:
            d_map[ym] = nd
            cls_map[ym] = round(float(val), 6)
            updated += 1

    if backfilled_since:
        cur = p_entry.get("backfilled_since")
        if not cur or backfilled_since < cur:
            p_entry["backfilled_since"] = backfilled_since
    return updated


MAX_BRIDGED_GAP_MONTHS = 24


def compute_monthly_returns(month_nav_map: dict, target_months: list, info: dict = None,
                            max_gap_months: int = MAX_BRIDGED_GAP_MONTHS) -> list:
    """Monthly % returns aligned to target_months (None before the first / after the last NAV).

    v4.3.0: when some month-end NAVs are missing (e.g. ABMIX70 / PMIX, Nov 2024 - Nov 2025), the move from the last
    NAV before the gap to the first NAV after it is spread evenly (geometrically) over the months in between. Before,
    the gap months AND the month after them were None, so the price change across the gap vanished and a fund that
    lost money could show a positive CAGR. Gaps longer than max_gap_months are left empty. info['gap_months'] counts
    the bridged months."""
    navs = month_nav_map or {}
    n = len(target_months)
    out = [None] * n
    if not n:
        return out
    # NAV level at index -1 (the month before the window) and at each target month
    points = []
    first_prev = navs.get(prev_month_ym(target_months[0]))
    if first_prev is not None and first_prev > 0:
        points.append((-1, float(first_prev)))
    for i, ym in enumerate(target_months):
        v = navs.get(ym)
        if v is not None and v > 0:
            points.append((i, float(v)))
    gaps = 0
    for (a, va), (b, vb) in zip(points, points[1:]):
        k = b - a
        if k == 1:
            out[b] = round(((vb / va) - 1.0) * 100.0, 2)
        elif k - 1 <= max_gap_months:
            r = round(((vb / va) ** (1.0 / k) - 1.0) * 100.0, 4)
            for j in range(a + 1, b + 1):
                if j >= 0:
                    out[j] = r
            gaps += k - 1
    if info is not None:
        info["gap_months"] = info.get("gap_months", 0) + gaps
    return out


def _is_dividend_class_key(ck: str) -> bool:
    """Classes whose NAV drops at each payout and so can't lend price history: dividend (D, (25D), -D68, -68D) and
    auto-redemption (R, -R, (R)) classes. v4.3.0 adds the vintage / auto-redemption forms."""
    u = (ck or "").upper().strip()
    return bool(
        re.search(r"(\(\d*D\)|[-\s]\d*D\d*)$", u)          # (D) (25D) -D -D68 -68D " D"
        or re.search(r"(\(R\)|[-\s]R)$", u)                   # (R) -R " R"
    )


def _fx_token(class_key: str) -> str:
    """Currency variant of a class name: 'UH' (unhedged), 'H' (hedged) or '' (not stated)."""
    u = (class_key or "").upper()
    if re.search(r"(?<![A-Z])UH(?![A-Z]{2})|UH(?=$|[-(\s])|UNHEDGE", u):   # not UHCRMF
        return "UH"
    if re.search(r"(?<![A-Z])H(?![A-Z])|(?<![A-Z])HEDGED?(?![A-Z])", u):
        return "H"
    return ""


def _ccy_token(class_key: str) -> str:
    """'USD' for a US-dollar class (NAV in USD), '' for a baht class."""
    return "USD" if re.search(r"USD|\$", (class_key or "").upper()) else ""


def apply_sibling_proxy(fund: dict, proj_classes_map: dict, target_months: list, min_own_for_no_proxy: int = 36,
                        fx_by_class: dict = None, ter_by_class: dict = None, info: dict = None):
    """Return (m_ret, proxy_used) splicing earlier non-dividend sibling months if own series < 36 months.
    v4.1.0: the sibling must be the same project (= same master fund) AND the same currency policy —
    an unhedged class is never back-filled with a hedged sibling's history (or the reverse)."""
    own_ck = ds.class_key(fund.get("sec_fund_class_name"))
    own_nav = proj_classes_map.get(own_ck)
    if own_nav is None and len(proj_classes_map) == 1:
        own_ck, own_nav = next(iter(proj_classes_map.items()))
    own_ret = compute_monthly_returns(own_nav or {}, target_months, info)
    own_n = sum(1 for x in own_ret if x is not None)
    if own_n >= min_own_for_no_proxy or not proj_classes_map:
        return own_ret, None

    first_own_idx = next((i for i, v in enumerate(own_ret) if v is not None), len(target_months))
    # A class name without its own currency tag inherits the project's (e.g. the project-level 'main' series of
    # TLUS500-UH is unhedged); a USD class is never mixed with a baht class.
    proj_tok = _fx_token(fund.get("proj_abbr_name") or "")
    own_tok = _fx_token(own_ck) or proj_tok
    own_ccy = _ccy_token(own_ck) or _ccy_token(fund.get("sec_fund_class_name"))
    best_sib, best_ret, best_gain = None, None, 0
    for sib_ck, sib_nav in proj_classes_map.items():
        if sib_ck == own_ck or _is_dividend_class_key(sib_ck):
            continue
        if (_fx_token(sib_ck) or proj_tok) != own_tok or _ccy_token(sib_ck) != own_ccy:
            continue
        own_fx, sib_fx = (fx_by_class or {}).get(own_ck), (fx_by_class or {}).get(sib_ck)
        if own_fx and sib_fx and own_fx != sib_fx:
            continue
        s_ret = compute_monthly_returns(sib_nav or {}, target_months)
        gain = sum(1 for i in range(first_own_idx) if s_ret[i] is not None)
        if gain > best_gain:
            best_gain = gain
            best_sib = sib_ck
            best_ret = s_ret

    if not best_sib or best_gain == 0:
        return own_ret, None

    # v4.3.0: borrowed months are adjusted for the fee gap (e.g. an -E class borrowing the -A class's history gets the
    # A class's return + (TER_A - TER_E) / 12 each month) and the gap is recorded as ter_diff_bps.
    ter_own = (ter_by_class or {}).get(own_ck)
    ter_sib = (ter_by_class or {}).get(best_sib)
    ter_diff = (ter_sib - ter_own) if (ter_own is not None and ter_sib is not None) else None
    monthly_adj = (ter_diff / 12.0) if ter_diff else 0.0
    merged = list(own_ret)
    for i in range(first_own_idx):
        if merged[i] is None and best_ret[i] is not None:
            merged[i] = round(best_ret[i] + monthly_adj, 4)
    proxy_info = {
        "class_key": best_sib,
        "reason": "sibling_class_same_proj_same_fx",
        "own_months": own_n,
        "proxy_months": best_gain,
        "ter_diff_bps": round(ter_diff * 100, 1) if ter_diff is not None else None,
        "ter_adjusted": bool(monthly_adj),
    }
    return merged, proxy_info


def summarize_return_series(m_ret: list) -> dict:
    """CAGR, annualized volatility (ddof=1) and max drawdown.

    v4.3.0: CAGR is annualised over the calendar months from the first to the last available return
    (calendar_months), not over the count of non-null months — a series with holes no longer gets a stretched or
    squeezed CAGR. Months still empty inside that span (gaps too long to bridge) are reported as unbridged_months."""
    valid = [float(x) for x in m_ret if x is not None]
    n = len(valid)
    idx = [i for i, x in enumerate(m_ret) if x is not None]
    cal = (idx[-1] - idx[0] + 1) if idx else 0
    if n < 6:
        return {"n_months": n, "calendar_months": cal, "unbridged_months": cal - n,
                "ann_return_pct": None, "ann_vol_pct": None, "max_dd_pct": None}

    wealth = 1.0
    peak = 1.0
    min_dd = 0.0
    for r in valid:
        wealth *= 1.0 + (r / 100.0)
        if wealth > peak:
            peak = wealth
        dd = (wealth / peak) - 1.0
        if dd < min_dd:
            min_dd = dd

    ann_ret = ((wealth ** (12.0 / cal)) - 1.0) * 100.0 if wealth > 0 else -100.0
    ann_vol = statistics.stdev(valid) * math.sqrt(12.0)
    return {
        "n_months": n,
        "calendar_months": cal,
        "unbridged_months": cal - n,
        "ann_return_pct": round(ann_ret, 2),
        "ann_vol_pct": round(ann_vol, 2),
        "max_dd_pct": round(min_dd * 100.0, 2),
    }


def _strip_cache_internal(cache_doc: dict) -> dict:
    """Return clean serializable cache copy without temporary _latest_dates helpers."""
    clean_projects = {}
    for pid, pdata in (cache_doc.get("projects") or {}).items():
        clean_projects[pid] = {
            "backfilled_since": pdata.get("backfilled_since"),
            "classes": pdata.get("classes") or {},
        }
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "updated_at": ds.now_ict_str(),
        "projects": clean_projects,
    }


def build_quant_from_cache(universe_funds: list, cache_doc: dict, target_months: list, rf_pct: float, is_demo: bool = False) -> dict:
    projects = cache_doc.get("projects") or {}
    entries = {}
    fx_maps = {}     # proj_id -> {class_key: fx_class} for classes we know from the universe
    ter_maps = {}    # proj_id -> {class_key: TER %} (v4.3.0: fee gap of a borrowed sibling history)
    for g in universe_funds:
        fxc = g.get("fx_class") or ds.fx_class_of(g)
        ck = ds.class_key(g.get("sec_fund_class_name"))
        if fxc:
            fx_maps.setdefault(g.get("proj_id"), {})[ck] = fxc
        if g.get("ter_pct") is not None:
            ter_maps.setdefault(g.get("proj_id"), {})[ck] = float(g["ter_pct"])
    for f in universe_funds:
        if f.get("eligibility") != "ELIGIBLE" and not f.get("in_portfolio"):
            continue
        uid = f.get("uid") or ds.make_uid(f.get("proj_id"), f.get("sec_fund_class_name"))
        pid = f.get("proj_id")
        proj_classes = (projects.get(pid) or {}).get("classes") or {}
        if not proj_classes:
            continue
        fx_by_class = fx_maps.get(pid, {})
        gap_info = {}
        m_ret, proxy_used = apply_sibling_proxy(f, proj_classes, target_months, fx_by_class=fx_by_class,
                                                ter_by_class=ter_maps.get(pid, {}), info=gap_info)
        if not any(x is not None for x in m_ret):
            continue
        stats = summarize_return_series(m_ret)
        entries[uid] = {
            "code": f["code"],
            "proxy_used": proxy_used,
            "gap_months": gap_info.get("gap_months", 0),
            "calendar_months": stats["calendar_months"],
            "n_months": stats["n_months"],
            "ann_return_pct": stats["ann_return_pct"],
            "ann_vol_pct": stats["ann_vol_pct"],
            "max_dd_pct": stats["max_dd_pct"],
            "m_ret": m_ret,
        }
    return {
        "schema_version": QUANT_SCHEMA_VERSION,
        "generated_at": ds.now_ict_str(),
        "is_demo": bool(is_demo),
        "risk_free_rate_pct": rf_pct,
        "months": target_months,
        "total_funds": len(entries),
        "funds": entries,
    }


def backfill_live_nav(api: SecApi, rules: dict, universe_funds: list, cache_doc: dict, target_months: list, today: datetime.date, limit: int):
    eps = rules["sec_api"]["endpoints"]
    qcfg = rules.get("quant_pipeline") or {}
    chunk_days = int(qcfg.get("backfill_chunk_days", 365))
    target_start_ym = prev_month_ym(target_months[0])

    # Prioritize portfolio funds, then highest quality score eligible funds not yet backfilled
    by_proj = {}
    for f in universe_funds:
        if f.get("eligibility") != "ELIGIBLE" and not f.get("in_portfolio"):
            continue
        pid = f.get("proj_id")
        if not pid or str(pid).startswith("BASELINE_"):
            continue
        by_proj.setdefault(pid, []).append(f)

    need = []
    projects_cache = cache_doc.get("projects") or {}
    for pid, flist in by_proj.items():
        cached = projects_cache.get(pid) or {}
        bf_since = cached.get("backfilled_since")
        earliest_reg = min((f.get("regis_date") or "9999-12-31")[:7] for f in flist)
        desired_ym = max(target_start_ym, earliest_reg)
        if bf_since and bf_since <= desired_ym:
            continue
        in_port = any(f.get("in_portfolio") for f in flist)
        # v4.0.2: PASS before CAUTION before "ข้อมูลไม่พอ" — a data-poor fund with Q 100 must not jump the queue
        v_rank = min({"PASS": 0, "CAUTION": 1, "INCOMPLETE": 2}.get(f.get("verdict"), 3) for f in flist)
        best_q = max((f.get("quality_score") or 0.0) for f in flist if {"PASS": 0, "CAUTION": 1, "INCOMPLETE": 2}.get(f.get("verdict"), 3) == v_rank)
        need.append((not in_port, v_rank, -best_q, pid, desired_ym))

    need.sort()
    selected = [(a, c, d, e) for a, _v, c, d, e in need[:limit]]
    print(f"[..] Quant NAV backfill: {len(need)} projects pending, fetching {len(selected)} this run", flush=True)

    breaker = ds.Breaker()
    for idx, (_, _, pid, desired_ym) in enumerate(selected, 1):
        start_d = max(
            datetime.date(int(desired_ym[:4]), int(desired_ym[5:7]), 1),
            today - datetime.timedelta(days=5 * 366 + 40),
        )
        cur_end = today
        all_rows = []
        failed_key = []
        errs = []
        while cur_end >= start_d:
            cur_start = max(start_d, cur_end - datetime.timedelta(days=chunk_days))
            try:
                rows = api.paginate(
                    eps["nav"],
                    {"proj_id": pid, "start_nav_date": cur_start.isoformat(), "end_nav_date": cur_end.isoformat()},
                    max_pages=20,
                )
                if rows:
                    all_rows.extend(rows)
            except SecAuthError:
                raise
            except SecApiError as e:
                failed_key.append("nav")
                errs.append(f"nav: {e}")
                break
            cur_end = cur_start - datetime.timedelta(days=1)

        breaker.record({"failed_keys": failed_key, "errors": errs})
        if all_rows:
            ingest_nav_rows_to_cache(cache_doc, pid, all_rows, backfilled_since=desired_ym)
        if idx % 10 == 0 or idx == 1:
            print(f"[..] Backfilled {idx}/{len(selected)} ({pid}: {len(all_rows)} rows, calls={api.calls})", flush=True)


def generate_demo_quant_matrix(universe_funds: list, target_months: list, rf_pct: float) -> dict:
    """Deterministic multi-factor synthetic 60M returns for offline/demo preview (seed=42)."""
    rng = random.Random(42)
    n_m = len(target_months)

    # Correlated monthly factor shocks (%):
    # MKT_US, MKT_DM_EX, MKT_EM, TH_EQ, TH_BOND, GL_BOND, GOLD, USDTHB
    factors = {k: [] for k in ("US", "DM_EX", "EM", "TH_EQ", "TH_BOND", "GL_BOND", "GOLD", "USDTHB")}
    for t in range(n_m):
        g_risk = rng.gauss(0.0, 1.0)
        g_rate = rng.gauss(0.0, 1.0)
        g_fx = rng.gauss(0.0, 1.0)
        factors["US"].append(0.95 + 3.6 * g_risk + rng.gauss(0.0, 1.4))
        factors["DM_EX"].append(0.65 + 2.9 * g_risk - 0.3 * g_rate + rng.gauss(0.0, 1.6))
        factors["EM"].append(0.55 + 2.5 * g_risk + rng.gauss(0.0, 2.4))
        factors["TH_EQ"].append(0.35 + 1.8 * g_risk + rng.gauss(0.0, 2.5))
        factors["TH_BOND"].append(0.22 - 0.55 * g_rate + rng.gauss(0.0, 0.35))
        factors["GL_BOND"].append(0.28 - 1.15 * g_rate + 0.25 * g_risk + rng.gauss(0.0, 0.75))
        factors["GOLD"].append(0.70 - 0.45 * g_risk - 0.65 * g_rate + rng.gauss(0.0, 3.1))
        factors["USDTHB"].append(0.03 - 0.55 * g_risk + 1.15 * g_fx + rng.gauss(0.0, 0.8))

    entries = {}
    for idx, f in enumerate(universe_funds):
        if f.get("eligibility") != "ELIGIBLE" and not f.get("in_portfolio"):
            continue
        uid = f.get("uid") or ds.make_uid(f.get("proj_id"), f.get("sec_fund_class_name"))
        prof = f.get("overlap_profile") or ""
        pb = f.get("peer_bucket") or "EQUITY"
        hedge = f.get("fx_hedging_pct")
        is_thb_only = str(f.get("invest_country_flag") or "") == "3"
        if is_thb_only or pb == "BOND" and hedge is not None and hedge >= 90:
            fx_exp = 0.0
        elif hedge is not None:
            fx_exp = max(0.0, 1.0 - hedge / 100.0)
        elif "-UH" in (f.get("code") or "").upper():
            fx_exp = 1.0
        else:
            fx_exp = 0.2

        ter_m = (f.get("ter_pct") if f.get("ter_pct") is not None else 0.5) / 12.0
        hedge_drag_m = (1.6 / 12.0) * (1.0 - fx_exp) if not is_thb_only else 0.0
        idio_sd = 0.22 if pb == "EQUITY" else (0.12 if pb == "BOND" else 0.18)
        f_rng = random.Random(1000 + idx)

        reg = (f.get("regis_date") or "2015-01-01")[:7]
        m_ret = []
        own_months = 0
        proxy_months = 0
        has_sibling_proxy = f.get("share_class") == "E-Class" and reg > target_months[0]
        proxy_used = None

        for t, ym in enumerate(target_months):
            if ym < reg and not has_sibling_proxy:
                m_ret.append(None)
                continue
            if pb == "GOLD" or prof == "GOLD":
                base = factors["GOLD"][t]
            elif pb == "BOND":
                if prof == "GLOBAL_BOND":
                    base = factors["GL_BOND"][t]
                elif prof == "TH_BOND_PLUS_GLOBAL":
                    base = 0.7 * factors["TH_BOND"][t] + 0.3 * factors["GL_BOND"][t]
                else:
                    base = factors["TH_BOND"][t]
            elif pb == "BALANCED":
                base = 0.30 * factors["TH_EQ"][t] + 0.70 * factors["TH_BOND"][t]
            elif prof in ("SP500", "US_TOTAL", "NASDAQ100"):
                mult = 1.18 if prof == "NASDAQ100" else 1.0
                base = mult * factors["US"][t]
            elif prof == "MSCI_WORLD":
                base = 0.73 * factors["US"][t] + 0.27 * factors["DM_EX"][t]
            elif prof == "MSCI_ACWI":
                base = 0.65 * factors["US"][t] + 0.24 * factors["DM_EX"][t] + 0.11 * factors["EM"][t]
            elif prof in ("MSCI_EM", "CHINA", "INDIA", "VIETNAM"):
                base = factors["EM"][t]
            elif prof in ("JAPAN", "EUROPE"):
                base = factors["DM_EX"][t]
            elif prof == "THAI_EQUITY":
                base = factors["TH_EQ"][t]
            else:
                base = 0.6 * factors["US"][t] + 0.4 * factors["DM_EX"][t]

            r = base + fx_exp * factors["USDTHB"][t] - ter_m - hedge_drag_m + f_rng.gauss(0.0, idio_sd)
            m_ret.append(round(r, 2))
            if ym < reg and has_sibling_proxy:
                proxy_months += 1
            else:
                own_months += 1

        if has_sibling_proxy and proxy_months > 0:
            proxy_used = {
                "class_key": f"{f.get('proj_abbr_name') or f['code']}(A)",
                "reason": "sibling_class_same_proj",
                "own_months": own_months,
                "proxy_months": proxy_months,
            }

        stats = summarize_return_series(m_ret)
        entries[uid] = {
            "code": f["code"],
            "proxy_used": proxy_used,
            "n_months": stats["n_months"],
            "ann_return_pct": stats["ann_return_pct"],
            "ann_vol_pct": stats["ann_vol_pct"],
            "max_dd_pct": stats["max_dd_pct"],
            "m_ret": m_ret,
        }

    return {
        "schema_version": QUANT_SCHEMA_VERSION,
        "generated_at": ds.now_ict_str(),
        "is_demo": True,
        "risk_free_rate_pct": rf_pct,
        "months": target_months,
        "total_funds": len(entries),
        "funds": entries,
    }


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ds.load_dotenv()

    parser = argparse.ArgumentParser(description="Build Monthly NAV Quant Matrix (data/quant_matrix.json)")
    parser.add_argument("--mode", choices=["live", "cache-only", "demo"], default="cache-only")
    parser.add_argument("--limit", type=int, default=None, help="Max projects to backfill per live run")
    parser.add_argument("--data-dir", default=str(DATA_DIR))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    rules = ds.load_json(CONFIG_DIR / "radar_rules.json")
    qcfg = rules.get("quant_pipeline") or {}
    lookback = int(qcfg.get("lookback_months", 60))
    rf_pct = float(qcfg.get("risk_free_rate_pct", 2.0))
    limit = int(args.limit if args.limit is not None else qcfg.get("max_backfill_projects_per_run", 30))

    universe_doc = ds.load_json(data_dir / "universe.json", default={}) or {}
    universe_funds = universe_doc.get("funds") or []
    if not universe_funds:
        print("[ERROR] data/universe.json ไม่มีข้อมูลกองทุน", file=sys.stderr)
        sys.exit(3)

    today = ds.today_ict()
    target_months = build_month_axis(today.strftime("%Y-%m"), lookback)

    if args.mode == "demo":
        quant = generate_demo_quant_matrix(universe_funds, target_months, rf_pct)
        print(f"[OK] quant demo matrix: funds={quant['total_funds']} months={len(target_months)}")
        if not args.dry_run:
            save_json_compact(data_dir / "quant_matrix.json", quant)
        return

    cache_path = data_dir / "nav_monthly_cache.json"
    cache_doc = ds.load_json(cache_path, default={"schema_version": CACHE_SCHEMA_VERSION, "projects": {}}) or {"projects": {}}

    if args.mode == "live":
        api_key = os.environ.get("SEC_API_KEY", "").strip()
        if not api_key:
            print("[ERROR] --mode live ต้องมี SEC_API_KEY", file=sys.stderr)
            sys.exit(2)
        api_key2 = os.environ.get("SEC_API_KEY_SECONDARY", "").strip() or None
        base_url = os.environ.get("SEC_API_BASE", "").strip() or rules["sec_api"].get("base_url", "https://api.sec.or.th")
        api = SecApi(
            api_key,
            base_url=base_url,
            secondary_key=api_key2,
            delay_sec=rules["sec_api"].get("request_delay_sec", 0.35),
            max_retries=rules["sec_api"].get("max_retries", 4),
            page_size=rules["sec_api"].get("page_size", 100),
        )
        try:
            backfill_live_nav(api, rules, universe_funds, cache_doc, target_months, today, limit)
        except SecAuthError as e:
            print(f"[ERROR] {e}", file=sys.stderr)
            sys.exit(2)
        except SecApiError as e:
            print(f"[ERROR] SEC API failed during quant backfill: {e}", file=sys.stderr)
            sys.exit(3)
        if not args.dry_run:
            ds.save_json(cache_path, _strip_cache_internal(cache_doc))

    if not (cache_doc.get("projects") or {}):
        print("[WARN] nav_monthly_cache.json ยังไม่มีข้อมูล — ข้ามการเขียนทับ quant_matrix.json")
        return

    quant = build_quant_from_cache(universe_funds, cache_doc, target_months, rf_pct, is_demo=False)
    print(f"[OK] quant matrix ({args.mode}): funds={quant['total_funds']} months={len(target_months)}")
    if not args.dry_run:
        save_json_compact(data_dir / "quant_matrix.json", quant)


if __name__ == "__main__":
    main()
