#!/usr/bin/env python3
"""
Minimal stdlib-only client for SEC Thailand Open Data API v2 (https://api.sec.or.th).

- Auth header: Ocp-Apim-Subscription-Key
- Pagination: page_size (1-100) + next_cursor ("" = no more pages)
- Errors are raised, never swallowed silently:
    SecAuthError  -> 401/403 (wrong key / not subscribed)  -> caller should abort
    SecApiError   -> 5xx / network / 400 after retries     -> caller decides
  404/204 are treated as "no data" (returns None / []).
"""

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Windows/macOS: ถ้าติดตั้ง truststore ไว้ (pip install truststore) จะใช้ระบบตรวจใบรับรองของ OS แทน OpenSSL
# แก้ปัญหา "CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate" บน Windows
# (บน GitHub Actions ไม่ได้ติดตั้ง จึงไม่มีผล)
try:
    import truststore  # type: ignore
    truststore.inject_into_ssl()
except Exception:
    pass


class SecApiError(Exception):
    """Non-recoverable API failure (after retries)."""


class SecAuthError(SecApiError):
    """401/403: key invalid, expired, or product not subscribed."""


class SecApi:
    def __init__(self, api_key, base_url="https://api.sec.or.th", secondary_key=None,
                 delay_sec=0.35, max_retries=4, timeout=30, page_size=100, verbose=False):
        if not api_key:
            raise ValueError("api_key is required")
        self.keys = [k for k in (api_key, secondary_key) if k]
        self.key_idx = 0
        self.base_url = base_url.rstrip("/")
        self.delay_sec = float(delay_sec)
        self.max_retries = int(max_retries)
        self.timeout = timeout
        self.page_size = max(1, min(100, int(page_size)))
        self.verbose = verbose
        self.calls = 0
        self.errors = 0
        self.last_call_ts = 0.0

    # ------------------------------------------------------------------ #
    def _throttle(self):
        wait = self.delay_sec - (time.time() - self.last_call_ts)
        if wait > 0:
            time.sleep(wait)
        self.last_call_ts = time.time()

    def build_url(self, path, params=None):
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        qs = urllib.parse.urlencode(clean)
        return f"{self.base_url}{path}" + (f"?{qs}" if qs else "")

    def get(self, path, params=None):
        """GET one page. Returns parsed JSON dict, or None for 204/404."""
        url = self.build_url(path, params)
        last_err = None
        auth_retry_done = False
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            self._throttle()
            self.calls += 1
            headers = {
                "Ocp-Apim-Subscription-Key": self.keys[self.key_idx],
                "Accept": "application/json",
                "User-Agent": "ThaiFund12GateAutoRadar/3.1 (+github-actions)",
            }
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    if resp.status == 204:
                        return None
                    raw = resp.read().decode("utf-8", errors="replace")
                    if not raw.strip():
                        return None
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError as e:
                        last_err = f"invalid JSON: {e}; body starts: {raw[:200]!r}"
                        # Usually a WAF/HTML page -> retry, then fail loudly
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                if e.code in (401, 403):
                    # One switch to the secondary key, if provided
                    if not auth_retry_done and len(self.keys) > 1:
                        self.key_idx = 1 - self.key_idx
                        auth_retry_done = True
                        attempt -= 1
                        continue
                    self.errors += 1
                    raise SecAuthError(
                        f"HTTP {e.code} on {path}: key ไม่ถูกต้อง / หมดอายุ / ยังไม่ได้ Subscribe Fund API. body={body!r}"
                    )
                if e.code in (404, 204):
                    return None
                if e.code in (421, 429) or e.code >= 500:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    try:
                        sleep_s = float(retry_after) if retry_after else self.delay_sec * (2 ** attempt)
                    except ValueError:
                        sleep_s = self.delay_sec * (2 ** attempt)
                    last_err = f"HTTP {e.code} body={body!r}"
                    time.sleep(min(sleep_s, 60))
                    continue
                # 400 etc. = our request is wrong -> fail loudly, no retry
                self.errors += 1
                raise SecApiError(f"HTTP {e.code} on {url}: {body!r}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                last_err = f"network: {e}"
                time.sleep(min(self.delay_sec * (2 ** attempt), 30))
                continue
            time.sleep(min(self.delay_sec * (2 ** attempt), 30))

        self.errors += 1
        raise SecApiError(f"GET {url} failed after {self.max_retries} attempts: {last_err}")

    def paginate(self, path, params=None, max_pages=500):
        """Follow next_cursor until exhausted. Returns list of items ([] if no data)."""
        items = []
        cursor = None
        seen_cursors = set()
        for _ in range(max_pages):
            p = dict(params or {})
            p["page_size"] = self.page_size
            if cursor:
                p["next_cursor"] = cursor
            data = self.get(path, p)
            if data is None:
                break
            if not isinstance(data, dict):
                raise SecApiError(f"Unexpected response type on {path}: {type(data).__name__}")
            page_items = data.get("items")
            if page_items is None:
                # Envelope changed? Surface it instead of silently returning nothing
                raise SecApiError(f"Response on {path} has no 'items' key. keys={list(data.keys())[:10]}")
            items.extend(page_items)
            cursor = data.get("next_cursor") or ""
            if not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
        else:
            print(f"[WARN] paginate {path}: hit max_pages={max_pages}", file=sys.stderr)
        return items
