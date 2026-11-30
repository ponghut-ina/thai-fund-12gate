#!/usr/bin/env python3
"""
probe_sec_api.py — ตรวจ SEC API key + ดูโครงสร้าง JSON จริงของกองในพอร์ต (รันในเครื่องตัวเอง)

วิธีใช้ (Windows PowerShell):
    $env:SEC_API_KEY = "<primary key>"
    python scripts\\probe_sec_api.py
หรือสร้างไฟล์ .env ที่ root ของโปรเจกต์:  SEC_API_KEY=<primary key>   (ไฟล์นี้ถูก .gitignore แล้ว)

ผลลัพธ์:
  - สรุปบนหน้าจอ (ไม่มี key อยู่ในนั้น) -> คัดลอกส่งให้ Claude/ผู้ดูแลโค้ดได้เลย
  - ไฟล์ดิบใน probe_output/*.json (ถูก .gitignore แล้ว ไม่ขึ้น GitHub)
"""

import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sec_api import SecApi, SecApiError, SecAuthError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "probe_output"


def load_dotenv():
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def search_terms(code):
    c = code.strip()
    terms = [c]
    for pat in (r"\([A-Z0-9]+\)$", r"-[A-Z0-9]{1,3}$", r"[- ]?THAI ?ESG$"):
        t = re.sub(pat, "", c, flags=re.I).strip(" -")
        if t and t not in terms:
            terms.append(t)
    return terms


def dump(name, obj):
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


REPORT = []


def out(line=""):
    """Print immediately (so the screen never looks frozen) and keep for the report file."""
    REPORT.append(line)
    print(line, flush=True)


