"""v4.11.0: DCA reminder, weekly comparison, picture."""
import datetime
import http.server
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import pytest  # noqa: E402
import notify_telegram as n  # noqa: E402
import telegram_image as pic  # noqa: E402

D = datetime.date.fromisoformat
DCA = json.loads((ROOT / "config" / "dca.json").read_text(encoding="utf-8"))
CFG = {"web_url": "https://example.test/", "max_news": 6}


def test_first_saturday_then_monday():
    assert n.dca_dates(2027, 1) == (D("2027-01-02"), D("2027-01-04"))
    assert n.dca_dates(2027, 5) == (D("2027-05-01"), D("2027-05-03"))
    for m in range(1, 13):
        sat, mon = n.dca_dates(2027, m)
        assert sat.weekday() == 5 and sat.day <= 7 and mon.weekday() == 0


def _year(skip=()):
    """Run the bot every morning and collect the days that carry a DCA reminder."""
    hits, last, day = {}, D("2026-12-31"), D("2027-01-01")
    while day < D("2027-07-01"):
        if day not in skip:
            text, short = n.dca_lines(DCA, last, day)
            if text:
                hits[day] = (text, short)
            last = day
        day += datetime.timedelta(days=1)
    return hits


def test_three_reminders_a_month_on_the_morning_itself():
    hits = _year()
    assert [str(d) for d in hits][:4] == ["2027-01-02", "2027-01-03", "2027-01-04", "2027-02-06"] and len(hits) == 18
    sat, sun, mon = (hits[D(f"2027-01-0{i}")] for i in (2, 3, 4))
    assert "วันนี้ย้ายเงิน DCA" in sat[0][0] and "เสาร์ 2 ม.ค." in sat[0][0] and "จันทร์ 4 ม.ค.: TLWORLD-X, SCBGOLDE" in sat[0][1]
    assert sun[1] == ["พรุ่งนี้วัน DCA: TLWORLD-X, SCBGOLDE"] and "ย้ายวันนี้" in "".join(sun[0])
    assert mon[1] == ["วันนี้วัน DCA: TLWORLD-X, SCBGOLDE"] and "ให้ทันเวลาปิดรับ" in "".join(mon[0])
    assert "กันเงิน RMF ไว้ก่อน ยังไม่ต้องซื้อ" in "".join(mon[0]) and "กันเงิน RMF ไว้ก่อน ยังไม่ต้องซื้อ" not in "".join(hits[D("2027-04-05")][0])


def test_missed_run_is_caught_by_the_next_one():
    hits = _year(skip={D("2027-01-02")})
    assert "ถ้ายังไม่ได้ย้ายเงิน" in "".join(hits[D("2027-01-03")][0])
    hits = _year(skip={D("2027-01-03"), D("2027-01-04")})
    assert "เลยวัน DCA แล้ว" in hits[D("2027-01-05")][0][0] and "ถ้ายังไม่ได้ซื้อ" in "".join(hits[D("2027-01-05")][0])


def test_night_messages_make_no_sound():
    t = lambda h: n.quiet_hours(datetime.datetime(2027, 1, 1, h, 49, tzinfo=n.ICT))
    assert t(3) and t(22) and t(5) and not t(6) and not t(8) and not t(21)


def test_first_try_says_it_will_try_again():
    assert "ลองใหม่เองประมาณ 07:47 น." in n.build_failure("", "", "07:47") and "ลองใหม่เอง" not in n.build_failure("", "")


def test_switched_off_and_next_date():
    assert n.dca_lines({**DCA, "enabled": False}, D("2026-12-31"), D("2027-01-01")) == ([], []) and n.dca_lines({}, D("2026-12-31"), D("2027-01-01")) == ([], [])
    items = [{"due": "2027-03-22"}]
    assert n.next_task(items, D("2026-12-29"), DCA) == "นัดถัดไป ย้ายเงิน DCA 2 ม.ค. 2570"
    assert n.next_task(items, D("2027-01-02"), DCA) == "นัดถัดไป DCA 4 ม.ค. 2570"
    assert n.next_task(items, D("2027-03-21"), DCA) == "นัดถัดไป 22 มี.ค. 2570"


