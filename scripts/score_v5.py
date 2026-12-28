#!/usr/bin/env python3
"""v4.7.4: next Quality Score formula, computed next to the current one ("shadow").

The Formula Freeze (radar_rules.json > formula_freeze) keeps the v4 formula until 30 Jun 2027. This module calculates
what the planned formula would say, stores it as fund["v5"], and changes nothing the site shows as score or verdict.
It becomes the real formula only when quality_score_v5.mode = "live" AND today >= not_before.

Three differences from v4:
  1. MDD of bond funds is compared with bonds of similar duration. SEC gives no duration, so the bucket comes from the
     volatility of monthly NAV (government-bond volatility is driven mostly by duration). The drawdown is measured over
     the same recent window for every bond fund, so a fund opened after the 2022 rate rise gets no free advantage.
  2. Tracking difference uses one common period for every fund (v4 takes 3y, else 5y, else 1y).
  3. PASS has a buffer: a fund enters at pass_enter and leaves only below pass_exit.
"""
import statistics

import discover_and_sync as ds

BUCKET_TH = {"SHORT": "อายุสั้น", "MEDIUM": "อายุปานกลาง", "LONG": "อายุยาว"}


def class_nav_map(fund, cache):
    """{YYYY-MM: nav} of this class, else the longest sibling class of the project (same portfolio, same volatility)."""
    pid = fund.get("proj_id") or str(fund.get("uid") or "").split("|")[0]
    classes = ((cache or {}).get("projects") or {}).get(pid, {}).get("classes") or {}
    key = str(fund.get("uid") or "").split("|")[-1]
    for k in (key, fund.get("code"), str(fund.get("code") or "").upper()):
        if k and classes.get(k):
            return classes[k]
    return max(classes.values(), key=len) if classes else {}


