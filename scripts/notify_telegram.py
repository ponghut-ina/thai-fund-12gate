#!/usr/bin/env python3
"""
v4.10.0: send a short Thai summary of each sync to Telegram.

    notify_telegram.py --before DIR            compare DIR (data/ before the sync) with data/ now, and send
    notify_telegram.py --failed LOGFILE        tell the owner that the run failed, and why
    notify_telegram.py --test                  send the current data once, to check the setup
    add --week FILE (universe.json of a week ago) to compare prices over the week, as the Sunday message does
    add --dry-run to print the message instead of sending it

Nothing is remembered between runs: "new" means "not in the data before this sync", so a re-run never repeats old news.
The repo and its logs are public: the token and chat id come from the environment only and are never printed,
and the message holds public fund data only (no baht amounts from the portfolio).
"""
import argparse
import calendar
import datetime
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_CHARS = 3900            # Telegram allows 4096 characters
MAX_CAPTION = 1000          # and 1024 under a picture
SCORE_MOVE = 3.0
STALE_NAV_DAYS = 7
ROADMAP_MARKS = (7, 1, 0)   # days before the due date
ICT = datetime.timezone(datetime.timedelta(hours=7))
MONTHS = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")
VERDICT = {"PASS": "ผ่านเกณฑ์", "CAUTION": "มีจุดต้องดู", "INCOMPLETE": "ข้อมูลยังไม่พอ", "HARD_FAIL": "ไม่ผ่านเกณฑ์"}
NEWS_KIND = {"AUM_FLOOR": "ขนาดกองต่ำกว่า 50 ลบ.", "NEW_FUND": "กองเปิดใหม่", "FEE_UP": "ค่าธรรมเนียมขึ้น", "FEE_DOWN": "ค่าธรรมเนียมลง",
             "FRONTEND_FEE_UP": "ค่าซื้อขึ้น", "FRONTEND_FEE_DOWN": "ค่าซื้อลง", "MASTER_CHANGE": "เปลี่ยนกองหลัก",
             "DIVIDEND_CHANGE": "เปลี่ยนนโยบายปันผล", "FX_POLICY_CHANGE": "เปลี่ยนการป้องกันค่าเงิน", "POLICY_CHANGE": "เปลี่ยนนโยบายลงทุน",
             "STATUS_CHANGE": "เปลี่ยนสถานะกอง", "TERM_CHANGE": "เปลี่ยนเงื่อนไขอายุกอง"}
CATEGORY = {"GLOBAL_US_INDEX": "หุ้นโลก/สหรัฐ", "REGIONAL_INDEX": "หุ้นรายภูมิภาค", "RMF": "RMF", "THAI_ESG_ESGX": "Thai ESG", "GOLD_SATELLITE": "ทองคำ",
            "THAI_GLOBAL_BOND": "ตราสารหนี้", "BALANCED": "กองผสม"}
FAIL_HINTS = (
    (r"NAV endpoint returned 0 rows", "ก.ล.ต. ส่งราคากองกลับมาว่างเปล่า มักเป็นปัญหาชั่วคราว รอรอบถัดไปได้"),
    (r"profiles endpoint returned 0 rows", "ก.ล.ต. ส่งรายชื่อกองกลับมาว่างเปล่า มักเป็นปัญหาชั่วคราว รอรอบถัดไปได้"),
    (r"HTTP 40[13]|key ไม่ถูกต้อง", "คีย์ ก.ล.ต. ใช้ไม่ได้ ให้ตรวจที่ secopendata.sec.or.th แล้วอัปเดต GitHub Secret"),
    (r"ไม่พบ SEC_API_KEY", "ไม่พบคีย์ ก.ล.ต. ใน GitHub Secrets"),
    (r"\[GUARD\]|sanity guard", "ข้อมูลรอบนี้ดูผิดปกติ บอทจึงไม่บันทึก"),
    (r"SEC API ล้มเหลว", "ติดต่อ ก.ล.ต. ไม่สำเร็จ มักเป็นปัญหาชั่วคราว รอรอบถัดไปได้"),
)

TOKEN_RE = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
CHAT_RE = re.compile(r"(?<![\d:])-?\d{5,}(?![\d:])")
esc = lambda s: html.escape(str(s if s is not None else ""), quote=False)