def test_dca_config_uses_tracked_funds_and_no_amounts():
    codes = {x["code"] for x in json.loads((ROOT / "config" / "portfolio.json").read_text(encoding="utf-8"))["tracked_core_funds"]}
    assert all(set(p["buy"]) <= codes and set(p) == {"from", "to", "buy", "note"} for p in DCA["plan"])
    assert "บาท" not in json.dumps(DCA["plan"], ensure_ascii=False)


def _fund(code, nav, date, **kw):
    return {"uid": code, "code": code, "proj_id": code, "sec_fund_class_name": code, "nav": nav, "nav_date": date, "verdict": "CAUTION",
            "quality_score": 60.0, "in_portfolio": True, "category": "GOLD_SATELLITE", **kw}


def _report(tmp_path, today, week=None, cache=None, **kw):
    for name, funds, day in (("b", [_fund("A(x)", 10.0, "2026-12-30")], "2027-01-01"), ("a", [_fund("A(x)", 10.2, "2026-12-31", **kw)], today)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "universe.json").write_text(json.dumps({"last_sync": day, "funds": funds}), encoding="utf-8")
    (tmp_path / "a" / "nav_monthly_cache.json").write_text(json.dumps(cache or {}), encoding="utf-8")
    return n.build_report(tmp_path / "b", tmp_path / "a", CFG, {}, dca=DCA, week=week)


def test_sunday_compares_with_last_week(tmp_path):
    r = _report(tmp_path, "2027-01-03", week={"funds": [_fund("A(x)", 9.9, "2026-12-24")]})
    assert r["sunday"] and "ราคาต่อหน่วย</b> (เทียบสัปดาห์ก่อน)" in r["text"] and "(+3.03%)" in r["text"]
    assert r["picture"]["period"] == "ราคาเทียบสัปดาห์ก่อน" and round(r["picture"]["rows"][0]["pct"], 2) == 3.03


def test_month_base_picks_the_right_share_class(tmp_path):
    cache = {"projects": {"A(x)": {"classes": {"A(E)": {"2026-12": 5.0}, "A(X)": {"2026-12": 10.0}}}}}      # the cache is in capitals
    r = _report(tmp_path, "2027-01-05", cache=cache)
    assert not r["sunday"] and round(r["picture"]["rows"][0]["pct"], 2) == 2.0 and "สิ้นเดือน ธ.ค." in r["picture"]["period"]


def test_unknown_class_shows_no_number_rather_than_another_class(tmp_path):
    r = _report(tmp_path, "2027-01-05", cache={"projects": {"A(x)": {"classes": {"A(E)": {"2026-12": 5.0}}}}})
    assert r["picture"]["rows"][0]["pct"] is None and "–" in pic.page(r["picture"])


def test_page_states():
    base = {"date": "3 ม.ค. 2570", "things": [], "next": "นัดถัดไป X", "period": "P", "rows": [{"code": "A<b>", "role": "r", "date": "d", "pct": -0.01}], "changed": 0, "news": 0, "passed": 0}
    quiet = pic.page(base)
    assert "ไม่มีอะไรต้องทำ" in quiet and "A&lt;b&gt;" in quiet and "-0.0%" not in quiet and quiet.count("วันนี้ไม่มี") == 2
    busy = pic.page({**base, "things": ["1", "2", "3", "4"], "changed": 1})
    assert "มี 4 เรื่องให้ดู" in busy and "และอีก 1 เรื่อง" in busy and "เปลี่ยน 1 กอง" in busy
    assert all((ROOT / "assets" / "fonts" / f"{s}-{sub}-{w}-normal.woff2").exists() for _, s, ws in pic.FONTS for w in ws for sub in pic.RANGES)