def save_report():
    OUT.mkdir(exist_ok=True)
    (OUT / "probe_report.txt").write_text("\n".join(REPORT), encoding="utf-8")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    load_dotenv()
    key = os.environ.get("SEC_API_KEY", "").strip()
    if not key:
        print("ไม่พบ SEC_API_KEY — ตั้งค่า env หรือสร้างไฟล์ .env ก่อน (ดู README)")
        sys.exit(1)
    rules = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
    portfolio = json.loads((ROOT / "config" / "portfolio.json").read_text(encoding="utf-8"))
    eps = rules["sec_api"]["endpoints"]
    base = os.environ.get("SEC_API_BASE", "").strip() or rules["sec_api"]["base_url"]
    api = SecApi(key, base_url=base, secondary_key=os.environ.get("SEC_API_KEY_SECONDARY") or None,
                 delay_sec=0.3, max_retries=2, timeout=20)
    report = REPORT
    out(f"# SEC API probe {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}  base={base}")
    out("[..] กำลังตรวจ key (ถ้าค้างเกิน 1 นาที = เครื่องต่อ api.sec.or.th ไม่ได้ / โดน firewall)")

    # 1) key check
    try:
        amcs = api.get(eps["amcs"], {"page_size": 5})
    except SecAuthError as e:
        out(f"[KEY ✗] {e}")
        out("  -> เข้า https://secopendata.sec.or.th > Profile ตรวจว่ามี subscription และคัดลอก Primary key ใหม่")
        save_report()
        sys.exit(2)
    except SecApiError as e:
        out(f"[API ✗] {e}")
        save_report()
        sys.exit(3)
    if not isinstance(amcs, dict) or "items" not in amcs:
        out(f"[API ?] โครงสร้างไม่ตรงที่คาด: {str(amcs)[:300]}")
        save_report()
        sys.exit(3)
    dump("amcs", amcs)
    out(f"[KEY ✓] amcs OK — envelope keys={sorted(amcs.keys())} sample={[a.get('comp_name_en') for a in amcs['items'][:3]]}")

    # 2) portfolio funds -> profiles
    today = datetime.date.today()
    seen_projects = {}
    for f in portfolio.get("tracked_core_funds", []):
        code = f["code"]
        rows = []
        used = None
        out(f"[..] ค้นหา {code} ...")
        for term in search_terms(code):
            try:
                rows = api.paginate(eps["profiles"], {"project_info": term}, max_pages=5)
            except SecApiError as e:
                out(f"  ✗ profiles error: {str(e)[:200]}")
                rows = []
            if rows:
                used = term
                break
        dump(f"profiles_{re.sub(r'[^A-Za-z0-9]+', '_', code)}", rows)
        if not rows:
            out(f"\n## {code}: ✗ ไม่พบใน profiles (ลองค้นด้วย {search_terms(code)})")
            continue
        out(f"\n## {code}: พบ {len(rows)} แถว (ค้นด้วย '{used}')")
        for r in rows[:12]:
            out(
                f"  - proj_id={r.get('proj_id')} abbr={r.get('proj_abbr_name')!r} class={r.get('fund_class_name')!r} "
                f"detail={r.get('fund_class_detail')!r} status={r.get('fund_status')} tax={r.get('fund_class_tax_incentive_type')!r} "
                f"flag={r.get('invest_country_flag')} style={r.get('management_style')} policy={r.get('policy_desc')!r} "
                f"master={r.get('feederfund_master_fund')!r} country={r.get('feederfund_country')!r}")
        norm = re.sub(r"[^0-9A-Z]", "", code.upper())
        exact = [r for r in rows if re.sub(r"[^0-9A-Z]", "", (r.get("fund_class_name") or "").upper()) == norm
                 or (r.get("fund_class_name") in ("main", "-", "") and re.sub(r"[^0-9A-Z]", "", (r.get("proj_abbr_name") or "").upper()) == norm)]
        if exact:
            r = exact[0]
            out(f"  => แนะนำใส่ใน manual_overrides.json ของ \"{code}\": "
                          f"\"sec_proj_id\": \"{r.get('proj_id')}\", \"sec_fund_class_name\": \"{r.get('fund_class_name')}\"")
            seen_projects.setdefault(r.get("proj_id"), code)
        else:
            out("  => ไม่มีคลาสชื่อตรงตัว — เลือกแถวที่ถูกแล้วใส่ sec_proj_id / sec_fund_class_name เอง")
            seen_projects.setdefault(rows[0].get("proj_id"), code)

    # 3) enrichment endpoints for each portfolio project
    for proj_id, code in seen_projects.items():
        out(f"\n## endpoints for {code} ({proj_id})")
        calls = {
            "nav": {"proj_id": proj_id, "start_nav_date": (today - datetime.timedelta(days=14)).isoformat(),
                    "end_nav_date": today.isoformat()},
            "factsheet_fees": {"proj_id": proj_id, "latest": "true"},
            "statistics": {"proj_id": proj_id, "latest": "true"},
            "urls": {"proj_id": proj_id},
            "risk_spectrum": {"proj_id": proj_id, "latest": "true"},
            "dividend_policy": {"proj_id": proj_id, "latest": "true"},
            "performance": {"proj_id": proj_id, "latest": "true"},
        }
        for k, params in calls.items():
            try:
                rows = api.paginate(eps[k], params, max_pages=5)
            except SecApiError as e:
                out(f"  {k:16} ✗ {str(e)[:160]}")
                continue
            dump(f"{k}_{proj_id}", rows)
            classes = sorted({str(r.get('fund_class_name')) for r in rows})
            line = f"  {k:16} rows={len(rows):3} classes={classes[:6]}"
            if k == "nav" and rows:
                last = sorted(rows, key=lambda r: r.get("nav_date") or "")[-1]
                same = [r for r in rows if r.get("nav_date") == last.get("nav_date")]
                line += f" latest={last.get('nav_date')} last_val={last.get('last_val')} net_asset(per class)={[r.get('net_asset') for r in same][:4]}"
            if k == "factsheet_fees":
                line += f" fee_types={sorted({r.get('fee_type_desc') for r in rows})}"
            if k == "statistics" and rows:
                r = rows[0]
                line += f" mdd={r.get('maximum_drawdown')!r} fx_hedging={r.get('fx_hedging')!r} te={r.get('tracking_error')!r}"
            if k == "performance":
                line += (f" types={sorted({r.get('performance_type_desc') for r in rows})}"
                         f" periods={sorted({str(r.get('reference_period')) for r in rows})}")
            if k == "dividend_policy":
                line += f" values={sorted({str(r.get('dividend_policy')) for r in rows})}"
            if k == "risk_spectrum" and rows:
                line += f" risk={rows[0].get('risk_spectrum')}"
            out(line)

    out(f"\napi_calls={api.calls} errors={api.errors}  raw JSON -> {OUT}")
    save_report()
    print("\n[✓] เสร็จ — คัดลอกข้อความด้านบน (หรือไฟล์ probe_output/probe_report.txt) ส่งกลับมาเพื่อปรับโค้ดให้ตรงข้อมูลจริง")


if __name__ == "__main__":
    main()
