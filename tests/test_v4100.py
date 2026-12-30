"""v4.10.0: Telegram summary after each sync."""
import datetime
import http.server
import json
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import notify_telegram as n  # noqa: E402

CFG = {"web_url": "https://example.test/", "max_news": 2}
TOKEN = "123456:SECRET-token"


def _fund(code, **kw):
    return {"uid": code, "code": code, "nav": 10.0, "nav_date": "2026-12-25", "verdict": "CAUTION", "quality_score": 60.0,
            "in_portfolio": False, **kw}


def _dirs(tmp_path, old, new, news_old=(), news_new=(), d0="2026-12-25", d1="2026-12-28"):
    for name, funds, news, day in (("b", old, news_old, d0), ("a", new, news_new, d1)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "universe.json").write_text(json.dumps({"last_sync": f"{day} 21:00 ICT", "funds": funds}), encoding="utf-8")
        (tmp_path / name / "structural_news.json").write_text(json.dumps({"items": list(news)}), encoding="utf-8")
    return tmp_path / "b", tmp_path / "a"


def test_quiet_day_is_silent_and_shows_prices(tmp_path):
    b, a = _dirs(tmp_path, [_fund("MY-A", in_portfolio=True)], [_fund("MY-A", in_portfolio=True, nav=10.1, nav_date="2026-12-28")])
    text, important, news = n.build_summary(b, a, CFG, {})
    assert "10.1000 (+1.00%) · 28 ธ.ค." in text and not important and not news


def test_tiny_move_is_not_minus_zero(tmp_path):
    b, a = _dirs(tmp_path, [_fund("MY-A", in_portfolio=True, nav=20.7158)], [_fund("MY-A", in_portfolio=True, nav=20.7157, nav_date="2026-12-28")])
    assert "-0.00" not in n.build_summary(b, a, CFG, {})[0]


def test_portfolio_change_makes_a_sound(tmp_path):
    b, a = _dirs(tmp_path, [_fund("MY-A", in_portfolio=True, verdict="PASS", quality_score=71.0), _fund("B<&>")],
                 [_fund("MY-A", in_portfolio=True), _fund("B<&>", verdict="PASS", quality_score=72.0)])
    text, important, _ = n.build_summary(b, a, CFG, {})
    assert important and "ผ่านเกณฑ์ → <b>มีจุดต้องดู</b> (คะแนน 71 → 60)" in text
    assert "B&lt;&amp;&gt;" in text and "ไม่ใช่คำแนะนำให้ซื้อ" in text


def test_only_new_news_portfolio_first_rest_counted(tmp_path):
    mk = lambda i, rel, t="FEE_UP": {"id": f"n{i}", "type": t, "relevance": rel, "category": "SEC_DATA", "title": f"T{i}", "summary": "จดทะเบียน 2026-12-23 · หมวด GLOBAL_US_INDEX (OTHER)", "url": "https://x.test/"}
    f = [_fund("MY-A", in_portfolio=True)]
    b, a = _dirs(tmp_path, f, f, [mk(0, "PORTFOLIO")], [mk(0, "PORTFOLIO"), mk(1, "RELATED"), mk(2, "PORTFOLIO"), mk(3, "RELATED"), mk(4, "RADAR", "AUM_FLOOR")])
    text, important, news = n.build_summary(b, a, CFG, {})
    assert important and news and "T0" not in text and "T3" not in text
    assert text.index("T2") < text.index("T1") and "ค่าธรรมเนียมขึ้น 1" in text and "ขนาดกองต่ำกว่า 50 ลบ. 1" in text
    assert "23 ธ.ค. 2569 · หมวด หุ้นโลก/สหรัฐ" in text and "GLOBAL_US" not in text


def test_roadmap_is_told_once_per_mark_even_when_a_run_was_missed():
    items = [{"title": "X", "due": "2027-03-22", "steps": ["s"]}]
    day = datetime.date.fromisoformat
    hits, last = [], day("2027-03-01")
    for d in ("2027-03-12", "2027-03-14", "2027-03-16", "2027-03-19", "2027-03-21", "2027-03-22", "2027-03-23"):
        if n.roadmap_lines(items, last, day(d))[0]:
            hits.append(d)
        last = day(d)
    assert hits == ["2027-03-16", "2027-03-21", "2027-03-22"]
    assert "เลยกำหนด 2 วัน" in n.roadmap_lines(items, day("2027-03-21"), day("2027-03-24"))[0][0]


def test_long_message_is_cut_between_lines():
    text = n.fit("H", [["<b>A</b>", "x"], ["<b>N</b>"] + [f"• <b>{'y' * 90}</b>"] * 80], "F")
    assert len(text) <= n.MAX_CHARS and text.count("<b>") == text.count("</b>") and "ดูที่เหลือในเว็บ" in text


def test_failure_reason_and_link():
    t = n.build_failure("[ERROR] SEC API ล้มเหลว: Fund profiles endpoint returned 0 rows", "https://x.test/1")
    assert "รายชื่อกองกลับมาว่างเปล่า" in t and "https://x.test/1" in t
    assert "ยังไม่ทราบสาเหตุ" in n.build_failure("", "")