def load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def to_date(s):
    try:
        return datetime.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def thai_date(s, year=False):
    d = s if isinstance(s, datetime.date) else to_date(s)
    return "ไม่ทราบวันที่" if not d else f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year + 543}" if year else "")


def plain(s):
    """Stored summaries hold ISO dates and category codes: write them the way a person would."""
    s = re.sub(r"\d{4}-\d{2}-\d{2}", lambda m: thai_date(m.group(), True), str(s or ""))
    s = re.sub(r"หมวด ([A-Z_]+)(?: \([A-Z_]+\))?", lambda m: f"หมวด {CATEGORY.get(m.group(1), m.group(1).replace('_', ' ').title())}", s)
    return s


def link(url, text):
    return f'<a href="{html.escape(url, quote=True)}">{esc(text)}</a>'


def fund_link(cfg, code):
    return link(f"{cfg['web_url']}#easy/fund/{urllib.parse.quote(str(code), safe='')}", code)


def portfolio_lines(old, new, cfg, today):
    """One line per portfolio fund: NAV, how far it moved since `old` (the last sync, or a week ago), and its NAV date."""
    out, moved = [], 0
    for f in (x for x in new.values() if x.get("in_portfolio")):
        nav, prev = f.get("nav"), old.get(f.get("uid")) or {}
        if not nav:
            out.append(f"• {fund_link(cfg, f['code'])}: ยังไม่มีราคา")
            continue
        change = ""
        if prev.get("nav") and prev.get("nav_date") != f.get("nav_date"):
            moved += 1
            pct = round((nav / prev["nav"] - 1) * 100, 2)
            change = f" ({pct:+.2f}%)" if pct else " (0.00%)"
        d = to_date(f.get("nav_date"))
        stale = f" · ราคาไม่ขยับ {(today - d).days} วันแล้ว" if d and (today - d).days > STALE_NAV_DAYS else ""
        out.append(f"• {fund_link(cfg, f['code'])}: {nav:,.4f}{change} · {thai_date(d)}{stale}")
    return out, moved


def result_changes(old, new, cfg):
    """Portfolio funds whose result or score moved (full lines, and short ones for the picture), plus other funds that newly pass."""
    mine, passed, short = [], [], []
    for uid, f in new.items():
        p = old.get(uid)
        if not p:
            continue
        a, b, qa, qb = p.get("verdict"), f.get("verdict"), p.get("quality_score"), f.get("quality_score")
        score = f"คะแนน {qa:.0f} → {qb:.0f}" if qa is not None and qb is not None else ""
        if f.get("in_portfolio"):
            if a != b:
                mine.append(f"• {fund_link(cfg, f['code'])}: {esc(VERDICT.get(a, a))} → <b>{esc(VERDICT.get(b, b))}</b>" + (f" ({score})" if score else ""))
                short.append(f"{f['code']} เปลี่ยนเป็น “{VERDICT.get(b, b)}”")
            elif score and abs(qb - qa) >= SCORE_MOVE:
                mine.append(f"• {fund_link(cfg, f['code'])}: {score} (ยัง{esc(VERDICT.get(b, b))})")
                short.append(f"{f['code']} {score}")
        elif b == "PASS" and a != "PASS" and qb is not None:
            passed.append((qb, f["code"]))
    return mine, [f"{fund_link(cfg, c)} {q:.0f}" for q, c in sorted(passed, reverse=True)], short


def roadmap_lines(items, last, today):
    """Dated tasks that crossed the 7-day, 1-day or due-day mark since the last sync."""
    out, short = [], []
    for x in items or []:
        due = to_date(x.get("due"))
        if not due or not last:
            continue
        if any(last < due - datetime.timedelta(days=m) <= today for m in ROADMAP_MARKS):
            n = (due - today).days
            when = f"อีก {n} วัน" if n > 0 else "วันนี้" if n == 0 else f"เลยกำหนด {-n} วัน"
            out.append(f"• <b>{esc(x.get('title'))}</b> · {thai_date(due)} ({when})")
            out += [f"   – {esc(s)}" for s in x.get("steps") or []]
            short.append(f"{x.get('title')} ({when})")
    return out, short


def dca_dates(year, month):
    """(first Saturday = move the money, the Monday after = buy)"""
    first = datetime.date(year, month, 1)
    sat = first + datetime.timedelta(days=(calendar.SATURDAY - first.weekday()) % 7)
    return sat, sat + datetime.timedelta(days=2)


