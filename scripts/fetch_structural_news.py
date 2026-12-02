#!/usr/bin/env python3
"""
Structural & Regulatory News Radar (signal-only) — v4.1

Sources (no hard-coded example news):
  1. SEC Open Data signals  — data/structural_signals.json, written by discover_and_sync.py when a live sync sees a
     structural change in a fund (master fund, status, dividend / FX / investment policy, TER, new fund, AUM floor).
  2. SEC Thailand website   — best-effort read of the public news list, kept only when the title is about mutual funds.
     Every run records what happened (HTTP status, links seen, matches, error) under "sources" in the output file,
     so a broken scraper is visible on the website and in the workflow log instead of failing silently.

Output: data/structural_news.json  {schema_version, last_sync, sources{}, items[]}
"""

import argparse
import datetime
import html as htmllib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
ICT = datetime.timezone(datetime.timedelta(hours=7))

SEC_NEWS_URLS = [
    "https://www.sec.or.th/TH/Pages/News_LISTVIEW.aspx",
]
SEC_BASE = "https://www.sec.or.th"
USER_AGENT = ("Mozilla/5.0 (compatible; ThaiFund12GateNewsRadar/4.1; "
              "+https://github.com/ponghut-ina/thai-fund-12gate)")

# Title must mention mutual funds (or their tax wrappers / fees) to count as a structural signal
SIGNAL_KEYWORDS = [
    "กองทุนรวม", "หน่วยลงทุน", "บริษัทหลักทรัพย์จัดการกองทุน", "บลจ", "RMF", "SSF", "THAI ESG", "THAIESG",
    "ลดหย่อนภาษี", "E-CLASS", "ค่าธรรมเนียม", "เลิกกองทุน", "แก้ไขเพิ่มเติมโครงการ", "หนังสือชี้ชวน",
    "ผู้ถือหน่วยลงทุน", "MASTER FUND", "FEEDER FUND", "MUTUAL FUND", "FUND MANAGEMENT",
]

WEB_KEEP_DAYS = 120
WEB_KEEP_MAX = 40
SIGNALS_KEEP_DAYS = 180
ITEMS_MAX = 300

TH_MONTHS = {
    "ม.ค.": 1, "มกราคม": 1, "ก.พ.": 2, "กุมภาพันธ์": 2, "มี.ค.": 3, "มีนาคม": 3, "เม.ย.": 4, "เมษายน": 4,
    "พ.ค.": 5, "พฤษภาคม": 5, "มิ.ย.": 6, "มิถุนายน": 6, "ก.ค.": 7, "กรกฎาคม": 7, "ส.ค.": 8, "สิงหาคม": 8,
    "ก.ย.": 9, "กันยายน": 9, "ต.ค.": 10, "ตุลาคม": 10, "พ.ย.": 11, "พฤศจิกายน": 11, "ธ.ค.": 12, "ธันวาคม": 12,
}
TH_MONTHS.update({k[:-1]: v for k, v in list(TH_MONTHS.items()) if k.endswith(".")})   # "พ.ย" without final dot
_TH_MONTH_RE = "|".join(sorted((re.escape(k) for k in TH_MONTHS), key=len, reverse=True))
DATE_PATTERNS = [
    re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(?!\d)"),                 # 27/11/2569 or 27/11/2026
    re.compile(rf"(?<!\d)(\d{{1,2}})\s*({_TH_MONTH_RE})\s*(\d{{2,4}})(?!\d)"),           # 27 พ.ย. 2569 / 27 พ.ย. 69
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"),                                 # 2026-11-27
]
ANCHOR_RE = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']*?SECID=(\d+)[^\"']*)[\"'][^>]*>(.*?)</a>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")


def now_ict():
    return datetime.datetime.now(ICT)


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def strip_tags(s):
    return re.sub(r"\s+", " ", htmllib.unescape(TAG_RE.sub(" ", s or ""))).strip()


def _year(y):
    y = int(y)
    if y < 100:          # 2-digit Thai Buddhist year, e.g. "69" -> 2569
        y += 2500
    if y > 2400:         # Buddhist Era -> CE
        y -= 543
    return y


def _dates_in(text):
    """All (position, date) found in text, in order of appearance."""
    found = []
    for i, pat in enumerate(DATE_PATTERNS):
        for m in pat.finditer(text):
            try:
                if i == 0:
                    d = datetime.date(_year(m.group(3)), int(m.group(2)), int(m.group(1)))
                elif i == 1:
                    d = datetime.date(_year(m.group(3)), TH_MONTHS[m.group(2)], int(m.group(1)))
                else:
                    d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except (ValueError, KeyError):
                continue
            if 2000 <= d.year <= 2100:
                found.append((m.start(), d))
    return sorted(found)


