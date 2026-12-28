"""v4.9.2: a daily run after portfolio.json changes must not become a full-market sweep when the funds are already on file."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import discover_and_sync as d  # noqa: E402

FUNDS = [
    {"code": "AAA-X", "proj_id": "M1_2569", "sec_fund_class_name": "main", "pinned_as": None, "in_portfolio": False},
    {"code": "OLD-A", "proj_id": "M2_2560", "sec_fund_class_name": "OLD-A", "pinned_as": "OLD-A", "in_portfolio": True},
]


def _pins(*codes):
    return d.Pins({"tracked_core_funds": [{"code": c} for c in codes]}, d.Overrides({}))


def test_new_portfolio_fund_already_on_file_is_found():
    assert d.pinned_in(FUNDS, _pins("AAA-X")) == {"AAA-X"}


def test_fund_without_a_record_is_still_missing():
    assert d.pinned_in(FUNDS, _pins("AAA-X", "ZZZ")) == {"AAA-X"}


class _Sec(http.server.BaseHTTPRequestHandler):
    """The SEC API as it was on 2026-12-28: the fund list is empty, NAV per project may still answer."""
    paths = []

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        self.paths.append(u.path)
        body = json.dumps({"items": [], "next_cursor": ""}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _run(tmp_path, portfolio_codes):
    work = tmp_path / "repo"
    for sub in ("scripts", "config", "data"):
        shutil.copytree(ROOT / sub, work / sub, ignore=shutil.ignore_patterns("__pycache__"))
    # keep three funds so the run is quick; nobody is pinned yet, as right after portfolio.json changed
    uni_path = work / "data" / "universe.json"
    doc = json.loads(uni_path.read_text(encoding="utf-8"))
    doc["sync_mode"] = "daily"
    doc["funds"] = [dict(f, pinned_as=None, in_portfolio=False) for f in doc["funds"] if f.get("proj_id")][:3]
    codes = [f["code"] for f in doc["funds"]]
    uni_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    pf = work / "config" / "portfolio.json"
    p = json.loads(pf.read_text(encoding="utf-8"))
    p["tracked_core_funds"] = [{"code": c} for c in (portfolio_codes or codes[:2])]
    pf.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    _Sec.paths = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Sec)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {**os.environ, "SEC_API_KEY": "test", "SEC_API_BASE": f"http://127.0.0.1:{srv.server_port}",
           "PYTHONIOENCODING": "utf-8", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    env.pop("SEC_API_KEY_SECONDARY", None)
    before = uni_path.read_bytes()
    r = subprocess.run([sys.executable, "scripts/discover_and_sync.py", "--mode", "daily", "--delay", "0"],
                       cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    srv.shutdown()
    return r, list(_Sec.paths), before, uni_path


def test_daily_run_survives_an_empty_fund_list(tmp_path):
    r, paths, _, uni = _run(tmp_path, None)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not any(p.endswith("/profiles") for p in paths), "daily run must not ask for the full fund list"
    funds = json.loads(uni.read_text(encoding="utf-8"))["funds"]
    assert len(funds) == 3 and sum(bool(f.get("in_portfolio")) for f in funds) == 2


def test_unknown_fund_still_sweeps_and_stops_without_writing(tmp_path):
    r, paths, before, uni = _run(tmp_path, ["NOT-A-FUND-X"])
    assert r.returncode == 3
    assert any(p.endswith("/profiles") for p in paths)
    assert "NOT-A-FUND-X" in r.stdout
    assert uni.read_bytes() == before


class _Api:
    def __init__(self, with_nav):
        self.with_nav, self.calls = with_nav, []

    def paginate(self, path, params, max_pages=0):
        self.calls.append(params["proj_id"])
        ok = params["proj_id"] in self.with_nav
        return [{"proj_id": params["proj_id"], "fund_class_name": "main", "nav_date": "2026-12-28", "last_val": 10.5, "net_asset": 1e9}] if ok else []


def _refresh(with_nav, n=40):
    rules = json.loads((ROOT / "config" / "radar_rules.json").read_text(encoding="utf-8"))
    prev = [{"code": f"F{i}", "proj_id": f"M{i}", "sec_fund_class_name": "main", "nav": 10.0, "nav_date": "2026-12-25"} for i in range(n)]
    import datetime
    api = _Api(with_nav)
    return api, lambda: d.refresh_daily(api, rules, prev, datetime.date(2026, 12, 28))


def test_daily_stops_when_every_nav_is_empty():
    api, run = _refresh(set())
    try:
        run()
    except d.SecApiError as e:
        assert "NAV endpoint returned 0 rows" in str(e)
    else:
        raise AssertionError("must stop")
    assert len(set(api.calls)) == d.EMPTY_NAV_LIMIT


def test_some_funds_without_nav_is_normal():
    _, run = _refresh({"M3"} | {f"M{i}" for i in range(30, 40)})
    funds, stats = run()
    assert len(funds) == 40 and stats["nav_updated"] == 11
