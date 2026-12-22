#!/usr/bin/env python3
"""
A minimal MCP client (streamable HTTP, JSON-RPC 2.0) for NSE's own MCP
servers (task 15). NSE publishes these endpoints for "third party
applications and AI systems", for informational use (docs/sources.md).

Python fetches and stores the numbers; the analyst only reads them in the
brief. Every request obeys the same policy as fetch.py: the host must be on
scrape.allowed_domains, one request at a time spaced by the host's gap_s, a
403 or 429 stops all MCP calls for the day, a 5xx is retried once.

  python3 scripts/nse_mcp.py tools                   # list tools -> out/nse_mcp_tools.json
  python3 scripts/nse_mcp.py call SERVER TOOL JSON   # one tool call
  python3 scripts/nse_mcp.py status                  # reachable? calls used
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402
import fetch  # noqa: E402

OUT = os.path.join(ROOT, "out")
PROTOCOL = "2025-06-18"
CLIENT_VERSION = "3.21"


class McpError(Exception):
    """The server returned a JSON-RPC error or a tool result with isError."""


class McpStopped(Exception):
    """No (more) MCP calls this run: 403/429 seen, call cap hit, or disabled."""


def mcfg(cfg: dict) -> dict:
    return cfg.get("nse_mcp") or {}


def parse_body(content_type: str, body: bytes, want_id) -> dict | None:
    """The JSON-RPC message with id == want_id from a JSON or SSE body.
    Server notifications and other ids are ignored. None if absent."""
    text = (body or b"").decode("utf-8", "replace")
    if "text/event-stream" in (content_type or ""):
        data = []
        msgs = []
        for line in text.splitlines() + [""]:
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif line.strip() == "" and data:
                try:
                    msgs.append(json.loads("\n".join(data)))
                except ValueError:
                    pass
                data = []
        for m in msgs:
            if isinstance(m, dict) and m.get("id") == want_id:
                return m
        return None
    if not text.strip():
        return None
    try:
        js = json.loads(text)
    except ValueError:
        return None
    for m in (js if isinstance(js, list) else [js]):
        if isinstance(m, dict) and m.get("id") == want_id:
            return m
    return None


def tool_result(res: dict):
    """structuredContent first; else text items, JSON-decoded when they are."""
    if res.get("isError"):
        parts = [c.get("text", "") for c in res.get("content") or []
                 if isinstance(c, dict)]
        raise McpError(" ".join(parts)[:300] or "tool error")
    if res.get("structuredContent") is not None:
        return res["structuredContent"]
    out = []
    for c in res.get("content") or []:
        if isinstance(c, dict) and c.get("type") == "text":
            t = c.get("text", "")
            try:
                out.append(json.loads(t))
            except ValueError:
                out.append(t)
    return out[0] if len(out) == 1 else out


class Client:
    def __init__(self, cfg: dict | None = None, session=None,
                 cache_root: str | None = None, today: str | None = None,
                 clock=time.time, sleep=time.sleep, log=print,
                 fresh: bool = False):
        self.cfg = cfg if cfg is not None else load_config()
        sc = self.cfg.get("scrape") or {}
        self.ua = sc.get("user_agent") or "MarketSentinel"
        self.timeout = float(sc.get("timeout_s", 30))
        self.min_gap = float(sc.get("min_gap_s", 2))
        self.servers = dict(mcfg(self.cfg).get("servers") or {})
        self.max_calls = int(mcfg(self.cfg).get("max_calls_per_run", 25))
        self.enabled = bool(mcfg(self.cfg).get("enabled", True))
        self.today = today or dt.date.today().isoformat()
        self.cache_dir = os.path.join(cache_root or fetch.CACHE_ROOT,
                                      self.today, "mcp")
        self.fresh = fresh
        self._session = session
        self.clock, self.sleep, self.log = clock, sleep, log
        self._last = -1e18
        self.sessions: dict = {}     # server -> Mcp-Session-Id (or "" if none)
        self.calls = 0               # network tools/call requests
        self.cache_hits = 0
        self.stopped = ""

    @property
    def session(self):
        if self._session is None:
            self._session = fetch._requests_session()
        return self._session

    # ------------------------------------------------------------ policy
    def _stop_file(self, host: str) -> str:
        return os.path.join(os.path.dirname(self.cache_dir),
                            f"STOPPED_{host}")

    def _check(self, url: str) -> None:
        ok, why = fetch.policy(url, self.cfg)
        if not ok:
            raise McpStopped(f"not allowed: {why}")
        host = fetch.host_of(url)
        if self.stopped:
            raise McpStopped(self.stopped)
        if os.path.exists(self._stop_file(host)):
            self.stopped = f"{host} answered 403/429 earlier today"
            raise McpStopped(self.stopped)

    def _gap(self, url: str) -> float:
        e = fetch.allowed_domains(self.cfg).get(fetch.host_of(url)) or {}
        return float(e.get("gap_s") or self.min_gap)

    def _post(self, server: str, payload: dict, expect_id=None):
        """One polite POST. Returns (message or None, response)."""
        url = self.servers[server]
        self._check(url)
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "User-Agent": self.ua,
                   "MCP-Protocol-Version": PROTOCOL}
        sid = self.sessions.get(server)
        if sid:
            headers["Mcp-Session-Id"] = sid
        for attempt in (1, 2):
            wait = self._last + self._gap(url) - self.clock()
            if wait > 0:
                self.sleep(wait)
            try:
                r = self.session.post(url, data=json.dumps(payload),
                                      headers=headers, timeout=self.timeout,
                                      allow_redirects=False)
            finally:
                self._last = self.clock()
            code = int(r.status_code)
            if code in (403, 429):
                host = fetch.host_of(url)
                os.makedirs(os.path.dirname(self.cache_dir), exist_ok=True)
                with open(self._stop_file(host), "w") as f:
                    f.write(f"HTTP {code}\n")
                self.stopped = f"{host} answered HTTP {code}"
                self.log(f"[nse_mcp] STOPPED for today: {self.stopped}")
                raise McpStopped(self.stopped)
            if code >= 500 and attempt == 1:
                continue
            if code >= 400:
                raise McpError(f"HTTP {code} from {server}")
            break
        if expect_id is None:
            return None, r
        msg = parse_body((r.headers or {}).get("Content-Type")
                         or (r.headers or {}).get("content-type") or "",
                         r.content, expect_id)
        if msg is None:
            raise McpError(f"no JSON-RPC reply with id {expect_id}")
        if msg.get("error"):
            e = msg["error"]
            raise McpError(str(e.get("message") if isinstance(e, dict) else e)[:300])
        return msg.get("result"), r

    # --------------------------------------------------------- handshake
    def _init(self, server: str) -> None:
        if server in self.sessions:
            return
        if server not in self.servers:
            raise McpStopped(f"unknown server {server}")
        version = PROTOCOL
        for attempt in (1, 2):
            req = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": version, "capabilities": {},
                              "clientInfo": {"name": "MarketSentinel",
                                             "version": CLIENT_VERSION}}}
            try:
                res, r = self._post(server, req, expect_id=1)
            except McpError as e:
                sup = _supported_versions(str(e))
                if attempt == 1 and sup:
                    version = sorted(sup)[-1]
                    continue
                raise
            break
        # the server may answer with another version: use that one
        h = {k.lower(): v for k, v in (r.headers or {}).items()}
        self.sessions[server] = h.get("mcp-session-id", "")
        if res and res.get("protocolVersion"):
            global PROTOCOL_USED
            PROTOCOL_USED = res["protocolVersion"]
        self._post(server, {"jsonrpc": "2.0",
                            "method": "notifications/initialized"})

    # -------------------------------------------------------------- calls
    def list_tools(self, server: str) -> list:
        self._init(server)
        tools, cursor, n = [], None, 0
        while n < 20:
            params = {"cursor": cursor} if cursor else {}
            res, _ = self._post(server, {"jsonrpc": "2.0", "id": 2 + n,
                                         "method": "tools/list",
                                         "params": params}, expect_id=2 + n)
            tools += (res or {}).get("tools") or []
            cursor = (res or {}).get("nextCursor")
            n += 1
            if not cursor:
                break
        return tools

    def _key(self, server, tool, args) -> str:
        h = hashlib.sha1(json.dumps([server, tool, args or {}],
                                    sort_keys=True).encode()).hexdigest()[:20]
        return os.path.join(self.cache_dir, h + ".json")

    def call(self, server: str, tool: str, args: dict | None = None):
        """The tool's result. Cached for the day per (server, tool, args)."""
        if not self.enabled:
            raise McpStopped("nse_mcp.enabled is false")
        path = self._key(server, tool, args)
        if not self.fresh and os.path.exists(path):
            with open(path) as f:
                self.cache_hits += 1
                return json.load(f)
        if self.calls >= self.max_calls:
            raise McpStopped(f"call cap {self.max_calls} reached")
        self._init(server)
        self.calls += 1
        res, _ = self._post(server, {"jsonrpc": "2.0", "id": 100 + self.calls,
                                     "method": "tools/call",
                                     "params": {"name": tool,
                                                "arguments": args or {}}},
                            expect_id=100 + self.calls)
        out = tool_result(res or {})
        os.makedirs(self.cache_dir, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(out, f)
        os.replace(path + ".tmp", path)
        return out


PROTOCOL_USED = PROTOCOL


def _supported_versions(msg: str) -> list:
    import re
    return re.findall(r"\b20\d\d-\d\d-\d\d\b", msg or "")


def need(client: Client, cfg: dict, need_name: str, extra_args: dict | None = None):
    """Call the tool mapped to our need `need_name`. Returns (result, note).
    A missing mapping means the feature is off: (None, one-line note)."""
    m = (mcfg(cfg).get("tools") or {}).get(need_name)
    if not m or not m.get("tool"):
        return None, f"NSE {need_name}: no tool mapped (off)"
    args = dict(m.get("args") or {})
    args.update(extra_args or {})
    try:
        return client.call(m.get("server"), m["tool"], args), ""
    except (McpStopped, McpError) as e:
        return None, f"NSE {need_name}: {str(e)[:80]}"


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    cfg = load_config()
    fresh = "--fresh" in argv
    argv = [a for a in argv if a != "--fresh"]
    c = Client(cfg, fresh=fresh)
    if cmd == "tools":
        doc = {}
        for s in c.servers:
            try:
                doc[s] = c.list_tools(s)
                print(f"[nse_mcp] {s}: {len(doc[s])} tools")
                for t in doc[s]:
                    print(f"   {t.get('name')}: "
                          f"{(t.get('description') or '')[:90]}")
            except (McpStopped, McpError, Exception) as e:  # noqa: BLE001
                doc[s] = {"error": str(e)}
                print(f"[nse_mcp] {s}: {e}")
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, "nse_mcp_tools.json"), "w") as f:
            json.dump(doc, f, indent=1)
        return 0
    if cmd == "call" and len(argv) >= 4:
        args = json.loads(argv[4]) if len(argv) > 4 else {}
        print(json.dumps(c.call(argv[2], argv[3], args), indent=1)[:6000])
        return 0
    if cmd == "status":
        for s in c.servers:
            try:
                c._init(s)
                print(f"{s}: reachable (protocol {PROTOCOL_USED}, "
                      f"session {'yes' if c.sessions.get(s) else 'none'})")
            except Exception as e:  # noqa: BLE001
                print(f"{s}: NOT reachable ({str(e)[:100]})")
        print(f"calls used {c.calls}/{c.max_calls}, cache hits {c.cache_hits}")
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
