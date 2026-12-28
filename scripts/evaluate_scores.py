#!/usr/bin/env python3
"""v4.7.4: did funds with a higher Quality Score go on to do better? Writes data/score_eval.json (reporting only).

Every monthly snapshot (data/snapshots/universe_YYYY-MM.json) says what the score was at that time. The return used is
the NAV from the END of that month to a later month end, so nothing after the score leaks into it. Funds are compared
only inside the same index / currency class / asset group (Spearman rank correlation, +1 = the score ranked them
perfectly), one class per project, dividend classes left out because their NAV drops at each payment.
"""
import argparse
import statistics
import sys
from pathlib import Path

import discover_and_sync as ds
import score_v5 as v5


def ranks(x):
    s = sorted(x)
    return [s.index(v) + (s.count(v) - 1) / 2 for v in x]


def spearman(a, b):
    ra, rb = ranks(a), ranks(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    va, vb = sum((x - ma) ** 2 for x in ra), sum((x - mb) ** 2 for x in rb)
    return None if not va or not vb else sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (va * vb) ** 0.5


def months_between(a, b):
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def evaluate_window(snap, by_code, cache, start, end, field, min_n):
    """Fund-weighted mean rank correlation between `field` and the return start -> end, inside comparable groups."""
    best = {}
    for s in snap.get("funds") or []:
        f = by_code.get(ds.norm_code(s.get("code")))
        score = s.get(field)
        if not f or score is None or s.get("verdict") == "HARD_FAIL" or f.get("dividend_policy") == "Y":
            continue
        prof = s.get("overlap_profile") or f.get("overlap_profile")
        nav = v5.class_nav_map(f, cache)
        if not prof or not nav.get(start) or not nav.get(end):
            continue
        ret = (float(nav[end]) / float(nav[start]) - 1) * 100
        pid = s.get("proj_id") or s.get("code")
        if pid not in best or (s.get("quality_score") or 0) > best[pid][0]:
            best[pid] = (s.get("quality_score") or 0, (prof, s.get("fx_class"), f.get("peer_bucket")), float(score), ret)
    groups = {}
    for _, key, score, ret in best.values():
        groups.setdefault(key, []).append((score, ret))
    rows = []
    for g in groups.values():
        if len(g) >= min_n:
            rho = spearman([x[0] for x in g], [x[1] for x in g])
            if rho is not None:
                rows.append((len(g), rho))
    n = sum(r[0] for r in rows)
    return {"rho": round(sum(a * b for a, b in rows) / n, 3) if n else None, "groups": len(rows), "funds": n}


def summarise(monthly, cfg):
    """One observation per month (windows do not overlap). Says plainly when the data cannot tell yet."""
    need, edge, win = int(cfg.get("min_months", 5)), float(cfg.get("min_edge_rho", 0.03)), float(cfg.get("min_win_ratio", 0.67))
    r4 = [m["v4"]["rho"] for m in monthly if m["v4"]["rho"] is not None]
    pairs = [(m["v4"]["rho"], m["v5"]["rho"]) for m in monthly if m["v4"]["rho"] is not None and m["v5"]["rho"] is not None]
    out = {"months_v4": len(r4), "months_both": len(pairs), "months_needed": need,
           "mean_rho_v4": round(statistics.mean(r4), 3) if r4 else None,
           "positive_months_v4": sum(x > 0 for x in r4)}
    if pairs:
        out["mean_rho_v4_same_months"] = round(statistics.mean(a for a, _ in pairs), 3)
        out["mean_rho_v5"] = round(statistics.mean(b for _, b in pairs), 3)
        out["v5_wins"] = sum(b > a for a, b in pairs)
    if len(r4) < need:
        out["v4_result"] = "COLLECTING"
    else:
        share = out["positive_months_v4"] / len(r4)
        out["v4_result"] = "WORKS" if out["mean_rho_v4"] > edge and share >= win else "NOT_PROVEN"
    if len(pairs) < need:
        out["v5_result"] = "COLLECTING"
    else:
        diff, share = out["mean_rho_v5"] - out["mean_rho_v4_same_months"], out["v5_wins"] / len(pairs)
        out["v5_result"] = "V5_BETTER" if diff >= edge and share >= win else "V4_BETTER" if diff <= -edge and share <= 1 - win else "NO_CLEAR_WINNER"
    return out


def run(data_dir, rules, today):
    cfg = (rules.get("quality_score_v5") or {}).get("eval") or {}
    min_n = int(cfg.get("min_group_n", 5))
    funds = (ds.load_json(data_dir / "universe.json", default={}) or {}).get("funds") or []
    by_code = {ds.norm_code(f.get("code")): f for f in funds}
    cache = ds.load_json(data_dir / "nav_monthly_cache.json", default={}) or {}
    last = v5._prev_month(today)                       # last complete month
    snaps = sorted((data_dir / "snapshots").glob("universe_*.json"))
    monthly, longest = [], []
    for p in snaps:
        month = p.stem.replace("universe_", "")
        if months_between(month, last) < 1:
            continue
        snap = ds.load_json(p, default={}) or {}
        def ev(end, field):
            return evaluate_window(snap, by_code, cache, month, end, field, min_n)
        nxt = v5._next_ym(month)
        monthly.append({"month": month, "end": nxt, "v4": ev(nxt, "quality_score"), "v5": ev(nxt, "v5_score")})
        longest.append({"month": month, "end": last, "months": months_between(month, last), "v4": ev(last, "quality_score"), "v5": ev(last, "v5_score")})
    return {"schema_version": "1.0-score-eval", "updated_at": ds.now_ict_str(), "snapshots": len(snaps),
            "summary": summarise(monthly, cfg), "monthly": monthly, "to_date": longest}


def main():
    ap = argparse.ArgumentParser(description="Check the Quality Score against later returns")
    ap.add_argument("--data-dir", default=str(ds.DATA_DIR))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    data_dir = Path(a.data_dir)
    doc = run(data_dir, ds.load_json(ds.CONFIG_DIR / "radar_rules.json"), ds.today_ict())
    s = doc["summary"]
    print(f"[OK] score eval: snapshots={doc['snapshots']} months={s['months_v4']}/{s['months_needed']} v4={s['v4_result']} v5={s['v5_result']}")
    if not a.dry_run:
        ds.save_json(data_dir / "score_eval.json", doc)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    main()
