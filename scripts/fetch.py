#!/usr/bin/env python3
"""
The one door for automated data collection from websites (task 13).

Every official-data and GDELT request goes through `Fetcher.get()`, which
refuses unless ALL of these hold:

1. The host is on `scrape.allowed_domains` in config, each entry with a
   one-line reason it is allowed. A redirect is followed by hand and the new
   host is checked too, so an allowed URL cannot bounce the request onto a
   domain that is not allowed.
2. The host's robots.txt allows the path for our user agent. robots.txt is
   read once per host per day. A 404 means no rules (allowed); a 401/403 on
   robots.txt, or a robots.txt that cannot be read, means refuse.
3. Politeness: one request at a time per host, at least `min_gap_s` apart
   (or the host's own `gap_s`), everything cached for the day under
   out/fetch_cache/<date>/.
4. A 403 or 429 STOPS that host for the rest of the day (a marker file in
   the day's cache), instead of retrying harder. Any other error is
   reported once and not retried.

The plain `requests` library does the work. A heavier fetch-and-parse
library was evaluated for this job and not adopted; see CHANGELOG-v3.19.md.

  python3 scripts/fetch.py check URL     # would this URL be fetched, and why
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import shutil
import sys
import threading
import time
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402

CACHE_ROOT = os.path.join(ROOT, "out", "fetch_cache")
MAX_REDIRECTS = 3
KEEP_CACHE_DAYS = 2


class Refused(Exception):
    """The policy said no: not allowed, robots.txt, or the host is stopped.
    No request was made."""


class Stopped(Refused):
    """The host answered 403 or 429 today; it is left alone until tomorrow."""


class FetchError(Exception):
    """The request was made and failed (not retried)."""


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def allowed_domains(cfg: dict) -> dict:
    """{host: entry} from scrape.allowed_domains."""
    out = {}
    for e in ((cfg.get("scrape") or {}).get("allowed_domains") or []):
        if isinstance(e, dict) and e.get("domain"):
            out[str(e["domain"]).lower()] = e
        elif isinstance(e, str):
            out[e.lower()] = {"domain": e.lower(), "why": ""}
    return out


def not_allowed_reason(cfg: dict, host: str) -> str:
    for e in ((cfg.get("scrape") or {}).get("not_allowed") or []):
        if isinstance(e, dict) and str(e.get("domain", "")).lower() == host:
            return e.get("why") or "listed as not allowed"
    return "not on scrape.allowed_domains"


def policy(url: str, cfg: dict) -> tuple:
    """(allowed, reason) for the allowlist alone (no network)."""
    host = host_of(url)
    if not host:
        return False, "no host in URL"
    if urlsplit(url).scheme not in ("https", "http"):
        return False, "only http(s) URLs"
    entry = allowed_domains(cfg).get(host)
    if entry is None:
        return False, f"{host}: {not_allowed_reason(cfg, host)}"
    return True, entry.get("why") or "on the allowlist"


class _Resp:
    """What a session returns, reduced to what we use (tests fake it)."""

    def __init__(self, status_code: int, content: bytes = b"",
                 headers: dict | None = None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}


def _requests_session():
    import requests
    return requests.Session()


class Fetcher:
    def __init__(self, cfg: dict | None = None, cache_root: str | None = None,
                 session=None, clock=time.time, sleep=time.sleep,
                 today: str | None = None, log=print):
        self.cfg = cfg if cfg is not None else load_config()
        sc = self.cfg.get("scrape") or {}
        self.ua = sc.get("user_agent") or "MarketSentinel"
        self.min_gap = float(sc.get("min_gap_s", 2))
        self.timeout = float(sc.get("timeout_s", 30))
        self.today = today or dt.date.today().isoformat()
        self.cache_dir = os.path.join(cache_root or CACHE_ROOT, self.today)
        self._session = session
        self.clock, self.sleep, self.log = clock, sleep, log
        self._last: dict = {}
        self._locks: dict = {}
        self._robots: dict = {}
        self.requests = 0

    # ---------------------------------------------------------- plumbing
    @property
    def session(self):
        if self._session is None:
            self._session = _requests_session()
        return self._session

    def _lock(self, host: str) -> threading.Lock:
        return self._locks.setdefault(host, threading.Lock())

    def _gap(self, host: str) -> float:
        e = allowed_domains(self.cfg).get(host) or {}
        return max(self.min_gap, float(e.get("gap_s") or 0))

    def _stop_marker(self, host: str) -> str:
        return os.path.join(self.cache_dir, f"STOPPED_{host}")

    def is_stopped(self, host: str) -> bool:
        return os.path.exists(self._stop_marker(host))

    def _stop(self, host: str, why: str) -> None:
        os.makedirs(self.cache_dir, exist_ok=True)
        with open(self._stop_marker(host), "w") as f:
            f.write(why + "\n")
        self.log(f"[fetch] {host} STOPPED for today: {why}")

    def _cache_path(self, url: str) -> str:
        h = hashlib.sha1(url.encode()).hexdigest()[:20]
        return os.path.join(self.cache_dir, h + ".bin")

    def _raw(self, url: str):
        """One polite request, no redirect following. Waits out the host's
        gap first; the per-host lock keeps it to one request at a time."""
        host = host_of(url)
        with self._lock(host):
            wait = self._last.get(host, -1e18) + self._gap(host) - self.clock()
            if wait > 0:
                self.sleep(wait)
            try:
                r = self.session.get(
                    url, headers={"User-Agent": self.ua,
                                  "Accept": "*/*"},
                    timeout=self.timeout, allow_redirects=False)
            finally:
                self._last[host] = self.clock()
                self.requests += 1
        return r

    # ------------------------------------------------------------ robots
    def robots_allows(self, url: str) -> bool:
        host = host_of(url)
        rp = self._robots.get(host)
        if rp is None:
            rp = self._load_robots(url)
            self._robots[host] = rp
        return rp.can_fetch(self.ua, url)

    def _load_robots(self, url: str):
        parts = urlsplit(url)
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        rp = robotparser.RobotFileParser()
        cached = self._cache_path(robots_url)
        status, body = None, b""
        if os.path.exists(cached):
            with open(cached, "rb") as f:
                head, _, body = f.read().partition(b"\n")
            status = int(head or b"0")
        else:
            try:
                r = self._raw(robots_url)
                status, body = int(r.status_code), r.content or b""
            except Exception as e:  # noqa: BLE001
                self.log(f"[fetch] robots.txt for {parts.netloc} unreadable "
                         f"({e}); refusing the host")
                status = -1
            if status >= 0:
                os.makedirs(self.cache_dir, exist_ok=True)
                with open(cached, "wb") as f:
                    f.write(str(status).encode() + b"\n" + body)
        if status in (403, 429):
            self._stop(parts.hostname or parts.netloc,
                       f"HTTP {status} on /robots.txt")
            rp.disallow_all = True
        elif status == 401:
            rp.disallow_all = True
        elif status == 200:
            rp.parse(body.decode("utf-8", "replace").splitlines())
        elif status is not None and 400 <= status < 500:
            rp.allow_all = True        # no robots.txt: no rules
        else:
            rp.disallow_all = True     # 5xx / network: fail closed
        return rp

    # --------------------------------------------------------------- get
    def get(self, url: str, use_cache: bool = True) -> bytes:
        """The body of `url`, from today's cache or one polite request.
        Raises Refused (no request made), Stopped, or FetchError."""
        ok, why = policy(url, self.cfg)
        if not ok:
            raise Refused(why)
        cached = self._cache_path(url)
        if use_cache and os.path.exists(cached):
            with open(cached, "rb") as f:
                return f.read()
        seen = 0
        cur = url
        while True:
            host = host_of(cur)
            if self.is_stopped(host):
                raise Stopped(f"{host} answered 403/429 earlier today")
            robots_ok = self.robots_allows(cur)
            if self.is_stopped(host):      # robots.txt itself answered 403/429
                raise Stopped(f"{host} answered 403/429 on robots.txt")
            if not robots_ok:
                raise Refused(f"{host}: robots.txt disallows {urlsplit(cur).path}")
            r = self._raw(cur)
            code = int(r.status_code)
            if code in (403, 429):
                self._stop(host, f"HTTP {code} on {urlsplit(cur).path}")
                raise Stopped(f"{host} answered HTTP {code}")
            if code in (301, 302, 303, 307, 308):
                seen += 1
                loc = (r.headers or {}).get("Location") or (
                    r.headers or {}).get("location")
                if not loc or seen > MAX_REDIRECTS:
                    raise FetchError(f"{host}: bad redirect")
                nxt = urljoin(cur, loc)
                ok, why = policy(nxt, self.cfg)
                if not ok:
                    raise Refused(f"redirect to {why}")
                cur = nxt
                continue
            if code != 200:
                raise FetchError(f"{host}: HTTP {code}")
            body = r.content or b""
            os.makedirs(self.cache_dir, exist_ok=True)
            tmp = cached + ".tmp"
            with open(tmp, "wb") as f:
                f.write(body)
            os.replace(tmp, cached)
            return body

    def prune(self, keep_days: int = KEEP_CACHE_DAYS) -> None:
        """Delete day folders older than keep_days."""
        root = os.path.dirname(self.cache_dir)
        try:
            names = os.listdir(root)
        except OSError:
            return
        cutoff = (dt.date.fromisoformat(self.today)
                  - dt.timedelta(days=keep_days)).isoformat()
        for n in names:
            if len(n) == 10 and n < cutoff:
                shutil.rmtree(os.path.join(root, n), ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "check":
        ok, why = policy(sys.argv[2], load_config())
        print(("ALLOWED: " if ok else "NOT ALLOWED: ") + why)
        sys.exit(0 if ok else 1)
    print(__doc__)
