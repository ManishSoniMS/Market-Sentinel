#!/usr/bin/env python3
"""
Sentinel Desk: the local API server (standard library only).

  python3 scripts/gui_server.py serve [--port N] [--open]
  python3 scripts/gui_server.py token     # print the running server's token
  python3 scripts/gui_server.py routes    # list the API routes

Localhost is not automatically safe: any web page in any browser tab can send
requests to 127.0.0.1. So: loopback bind only, a Host check (DNS rebinding),
a per-start token in a custom header (which forces a preflight that is always
refused, with no CORS headers), JSON-only POST writes, and no shell anywhere.

The endpoints themselves are scripts/gui_api.py. That file and the pipeline
scripts are reloaded when they change; a change to THIS file needs a restart.
"""
from __future__ import annotations

import errno
import hmac
import importlib.util
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOOPBACK = ("127.0.0.1", "::1", "localhost")
MAX_BODY = 64 * 1024
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' "
       "'unsafe-inline'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'")

_API = [0.0, None]
_API_LOCK = threading.Lock()


def api():
    """scripts/gui_api.py, reloaded when a self-update changes it."""
    path = os.path.join(HERE, "gui_api.py")
    with _API_LOCK:
        m = os.path.getmtime(path)
        if _API[1] is None or m != _API[0]:
            spec = importlib.util.spec_from_file_location("gui_api_live", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _API[0], _API[1] = m, mod
        return _API[1]


def _q(q: dict, name: str, default=None):
    return q.get(name, [default])[0]


def _flag(q: dict, name: str) -> bool:
    return _q(q, name, "0") in ("1", "true")


# (method, path pattern, handler(api, root, match, query, body), audit field)
# The last column names what a write records in data/gui_audit.jsonl.
ROUTES = [
    ("GET", r"/api/status", lambda a, r, m, q, b: a.status(r)),
    ("GET", r"/api/today", lambda a, r, m, q, b: a.today(r)),
    ("GET", r"/api/report/(india|us|weekly)",
     lambda a, r, m, q, b: a.report(r, m[1], _q(q, "date"))),
    ("GET", r"/api/idea/([^/]+)", lambda a, r, m, q, b: a.idea(r, m[1])),
    ("GET", r"/api/prices/([^/]+)",
     lambda a, r, m, q, b: a.prices(r, m[1], _q(q, "range", "1y"),
                                    _flag(q, "fetch"))),
    ("GET", r"/api/charts", lambda a, r, m, q, b: a.charts(r)),
    ("GET", r"/api/calls",
     lambda a, r, m, q, b: a.calls(r, _q(q, "market"), _q(q, "status"),
                                   _q(q, "epoch"), _q(q, "limit", 200))),
    ("GET", r"/api/calls/(\d+)", lambda a, r, m, q, b: a.call(r, m[1])),
    ("GET", r"/api/scorecard", lambda a, r, m, q, b: a.scorecard(r)),
    ("GET", r"/api/attribution", lambda a, r, m, q, b: a.attribution(r)),
    ("GET", r"/api/shadow", lambda a, r, m, q, b: a.shadow(r)),
    ("GET", r"/api/portfolio",
     lambda a, r, m, q, b: a.portfolio(r, _flag(q, "live"))),
    ("GET", r"/api/ledger",
     lambda a, r, m, q, b: a.ledger(r, _q(q, "kind", "all"),
                                    _flag(q, "voided"), _q(q, "n", 200))),
    ("GET", r"/api/tax", lambda a, r, m, q, b: a.tax(r, _q(q, "fy"))),
    ("GET", r"/api/risk", lambda a, r, m, q, b: a.risk(r)),
    ("GET", r"/api/intl", lambda a, r, m, q, b: a.intl(r)),
    ("GET", r"/api/intl/routes",
     lambda a, r, m, q, b: a.intl_routes(r, _q(q, "amount"))),
    ("GET", r"/api/health", lambda a, r, m, q, b: a.health(r)),
    ("GET", r"/api/compliance", lambda a, r, m, q, b: a.compliance(r)),
    ("GET", r"/api/ipo", lambda a, r, m, q, b: a.ipo(r)),
    ("GET", r"/api/ipo/why",
     lambda a, r, m, q, b: a.ipo_why(r, _q(q, "name", ""))),
    ("GET", r"/api/value", lambda a, r, m, q, b: a.value(r)),
    ("GET", r"/api/markets", lambda a, r, m, q, b: a.markets(r)),
    ("GET", r"/api/pipeline",
     lambda a, r, m, q, b: a.pipeline(r, _q(q, "date"))),
    ("GET", r"/api/usage", lambda a, r, m, q, b: a.usage(r, _q(q, "n", 60))),
    ("GET", r"/api/logs", lambda a, r, m, q, b: a.logs(r)),
    ("GET", r"/api/logs/([^/]+)",
     lambda a, r, m, q, b: a.log(r, m[1], _q(q, "tail"))),
    ("GET", r"/api/config", lambda a, r, m, q, b: a.config(r)),
    ("GET", r"/api/help", lambda a, r, m, q, b: a.help_(r)),
    ("GET", r"/api/file/([^/]+)", None),                  # image bytes
    ("GET", r"/api/jobs", lambda a, r, m, q, b: a.jobs(r)),
    ("GET", r"/api/jobs/([\w-]+)", lambda a, r, m, q, b: a.job(r, m[1])),
    ("GET", r"/api/jobs/([\w-]+)/stream", None),          # server-sent events
    ("POST", r"/api/command",
     lambda a, r, m, q, b: a.command(r, b.get("text")), "text"),
    ("POST", r"/api/plan/(buy|sell)",
     lambda a, r, m, q, b: a.plan(r, m[1], b), None),     # read-only
    ("POST", r"/api/ledger/void",
     lambda a, r, m, q, b: a.ledger_void(r, b.get("id"),
                                         b.get("confirm", False)), "id"),
    ("POST", r"/api/ledger/restore",
     lambda a, r, m, q, b: a.ledger_restore(r, b.get("id")), "id"),
    ("POST", r"/api/ledger/undo",
     lambda a, r, m, q, b: a.ledger_undo(r), "id"),
    ("POST", r"/api/config/local",
     lambda a, r, m, q, b: a.config_set(r, b.get("key"), b.get("value"),
                                        b.get("preview", False)),
     "key"),
    ("POST", r"/api/jobs",
     lambda a, r, m, q, b: a.start_job(r, b.get("job"), b.get("confirm"),
                                       b.get("name")), "job"),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # off: with it on, a second server could take over the port on macOS
    allow_reuse_address = os.name != "nt" and sys.platform != "darwin"

    def __init__(self, host: str, port: int, root: str, token: str):
        if host not in LOOPBACK:
            raise ValueError(f"gui.host must be a loopback address, not "
                             f"{host!r}. For remote use, tunnel over SSH: "
                             f"ssh -L 8765:127.0.0.1:8765 phone")
        if ":" in host:
            self.address_family = socket.AF_INET6
        self.root, self.token = root, token
        super().__init__((host, port), Handler)

    def allowed_hosts(self) -> set:
        port = self.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


class Handler(BaseHTTPRequestHandler):
    server_version = "SentinelDesk"
    sys_version = ""
    timeout = 60
    _status = 0

    def log_message(self, *args):          # replaced by one line per request
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.path.startswith("/api"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_response(self, code, message=None):
        self._status = int(code)
        super().send_response(code, message)

    def _send(self, code: int, body: bytes, ctype: str, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, doc: dict):
        body = json.dumps(doc, ensure_ascii=False, default=str,
                          allow_nan=False).encode("utf-8", "replace")
        self._send(code, body, "application/json; charset=utf-8")

    def _fail(self, code: int, message: str, **extra):
        self._json(code, {"ok": False, "error": message, **extra})

    # every method goes through one gate
    def _handle(self):
        t0 = time.monotonic()
        path = "/"
        try:
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            host = (self.headers.get("Host") or "").lower()
            if host not in self.server.allowed_hosts():
                return self._fail(421, "unexpected Host header")
            if self.command == "OPTIONS":
                return self._fail(403, "cross-origin requests are refused")
            if path == "/api" or path.startswith("/api/"):
                return self._api(path, urllib.parse.parse_qs(url.query))
            if self.command not in ("GET", "HEAD"):
                return self._fail(405, "method not allowed")
            return self._static(path)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()             # full trace to stderr only
            try:
                msg = f"{type(e).__name__}: {e}".replace(self.server.root, ".")
                self._fail(500, msg.replace(os.path.expanduser("~"), "~")[:200])
            except OSError:
                pass
        finally:
            sys.stderr.write(f"{self.command} {path} {self._status} "
                             f"{(time.monotonic() - t0) * 1000:.0f}ms\n")

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = _handle
    do_OPTIONS = _handle

    def _api(self, path: str, query: dict):
        given = self.headers.get("X-Sentinel-Token") or ""
        if not hmac.compare_digest(given.encode("utf-8", "replace"),
                                   self.server.token.encode()):
            return self._fail(401, "missing or wrong X-Sentinel-Token")
        method = "GET" if self.command == "HEAD" else self.command
        known = False
        for route in ROUTES:
            m = re.fullmatch(route[1], path)
            if not m:
                continue
            known = True
            if route[0] != method:
                continue
            groups = [m[0]] + [urllib.parse.unquote(g) for g in m.groups()]
            a = api()
            body = {}
            if method == "POST":
                body = self._body()
                if body is None:
                    return
            field = route[3] if len(route) > 3 else None
            return self._run(a, route[2], groups, query, body, path, field)
        if known:
            return self._fail(405, "method not allowed")
        return self._fail(404, "no such endpoint")

    def _body(self) -> dict | None:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0]
        if ctype.strip().lower() != "application/json":
            self.close_connection = True
            self._fail(415, "writes need Content-Type: application/json")
            return None
        try:
            size = int(self.headers.get("Content-Length") or "")
        except ValueError:
            self.close_connection = True
            self._fail(411, "Content-Length required")
            return None
        if size < 0 or size > MAX_BODY:
            self.close_connection = True
            self._fail(413, "body larger than 64 KB")
            return None
        try:
            doc = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            doc = None
        if not isinstance(doc, dict):
            self._fail(400, "body must be a JSON object")
            return None
        return doc

    def _run(self, a, fn, groups, query, body, path, field):
        root = self.server.root
        detail = str(body.get(field, "")) if field else ""
        try:
            if fn is None:
                if path.startswith("/api/file/"):
                    return self._image(a, groups[1])
                return self._events(a, groups[1])
            doc = fn(a, root, groups, query, body)
        except a.ApiError as e:
            if field:
                a.audit(root, path, detail, str(e.status))
            return self._fail(e.status, e.message, **e.extra)
        except Exception:
            if field:
                a.audit(root, path, detail, "500")
            raise
        if field:
            a.audit(root, path, detail, "ok")
        return self._json(200, doc)

    def _image(self, a, name: str):
        with open(a.image_path(self.server.root, name), "rb") as f:
            self._send(200, f.read(), "image/png")

    def _events(self, a, job_id: str):
        stream = a.follow_job(self.server.root, job_id)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        for kind, value in stream:
            if kind == "beat":
                self.wfile.write(b": heartbeat\n\n")
            elif kind == "line":
                text = value.replace("\r", "")
                self.wfile.write(f"data: {text}\n\n".encode("utf-8", "replace"))
            else:
                done = json.dumps({"status": (value or {}).get("status"),
                                   "exit_code": (value or {}).get(
                                       "exit_code")})
                self.wfile.write(f"event: done\ndata: {done}\n\n".encode())
            self.wfile.flush()

    def _static(self, path: str):
        dist = os.path.join(self.server.root, "gui", "dist")
        base = dist if os.path.isdir(dist) else os.path.join(
            self.server.root, "gui")
        rel = urllib.parse.unquote(path).lstrip("/")
        # SPA fallback: a path without an extension is a client-side route
        if not os.path.splitext(rel)[1]:
            rel = "index.html"
        target = os.path.realpath(os.path.join(base, rel))
        if ("\0" in rel or not target.startswith(
                os.path.realpath(base) + os.sep)
                or not os.path.isfile(target)):
            return self._fail(404, "not found")
        with open(target, "rb") as f:
            body = f.read()
        if target.endswith(".html"):
            meta = (f'<meta name="sentinel-token" '
                    f'content="{self.server.token}">').encode()
            # the built page carries a placeholder tag; an older page has none
            slot = b'<meta name="sentinel-token" content="__SENTINEL_TOKEN__">'
            body = (body.replace(slot, meta, 1) if slot in body
                    else body.replace(b"<head>", b"<head>\n" + meta, 1))
            return self._send(200, body, "text/html; charset=utf-8",
                              [("Content-Security-Policy", CSP),
                               ("Cache-Control", "no-store")])
        ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if target.endswith((".js", ".mjs")):
            ctype = "text/javascript"
        cache = ([("Cache-Control", "public, max-age=31536000, immutable")]
                 if rel.startswith("assets/") else [])
        return self._send(200, body, ctype, cache)


# ------------------------------------------------------------------ command
def token_path(root: str) -> str:
    return os.path.join(root, "out", "gui_token")


def serve(root: str = REPO, port: int | None = None, open_browser=False) -> int:
    a = api()
    cfg = a.gui_cfg(root)
    host = str(cfg["host"])
    port = int(cfg["port"] if port is None else port)
    token = secrets.token_hex(32)
    try:
        httpd = Server(host, port, root, token)
    except ValueError as e:
        print(f"[gui] {e}", file=sys.stderr)
        return 2
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        print(f"[gui] port {port} is already in use. Sentinel Desk may "
              f"already be running (PID in out/gui.pid); stop it or pass "
              f"--port.", file=sys.stderr)
        return 1
    # only now, so a refused second start cannot replace the live token
    os.makedirs(os.path.join(root, "out"), exist_ok=True)
    a._write_atomic(token_path(root), token + "\n")
    a._write_atomic(os.path.join(root, "out", "gui.pid"), f"{os.getpid()}\n")
    shown = f"[{host}]" if ":" in host else host
    url = f"http://{shown}:{httpd.server_address[1]}/"
    print(f"[gui] Sentinel Desk on {url}  ({a.role(root)} device)", flush=True)
    if open_browser:
        threading.Timer(0.3, webbrowser.open, (url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[gui] stopped")
    finally:
        httpd.server_close()
    return 0


def main(argv: list) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "serve":
        port = None
        if "--port" in argv:
            try:
                port = int(argv[argv.index("--port") + 1])
            except (IndexError, ValueError):
                print("--port needs a number", file=sys.stderr)
                return 2
        return serve(port=port, open_browser="--open" in argv)
    if cmd == "token":
        try:
            with open(token_path(REPO)) as f:
                print(f.read().strip())
            return 0
        except OSError:
            print("no out/gui_token — start the server: bash scripts/gui.sh",
                  file=sys.stderr)
            return 1
    if cmd == "routes":
        for route in ROUTES:
            print(f"{route[0]:<5} {route[1]}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