def dca_plan(cfg, day):
    ym = f"{day:%Y-%m}"
    return next((p for p in (cfg or {}).get("plan") or [] if p.get("from", "") <= ym <= (p.get("to") or "9999-12")), None) if (cfg or {}).get("enabled") else None


def dca_months(today):
    for k in (0, 1):
        y, m = divmod(today.year * 12 + today.month - 1 + k, 12)
        yield dca_dates(y, m + 1)


def dca_lines(cfg, last, today):
    """Reminders on the morning itself: Saturday (move the money), Sunday (buying is tomorrow), Monday (buy). A missed run is caught by the next one."""
    for sat, mon in dca_months(today):
        p, sun = dca_plan(cfg, sat), mon - datetime.timedelta(days=1)
        if not p or not last or not any(last < d <= today for d in (sat, sun, mon)):
            continue
        buy, steps = ", ".join(p.get("buy") or []), []
        if today == sat:
            title, on = "วันนี้ย้ายเงิน DCA", sat
            steps.append(f"แล้วซื้อวันจันทร์ {thai_date(mon)}: {buy}")
            short = f"{title} แล้วซื้อวันจันทร์"
        else:
            title, on = ("พรุ่งนี้วัน DCA" if today == sun else "วันนี้วัน DCA" if today == mon else "เลยวัน DCA แล้ว"), mon
            steps.append(f"ซื้อ: {buy}")
            short = f"{title}: {buy}"
            if today == sun:
                steps.append("ถ้ายังไม่ได้ย้ายเงิน ย้ายวันนี้")
            elif today == mon:
                steps.append("ส่งคำสั่งซื้อให้ทันเวลาปิดรับของแต่ละกอง (ดูในแอปที่ใช้ซื้อ)")
                steps.append("ถ้าวันนี้เป็นวันหยุดกองทุน ให้ซื้อวันทำการถัดไป")
            else:
                steps.append("ถ้ายังไม่ได้ซื้อ ซื้อวันทำการถัดไปได้")
        steps += [p["note"]] if p.get("note") else []
        return [f"• <b>{title}</b> · {'เสาร์' if on == sat else 'จันทร์'} {thai_date(on)}"] + [f"   – {esc(s)}" for s in steps], [short]
    return [], []


def news_lines(before, after, cfg):
    known = {x.get("id") for x in before.get("items") or []}
    fresh = [x for x in after.get("items") or [] if x.get("id") not in known]
    rank = {"PORTFOLIO": 0, "RELATED": 1}
    near = sorted((x for x in fresh if x.get("relevance") in rank or x.get("category") != "SEC_DATA"), key=lambda x: rank.get(x.get("relevance"), 2))
    top = near[:int(cfg.get("max_news", 6))]
    lines = []
    for x in top:
        title = link(x["url"], x.get("title")) if str(x.get("url") or "").startswith("https://") else esc(x.get("title"))
        tag = "[ในพอร์ต] " if x.get("relevance") == "PORTFOLIO" else ""
        lines.append(f"• {tag}{title}" + (f"\n   {esc(plain(x['summary']))}" if x.get("summary") else ""))
    shown = {x.get("id") for x in top}
    rest = Counter(NEWS_KIND.get(x.get("type"), "อื่น ๆ") for x in fresh if x.get("id") not in shown)
    if rest:
        lines.append("• กองอื่นในตลาด: " + " · ".join(f"{esc(k)} {n}" for k, n in rest.most_common()))
    return lines, [str(x.get("title") or "") for x in fresh if x.get("relevance") == "PORTFOLIO"]


def next_task(items, today, dca=None):
    """The nearest dated thing still ahead, e.g. "นัดถัดไป ย้ายเงิน DCA 2 ม.ค. 2570"."""
    ahead = [(d, "") for d in (to_date(x.get("due")) for x in items or []) if d and d > today]
    for sat, mon in dca_months(today):
        if dca_plan(dca, sat):
            ahead += [(d, what) for d, what in ((sat, "ย้ายเงิน DCA "), (mon, "DCA ")) if d > today]
    if not ahead:
        return ""
    d, what = min(ahead)
    return f"นัดถัดไป {what}{thai_date(d, True)}"


def section(title, lines, note="", none=""):
    """v4.10.2: every heading is always there, so an empty one reads as "checked, nothing today" and not as missing."""
    return [f"<b>{title}</b>{note}"] + lines if lines else [f"<b>{title}</b>: วันนี้ไม่มี{none}"]