def parse_date_near(text, pos):
    """Closest date to position `pos` in `text` (any supported format) as ISO string, or None."""
    found = _dates_in(text)
    if not found:
        return None
    return min(found, key=lambda x: abs(x[0] - pos))[1].isoformat()


def is_signal_title(title):
    t = (title or "").upper().replace(" ", "")
    return any(k.upper().replace(" ", "") in t for k in SIGNAL_KEYWORDS)


def parse_sec_news_html(page, base=SEC_BASE):
    """Return (all_links, matched_items). Titles may contain nested tags.
    Dates: the text between two news links belongs either to the link before or the link after it; the listing's
    layout (date before vs after the title) is decided by majority, then applied to every link."""
    anchors = list(ANCHOR_RE.finditer(page))
    segs_before, segs_after = [], []
    for i, m in enumerate(anchors):
        prev_end = anchors[i - 1].end() if i else max(0, m.start() - 600)
        next_start = anchors[i + 1].start() if i + 1 < len(anchors) else min(len(page), m.end() + 600)
        before = _dates_in(strip_tags(page[prev_end:m.start()]))
        after = _dates_in(strip_tags(page[m.end():next_start]))
        segs_before.append(before[-1][1] if before else None)   # date right before this title
        segs_after.append(after[0][1] if after else None)       # date right after this title
    layout_before = sum(1 for d in segs_before if d) >= sum(1 for d in segs_after if d)
    links, seen = [], set()
    for i, m in enumerate(anchors):
        href, secid, inner = m.group(1), m.group(2), m.group(3)
        title = strip_tags(inner)
        if len(title) < 10 or secid in seen:
            continue
        seen.add(secid)
        d = segs_before[i] if layout_before else segs_after[i]
        href = htmllib.unescape(href)
        if href.startswith("http"):
            url = href
        elif href.startswith("/"):
            url = base + href
        else:
            url = f"{base}/TH/Pages/{href}"
        links.append({"secid": secid, "title": title, "date": d.isoformat() if d else None, "url": url})
    matched = [x for x in links if is_signal_title(x["title"])]
    return links, matched


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "th,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.status, resp.headers.get("Content-Type", ""), raw.decode(charset, errors="replace")


def fetch_sec_web(prev_items):
    """Best-effort SEC website news. Returns (items, diagnostics)."""
    diag = {"ok": False, "checked_at": now_ict().strftime("%Y-%m-%d %H:%M ICT"), "url": None, "http_status": None,
            "bytes": 0, "links_seen": 0, "matched": 0, "new_items": 0, "error": None, "sample_titles": []}
    first_seen = {x.get("url"): x.get("first_seen") for x in prev_items}
    today = now_ict().date().isoformat()
    for url in SEC_NEWS_URLS:
        diag["url"] = url
        try:
            status, ctype, page = fetch(url)
        except urllib.error.HTTPError as e:
            diag.update(http_status=e.code, error=f"HTTP {e.code} {e.reason}")
            continue
        except Exception as e:  # network, TLS, timeout …
            diag["error"] = f"{type(e).__name__}: {str(e)[:160]}"
            continue
        diag.update(http_status=status, bytes=len(page))
        links, matched = parse_sec_news_html(page)
        diag["links_seen"] = len(links)
        diag["matched"] = len(matched)
        diag["sample_titles"] = [x["title"][:90] for x in links[:5]]
        if not links:
            text = strip_tags(page)
            blocked = re.search(r"request rejected|access denied|forbidden|captcha|cloudflare", text, re.I)
            diag["error"] = ("เว็บ ก.ล.ต. ปฏิเสธการเข้าถึงจากเครื่องของ GitHub" if blocked else
                             "ไม่พบลิงก์ข่าว (SECID) ในหน้า — หน้าเว็บอาจโหลดรายการด้วย JavaScript หรือเปลี่ยนรูปแบบ")
            diag["page_hint"] = text[:240]
            diag["secid_mentions"] = page.count("SECID")
            continue
        items = []
        for x in matched:
            fs = first_seen.get(x["url"]) or today
            items.append({
                "id": f"sec-web-{x['secid']}", "date": x["date"] or fs, "date_is_estimate": not x["date"],
                "first_seen": fs, "category": "SEC_RULE", "source": "เว็บไซต์ ก.ล.ต. (ดึงอัตโนมัติ)", "origin": "SEC_WEB",
                "title": x["title"],
                "summary": "หัวข้อข่าวจากหน้าข่าว ก.ล.ต. ที่เกี่ยวกับกองทุนรวม — เปิดลิงก์ต้นฉบับเพื่ออ่านรายละเอียด",
                "impact": "ตรวจว่ากระทบกองในพอร์ต, เกณฑ์ภาษี หรือค่าธรรมเนียมหรือไม่",
                "url": x["url"],
            })
        known = {x.get("url") for x in prev_items}
        diag["new_items"] = sum(1 for x in items if x["url"] not in known)
        diag["ok"] = True
        diag["error"] = None if matched else "พบข่าวในหน้า แต่ไม่มีหัวข้อเกี่ยวกับกองทุนรวมในรอบนี้"
        return items, diag
    return [], diag