def test_picture_problem_never_stops_the_text(monkeypatch):
    sent = []
    monkeypatch.setattr(n, "send", lambda text, t, c, silent=False: sent.append(("text", silent)))

    def broken(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(pic, "render", broken)
    assert n.draw({"things": []}, "x.png") is None
    monkeypatch.setattr(n, "send_photo", broken)
    n.deliver("hi", "x.png", "t", "c")
    assert sent == [("text", False)]


def test_short_text_goes_under_the_picture_long_text_after_it(monkeypatch):
    log = []
    monkeypatch.setattr(n, "send", lambda text, t, c, silent=False: log.append(("text", silent)))
    monkeypatch.setattr(n, "send_photo", lambda p, cap, t, c, silent=False: log.append(("photo", bool(cap), silent)))
    n.deliver("<b>สั้น</b>", "x", "t", "c")
    n.deliver("ย" * 1500, "x", "t", "c")
    assert log == [("photo", True, False), ("photo", False, True), ("text", False)]      # one sound per message, not two
    assert n.visible_len('<a href="https://long.example/">A&amp;B</a>😀') == 5


def test_photo_upload_format(tmp_path):
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.update(path=self.path, type=self.headers["Content-Type"], body=self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (tmp_path / "p.png").write_bytes(b"\x89PNG\r\n\x00data")
    n.send_photo(tmp_path / "p.png", "คำอธิบาย", "123", "42", base=f"http://127.0.0.1:{srv.server_port}")
    srv.shutdown()
    import email
    m = email.message_from_bytes(b"Content-Type: " + got["type"].encode() + b"\r\n\r\n" + got["body"])
    parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in m.get_payload()}
    assert got["path"] == "/bot123/sendPhoto" and parts["photo"] == b"\x89PNG\r\n\x00data"
    assert parts["caption"].decode() == "คำอธิบาย" and parts["chat_id"] == b"42" and parts["parse_mode"] == b"HTML"


def test_art_exists_is_light_and_matches_the_day():
    import re
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    used = set(re.findall(r'src="\./assets/art/([a-z]+)\.webp"', html))
    assert used == {"start", "check", "pro", "find", "plan"} and "assets/art/" in html and ".svg\" width" not in html
    for name in used | {"quiet", "dca", "alert"}:
        raw = (ROOT / "assets" / "art" / f"{name}.webp").read_bytes()
        assert raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and raw[12:16] == b"VP8X" and raw[20] & 0x10   # has transparency
        assert len(raw) < (120_000 if name in {"start", "quiet", "dca", "alert"} else 40_000)
    for name in used:      # the size written in the page is the real one, so nothing jumps while loading
        raw = (ROOT / "assets" / "art" / f"{name}.webp").read_bytes()
        size = tuple(int.from_bytes(raw[i:i + 3], "little") + 1 for i in (24, 27))
        assert f'{name}.webp" width="{size[0]}" height="{size[1]}"' in html
    base = {"date": "x", "things": [], "next": "", "period": "P", "rows": [], "changed": 0, "news": 0, "passed": 0}
    assert "/quiet.webp'" in pic.page(base) and "/alert.webp'" in pic.page({**base, "things": ["1"]}) and "/dca.webp'" in pic.page({**base, "things": ["1"], "art": "dca"})
    assert pic.art("nothing") == ""


def test_dca_day_uses_the_dca_drawing(tmp_path):
    assert _report(tmp_path, "2027-01-03")["picture"]["art"] == "dca"


def test_morning_schedule_and_skip_rule():
    yaml = pytest.importorskip("yaml")
    w = yaml.safe_load((ROOT / ".github" / "workflows" / "auto_radar.yml").read_text(encoding="utf-8"))
    assert [c["cron"] for c in w[True]["schedule"]] == ["17 23 * * *", "47 0 * * *"]
    assert w["jobs"]["sync"]["needs"] == "check" and "needs.check.outputs.go" in w["jobs"]["sync"]["if"]