def fit(head, blocks, foot):
    """Join the blocks; when too long, drop whole lines from the last block up so no tag is ever cut in half."""
    blocks = [list(b) for b in blocks if b]
    cut = False
    while True:
        text = "\n\n".join([head] + ["\n".join(b) for b in blocks] + (["ข้อความยาวเกิน ดูที่เหลือในเว็บ"] if cut else []) + [foot])
        if len(text) <= MAX_CHARS or not blocks:
            return text
        cut = True
        blocks[-1].pop()
        if len(blocks[-1]) <= 1:
            blocks.pop()


def fund_role(f, labels):
    return labels.get(f.get("code")) or CATEGORY.get(f.get("category")) or ""


def picture_rows(new, week, cache, labels, today):
    """Bars for the picture: the move over the week when there is a week-old file, else since the end of last month."""
    last_month = today.replace(day=1) - datetime.timedelta(days=1)
    rows = []
    for f in (x for x in new.values() if x.get("in_portfolio")):
        if week:
            base = (week.get(f.get("uid")) or {}).get("nav")
        else:
            classes = ((cache.get("projects") or {}).get(f.get("proj_id")) or {}).get("classes") or {}
            name = str(f.get("sec_fund_class_name") or "main").upper()      # the cache writes class names in capitals
            months = next((v for k, v in classes.items() if k.upper() == name), None) or {}
            base = months.get(f"{last_month:%Y-%m}")
        pct = (f["nav"] / base - 1) * 100 if f.get("nav") and base else None
        rows.append({"code": f["code"], "role": fund_role(f, labels), "date": thai_date(f.get("nav_date")), "pct": pct})
    return rows, "ราคาเทียบสัปดาห์ก่อน" if week else f"ราคาตั้งแต่สิ้นเดือน {MONTHS[last_month.month - 1]}"


def build_summary(before_dir, after_dir, cfg, roadmap, test=False, dca=None, week=None):
    """Return (text, important, has_news)."""
    r = build_report(before_dir, after_dir, cfg, roadmap, test, dca, week)
    return r["text"], r["important"], r["has_news"]


def build_report(before_dir, after_dir, cfg, roadmap, test=False, dca=None, week=None, labels=None):
    b, a = Path(before_dir), Path(after_dir)
    ub, ua = load(b / "universe.json", {}), load(a / "universe.json", {})
    old = {f.get("uid"): f for f in ub.get("funds") or []}
    new = {f.get("uid"): f for f in ua.get("funds") or []}
    today = to_date(ua.get("last_sync")) or datetime.datetime.now(ICT).date()
    week = {f.get("uid"): f for f in (week or {}).get("funds") or []}
    items, last = (roadmap or {}).get("items"), to_date(ub.get("last_sync"))
    nav, moved = portfolio_lines(week or old, new, cfg, today)
    mine, passed, mine_short = result_changes(old, new, cfg)
    (tasks, task_short), (dca_text, dca_short) = roadmap_lines(items, last, today), dca_lines(dca, last, today)
    tasks, upcoming = dca_text + tasks, next_task(items, today, dca)
    nb, na = load(b / "structural_news.json", {}), load(a / "structural_news.json", {})
    if test:        # show the latest day's news again, so the test message looks like a real one
        last_day = max((x.get("date") or "" for x in na.get("items") or []), default="")
        nb = {"items": [x for x in na.get("items") or [] if (x.get("date") or "") != last_day]}
    news, mine_news = news_lines(nb, na, cfg)
    head = (f"<b>{'ทดสอบ Telegram สำเร็จ' if test else 'กองทุนของฉัน'}</b> · ข้อมูลรอบ {thai_date(today, True)}")
    if not moved and not test:
        head += "\nยังไม่มีราคาใหม่ของกองในพอร์ต"
    held = (ua.get("stats") or {}).get("held_back") or 0
    if held >= 20:
        head += f"\nก.ล.ต. ส่งข้อมูลมาไม่ครบ {held} กอง ใช้ราคาล่าสุดที่มีไปก่อน"
    passed_line = [" · ".join(passed[:5]) + (f" และอีก {len(passed) - 5} กอง" if len(passed) > 5 else "")] if passed else []
    text = fit(head, [section("ถึงเวลาทำ", tasks, none=f" ({upcoming})" if upcoming else ""),
                      section("ผลประเมินกองในพอร์ตเปลี่ยน", mine), section("ราคาต่อหน่วย", nav, note=" (เทียบสัปดาห์ก่อน)" if week else ""),
                      section("ข่าวและการเปลี่ยนแปลงของกอง", news),
                      section("กองอื่นที่เพิ่งผ่านเกณฑ์", passed_line, note=" (ไม่ใช่คำแนะนำให้ซื้อ)")], link(cfg["web_url"], "เปิดเว็บ"))
    rows, period = picture_rows(new, week, load(a / "nav_monthly_cache.json", {}), labels or {}, today)
    return {"text": text, "important": bool(tasks or mine or mine_news), "has_news": bool(news or passed), "sunday": today.weekday() == calendar.SUNDAY,
            "picture": {"date": thai_date(today, True), "things": dca_short + task_short + mine_short + mine_news, "next": upcoming, "period": period,
                        "art": "dca" if dca_short and not mine and not mine_news else None,
                        "rows": rows, "changed": len(mine), "news": len(mine_news), "passed": len(passed)}}


