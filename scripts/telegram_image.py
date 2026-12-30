"""
v4.11.0: draw the one-page picture that goes with the Telegram summary (same folders and colours as the web page).

page(report) -> HTML; render(html, out) -> PNG through the Chrome that GitHub's runner already has.
Fonts come from assets/fonts, so nothing is downloaded. The picture holds public fund data only, never baht amounts.
"""
import html
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = (("Bai Jamjuree", "bai-jamjuree", (700,)), ("IBM Plex Sans Thai", "ibm-plex-sans-thai", (400, 600, 700)))
RANGES = {"thai": "U+02D7,U+0303,U+0331,U+0E01-0E5B,U+200C-200D,U+25CC", "latin": "U+0000-00FF,U+2000-200B,U+2010-206F,U+20AC,U+2212"}
esc = lambda s: html.escape(str(s), quote=True)

# a fund code such as TLWORLD-X must not be split at its hyphen
keep = lambda s: esc(s).replace("-", "&#8288;-&#8288;")

CSS = """
*{margin:0;box-sizing:border-box}
body{width:1080px;background:#F5F2ED;font-family:'IBM Plex Sans Thai',sans-serif;color:#262327;padding:40px 48px 44px}
h1{font:700 62px/1.3 'Bai Jamjuree',sans-serif;color:#3B1A3F}.dt{color:#453C48;font-size:36px;line-height:1.5}
.hero{position:relative;margin-top:92px;min-height:290px;padding-right:470px!important;background:var(--t);border-top:12px solid var(--h);border-radius:0 20px 0 0;padding:14px 40px 52px}
.hero:before{content:'วันนี้';position:absolute;top:-62px;left:0;height:56px;padding:4px 36px 0;border-radius:18px 18px 0 0;background:var(--h);color:#fff;font-size:36px;font-weight:600;line-height:1.4}
.hero b{display:block;color:var(--h);font:700 60px/1.35 'Bai Jamjuree',sans-serif}.hero span{display:block;font-size:38px;line-height:1.5;text-wrap:balance}
.art{position:absolute;right:30px;bottom:34px;width:440px;height:auto}
.sheet{position:relative;margin-top:-20px;background:#fff;border-radius:20px 20px 6px 6px;padding:34px 40px 14px;box-shadow:0 5px 0 #CFC5CB}
.sheet h2{font:700 42px/1.35 'Bai Jamjuree',sans-serif}.sheet p{font-size:34px;color:#453C48;margin-bottom:8px}
.r{display:grid;grid-template-columns:420px 1fr 170px;column-gap:20px;align-items:center;padding:14px 0;border-top:2px solid #D9CFDB}
.nm b{display:block;font-size:39px;line-height:1.3;font-weight:700;overflow-wrap:anywhere}.nm span{display:block;font-size:33px;line-height:1.4;color:#453C48}
.bar{position:relative;height:36px}.bar s{position:absolute;left:50%;top:-10px;bottom:-10px;width:2px;background:#8F8592}.bar i{position:absolute;top:0;bottom:0}
.up{left:50%;background:#1F5A96;border-radius:0 6px 6px 0}.dn{right:50%;background:#D0672F;border-radius:6px 0 0 6px}
.pc{font-size:42px;font-weight:700;text-align:right;font-variant-numeric:tabular-nums}
.ft{display:grid;grid-template-columns:repeat(3,1fr);gap:18px;margin-top:52px}
.f{position:relative;background:#fff;border-top:8px solid var(--c);border-radius:0 12px 6px 6px;padding:14px 22px 20px;box-shadow:0 5px 0 #CFC5CB}
.f:before{content:'';position:absolute;left:0;top:-28px;width:110px;height:22px;border-radius:12px 12px 0 0;background:var(--c)}
.f span{display:block;font-size:33px;line-height:1.4;color:#453C48}.f b{font-size:38px;line-height:1.4}
"""