def merge_web(new_items, prev_items):
    cut = (now_ict().date() - datetime.timedelta(days=WEB_KEEP_DAYS)).isoformat()
    seen, out = set(), []
    for it in list(new_items) + list(prev_items):
        if it.get("url") in seen or (it.get("date") or "") < cut:
            continue
        seen.add(it.get("url"))
        out.append(it)
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return out[:WEB_KEEP_MAX]


def load_signals(data_dir):
    doc = load_json(data_dir / "structural_signals.json", default={}) or {}
    cut = (now_ict().date() - datetime.timedelta(days=SIGNALS_KEEP_DAYS)).isoformat()
    items = [x for x in (doc.get("items") or []) if (x.get("date") or "") >= cut]
    return items, {"ok": True, "items": len(items), "last_update": doc.get("last_update"),
                   "portfolio_or_related": sum(1 for x in items if x.get("relevance") in ("PORTFOLIO", "RELATED"))}


def build(data_dir, live=True):
    prev = load_json(data_dir / "structural_news.json", default={}) or {}
    prev_web = [x for x in (prev.get("items") or []) if x.get("origin") == "SEC_WEB"]
    if live:
        web_items, web_diag = fetch_sec_web(prev_web)
    else:
        web_items, web_diag = [], {"ok": None, "error": "ข้ามการดึงเว็บ (โหมด offline)"}
    web = merge_web(web_items, prev_web)
    signals, sig_diag = load_signals(data_dir)
    items = sorted(signals + web, key=lambda x: x.get("date") or "", reverse=True)[:ITEMS_MAX]
    return {
        "schema_version": "4.1-structural-news",
        "last_sync": now_ict().strftime("%Y-%m-%d %H:%M ICT"),
        "mode": "live" if live else "offline",
        "policy": "Signal-only: การเปลี่ยนแปลงเชิงโครงสร้างของกองทุนจาก SEC Open Data + หัวข้อข่าวกองทุนรวมจากเว็บ ก.ล.ต. (ไม่มีข่าวราคาตลาดรายวัน)",
        "sources": {"sec_data": sig_diag, "sec_web": web_diag},
        "items": items,
    }


def main():
    ap = argparse.ArgumentParser(description="Structural & Regulatory News (signal-only)")
    ap.add_argument("--mode", choices=["live", "offline", "demo"], default="live",
                    help="live = also read the SEC website; offline/demo = rebuild from SEC data signals only")
    ap.add_argument("--data-dir", default=str(DATA_DIR))
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    payload = build(data_dir, live=(args.mode == "live"))
    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = data_dir / ".structural_news.json.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(data_dir / "structural_news.json")

    w, sd = payload["sources"]["sec_web"], payload["sources"]["sec_data"]
    print(f"[NEWS] SEC data signals: {sd['items']} รายการ (พอร์ต/เกี่ยวข้อง {sd['portfolio_or_related']})")
    if w.get("ok"):
        print(f"[NEWS] SEC website: OK — HTTP {w['http_status']}, ลิงก์ข่าว {w['links_seen']}, "
              f"เกี่ยวกับกองทุน {w['matched']}, ใหม่ {w['new_items']}")
    elif w.get("ok") is False:
        print(f"[NEWS] SEC website: FAILED — {w.get('error')} (HTTP {w.get('http_status')}, {w.get('bytes')} bytes)",
              file=sys.stderr)
        if w.get("page_hint"):
            print(f"[NEWS]   page starts with: {w['page_hint'][:160]}", file=sys.stderr)
    print(f"[OK] Wrote {len(payload['items'])} structural news items to {data_dir / 'structural_news.json'}")


if __name__ == "__main__":
    main()
