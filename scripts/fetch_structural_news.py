#!/usr/bin/env python3
"""
Structural & Regulatory News Radar (Signal-Only)
Fetches official regulatory & AMC announcements (SEC Thailand, Revenue Department, AMCs)
filtered strictly for structural mutual fund / tax / fee / policy changes — excluding daily market noise.
"""

import argparse
import datetime
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

SIGNAL_KEYWORDS = [
    "กองทุนรวม", "RMF", "THAI ESG", "THAIESGX", "ลดหย่อนภาษี",
    "E-CLASS", "ค่าธรรมเนียม", "เลิกกองทุน", "แก้ไขเพิ่มเติมโครงการ",
    "หนังสือชี้ชวน", "ผู้ถือหน่วยลงทุน", "MASTER FUND"
]

BASELINE_NEWS = [
    {
        "id": "news-sec-13607",
        "date": "2026-11-27",
        "category": "SEC_RULE",
        "source": "สำนักงาน ก.ล.ต. (SEC Thailand)",
        "title": "ก.ล.ต. เปิดรับฟังความคิดเห็นปรับปรุงหลักเกณฑ์กองทุนรวมรูปแบบโทเคน (Tokenized Fund)",
        "summary": "ปรับปรุงหลักเกณฑ์การรับหรือส่งมอบหลักทรัพย์หรือทรัพย์สินสำหรับกองทุนรวมที่ออกหน่วยลงทุนในรูปแบบโทเคน เพื่อติดตามแนวโน้มโครงสร้างกองทุนรวมไทยในอนาคต",
        "impact": "ติดตามโครงสร้างกองทุนรวมใหม่ (ยังไม่มีผลกระทบต่อพอร์ต Index หลัก)",
        "url": "https://www.sec.or.th/TH/Pages/News_Detail.aspx?SECID=13607"
    },
    {
        "id": "news-rd-21221",
        "date": "2026-11-20",
        "category": "TAX_RULE",
        "source": "กรมสรรพากร (Revenue Department)",
        "title": "ศูนย์รวมกฎหมายออกใหม่ & ข้อกำหนดสิทธิลดหย่อน RMF / Thai ESG",
        "summary": "ตรวจสอบประกาศกรมสรรพากรล่าสุดเกี่ยวกับเพดานลดหย่อน RMF (30% ไม่เกิน 500,000 บาท) และข้อกำหนดการนำส่งข้อมูล Thai ESG (ส่งภายใน 15 ม.ค. ของปีถัดไป)",
        "impact": "ใช้ตรวจสอบก่อนอัปเดตเกณฑ์ภาษีปี 2026–2027 ใน Skill",
        "url": "https://www.rd.go.th/21221.html"
    },
    {
        "id": "news-scbam-tax-2026",
        "date": "2026-11-15",
        "category": "AMC_POLICY",
        "source": "บลจ.ไทยพาณิชย์ (SCBAM)",
        "title": "อัปเดตกลุ่มกองทุน SCBAM e-Class และกองทุนลดหย่อนภาษี 2569 (RMF / Thai ESG)",
        "summary": "ติดตามรายชื่อกองทุน e-Class ปกติและ Thai ESG e-Class รวมถึงเงื่อนไขเพดานวงเงินรวม 1,000,000 บาทผ่าน SCBAM Fund Click",
        "impact": "กระทบ Gate 12 (เพดาน E-Class) และรายชื่อกองทุน RMF/Thai ESG",
        "url": "https://www.scbam.com/th/page/scbam-fund-click"
    },
    {
        "id": "news-kkpam-notice",
        "date": "2026-11-19",
        "category": "AMC_POLICY",
        "source": "บลจ.เกียรตินาคินภัทร (KKPAM)",
        "title": "หน้าประกาศแจ้งผู้ถือหน่วยลงทุน & การแก้ไขเพิ่มเติมโครงการกองทุนรวม KKPAM",
        "summary": "ติดตามประกาศวันหยุดซื้อขาย/สับเปลี่ยนหน่วยลงทุน และการแก้ไขเพิ่มเติมโครงการกองทุนรวมในเครือ KKPAM (เช่น KKP US500-UH-E, KKP INRMF, KKP GB THAI ESG)",
        "impact": "ใช้ตรวจสัญญาณ Hard-Fail (เปลี่ยน Master Fund / นโยบาย / ค่าธรรมเนียม)",
        "url": "https://am.kkpfg.com/th/news/2026111967119"
    }
]


def fetch_sec_news_live():
    """Best-effort parser for SEC Thailand News_LISTVIEW page filtering strictly by structural keywords."""
    url = "https://www.sec.or.th/TH/Pages/News_LISTVIEW.aspx"
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ThaiFund12GateAutoRadar/3.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        matches = re.findall(r'href="([^"]*News_Detail\.aspx\?SECID=\d+)"[^>]*>([^<]{15,200})<', html)
        seen = set()
        today_iso = datetime.date.today().isoformat()
        for href, title in matches:
            clean_title = re.sub(r"\s+", " ", title).strip()
            if clean_title in seen:
                continue
            if any(kw.upper() in clean_title.upper() for kw in SIGNAL_KEYWORDS):
                seen.add(clean_title)
                full_url = href if href.startswith("http") else f"https://www.sec.or.th{href if href.startswith('/') else '/TH/Pages/' + href}"
                items.append({
                    "id": f"sec-live-{len(items)+1}",
                    "date": today_iso,
                    "category": "SEC_RULE",
                    "source": "สำนักงาน ก.ล.ต. (Auto-Scraped)",
                    "title": clean_title,
                    "summary": "ตรวจพบคำสำคัญเชิงโครงสร้างกองทุนรวมจากหน้าข่าว ก.ล.ต. อัตโนมัติ (กรุณาเปิดลิงก์ทางการเพื่ออ่านรายละเอียด)",
                    "impact": "ตรวจสอบผลกระทบต่อเกณฑ์ 12-Gate หรือ Skill",
                    "url": full_url
                })
                if len(items) >= 8:
                    break
    except Exception:
        pass
    return items


def main():
    parser = argparse.ArgumentParser(description="Fetch Structural & Regulatory News (Signal-Only)")
    parser.add_argument("--mode", choices=["live", "demo"], default="demo")
    args = parser.parse_args()

    live_items = fetch_sec_news_live() if args.mode == "live" else []
    merged = live_items + [b for b in BASELINE_NEWS if b["url"] not in {x["url"] for x in live_items}]

    now_iso = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).strftime("%Y-%m-%d %H:%M ICT")
    payload = {
        "schema_version": "3.0-structural-news",
        "last_sync": now_iso,
        "mode": args.mode,
        "policy": "Signal-only: SEC Thailand, Revenue Department tax rules, and AMC structural notices (excludes daily market price noise).",
        "items": merged[:20]
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / "structural_news.json"
    with out.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[OK] Wrote {len(payload['items'])} structural news items to {out}")


if __name__ == "__main__":
    main()