def font_css():
    out = []
    for family, slug, weights in FONTS:
        for w in weights:
            for subset, rng in RANGES.items():
                p = ROOT / "assets" / "fonts" / f"{slug}-{subset}-{w}-normal.woff2"
                out.append(f"@font-face{{font-family:'{family}';font-weight:{w};src:url('{p.as_uri()}') format('woff2');unicode-range:{rng}}}")
    return "".join(out)


def art(name):
    """The drawing from assets/art, placed inside the page. No drawing is not a reason to have no picture."""
    try:
        return (ROOT / "assets" / "art" / f"{name}.svg").read_text(encoding="utf-8").replace("<svg ", "<svg class=art ", 1)
    except OSError:
        return ""


def page(r):
    """r: date, things [str], next, period, rows [{code, role, date, pct}], changed, news, passed (counts), art (optional)."""
    things = r["things"]
    drawing = art(r.get("art") or ("alert" if things else "quiet"))
    top = max([abs(x["pct"]) for x in r["rows"] if x["pct"] is not None] + [0.1])
    rows = ""
    for x in r["rows"]:
        v = x["pct"]
        shown = None if v is None else round(v, 1) + 0.0
        if shown:
            bar = f"<i class='{'up' if v > 0 else 'dn'}' style='width:{max(abs(v) / top * 50, 1):.1f}%'></i>"
        else:
            bar = ""
        text = "–" if shown is None else f"{shown:+.1f}%" if shown else "0.0%"
        rows += (f"<div class=r><div class=nm><b>{esc(x['code'])}</b><span>{esc(x['role'])}</span><span>ราคาวันที่ {esc(x['date'])}</span></div>"
                 f"<div class=bar><s></s>{bar}</div><div class=pc>{text}</div></div>")
    if things:
        lines = "".join(f"<span>{keep(t)}</span>" for t in things[:3]) + (f"<span>และอีก {len(things) - 3} เรื่อง</span>" if len(things) > 3 else "")
        hero = f"<b>มี {len(things)} เรื่องให้ดู</b>{lines}"
    else:
        hero = "<b>ไม่มีอะไรต้องทำ</b>" + (f"<span>{esc(r['next'])}</span>" if r.get("next") else "")
    foot = "".join(f"<div class=f style='--c:{c}'><span>{t}</span><b>{esc(v)}</b></div>" for t, v, c in (
        ("ผลประเมิน", f"เปลี่ยน {r['changed']} กอง" if r["changed"] else "ไม่เปลี่ยน", "#B34A1C" if r["changed"] else "#22694A"),
        ("ข่าวในพอร์ต", f"{r['news']} เรื่อง" if r["news"] else "วันนี้ไม่มี", "#3F7FC4"),
        ("เพิ่งผ่านเกณฑ์", f"{r['passed']} กอง" if r["passed"] else "วันนี้ไม่มี", "#8C3F6B")))
    return (f"<!DOCTYPE html><html lang=th><meta charset=utf-8><style>{font_css()}{CSS}</style><body style='{'--h:#B34A1C;--t:#F3DDD1' if things else '--h:#22694A;--t:#DCE7DF'}'>"
            f"<h1>กองทุนของฉัน</h1><div class=dt>ข้อมูลรอบ {esc(r['date'])}</div><div class=hero>{hero}{drawing}</div>"
            f"<div class=sheet><h2>{esc(r['period'])}</h2><p>ขวา = ขึ้น · ซ้าย = ลง</p>{rows}</div><div class=ft>{foot}</div></body></html>")


def render(doc, out):
    from playwright.sync_api import sync_playwright      # only needed on days that send a picture
    src = Path(out).with_suffix(".html")
    src.write_text(doc, encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", args=["--allow-file-access-from-files"], timeout=60000)
        try:
            g = b.new_page(viewport={"width": 1080, "height": 900})
            g.goto(src.as_uri())
            if not g.evaluate("document.fonts.ready.then(() => document.fonts.check(\"700 40px 'Bai Jamjuree'\", 'กอง') && document.fonts.check(\"400 40px 'IBM Plex Sans Thai'\", 'กอง'))"):
                raise RuntimeError("fonts not loaded")
            g.locator("body").screenshot(path=str(out))
        finally:
            b.close()
    return Path(out)