class _Tg(http.server.BaseHTTPRequestHandler):
    replies, seen = [], []

    def do_POST(self):
        self.seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        code, body = self.replies.pop(0)
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *a):
        pass


def _send(replies):
    _Tg.replies, _Tg.seen, waits = list(replies), [], []
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Tg)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        n.send("hi", TOKEN, "42", silent=True, base=f"http://127.0.0.1:{srv.server_port}", sleep=waits.append)
        return None, waits
    except RuntimeError as e:
        return str(e), waits
    finally:
        srv.shutdown()


def test_send_waits_as_told_then_succeeds():
    err, waits = _send([(429, {"ok": False, "parameters": {"retry_after": 7}}), (200, {"ok": True})])
    assert err is None and waits == [7]
    path, body = _Tg.seen[-1]
    assert path == f"/bot{TOKEN}/sendMessage" and body["parse_mode"] == "HTML" and body["disable_notification"] is True


def test_wrong_chat_stops_at_once_and_never_shows_the_token():
    err, waits = _send([(400, {"ok": False, "description": f"Bad Request: chat not found {TOKEN}"})])
    assert "chat id ผิด" in err and TOKEN not in err and not waits


def test_without_secrets_it_is_skipped(monkeypatch, capsys):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(k, raising=False)
    assert n.main(["--before", "nowhere"]) == 0 and "ข้ามการส่ง" in capsys.readouterr().out
    assert n.main(["--test"]) == 1


def test_real_data_renders_within_the_limit():
    text, _, _ = n.build_summary(ROOT / "data", ROOT / "data", {**CFG, "max_news": 6}, {}, test=True)
    assert len(text) <= n.MAX_CHARS and re.search(r"ทดสอบ Telegram สำเร็จ", text)


def test_workflow_and_config_hold_no_secret():
    w = (ROOT / ".github" / "workflows" / "auto_radar.yml").read_text(encoding="utf-8")
    assert w.index("data_before\"\n") < w.index("discover_and_sync.py") < w.index("Commit & push data") < w.index("--before") < w.index("--failed")
    assert "set -euo pipefail" in w and "tee \"$RUNNER_TEMP/sync.log\"" in w
    for f in ("config/telegram.json", "README.md", ".github/workflows/auto_radar.yml", ".github/workflows/telegram_test.yml"):
        assert not re.search(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}", (ROOT / f).read_text(encoding="utf-8")), f


GOOD = "1234567890:" + "A" * 35


def _main(monkeypatch, token, chat):
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", chat)
    monkeypatch.setattr(n, "deliver", lambda text, pic, t, c, silent=False: sent.append((t, c)))
    monkeypatch.setattr(n, "draw", lambda p, out: None)
    return n.main(["--test"]), sent


def test_secret_pasted_with_extra_words_still_works(monkeypatch):
    assert _main(monkeypatch, f"Use this token: {GOOD}\n", "CHAT ID = 987654321") == (0, [(GOOD, "987654321")])
    assert _main(monkeypatch, GOOD, "-1001234567890")[1] == [(GOOD, "-1001234567890")]


def test_wrong_secret_is_named_but_not_shown(monkeypatch, capsys):
    code, sent = _main(monkeypatch, "my fund bot", "987654321")
    out = capsys.readouterr().out
    assert code == 1 and not sent and "TELEGRAM_BOT_TOKEN" in out and "TELEGRAM_CHAT_ID" not in out and "my fund bot" not in out
    assert _main(monkeypatch, GOOD, GOOD)[0] == 1      # token pasted into the chat id box


def test_unexpected_error_never_shows_the_token():
    try:
        n.send("hi", "12 34:bad token", "42", base="http://127.0.0.1:1", tries=1)
    except RuntimeError as e:
        assert "bad token" not in str(e)
    else:
        raise AssertionError("must raise")


HEADINGS = ["ถึงเวลาทำ", "ผลประเมินกองในพอร์ตเปลี่ยน", "ราคาต่อหน่วย", "ข่าวและการเปลี่ยนแปลงของกอง", "กองอื่นที่เพิ่งผ่านเกณฑ์"]


def test_every_heading_is_always_there(tmp_path):
    f = [_fund("MY-A", in_portfolio=True)]
    b, a = _dirs(tmp_path, f, f)
    text, important, news = n.build_summary(b, a, CFG, {"items": [{"title": "X", "due": "2027-04-19"}, {"title": "Y", "due": "2027-03-22"}, {"title": "old", "due": "2026-01-01"}]})
    at = [text.index(f"<b>{h}</b>") for h in HEADINGS]
    assert at == sorted(at) and text.count("วันนี้ไม่มี") == 4 and "นัดถัดไป 22 มี.ค. 2570" in text
    assert not important and not news            # an empty heading must not make a sound or count as news


def test_heading_with_news_does_not_say_none(tmp_path):
    b, a = _dirs(tmp_path, [_fund("MY-A", in_portfolio=True), _fund("B")], [_fund("MY-A", in_portfolio=True), _fund("B", verdict="PASS", quality_score=72.0)])
    text = n.build_summary(b, a, CFG, {})[0]
    assert text.count("วันนี้ไม่มี") == 3 and "กองอื่นที่เพิ่งผ่านเกณฑ์</b> (ไม่ใช่คำแนะนำให้ซื้อ)" in text