def quiet_hours(now):
    """22:00-06:00: GitHub can start a run hours late, and nobody wants a sound at 3 am."""
    return now.hour >= 22 or now.hour < 6


def build_failure(log_text, run_url, retry_at=""):
    reason = next((msg for pat, msg in FAIL_HINTS if re.search(pat, log_text, re.I)), "ยังไม่ทราบสาเหตุ ให้เปิดบันทึกด้านล่างดู")
    return ("<b>บอทอัปเดตข้อมูลไม่สำเร็จ</b>\n" + esc(reason) + "\n\nเว็บยังใช้ข้อมูลรอบก่อนได้ตามปกติ"
            + (f"\nบอทจะลองใหม่เองประมาณ {esc(retry_at)} น." if retry_at else "")
            + (f"\n{link(run_url, 'ดูบันทึกการรัน')}" if run_url else ""))


def visible_len(text):
    """Length as Telegram counts it: without the tags, in UTF-16 units."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2


def send(text, token, chat_id, silent=False, **kw):
    body = json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_notification": bool(silent),
                       "link_preview_options": {"is_disabled": True}}).encode("utf-8")
    _post("sendMessage", body, "application/json", token, chat_id, **kw)


def send_photo(path, caption, token, chat_id, silent=False, **kw):
    mark = uuid.uuid4().hex
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML", "disable_notification": "true" if silent else "false"}
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8") for k, v in fields.items() if v)
    body += (f'--{mark}\r\nContent-Disposition: form-data; name="photo"; filename="summary.png"\r\nContent-Type: image/png\r\n\r\n').encode()
    body += Path(path).read_bytes() + f"\r\n--{mark}--\r\n".encode()
    _post("sendPhoto", body, f"multipart/form-data; boundary={mark}", token, chat_id, **kw)


def deliver(text, picture, token, chat_id, silent=False):
    """Picture and text as one message when the text fits under it, else picture (no sound) then text. The text always goes out."""
    if picture:
        whole = visible_len(text) <= MAX_CAPTION
        try:
            send_photo(picture, text if whole else "", token, chat_id, silent=silent or not whole)
            if whole:
                return
        except RuntimeError as e:
            print(f"::warning::ส่งรูปไม่สำเร็จ ส่งเฉพาะข้อความแทน: {e}")
    send(text, token, chat_id, silent=silent)


def draw(picture, out):
    """Path of the PNG, or None: a missing picture must never stop the text."""
    try:
        import telegram_image
        return telegram_image.render(telegram_image.page(picture), out)
    except Exception as e:
        print(f"::warning::สร้างรูปไม่สำเร็จ ส่งเฉพาะข้อความแทน: {type(e).__name__}: {str(e)[:200]}")
        return None


def _post(method, body, ctype, token, chat_id, base="https://api.telegram.org", tries=4, sleep=time.sleep):
    """POST to the Bot API. Raises RuntimeError with a message that never contains the token."""
    err = "unknown"
    for i in range(tries):
        wait = 2 ** (i + 1)
        try:
            req = urllib.request.Request(f"{base}/bot{token}/{method}", data=body, headers={"Content-Type": ctype})
            with urllib.request.urlopen(req, timeout=40) as r:
                if json.loads(r.read().decode("utf-8")).get("ok"):
                    return
                err = "Telegram ตอบว่าไม่สำเร็จ"
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read().decode("utf-8"))
            except ValueError:
                d = {}
            err = f"HTTP {e.code} {d.get('description', '')}"
            if e.code == 429:
                wait = min(60, int((d.get("parameters") or {}).get("retry_after") or wait))
            elif e.code < 500:
                hint = {401: "token ผิด", 404: "token ผิด", 403: "ยังไม่ได้กด Start ที่บอท หรือบล็อกบอทไว้",
                        400: "chat id ผิด หรือยังไม่ได้กด Start ที่บอท"}.get(e.code, "")
                err += f" ({hint})" if hint else ""
                break
        except Exception as e:      # the message of some errors holds the URL, and so the token: keep the type only
            err = f"network: {type(e).__name__}"
        if i < tries - 1:
            sleep(wait)
    for secret in (token, str(chat_id)):
        err = err.replace(secret, "***")
    raise RuntimeError(err)


def main(argv=None):
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--before")
    g.add_argument("--failed")
    g.add_argument("--test", action="store_true")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--week", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--picture-out", default="", help="with --dry-run: also draw the picture here")
    args = ap.parse_args(argv)
    cfg = {"send_when": "every_run", "image_when": "sunday_and_important", "max_news": 6, "web_url": "https://ponghut-ina.github.io/thai-fund-12gate/",
           **load(ROOT / "config" / "telegram.json", {})}
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not args.dry_run and not (token and chat):
        print("::notice::ยังไม่ได้ตั้ง TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID ใน GitHub Secrets — ข้ามการส่ง Telegram")
        return 1 if args.test else 0

    if not args.dry_run:
        # v4.10.1: a secret pasted with extra words or a line break still works; anything else is explained, not crashed on
        t, c = TOKEN_RE.search(token), CHAT_RE.search(chat)
        bad = [k for k, m in (("TELEGRAM_BOT_TOKEN", t), ("TELEGRAM_CHAT_ID", c)) if not m]
        if bad:
            print(f"::warning::ค่าใน GitHub Secret {' และ '.join(bad)} ไม่ถูกรูปแบบ — token ต้องเป็น ตัวเลข:ตัวอักษรยาว ๆ จาก BotFather และ chat id ต้องเป็นตัวเลข")
            return 1
        token, chat = t.group(), c.group()

    silent, picture = False, None
    if args.failed is not None:
        try:
            log = Path(args.failed).read_text(encoding="utf-8", errors="replace")
        except OSError:
            log = ""
        retry_at = os.environ.get("RETRY_AT", "")
        text, silent = build_failure(log, os.environ.get("RUN_URL", ""), retry_at), bool(retry_at)
    else:
        labels = {x.get("code"): x.get("label_th") for x in load(ROOT / "config" / "portfolio.json", {}).get("tracked_core_funds") or []}
        r = build_report(args.data_dir if args.test else args.before, args.data_dir, cfg, load(ROOT / "config" / "roadmap.json", {}), test=args.test,
                         dca=load(ROOT / "config" / "dca.json", {}), week=load(args.week, {}) if args.week else None, labels=labels)
        text, important, has_news = r["text"], r["important"], r["has_news"]
        when = cfg.get("image_when")
        if args.test or when == "always" or (when == "sunday_and_important" and (important or r["sunday"])):
            picture = r["picture"]
        if not args.test:
            if cfg.get("send_when") == "news_only" and not (important or has_news):
                print("[OK] ไม่มีเรื่องใหม่ — ไม่ส่ง Telegram (send_when=news_only)")
                return 0
            silent = not important
    if not args.test and quiet_hours(datetime.datetime.now(ICT)):
        silent = True
    if args.dry_run:
        print(text + f"\n--- {len(text)} chars, visible={visible_len(text)}, silent={silent}, picture={bool(picture)}")
        if args.picture_out and picture:
            print(draw(picture, args.picture_out))
        return 0
    try:
        with tempfile.TemporaryDirectory() as tmp:
            deliver(text, draw(picture, Path(tmp) / "summary.png") if picture else None, token, chat, silent=silent)
    except RuntimeError as e:
        print(f"::warning::ส่ง Telegram ไม่สำเร็จ: {e}")
        return 1
    print("[OK] ส่ง Telegram แล้ว")
    return 0


if __name__ == "__main__":
    sys.exit(main())