def _next_ym(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def _prev_ym(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"


def monthly_returns(nav, last_month, n_months):
    """Returns (%) of consecutive months up to last_month (gaps are skipped, not bridged)."""
    ms = sorted(m for m in nav if m <= last_month and nav[m])
    out = [(float(nav[b]) / float(nav[a]) - 1) * 100 for a, b in zip(ms, ms[1:]) if _next_ym(a) == b and float(nav[a]) > 0]
    return out[-n_months:]


def annual_vol(nav, last_month, n_months=36, min_months=12):
    r = monthly_returns(nav, last_month, n_months)
    return round(statistics.stdev(r) * 12 ** 0.5, 2) if len(r) >= max(2, min_months) else None


def window_mdd(nav, last_month, n_months=36, min_navs=30):
    """Max drawdown (%) of month-end NAV inside the last n_months, None when the fund does not cover the window."""
    first = last_month
    for _ in range(n_months - 1):
        first = _prev_ym(first)
    vals = [float(nav[m]) for m in sorted(nav) if first <= m <= last_month and nav[m]]
    if len(vals) < min_navs:
        return None
    peak, dd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return round(dd * 100, 2)


def duration_bucket(vol, cfg):
    if vol is None:
        return None
    c = cfg.get("bond_duration_vol_pct") or {}
    return "SHORT" if vol < float(c.get("short_max", 1.0)) else "MEDIUM" if vol < float(c.get("medium_max", 3.0)) else "LONG"


def _percentile(v, arr):
    return round((sum(x < v for x in arr) + 0.5 * sum(x == v for x in arr)) / len(arr) * 100.0, 2)


def is_live(rules, today):
    c = rules.get("quality_score_v5") or {}
    return c.get("mode") == "live" and today.isoformat() >= str(c.get("not_before") or "9999")


def verdict_v5(score, conf, base_verdict, prev, cfg, min_conf):
    """Structure and NAV problems keep the v4 verdict; only the PASS line behaves differently."""
    if base_verdict == "HARD_FAIL":
        return base_verdict
    if score is None or conf < min_conf or base_verdict == "INCOMPLETE":
        return "INCOMPLETE"
    enter, leave = float(cfg.get("pass_enter", 70)), float(cfg.get("pass_exit", 68))
    return "PASS" if score >= (leave if prev == "PASS" else enter) else "CAUTION"


def attach_v5(funds, prev_funds, rules, cache, today):
    """Adds fund["v5"] = {score, verdict, conf, mdd, td, ...}. Returns "live", "shadow" or None (not configured)."""
    cfg, q4 = rules.get("quality_score_v5"), rules.get("quality_score_v4") or {}
    if not cfg or cfg.get("mode") == "off":
        for f in funds:
            f.pop("v5", None)
        return None
    prev = {p.get("uid"): (p.get("v5") or {}).get("verdict") for p in prev_funds or []}
    w = q4.get("weights") or ds.DEFAULT_QUALITY_V4["weights"]
    neutral = float(q4.get("missing_dimension_score", 50))
    min_n, min_conf = int(q4.get("mdd_min_peer_n", 5)), float(q4.get("min_confidence_pct", 60))
    best, worst = q4.get("td_anchors_pct") or ds.DEFAULT_QUALITY_V4["td_anchors_pct"]
    tol = float(q4.get("td_positive_tolerance_pct", 1.5))
    period = cfg.get("td_common_period", "1y")
    last_month = _prev_month(today)

    groups, info = {}, {}
    for f in funds:
        if f.get("peer_bucket") != "BOND":
            continue
        nav, n_m = class_nav_map(f, cache), int(cfg.get("bond_window_months", 36))
        vol = annual_vol(nav, last_month, n_m, int(cfg.get("bond_vol_min_months", 12)))
        b = duration_bucket(vol, cfg)
        dd = window_mdd(nav, last_month, n_m, int(cfg.get("bond_window_min_navs", 30)))
        info[f["uid"]] = (vol, b, dd)
        if b and dd is not None:
            groups.setdefault((f.get("overlap_profile"), b), []).append(dd)
            groups.setdefault((None, b), []).append(dd)

    for f in funds:
        bd = f.get("quality_breakdown") or {}
        parts = {d: (bd.get(d) or {}).get("score") for d in w}
        out = {}
        vol, b, dd = info.get(f.get("uid"), (None, None, None))
        if b:
            out.update({"vol": vol, "bucket": b})
            if parts.get("mdd") is not None and dd is not None:
                prof = f.get("overlap_profile")
                for key in ((prof, b), (None, b)):
                    arr = groups.get(key) or []
                    if len(arr) >= min_n:
                        parts["mdd"], out["mdd"] = _percentile(dd, arr), dd
                        out["mdd_group"] = f"{'กลุ่ม ' + prof if key[0] else 'ตราสารหนี้ทุกประเภท'} {BUCKET_TH[b]}"
                        out["mdd_n"], out["mdd_median"] = len(arr), round(statistics.median(arr), 2)
                        break
        td_all = f.get("td_by_period") or {}
        if td_all.get(period) is not None:
            v = float(td_all[period])
            parts["td"] = ds.score_td(v, float(best), float(worst), tol if ds.td_penalises_positive(f) else None)
            out["td"], out["td_period"] = v, period
        elif f.get("td_pct") is not None:
            out["td"], out["td_period"] = f["td_pct"], f.get("td_period")      # until the fund is fetched again
            out["td_other_period"] = f.get("td_period") != period
        conf = sum(int(w[d]) for d in w if parts.get(d) is not None)
        total = sum(int(x) for x in w.values()) or 100
        score = round(sum((neutral if parts.get(d) is None else float(parts[d])) * int(w[d]) for d in w) / total, 1) if conf else None
        out.update({"score": score, "conf": conf, "parts": {d: parts.get(d) for d in ("td", "mdd")},
                    "verdict": verdict_v5(score, conf, f.get("verdict"), prev.get(f.get("uid")), cfg, min_conf)})
        f["v5"] = out

    if not is_live(rules, today):
        if cfg.get("mode") == "live":
            print(f"[WARN] quality_score_v5.mode = live แต่ยังไม่ถึง {cfg.get('not_before')} — ใช้สูตร v4 ต่อ")
        return "shadow"
    for f in funds:                       # promoted: v5 becomes the score and verdict the site shows
        v = f["v5"]
        f["quality_score_v4"], f["verdict_v4"] = f.get("quality_score"), f.get("verdict")
        f["quality_score"], f["verdict"], f["data_confidence_pct"] = v["score"], v["verdict"], v["conf"]
        bd = f.get("quality_breakdown") or {}
        for d in ("td", "mdd"):
            if isinstance(bd.get(d), dict):
                bd[d]["score"] = v["parts"][d]
        if v.get("mdd_group") and isinstance(bd.get("mdd"), dict):
            bd["mdd"].update({"raw": v["mdd"], "peer_group": v["mdd_group"], "peer_n": v["mdd_n"], "peer_median": v["mdd_median"]})
        if v.get("td") is not None and isinstance(bd.get("td"), dict):
            bd["td"].update({"raw": v["td"], "period": v["td_period"]})
    return "live"


def _prev_month(today):
    return _prev_ym(today.strftime("%Y-%m"))
