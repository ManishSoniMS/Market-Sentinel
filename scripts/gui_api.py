#!/usr/bin/env python3
"""
Sentinel Desk API: one pure function per endpoint of scripts/gui_server.py.

Each takes a `root` and returns a dict; there is no HTTP in here, so the
self-test calls them directly on a fixture folder.

Two rules shape this file:
  * Python computes, the GUI only formats. Every number the UI shows is
    produced here or by the pipeline module that already owns it.
  * Writes go through the same code path as Telegram (portfolio.handle_rich,
    delete_entry, restore_entry, undo_last).

Pipeline scripts are loaded by path and cached until a script or config file
changes, so a self-update is picked up on the next request. Each is loaded in
one of three modes:
  ro    ledger reads from an in-memory copy, prices and FX from the local
        cache: no network, and nothing on disk can change
  live  ledger still a copy, but prices may be fetched
  rw    the module as Telegram runs it (writes only)
"""
from __future__ import annotations

import datetime as dt
import difflib
import glob
import html
import importlib.util
import json
import math
import os
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import config_loader  # noqa: E402

DEFAULTS = {"host": "127.0.0.1", "port": 8765, "stale_hours": 26,
            "archive_days": 90, "job_timeout_min": 45,
            "log_tail_lines": 2000}

NAME_RE = re.compile(r"^[A-Za-z0-9&.\- ]{1,40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FY_RE = re.compile(r"^\d{4}-\d{2}$")
LOG_RE = re.compile(r"^(run_[\w.-]+|self_update|job_[\w-]+)\.log$")
IMAGE_RE = re.compile(r"^(terminal_gp_|chart_)[\w.&-]+\.png$")
ENTRY_ID_RE = re.compile(r"^[TtCcIi]?\d{1,9}$")
SECRET_RE = re.compile(r"token|secret|pass|key|chat_id", re.I)
REDACTED = "[redacted]"
AUDIT_KEEP = 2000
JOBS_KEEP = 50
RATE_PER_MIN = 10
RANGES = {"3m": 63, "6m": 126, "1y": 252, "2y": 504}
COMMAND_MAX_LEN = 400
NEAR_LONG_TERM_DAYS = 60


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


# ------------------------------------------------------------ module loading
_CACHE: dict = {}
_LOCK = threading.RLock()
_CODE_STAMP = None


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _code_stamp() -> tuple:
    return tuple(sorted((p, _mtime(p))
                        for p in glob.glob(os.path.join(HERE, "*.py"))))


def module(root: str, name: str, mode: str = "ro"):
    """scripts/<name>.py with its paths pointed at `root`."""
    global _CODE_STAMP
    root = os.path.abspath(root)
    with _LOCK:
        code = _code_stamp()
        if code != _CODE_STAMP:
            if _CODE_STAMP is not None:
                _CACHE.clear()
                # plain `import prices` style imports must reload as well
                for mname, mod in list(sys.modules.items()):
                    f = getattr(mod, "__file__", None) or ""
                    if (os.path.dirname(f) == HERE
                            and not mname.startswith(("gui_", "__"))):
                        del sys.modules[mname]
            _CODE_STAMP = code
        key = (root, name, mode)
        cfg = tuple(_mtime(os.path.join(root, f))
                    for f in (config_loader.TRACKED, config_loader.LOCAL))
        hit = _CACHE.get(key)
        if hit and hit[0] == cfg:
            return hit[1]
        spec = importlib.util.spec_from_file_location(
            f"gui_loaded_{name}_{mode}", os.path.join(HERE, f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if root != REPO:
            for attr, val in list(vars(mod).items()):
                if attr.startswith("__") or attr in ("HERE", "SCRIPTS"):
                    continue
                if isinstance(val, str) and (
                        val == REPO or val.startswith(REPO + os.sep)):
                    setattr(mod, attr, root + val[len(REPO):])
        _CACHE[key] = (cfg, mod)
        _wire(root, name, mod, mode)
        return mod


def _wire(root: str, name: str, mod, mode: str) -> None:
    """Point a module's own lazy loaders at ours, and make the read modes
    incapable of writing a ledger or (ro) reaching the network."""
    if hasattr(mod, "_load_script"):
        mod._load_script = lambda n: module(root, n, mode)
    if name == "portfolio":
        mod._plan = lambda: module(root, "plan", mode)
        mod._ipo = lambda: module(root, "ipo", mode)
        mod._terminal = lambda: module(root, "terminal",
                                       "rw" if mode == "rw" else mode)
        if mode != "rw":
            mod.db = lambda: _copy_db(
                mod.DB, mod.SCHEMA, mod.MIGRATIONS,
                module(root, "plan", mode).CASH_SCHEMA)
        getter = (_cached_getter(root) if mode == "ro"
                  else _live_getter(root))
        real = getattr(mod, "held_prices")
        mod.held_prices = lambda tickers, getter_=None: real(
            tickers, getter=getter_ or getter)
    elif name == "plan" and mode != "rw":
        mod.db = lambda: _copy_db(mod.PDB, None, (), mod.CASH_SCHEMA,
                                  mod.ensure_columns)
        mod.cash_db = mod.db
        if mode == "ro":
            mod.fx_rate = lambda force_live=False: _cached_fx(mod)
    elif name == "ipo" and mode != "rw":
        mod._write_apps = lambda apps: None
    elif name == "compliance" and mode != "rw":
        mod.db = lambda: _copy_db(mod.DB, mod.SCHEMA, ())
        mod.usdinr_rate = lambda: float(_cached_fx(
            module(root, "plan", "ro"))["usd_inr"])
    elif name == "attribution":
        mod._plan = lambda: module(root, "plan", mode)
        mod._load_lots = lambda tickers: {
            t: module(root, "portfolio", mode).lots_for(t) for t in tickers}
        if mode == "ro":
            def bench(symbol, start):
                s = _series(root, [symbol], start=start).get(symbol)
                return mod.window_return(s, start) if s else None
            mod.yahoo_bench_return = bench


def _ro_connect(path: str) -> sqlite3.Connection:
    uri = "file:" + urllib.parse.quote(os.path.abspath(path)) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _copy_db(path, schema, migrations, extra_schema=None, after=None):
    """An in-memory copy of a ledger. The module functions apply their own
    schema and migrations when they open a database; on a copy that can never
    touch the owner's file."""
    mem = sqlite3.connect(":memory:", check_same_thread=False)
    if os.path.exists(path):
        src = _ro_connect(path)
        try:
            src.backup(mem)
        finally:
            src.close()
    for s in (schema, extra_schema):
        if s:
            mem.executescript(s)
    for table, col, decl in migrations:
        have = {r[1] for r in mem.execute(f"PRAGMA table_info({table})")}
        if have and col not in have:
            mem.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    mem.row_factory = sqlite3.Row
    if after:
        after(mem)
    mem.commit()
    return mem


def _cached_fx(plan) -> dict:
    """The cached USD/INR rate however old, else the config fallback."""
    try:
        with open(plan.FX_CACHE) as f:
            d = json.load(f)
        float(d["usd_inr"])
        return d
    except Exception:  # noqa: BLE001
        return {"usd_inr": plan.FX_FALLBACK,
                "source": "config fallback (no cached quote)", "as_of": None}


# ------------------------------------------------------------- cached prices
def _prices_db(root: str) -> str:
    return os.path.join(root, "data", "prices.db")


def _bars(root: str, ticker: str, start: str | None = None) -> list:
    path = _prices_db(root)
    if not os.path.exists(path):
        return []
    conn = _ro_connect(path)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close, volume FROM ohlcv "
            "WHERE ticker=? AND date>=? AND close IS NOT NULL ORDER BY date",
            (ticker, start or ""))]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _series(root: str, tickers: list, start: str | None = None) -> dict:
    out = {}
    for t in tickers:
        rows = _bars(root, t, start)
        if rows:
            out[t] = [(r["date"], float(r["close"])) for r in rows]
    return out


def _cached_getter(root: str):
    def getter(symbols):
        oldest = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        return {s: v[-1][1] for s, v in _series(root, symbols).items()
                if v[-1][0] >= oldest}
    return getter


def _live_getter(root: str):
    def getter(symbols):
        import prices
        return prices.last_close(symbols, path=_prices_db(root))
    return getter


# ------------------------------------------------------------ envelope bits
def gui_cfg(root: str) -> dict:
    out = dict(DEFAULTS)
    try:
        out.update(config_loader.load(root).get("gui") or {})
    except OSError:
        pass
    return out


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Sources:
    """The files a response was built from, and why any are missing."""

    def __init__(self, root: str):
        self.root = root
        self.stale_h = float(gui_cfg(root)["stale_hours"])
        self.rows: dict = {}
        self.missing: list = []

    def path(self, rel: str) -> str:
        return os.path.join(self.root, rel)

    def use(self, rel: str, writer_cmd: str | None = None) -> bool:
        p = self.path(rel)
        if not os.path.exists(p):
            reason = f"{rel} not written yet — {writer_cmd or 'no command'}"
            if reason not in self.missing:
                self.missing.append(reason)
            return False
        m = os.path.getmtime(p)
        age = max(0.0, (time.time() - m) / 3600)
        self.rows[rel] = {
            "path": rel,
            "mtime": dt.datetime.fromtimestamp(m).astimezone().isoformat(
                timespec="seconds"),
            "age_h": round(age, 1), "stale": age > self.stale_h}
        return True

    def json(self, rel: str, writer_cmd: str, default=None):
        if not self.use(rel, writer_cmd):
            return default
        try:
            with open(self.path(rel)) as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            self.missing.append(f"{rel} cannot be read ({type(e).__name__}) "
                                f"— {writer_cmd}")
            return default

    def jsonl(self, rel: str, writer_cmd: str) -> list | None:
        if not self.use(rel, writer_cmd):
            return None
        out = []
        with open(self.path(rel), errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        return out

    def envelope(self, data, **extra) -> dict:
        rows = sorted(self.rows.values(), key=lambda r: r["path"])
        out = {"ok": True,
               "as_of": max((r["mtime"] for r in rows), default=None),
               "sources": rows, "data": data}
        if self.missing:
            out["reason" if data is None else "missing"] = (
                "; ".join(self.missing) if data is None else self.missing)
        out.update(extra)
        return out


# Which command writes each file, for the "not written yet" reason.
RUN_IN = "bash scripts/run_daily.sh --force"
RUN_US = "bash scripts/run_us.sh --force"
RUN_WK = "bash scripts/run_weekly.sh"
P_EXPORT = "python3 scripts/portfolio.py export"
LEDGER = "register a trade with /buy"


def _name(value: str, what: str = "ticker") -> str:
    v = (value or "").strip()
    if not NAME_RE.match(v) or v.startswith("-") or not v.strip(". "):
        raise ApiError(400, f"invalid {what}")
    return v


def _int(value, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(int(value), hi))
    except (TypeError, ValueError):
        return default


def role(root: str) -> str:
    return module(root, "portfolio", "ro").device_role()


def reader_message(root: str) -> str:
    return module(root, "portfolio", "ro").READER_MSG


def require_writer(root: str) -> None:
    if role(root) != "writer":
        raise ApiError(403, reader_message(root), role="reader")


# =================================================================== status
def version(root: str) -> str | None:
    found = []
    for p in glob.glob(os.path.join(root, "CHANGELOG-v*.md")):
        m = re.search(r"CHANGELOG-v([\d.]+)\.md$", p)
        if m:
            found.append(tuple(int(x) for x in m.group(1).split(".") if x))
    return "v" + ".".join(map(str, max(found))) if found else None


def _commit(root: str) -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _pid_alive(root: str, pid) -> bool:
    return bool(pid) and module(root, "self_update").pid_alive(int(pid))


def run_lock(root: str) -> dict:
    su = module(root, "self_update")
    pid = su.lock_holder(os.path.join(root, su.LOCK))
    return {"pid": pid, "alive": _pid_alive(root, pid)}


def listener(root: str) -> dict:
    """Read the lock file, never flock it: taking the lock even for an
    instant could make a starting listener give up."""
    try:
        with open(os.path.join(root, "out", "telegram_consumer.lock")) as f:
            line = f.readline().strip()
    except OSError:
        return {"alive": False, "mode": None, "pid": None, "since": None}
    m = re.match(r"(\w+) pid=(\d+) (\S+)", line)
    if not m:
        return {"alive": False, "mode": None, "pid": None, "since": None}
    mode, pid, since = m.group(1), int(m.group(2)), m.group(3)
    return {"alive": mode == "listen" and _pid_alive(root, pid),
            "mode": mode, "pid": pid, "since": since}


def _warnings(src: Sources) -> list:
    p = "out/health_warnings.txt"
    if not os.path.exists(src.path(p)):
        return []               # absent means the last self-test was clean
    src.use(p)
    with open(src.path(p), errors="replace") as f:
        return [ln.strip() for ln in f if ln.strip()]


def status(root: str) -> dict:
    src = Sources(root)
    runs = src.jsonl("out/usage.jsonl", RUN_IN)
    return src.envelope({
        "role": role(root),
        "version": version(root),
        "commit": _commit(root),
        "market_status": src.json(
            "out/market_status.json",
            "python3 scripts/market_calendar.py status"),
        "run_lock": run_lock(root),
        "self_update": src.json("out/self_update.json",
                                "bash scripts/self_update.sh --dry-run"),
        "health_warnings": _warnings(src),
        "listener": listener(root),
        "usage_runs": runs[-5:] if runs is not None else None,
        "stale_hours": src.stale_h,
        "about": about(root),
    })


def about(root: str) -> dict:
    """Never the token, only where it is kept."""
    return {"build_hash": _first_line(os.path.join(root, "gui", "dist",
                                                   "BUILD_HASH")),
            "pid": os.getpid(),
            "token_path": os.path.join(root, "out", "gui_token"),
            "disclaimer": "Research automation, not SEBI-registered advice."}


def _report_counts(rep: dict | None) -> dict | None:
    if rep is None:
        return None
    ideas = rep.get("ideas") or []
    return {"date": rep.get("date"), "no_trade_day": rep.get("no_trade_day"),
            "ideas": len(ideas),
            "value_cards": sum(1 for i in ideas if i.get("setup") == "value"),
            "near_misses": len(rep.get("near_misses") or []),
            "exit_alerts": len(rep.get("exit_alerts") or [])}


def _week_usage(runs: list) -> dict:
    since = (dt.date.today() - dt.timedelta(days=6)).isoformat()
    rows = [r for r in runs if str(r.get("date", "")) >= since]
    cl = [r.get("claude") or {} for r in rows]
    return {"since": since, "runs": len(rows),
            "failed": sum(1 for r in rows if not r.get("ok")),
            "turns": sum(int(c.get("turns") or 0) for c in cl),
            "tokens": sum(int(c.get("tokens") or 0) for c in cl),
            "cost_usd": round(sum(float(c.get("cost_usd") or 0)
                                  for c in cl), 4)}


def _events_ahead(news: dict | None, n: int = 5) -> list:
    today = dt.date.today().isoformat()
    ev = ((news or {}).get("events_ahead") or {}).get("events") or []
    return sorted((e for e in ev if str(e.get("date", "")) >= today),
                  key=lambda e: e["date"])[:n]


def _market_of(call: dict) -> str:
    if call.get("section") == "crypto":
        return "crypto"
    return "us" if call.get("currency") == "USD" else "india"


def nearest_calls(rows: list, charts: dict | None, n: int = 5) -> list:
    """The open calls closest to their stop or target, by the last tracked
    price. Distance is in percent of that price; ATR is added when the chart
    file has the ticker. A call with no price or no level is left out."""
    out = []
    for c in rows:
        last = c.get("last_price")
        if not last:
            continue
        levels = [(k, c.get(f)) for k, f in (("stop", "stop_loss"),
                                             ("target", "target_1"))]
        gaps = [(abs(last - v) / last * 100, k, v) for k, v in levels if v]
        if not gaps:
            continue
        pct, which, level = min(gaps)
        chart = _match((charts or {}).get("charts"), c["ticker"])[1] or {}
        atr = chart.get("atr")
        out.append({"id": c["id"], "ticker": c["ticker"],
                    "market": _market_of(c), "status": c["status"],
                    "last_price": last, "currency": c.get("currency") or "INR",
                    "nearest": which, "level": level,
                    "distance_pct": round(pct, 1),
                    "distance_atr": round(abs(last - level) / atr, 1)
                    if atr else None,
                    "updated": c.get("updated")})
    return sorted(out, key=lambda r: r["distance_pct"])[:n]


def _last_runs(runs: list | None) -> list | None:
    if runs is None:
        return None
    latest = {}
    for r in runs:
        latest[r.get("kind")] = r
    return [{"kind": k, "date": r.get("date"), "ok": r.get("ok"),
             "wall_s": r.get("wall_s"),
             "turns": (r.get("claude") or {}).get("turns")}
            for k, r in latest.items() if k]


def today(root: str) -> dict:
    src = Sources(root)
    ctx = src.json("out/market_context.json", RUN_IN) or {}
    reports = {
        "india": _report_counts(src.json("out/report.json", RUN_IN)),
        "us": _report_counts(src.json("out/report_us.json", RUN_US))}
    capital = src.json("out/capital.json", "python3 scripts/plan.py capital")
    news = src.json("out/news.json", RUN_IN)
    ipo_doc = src.json("out/ipo.json", "python3 scripts/ipo.py calendar")
    runs = src.jsonl("out/usage.jsonl", RUN_IN)
    book = _portfolio_data(root, src, live=False)
    tg = module(root, "send_telegram")
    charts = src.json("out/charts.json", "python3 scripts/chart.py run")
    calls_open = open_by_market = near = None
    if src.use("data/calls.db", RUN_IN):
        rows = _query(
            src.path("data/calls.db"),
            "SELECT * FROM calls WHERE close_date IS NULL AND "
            "COALESCE(tier,'published')='published' AND "
            "COALESCE(tracked,1)=1 AND status IN ('PENDING','TRIGGERED')")
        calls_open, open_by_market = {}, {}
        for r in rows:
            calls_open[r["status"]] = calls_open.get(r["status"], 0) + 1
            m = _market_of(r)
            open_by_market[m] = open_by_market.get(m, 0) + 1
        near = nearest_calls(rows, charts)
    today_iso = dt.date.today().isoformat()
    live_ipos = ipo_rows = None
    if ipo_doc is not None:
        ipo_rows = [
            {k: i.get(k) for k in ("name", "open_date", "close_date",
                                   "listing_date", "verdict_final")}
            | {"doc_status": (i.get("doc_check") or {}).get("doc_status")}
            for i in ipo_doc.get("ipos") or []
            if str(i.get("close_date") or "9999") >= today_iso]
        live_ipos = len(ipo_rows)
    return src.envelope({
        "market_status": src.json(
            "out/market_status.json",
            "python3 scripts/market_calendar.py status"),
        "regimes": {"live": ctx.get("regimes"),
                    "mechanical": ctx.get("regime_mechanical"),
                    "shadow_breadth": (ctx.get("nse") or {}).get(
                        "breadth_regime_shadow")} if ctx else None,
        "reports": reports,
        "capital": capital,
        "portfolio": None if book is None else {
            "totals": book["totals"], "day_change": book["day_change"]},
        "open_calls": calls_open,
        "open_calls_by_market": open_by_market,
        "nearest_calls": near,
        "indices": ctx.get("indices"),
        "last_runs": _last_runs(runs),
        "ipos": ipo_rows,
        "events": _events_ahead(news),
        "live_ipos": live_ipos,
        # the three sources Telegram's SYSTEM HEALTH block counts: advisory
        # tests alone read "No warnings" while the backup was off
        "health": {"warnings": _warnings(src) + tg.self_update_health()
                   + tg.backup_health_lines(root),
                   "self_update": src.json(
                       "out/self_update.json",
                       "bash scripts/self_update.sh --dry-run")},
        "usage_week": _week_usage(runs) if runs is not None else None,
    })


# =================================================================== reports
REPORTS = {"india": ("report.json", RUN_IN), "us": ("report_us.json", RUN_US),
           "weekly": ("week_ahead.json", RUN_WK)}


def _archive_dates(root: str, fname: str) -> list:
    hits = glob.glob(os.path.join(root, "out", "archive", "*", fname))
    dates = (os.path.basename(os.path.dirname(p)) for p in hits)
    return sorted((d for d in dates if DATE_RE.match(d)), reverse=True)


def _day_dir(root: str, date: str | None) -> str:
    if not date:
        return "out"
    if not DATE_RE.match(date):
        raise ApiError(400, "date must be YYYY-MM-DD")
    d = os.path.join("out", "archive", date)
    _inside(os.path.join(root, d), os.path.join(root, "out"))
    return d


def _report_blocks(root: str, kind: str, base: str, doc: dict,
                   src: Sources) -> dict:
    """What send_telegram.py puts around the report JSON. Read from the same
    files and worded by the same functions, so nothing is re-derived in the
    frontend. For a past date only what that day archived is shown."""
    tg = module(root, "send_telegram")
    live = base == "out"

    def read(name, cmd):
        rel = f"{base}/{name}"
        if not os.path.exists(src.path(rel)):
            return None
        return src.json(rel, cmd)

    out = {"archived": not live, "notices": [],
           "stage_labels": {"india": tg.STAGE_LABELS,
                            "us": tg.STAGE_LABELS_US,
                            "weekly": tg.STAGE_LABELS_WEEK}[kind],
           "gate_labels": tg.GATE_WEEKLY if kind == "weekly"
           else tg.GATE_SHORT,
           "world_channels": tg.WORLD_CHANNEL}
    cap = doc.get("capital") or (read("capital.json", "plan.py capital")
                                 if kind != "weekly" else None)
    if cap and cap.get("capital_inr"):
        out["capital"] = dict(cap, how=tg.CAPITAL_HOW.get(cap.get("source"),
                                                          ""))
    if live:
        notes = tg.update_lines()
        notes += tg.health_warning_lines(
            tg.self_update_health()
            + (tg.backup_health_lines(root) if kind == "india" else []))
        # the weekly message ends with usage, not the daily lite-mode line
        notes += tg.usage_lines() if kind == "weekly" else tg.lite_lines(kind)
        out["notices"] = [n.strip() for n in notes]
    if kind == "india":
        ctx = read("market_context.json", RUN_IN) or {}
        out["news_blind"] = bool((ctx.get("data_quality")
                                  or {}).get("news_blind"))
        out["cheap_etfs"] = tg.cheap_etfs(read("intl.json",
                                               "python3 scripts/intl.py"))
        out["ipo"] = read("ipo.json", "python3 scripts/ipo.py calendar")
        out["rebalance"] = (read("value.json", "python3 scripts/value.py")
                            or {}).get("rebalance") or []
    if kind == "us":
        status_ = read("market_status.json",
                       "python3 scripts/market_calendar.py status") or {}
        out["us_session"] = status_.get("us_session")
        out["intl"] = read("intl.json", "python3 scripts/intl.py analyse")
        out["compliance"] = read("compliance.json",
                                 "python3 scripts/compliance.py")
    if kind == "weekly":
        sc = read("scorecard.json", RUN_WK)
        att = read("attribution.json", RUN_WK)
        out["attribution"] = att
        if (att or {}).get("diagnose", {}).get("rows"):
            out["diagnose_summary"] = module(
                root, "attribution").diagnose_summary(att["diagnose"])
        out["intl"] = read("intl.json", "python3 scripts/intl.py analyse")
        out["compliance"] = read("compliance.json",
                                 "python3 scripts/compliance.py")
        out["risk"] = read("risk.json", "python3 scripts/risk.py analyse")
        news = read("news.json", RUN_IN) if live else None
        out["events_ahead"] = (news or {}).get("events_ahead")
        if sc:
            out["health_verdict"] = tg.health_verdict(sc)
            if sc.get("funnel_week"):
                out["funnel_verdict"] = tg.funnel_verdict(sc["funnel_week"])
    return out


def report(root: str, kind: str, date: str | None = None) -> dict:
    if kind not in REPORTS:
        raise ApiError(404, "report is one of india, us, weekly")
    fname, cmd = REPORTS[kind]
    src = Sources(root)
    base = _day_dir(root, date)
    doc = src.json(f"{base}/{fname}", cmd)
    data = None
    if doc is not None:
        data = {"report": doc}
        if kind == "weekly":
            data["scorecard"] = src.json(f"{base}/scorecard.json", cmd)
        data["blocks"] = _report_blocks(root, kind, base, doc, src)
    return src.envelope(data, date=date, archive_dates=_archive_dates(
        root, fname))


def _match(table: dict | None, ticker: str):
    """(key, value) for a ticker in a {ticker: x} map, ignoring the suffix."""
    table, key = table or {}, ticker.upper()
    if key in table:
        return key, table[key]
    for k, v in table.items():
        if k.upper().split(".")[0] == key.split(".")[0]:
            return k, v
    return None, None


def idea(root: str, ticker: str) -> dict:
    t = _name(ticker).upper()
    src = Sources(root)
    reports = [r for r in (src.json("out/report.json", RUN_IN),
                           src.json("out/report_us.json", RUN_US)) if r]
    card, near = module(root, "portfolio").card_for(t, reports)
    full = (card or {}).get("ticker") or t
    charts = src.json("out/charts.json", "python3 scripts/chart.py run") or {}
    key, chart = _match(charts.get("charts"), full)
    full = key or full
    life = src.json("out/lifecycle.json",
                    "python3 scripts/lifecycle.py build") or {}
    lkey, dossier = _match(life.get("assets"), full)
    full = key or lkey or full
    research = None
    base = full.upper()
    if NAME_RE.match(base):
        for cand in dict.fromkeys([base, base + ".NS"]):
            rel = f"out/research_cache/{cand}.json"
            if os.path.exists(src.path(rel)):
                research = src.json(rel, RUN_IN)
                break
    news = src.json("out/news.json", RUN_IN) or {}
    stem = full.upper().split(".")[0]
    stories = [c for c in news.get("clusters") or []
               if any(str(x).upper().split(".")[0] == stem
                      for x in (c.get("holdings") or [])
                      + (c.get("candidates") or []))]
    gate = None
    pre = src.json("out/pre_gate.json", RUN_IN) or {}
    for market, block in (pre.get("markets") or pre).items():
        if not isinstance(block, dict):
            continue
        for d in block.get("dropped") or []:
            if str(d.get("ticker", "")).upper().split(".")[0] == stem:
                gate = {"market": market, "kept": False, "why": d.get("why")}
        if any(str(k).upper().split(".")[0] == stem
               for k in block.get("kept") or []):
            gate = {"market": market, "kept": True, "why": None}
    shadow = None
    if src.use("data/calls.db", RUN_IN):
        rows = _query(src.path("data/calls.db"),
                      "SELECT * FROM chart_shadow WHERE UPPER(ticker)=? "
                      "ORDER BY pub_date DESC LIMIT 1", (full.upper(),))
        shadow = rows[0] if rows else None
    data = {"ticker": full, "idea": card, "near_miss": near,
            "chart": chart,
            "chart_line": _match(charts.get("lines"), full)[1],
            "dossier": dossier, "research": research, "news": stories,
            "pre_gate": gate, "chart_shadow": shadow}
    return src.envelope(data)


def _sma(closes: list, n: int) -> list:
    out, total = [], 0.0
    for i, c in enumerate(closes):
        total += c
        if i >= n:
            total -= closes[i - n]
        out.append(round(total / n, 4) if i >= n - 1 else None)
    return out


def prices(root: str, ticker: str, rng: str = "1y", fetch: bool = False) -> dict:
    t = _name(ticker).upper()
    if rng not in RANGES:
        raise ApiError(400, "range is one of " + ", ".join(RANGES))
    src = Sources(root)
    pf = module(root, "portfolio")
    cands = pf.symbol_candidates(t)
    if "." not in t and not t.endswith("-USD"):
        # the exchange-suffixed symbol first: a bare NSE name is not on the
        # price source, and ?fetch=1 wasted a request finding that out
        cands = list(dict.fromkeys(
            pf.symbol_candidates(pf.normalize(t)[0]) + cands))
    note = None
    if fetch:
        import prices as store
        start = (dt.date.today() - dt.timedelta(days=760)).isoformat()
        got = {}
        for c in cands:
            got = store.frames([c], start=start, path=_prices_db(root))
            if got:
                break
        note = "fetched from the price source for this request"
        if not got:
            note = "a fetch was tried and returned nothing"
    symbol, bars = t, []
    if src.use("data/prices.db", RUN_IN):
        for c in cands:
            bars = _bars(root, c)
            if bars:
                symbol = c
                break
    if not bars:
        if not src.missing:
            src.missing.append(f"data/prices.db holds no bars for {t} — "
                               f"request with ?fetch=1")
        return src.envelope(None, fetched=fetch, note=note)
    closes = [b["close"] for b in bars]
    for n in (20, 50, 200):
        for b, v in zip(bars, _sma(closes, n)):
            b[f"dma{n}"] = v
    return src.envelope({"ticker": t, "symbol": symbol, "range": rng,
                         "bars": bars[-RANGES[rng]:],
                         "sessions_stored": len(bars)},
                        fetched=fetch, note=note)


def charts(root: str) -> dict:
    src = Sources(root)
    return src.envelope(src.json("out/charts.json",
                                 "python3 scripts/chart.py run"))


# ===================================================================== calls
def _query(path: str, sql: str, args: tuple = ()) -> list:
    conn = _ro_connect(path)
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []       # a ledger that predates the table
        raise
    finally:
        conn.close()


PRE_EPOCH = "pre-epoch"


def _days_held(c: dict) -> int | None:
    """Days from the fill to the close (or to today while it is open)."""
    if not c.get("trigger_date"):
        return None
    try:
        start = dt.date.fromisoformat(c["trigger_date"][:10])
        end = (dt.date.fromisoformat(c["close_date"][:10])
               if c.get("close_date") else dt.date.today())
    except ValueError:
        return None
    return (end - start).days


def calls(root: str, market: str | None = None, status_: str | None = None,
          epoch: str | None = None, limit=200) -> dict:
    src = Sources(root)
    if not src.use("data/calls.db", RUN_IN):
        return src.envelope(None)
    db = src.path("data/calls.db")
    where, args = [], []
    if market:
        m = {"india": "COALESCE(currency,'INR')='INR' AND section!='crypto'",
             "us": "currency='USD' AND section!='crypto'",
             "crypto": "section='crypto'"}.get(market)
        if not m:
            raise ApiError(400, "market is one of india, us, crypto")
        where.append(m)
    if status_:
        where.append("status=?")
        args.append(status_.upper())
    current = str(config_loader.load(root).get("ruleset_version") or "") or None
    if epoch == "current":
        epoch = current
    if epoch:
        where.append("COALESCE(ruleset_version,?)=?")
        args += [PRE_EPOCH, epoch]
    sql = "SELECT * FROM calls"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY pub_date DESC, id DESC LIMIT ?"
    rows = _query(db, sql, tuple(args) + (_int(limit, 200, 1, 2000),))
    adj: dict = {}
    for a in _query(db, "SELECT * FROM call_adjustments ORDER BY ex_date"):
        adj.setdefault(a["call_id"], []).append(a)
    for r in rows:
        r["adjustments"] = adj.get(r["id"], [])
        r["market"] = _market_of(r)
        r["days_held"] = _days_held(r)
    # the summary covers the chosen epoch and market, whatever the status
    # filter says, and never adds one market to another
    sql = "SELECT * FROM calls WHERE COALESCE(tier,'published')='published' " \
          "AND COALESCE(tracked,1)=1"
    every = _query(db, sql + (" AND COALESCE(ruleset_version,?)=?"
                              if epoch else ""),
                   (PRE_EPOCH, epoch) if epoch else ())
    sc = module(root, "scorecard")
    summary = {m: sc.closed_summary([c for c in every if _market_of(c) == m])
               for m in sorted({_market_of(c) for c in every})
               if not market or m == market}
    epochs = [r["e"] for r in _query(
        db, "SELECT DISTINCT COALESCE(ruleset_version,?) e FROM calls "
            "ORDER BY e", (PRE_EPOCH,))]
    return src.envelope({"calls": rows, "epochs": epochs, "summary": summary,
                         "current_epoch": current})


def call(root: str, call_id) -> dict:
    src = Sources(root)
    if not str(call_id).isdigit():
        raise ApiError(404, "no such call")
    if not src.use("data/calls.db", RUN_IN):
        return src.envelope(None)
    db, cid = src.path("data/calls.db"), (int(call_id),)
    rows = _query(db, "SELECT * FROM calls WHERE id=?", cid)
    if not rows:
        raise ApiError(404, "no such call")
    shadow = _query(db, "SELECT * FROM chart_shadow WHERE call_id=?", cid)
    return src.envelope({
        "call": rows[0],
        "adjustments": _query(
            db, "SELECT * FROM call_adjustments WHERE call_id=? "
                "ORDER BY ex_date", cid),
        "chart_shadow": shadow[0] if shadow else None})


def scorecard_groups(root: str, rows: list) -> list:
    """One entry per ruleset epoch and market; neither is ever pooled."""
    sc = module(root, "scorecard")
    keyed: dict = {}
    for c in rows:
        keyed.setdefault((c.get("ruleset_version") or PRE_EPOCH,
                          _market_of(c)), []).append(c)
    current = str(config_loader.load(root).get("ruleset_version") or "")
    return [{"epoch": e, "market": m, "current": e == current,
             **sc.closed_summary(cs),
             "r_distribution": sc.r_distribution(cs)}
            for (e, m), cs in sorted(
                keyed.items(),
                key=lambda kv: (kv[0][0] != current, kv[0]))]


def scorecard(root: str) -> dict:
    src = Sources(root)
    doc = src.json("out/scorecard.json", RUN_WK)
    groups = None
    if src.use("data/calls.db", RUN_IN):
        groups = scorecard_groups(root, _query(
            src.path("data/calls.db"),
            "SELECT * FROM calls WHERE COALESCE(tier,'published')='published' "
            "AND COALESCE(tracked,1)=1"))
    if doc is None and groups is None:
        return src.envelope(None)
    invariants = None
    if doc is not None:
        broken = doc.get("integrity_warnings") or []
        invariants = [{"name": "Cumulative closed counts never shrink",
                       "ok": not broken, "detail": "; ".join(broken) or None}]
    return src.envelope({"groups": groups or [], "invariants": invariants,
                         "week_ending": (doc or {}).get("week_ending"),
                         "weekly": doc})


def attribution(root: str) -> dict:
    src = Sources(root)
    doc = src.json("out/attribution.json", RUN_WK)
    diag = None
    if src.use("out/portfolio.json", P_EXPORT):
        diag = module(root, "attribution").diagnose(print_out=False)
    data = None if doc is None and diag is None else {
        "weekly": doc, "diagnose": diag,
        "summary": module(root, "attribution").diagnose_summary(diag)
        if diag else None}
    return src.envelope(data)


def shadow(root: str) -> dict:
    src = Sources(root)
    if not src.use("data/calls.db", RUN_IN):
        return src.envelope(None)
    funnel = src.jsonl("data/funnel.jsonl", RUN_IN) or []
    sr_checks: list = []
    closes = dict(_series(root, ["^NSEI"]).get("^NSEI") or [])
    if closes:
        src.use("data/prices.db")
    conn = _ro_connect(src.path("data/calls.db"))
    try:
        sr = module(root, "shadow_review")
        try:
            data = sr.review(conn, funnel, closes)
            sr_checks = sr.per_check_summary(sr.closed_shadow_rows(conn))
        except sqlite3.OperationalError:
            data = {"chart_shadow": sr.chart_shadow_summary([]),
                    "breadth_shadow": sr.breadth_disagreements(funnel, closes)}
    finally:
        conn.close()
    chart = data["chart_shadow"]
    data["chart_shadow"] = {
        "would_block": sr.gated(chart["would_block"]),
        "would_pass": sr.gated(chart["would_pass"]),
        "recommendation": chart["recommendation"]}
    data["checks"] = sr_checks
    data["min_group"] = sr.MIN_GROUP
    return src.envelope(data)


# ================================================================= portfolio
def allocation(pos: list, usd_inr: float) -> dict:
    """Weights by holding and by market, in rupees."""
    def inr_value(p):
        v = p.get("market_value") or p["invested"]
        return v * usd_inr if p["currency"] == "USD" else v

    total = sum(inr_value(p) for p in pos)
    if not total:
        return {"by_holding": [], "by_market": [], "usd_inr": None}
    markets: dict = {}
    for p in pos:
        m = ("Crypto" if p["ticker"].endswith("-USD")
             else "US" if p["currency"] == "USD" else "India")
        markets[m] = markets.get(m, 0.0) + inr_value(p)
    holding = [{"label": p["ticker"],
                "weight_pct": round(100 * inr_value(p) / total, 1)}
               for p in pos]
    return {"by_holding": sorted(holding, key=lambda r: -r["weight_pct"]),
            "by_market": [{"label": k, "weight_pct": round(100 * v / total, 1)}
                          for k, v in sorted(markets.items(),
                                             key=lambda kv: -kv[1])],
            "usd_inr": usd_inr if any(p["currency"] == "USD"
                                      for p in pos) else None}


def _portfolio_data(root: str, src: Sources, live: bool) -> dict | None:
    if not src.use("data/portfolio.db", LEDGER):
        return None
    mode = "live" if live else "ro"
    pf = module(root, "portfolio", mode)
    pos = pf.positions(with_prices=True)
    hol = module(root, "market_calendar").load_holidays(
        "nse_holidays.csv",
        tuple(os.path.join(root, d) for d in ("calendar", "data")))
    pf.annotate_ipo_windows(pos, holidays=hol)
    series = {}
    for p in pos:
        for c in pf.symbol_candidates(p["ticker"]):
            s = _series(root, [c]).get(c)
            if s:
                series[p["ticker"]] = s
                break
    if series:
        src.use("data/prices.db")
    for p in pos:
        p["lot_rows"] = pf.lots_for(p["ticker"])
        s = series.get(p["ticker"])
        p["price_as_of"] = s[-1][0] if s else None
    plan_mod = module(root, "plan", mode)
    fy = plan_mod.realised_this_fy()
    fx = float(_cached_fx(plan_mod)["usd_inr"])
    totals = pf.totals_by_currency(pos)
    wallet = pf._wallet_snapshot()
    return {"positions": pos, "totals": totals,
            "day_change": pf.day_change(pos, series),
            "wallet": wallet, "realized": pf.realized_summary(),
            "realized_fy": {
                "fy": fy["fy"], "sales": fy["sales"],
                "inr": round(sum(fy["buckets"].values())
                             - fy["crypto_losses_unusable"], 2)},
            "allocation": allocation(pos, fx),
            "unresolved_prices": [p["ticker"] for p in pos
                                  if p.get("price_source") == "UNRESOLVED"],
            "prices": "fetched" if live else "local price cache"}


def portfolio(root: str, live: bool = False) -> dict:
    src = Sources(root)
    return src.envelope(_portfolio_data(root, src, live))


def _entry_row(pf, conn, e: dict) -> dict:
    r, k = e["row"], e["kind"]
    row = {"id": f"{k}{e['id']}", "kind": {"T": "trade", "C": "cash",
                                          "I": "ipo"}[k],
           "voided": bool(e["voided_at"]), "voided_at": e["voided_at"],
           "text": pf.plain(pf.entry_line(conn, e))}
    if k == "T":
        link = pf._cash_link(conn, e["id"])
        row.update(date=r["txn_date"], ticker=r["ticker"], side=r["side"],
                   qty=r["qty"], price=r["price"], purpose=r["purpose"],
                   currency=r["currency"] or "INR",
                   value=round(r["qty"] * r["price"], 2),
                   linked_id=f"C{link}" if link else None)
    elif k == "C":
        row.update(date=r["txn_date"], currency=r["currency"] or "INR",
                   amount=r["amount"], type=r["kind"], note=r["note"],
                   linked_id=f"T{r['txn_id']}" if r["txn_id"] else None)
    else:
        row.update(date=r["applied_on"], name=r.get("name"),
                   currency="INR", amount=r.get("amount_blocked"),
                   release_by=r.get("release_by"),
                   status=r.get("status", "open"), linked_id=None)
    return row


def ledger(root: str, kind: str = "all", voided=False, n=200) -> dict:
    kinds = {"trades": {"T"}, "cash": {"C"}, "ipo": {"I"},
             "all": {"T", "C", "I"}}.get(kind)
    if kinds is None:
        raise ApiError(400, "kind is one of trades, cash, ipo, all")
    src = Sources(root)
    have = src.use("data/portfolio.db", LEDGER)
    apps = os.path.exists(src.path("data/ipo_applications.json"))
    if apps:
        src.use("data/ipo_applications.json")
    if not have and not apps:
        return src.envelope(None)
    pf = module(root, "portfolio")
    conn = pf._ledger()
    entries = pf.ledger_entries(conn, kinds, bool(voided),
                                _int(n, 200, 1, 5000))
    return src.envelope({"entries": [_entry_row(pf, conn, e)
                                     for e in entries]})


def tax(root: str, fy: str | None = None) -> dict:
    if fy and not (FY_RE.match(fy) and
                   int(fy[5:]) == (int(fy[:4]) + 1) % 100):
        raise ApiError(400, "fy looks like 2026-27")
    src = Sources(root)
    if not src.use("data/portfolio.db", LEDGER):
        return src.envelope(None)
    plan_ = module(root, "plan")
    data = plan_.taxbook_data(fy)
    data["sales_rows"] = plan_.realised_sales(data["fy"])
    this = plan_.fy_of(dt.date.today().isoformat())
    seen = {this, data["fy"]}
    for r in _query(src.path("data/portfolio.db"),
                    "SELECT DISTINCT txn_date d FROM txns "
                    "WHERE side='SELL' AND voided_at IS NULL"):
        seen.add(plan_.fy_of(r["d"]))
    data["years"] = sorted(seen, reverse=True)
    near = [p for p in module(root, "portfolio").positions(with_prices=False)
            if 0 < (p.get("days_to_ltcg") or 0) <= NEAR_LONG_TERM_DAYS]
    data["near_long_term"] = [
        {"ticker": p["ticker"], "qty": p["qty"],
         "days_to_long_term": p["days_to_ltcg"], "first_buy": p["first_buy"]}
        for p in sorted(near, key=lambda p: p["days_to_ltcg"])]
    data["near_days"] = NEAR_LONG_TERM_DAYS
    tax_cfg = config_loader.load(root).get("costs", {}).get("tax", {})
    data["rates"] = {k: v for k, v in tax_cfg.items()
                     if isinstance(v, (int, float))}
    return src.envelope(data)


def intl_routes(root: str, amount) -> dict:
    """intl.py routes AMOUNT, as data."""
    value_ = _number(amount, "amount")
    if value_ > 1e9:
        raise ApiError(400, "amount is too large")
    src = Sources(root)
    src.use(config_loader.TRACKED)
    mod = module(root, "intl")
    return src.envelope({"amount_inr": value_,
                         "routes": mod.ranked_routes(value_)})


def risk(root: str) -> dict:
    src = Sources(root)
    return src.envelope(src.json("out/risk.json",
                                 "python3 scripts/risk.py analyse"))


def intl(root: str) -> dict:
    src = Sources(root)
    return src.envelope(src.json("out/intl.json",
                                 "python3 scripts/intl.py analyse"))


def compliance(root: str) -> dict:
    src = Sources(root)
    if not src.use("out/portfolio.json", P_EXPORT):
        return src.envelope(None)
    if os.path.exists(src.path("data/compliance.db")):
        src.use("data/compliance.db")
    c = module(root, "compliance")
    return src.envelope({"status": c.status_obj(),
                         "schedule_fa": c.schedule_fa()})


# ======================================================================= ipo
def _plain(fragment: str) -> str:
    """Telegram HTML back to plain text."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def ipo_view(root: str, i: dict) -> dict:
    """One IPO as the two Telegram cards show it, in their order."""
    st = module(root, "send_telegram")
    dc = i.get("doc_check") or {}
    read = st._doc_read(dc)
    facts = dc.get("facts") or {}

    def fact(label, f, money):
        return {"label": label, "value": st._fv(f, money),
                "verified": f.get("status") == "verified",
                "page": f.get("page"), "quote": f.get("quote"),
                "reason": f.get("reason") or None}

    margins = next((c.get("margins") or [] for c in dc.get("checks") or []
                    if str(c.get("name", "")).startswith("PAT margin")), [])
    pat = []
    for per in dc.get("periods") or []:
        f = facts.get(f"pat.{per}")
        if f and f.get("status") == "verified":
            pat.append({"period": per, "value": st._fv(f, True),
                        "margin_pct": dict(margins).get(per)})
    pe = dc.get("pe_at_upper_band")
    pe_verified = pe is not None and (facts.get("eps_basic") or {}).get(
        "status") == "verified"
    if not pe_verified:
        pe = i.get("pe_at_upper_band")
    analyst = dc.get("verdict_original")
    verdict = i.get("verdict")
    return {
        "name": i.get("name"), "exchange": i.get("exchange"),
        "open_date": i.get("open_date"), "close_date": i.get("close_date"),
        "listing_date": i.get("listing_date"),
        "band_low": i.get("price_band_low"),
        "band_high": i.get("price_band_high"),
        "lot_size": i.get("lot_size"), "lot_cost_inr": i.get("lot_cost_inr"),
        "affordable": i.get("affordable"),
        "budget_fit": i.get("affordability") or i.get("verdict_final"),
        "budget_reason": i.get("affordability_reason"),
        "verdict": verdict,
        "analyst_verdict": analyst if analyst and analyst != verdict else None,
        "gate_reason": dc.get("gate_reason"),
        "doc": {"read": read, "status": dc.get("doc_status"),
                "reason": None if read else _plain(
                    st.doc_reason(dc, i.get("name") or "NAME")),
                "type": dc.get("doc_type"), "date": dc.get("doc_date"),
                "url": dc.get("doc_url"),
                "matched_name": dc.get("matched_name"),
                "facts_verified": dc.get("facts_verified"),
                "facts_total": dc.get("facts_total"),
                "differs": dc.get("differs")},
        "fact_groups": [{"title": g, "facts": [fact(*r) for r in rows]}
                        for g, rows in st.fact_sheet(dc)],
        "peers": dc.get("peers") or [], "checks": dc.get("checks") or [],
        "risks": dc.get("risks") or [],
        "web_vs_doc": [d for d in dc.get("web_vs_doc") or []
                       if d.get("status") != "match"],
        "pre_ipo": dc.get("pre_ipo") or [],
        "pe_at_upper_band": pe, "pe_from_document": bool(pe_verified),
        "pat": pat,
        "gmp": None if i.get("gmp") is None else {
            "value": i["gmp"], "source": i.get("gmp_source") or "not stated"},
        "thesis": i.get("thesis"), "red_flags": i.get("red_flags"),
        "what_would_change_it": i.get("what_would_change_it"),
        "data_problems": i.get("data_problems") or []}


def ipo(root: str) -> dict:
    src = Sources(root)
    cal = src.json("out/ipo.json", "python3 scripts/ipo.py calendar")
    analysis = src.json("out/ipo_analysis.json", RUN_IN)
    log = src.jsonl("data/ipo_log.jsonl", RUN_IN) or []
    docs = src.json("out/ipo_docs/index.json", "python3 scripts/ipo.py docs")
    if os.path.exists(src.path("data/ipo_applications.json")):
        src.use("data/ipo_applications.json")
    mod = module(root, "ipo")
    latest = {}
    for r in log:
        if r.get("name"):
            latest[r["name"]] = r
    apps = mod.open_applications()
    data = {"calendar": cal, "analysis": analysis,
            "ipos": [ipo_view(root, i) for i in (cal or {}).get("ipos") or []],
            "gates": list(latest.values()), "documents": docs,
            "open_applications": apps,
            "budget": {
                "max_application_inr": mod.IPO_CFG.get(
                    "max_application_inr", 20000),
                "blocked_inr": round(sum(a.get("amount_blocked", 0)
                                         for a in apps), 2)}}
    return src.envelope(data)


def ipo_why(root: str, name: str) -> dict:
    n = _name(name, "name")
    src = Sources(root)
    steps = module(root, "ipo_doc").diagnose(n, fetch=False)
    return src.envelope({"name": n, "steps": steps})


# ============================================= value, markets, pipeline
def value_rows(root: str, screen: dict | None, tranches: list,
               reports: list, dossiers: dict, today: str) -> list:
    """The value book: every name published or passing today's screen."""
    vm = module(root, "value")
    costs = module(root, "costs")
    cap = float(vm.VCFG.get("max_plausible_upside_pct", 60))
    screened = {c["ticker"]: c for c in (screen or {}).get("candidates") or []}
    ideas: dict = {}
    for rep in reports:
        for i in (rep or {}).get("ideas") or []:
            if i.get("setup") == "value" or i.get("section") == "value":
                ideas[i.get("ticker")] = i
    held: dict = {}
    for r in tranches:
        if (r.get("setup") or "value") == "value":
            held.setdefault(r["ticker"], []).append(r)
    firsts = [dict(min(rs, key=lambda r: (r.get("pub_date") or "",
                                          r.get("tranche_no") or 0)))
              for rs in held.values()]
    ltcg = float(config_loader.load(root)["costs"]["tax"]["ltcg_equity_pct"])
    alerts = {a["ticker"]: a["line"] for a in vm.method_alerts(
        firsts, dossiers, ltcg, today)} if dossiers else {}
    out = []
    for tk in list(held) + [t for t in screened if t not in held]:
        cand, idea = screened.get(tk), ideas.get(tk)
        rows = held.get(tk) or []
        fv = (cand or {}).get("fair_value")
        block = (idea or {}).get("value") or {}
        mid = block.get("fair_mid") or (fv or {}).get("mid")
        low = block.get("fair_low") or (fv or {}).get("low")
        high = block.get("fair_high") or (fv or {}).get("high")
        method, as_of = None, None
        if block.get("fair_mid"):
            method = ("adjusted by the analyst"
                      if block.get("adjusted") else "latest EPS x median P/E")
            as_of = idea.get("date") or (screen or {}).get("as_of")
        elif fv:
            method = (f"{fv.get('eps_basis') or 'latest'} EPS x own and "
                      f"sector median P/E")
            as_of = (screen or {}).get("as_of")
        elif rows:
            latest = max(rows, key=lambda r: r.get("pub_date") or "")
            mid, as_of = latest.get("fair_mid"), latest.get("pub_date")
            method = "midpoint stored at publication"
        price, price_as_of = (cand or {}).get("price"), (screen or {}).get(
            "as_of")
        if price is None and rows:
            latest = max(rows, key=lambda r: r.get("updated") or "")
            price, price_as_of = latest.get("last_price"), latest.get(
                "updated")
        flags = []
        up = (fv or {}).get("after_tax_upside_pct")
        if up is not None and up > cap:
            flags.append(f"fair value likely distorted (+{up:g}% after tax, "
                         f"above the {cap:g}% plausible cap)")
        if tk in alerts:
            flags.append(alerts[tk])
        if (idea or {}).get("value_cap_flag"):
            flags.append(idea["value_cap_flag"])
        verdict = None
        if fv is not None:
            # without the analyst's thesis-break the last rule cannot be
            # judged, so it is not reported as a failure of the numbers
            why = costs.value_verdict(
                idea or {"thesis_break": "not judged by the analyst yet"},
                dossiers.get(tk), fv, vm.VCFG)
            verdict = why or ("passes every value gate" if idea
                              else "passes the numbers; not judged by the "
                                   "analyst today")
        out.append({
            "ticker": tk,
            "name": (cand or idea or (rows[0] if rows else {})).get("name"),
            "published": bool(rows), "price": price,
            "price_as_of": price_as_of,
            "fair_low": low, "fair_mid": mid, "fair_high": high,
            "method": method, "fair_as_of": as_of,
            "margin_of_safety_pct": vm.margin_of_safety_pct(price, mid),
            "after_tax_upside_pct": up,
            "tranches": vm.tranche_state(rows, (cand or {}).get("plan")),
            "verdict": verdict, "flags": flags,
            "notes": (cand or {}).get("flags") or []})
    return out


def value(root: str) -> dict:
    src = Sources(root)
    doc = src.json("out/value.json", "python3 scripts/value.py")
    tranches = None
    if src.use("data/calls.db", RUN_IN):
        tranches = _query(src.path("data/calls.db"),
                          "SELECT * FROM value_tranches ORDER BY pub_date "
                          "DESC, ticker, tranche_no")
    if doc is None and tranches is None:
        return src.envelope(None)
    reports = [src.json(f"out/{f}", cmd) for f, cmd in
               (("report.json", RUN_IN), ("report_us.json", RUN_US))]
    dossiers = module(root, "value").load_dossiers()
    return src.envelope({
        "screen": doc, "tranches": tranches,
        "rows": value_rows(root, doc, tranches or [], reports, dossiers,
                           dt.date.today().isoformat()),
        "rebalance": (doc or {}).get("rebalance") or []})


def market_movers(root: str) -> dict | None:
    """/most, as data."""
    term = module(root, "terminal")
    cache = module(root, "pricecache").load(term._cache_path())
    if not cache.get("tickers"):
        return None
    out = {"as_of": cache.get("as_of"), "markets": {}}
    for market, rows in term.movers(cache).items():
        if not rows:
            continue
        out["markets"][market] = {"names": len(rows), **{
            kind: [{"ticker": r[0], "chg_1d_pct": round(r[1], 2),
                    "volume_x": round(r[2], 1), "close": r[3]} for r in top]
            for kind, top in term.top_movers(rows).items()}}
    return out


def markets(root: str) -> dict:
    src = Sources(root)
    ctx = src.json("out/market_context.json", RUN_IN)
    news = src.json("out/news.json", RUN_IN)
    earnings = src.json("out/earnings.json",
                        "python3 scripts/earnings.py scan")
    official = src.json("out/official.json",
                        "python3 scripts/official.py run")
    if ctx is None and news is None and earnings is None and official is None:
        return src.envelope(None)
    week = src.json("out/week_ahead.json", RUN_WK)
    fx = src.json("out/fx_rate.json", RUN_IN)
    movers = None
    if src.use("out/price_cache.json", RUN_IN):
        movers = market_movers(root)
    return src.envelope({"context": ctx, "news": news, "earnings": earnings,
                         "official": official, "week": week,
                         "usd_inr": (fx or {}).get("usd_inr"),
                         "movers": movers,
                         "nse": (ctx or {}).get("nse"),
                         "events_ahead": _events_ahead(news, 20)})


FUNNEL_STAGES = (
    ("universe", "Universe"), ("screened", "Shortlist"),
    ("pre_gate", "Removed by pre-gate"), ("considered", "Considered"),
    ("proposed", "Proposed"), ("published", "Published"),
    ("near_misses", "Near misses"))


def _universe_size(root: str) -> int | None:
    path = os.path.join(root, "data", "universe_india.csv")
    try:
        with open(path, errors="replace") as f:
            return max(0, sum(1 for line in f if line.strip()) - 1)
    except OSError:
        return None


def funnel_view(row: dict | None, gate: dict | None,
                universe: int | None) -> dict | None:
    """One India run's funnel. The counts are funnel.jsonl's, the same ones
    the Telegram report prints."""
    if row is None:
        return None
    dropped: list = []
    for m in ((gate or {}).get("markets") or {}).values():
        if m.get("date") in (None, row.get("date")):
            dropped += m.get("dropped") or []
    reasons: dict = {}
    for d in dropped:
        # the reason is per name; group on the words, not on the figures
        words = re.sub(r"[\d.]+%?", "#", str(d.get("why") or "no reason"))
        g = reasons.setdefault(words, {"reason": d.get("why"), "tickers": []})
        g["tickers"].append({"ticker": d.get("ticker"), "why": d.get("why")})
    counts = {**row, "universe": universe,
              "pre_gate": (row.get("dropped_by_gate") or {}).get("pre_gate",
                                                                 0)}
    return {"date": row.get("date"), "regime": row.get("regime"),
            "cause": row.get("cause"),
            "stages": [{"key": k, "label": label, "count": counts.get(k, 0)}
                       for k, label in FUNNEL_STAGES
                       if not (k == "universe" and universe is None)],
            "pre_gate_groups": list(reasons.values()),
            "rejected_by_stage": row.get("rejected_by_stage") or {},
            "dropped_by_gate": row.get("dropped_by_gate") or {}}


def pipeline(root: str, date: str | None = None) -> dict:
    src = Sources(root)
    base = _day_dir(root, date)
    shortlist = src.json("out/shortlist.json", RUN_IN)
    gate = src.json(f"{base}/pre_gate.json", RUN_IN)
    brief = src.json("out/analyst_brief.json", RUN_IN)
    lite = None
    if os.path.exists(src.path("out/lite_run.json")):
        lite = src.json("out/lite_run.json", RUN_IN)
    funnel = src.jsonl("data/funnel.jsonl", RUN_IN)
    view = history = None
    if funnel:
        rows = [r for r in funnel if not date or r.get("date") == date]
        view = funnel_view(rows[-1] if rows else None, gate,
                           _universe_size(root))
    if funnel is not None:
        since = (dt.date.today() - dt.timedelta(days=60)).isoformat()
        funnel = [r for r in funnel if str(r.get("date", "")) >= since]
    if funnel:
        history = [{"key": k, "label": label, "values": [
            (r.get("dropped_by_gate") or {}).get("pre_gate", 0)
            if k == "pre_gate" else r.get(k, 0) for r in funnel],
            "latest": ((funnel[-1].get("dropped_by_gate") or {}).get(
                "pre_gate", 0) if k == "pre_gate" else funnel[-1].get(k, 0))}
            for k, label in FUNNEL_STAGES if k != "universe"]
    lessons = None
    if src.use("data/lessons.md", RUN_WK):
        mod = module(root, "lessons")
        with open(src.path("data/lessons.md"), errors="replace") as f:
            parsed = mod.parse_lessons(f.read())
        lessons = {"lessons": parsed, "check": mod.check(parsed)}
    summary = None
    if brief is not None:
        summary = {
            "as_of": brief.get("as_of"), "market": brief.get("market"),
            "counts": {k: len(v) for k, v in brief.items()
                       if isinstance(v, (list, dict))},
            "chart_lines": brief.get("charts"), "nse_line": brief.get("nse"),
            "world": brief.get("world")}
    return src.envelope({"shortlist": shortlist, "pre_gate": gate,
                         "brief": summary, "lite_run": lite,
                         "funnel": funnel, "funnel_view": view,
                         "history": history, "lessons": lessons},
                        date=date, archive_dates=_archive_dates(
                            root, "pre_gate.json"))


def usage(root: str, n=60) -> dict:
    src = Sources(root)
    runs = src.jsonl("out/usage.jsonl", RUN_IN)
    return src.envelope(None if runs is None else
                        {"runs": runs[-_int(n, 60, 1, 400):]})


# =================================================================== health
FRESH_FILES = (
    ("out/report.json", RUN_IN), ("out/report_us.json", RUN_US),
    ("out/market_context.json", RUN_IN), ("out/news.json", RUN_IN),
    ("out/earnings.json", "python3 scripts/earnings.py scan"),
    ("out/official.json", "python3 scripts/official.py run"),
    ("out/portfolio.json", P_EXPORT), ("out/value.json",
                                       "python3 scripts/value.py"),
    ("out/ipo.json", "python3 scripts/ipo.py calendar"),
    ("out/intl.json", "python3 scripts/intl.py analyse"),
    ("out/risk.json", "python3 scripts/risk.py analyse"),
    ("out/scorecard.json", RUN_WK), ("out/week_ahead.json", RUN_WK))


def _first_line(path: str) -> str | None:
    try:
        with open(path, errors="replace") as f:
            return f.readline().strip() or None
    except OSError:
        return None


def _cron_from_doctor(root: str) -> tuple:
    """What the last Doctor job said about cron; this endpoint never runs
    crontab itself."""
    for rec in _job_records(root):
        if rec.get("job") != "doctor" or rec.get("status") == "running":
            continue
        try:
            with open(os.path.join(_jobs_dir(root), rec["log"]),
                      errors="replace") as f:
                lines = [ln.strip() for ln in f if "cron" in ln.lower()]
        except (OSError, KeyError):
            break
        if lines:
            return " ".join(lines[:3]), rec.get("ended")
        break
    return None, None


def health(root: str) -> dict:
    src = Sources(root)
    items: list = []

    def add(key, label, status_, value_, fix=None):
        items.append({"key": key, "label": label, "status": status_,
                      "value": value_, "fix": fix})

    r = role(root)
    add("role", "Device role", "ok", r,
        None if r == "writer" else
        "echo writer > data/device_role (on the one writer device)")
    add("version", "Version", "ok",
        " ".join(x for x in (version(root), _commit(root)) if x) or "unknown")
    su = src.json("out/self_update.json",
                  "bash scripts/self_update.sh --dry-run")
    if su is None:
        add("self_update", "Self-update", "missing", "no result yet",
            "bash scripts/self_update.sh --dry-run")
    else:
        alert = su.get("alert")
        add("self_update", "Self-update", "failed" if alert else "ok",
            " — ".join(x for x in (su.get("line") or su.get("action"),
                                   alert) if x),
            "bash scripts/doctor.sh" if alert else None)
    good = _first_line(os.path.join(root, "data", ".last_good_commit"))
    add("last_good", "Last verified code", "ok" if good else "missing",
        good[:7] if good else "none yet")
    bad = _first_line(os.path.join(root, "data", ".bad_commit"))
    add("bad_commit", "Rejected remote code", "failed" if bad else "ok",
        bad[:7] if bad else "none",
        "fix the failing tests upstream, then push" if bad else None)
    st = module(root, "state")
    dumps = [(f, _mtime(os.path.join(root, "state", f)))
             for _db, f, *_ in st.ARTIFACTS]
    dumps = [(f, m) for f, m in dumps if m]
    backup = [_plain(x) for x in
              module(root, "send_telegram").backup_health_lines(root)]
    add("backup", "Backup state",
        "missing" if not dumps else "stale" if backup else "ok",
        "; ".join(backup) if backup else "; ".join(
            f"{f} {int((time.time() - m) / 3600)}h old" for f, m in dumps)
        or "no state dump yet", "python3 scripts/state.py dump"
        if backup or not dumps else None)
    has = bool(st.PASSPHRASE)
    add("passphrase", "STATE_PASSPHRASE set", "ok" if has else "missing",
        "yes" if has else "no",
        None if has else "add STATE_PASSPHRASE to .env")
    li = listener(root)
    add("listener", "Telegram listener", "ok" if li["alive"] else "stale",
        f"running since {li['since']}" if li["alive"] else "not running",
        None if li["alive"] else "python3 scripts/portfolio.py listen")
    cron, when = _cron_from_doctor(root)
    add("cron", "Cron", "missing" if cron is None else "ok",
        f"{cron} (Doctor, {when})" if cron else "not checked: run Doctor",
        None if cron else "bash scripts/doctor.sh")
    warnings = _warnings(src)
    add("warnings", "Self-test warnings", "stale" if warnings else "ok",
        "; ".join(warnings) or "none",
        "python3 tests/run_tests.py" if warnings else None)
    today_ = dt.date.today().isoformat()
    stops = [{"host": os.path.basename(p)[len("STOPPED_"):],
              "why": _first_line(p)} for p in sorted(glob.glob(
                  os.path.join(root, "out", "fetch_cache", today_,
                               "STOPPED_*")))]
    add("stops", "Fetch-policy stops today", "capped" if stops else "ok",
        "; ".join(f"{s['host']}: {s['why'] or 'stopped'}" for s in stops)
        or "none", "clears by itself tomorrow" if stops else None)
    files = []
    for rel, cmd in FRESH_FILES:
        present = src.use(rel)
        row = src.rows.get(rel) or {}
        files.append({"path": rel, "mtime": row.get("mtime"),
                      "age_h": row.get("age_h"),
                      "status": "missing" if not present else
                      "stale" if row.get("stale") else "ok", "fix": cmd})
    src.missing.clear()         # listed per file above
    return src.envelope({"items": items, "files": files})


# ============================================================== logs, files
def _inside(path: str, base: str) -> str:
    """`path` with symlinks resolved, or 404 if it leaves `base`."""
    real, root = os.path.realpath(path), os.path.realpath(base)
    if real != root and not real.startswith(root + os.sep):
        raise ApiError(404, "not found")
    return real


def _log_paths(root: str) -> dict:
    out = os.path.join(root, "out")
    found = {}
    for d in (out, os.path.join(out, "gui_jobs")):
        for p in glob.glob(os.path.join(d, "*.log")):
            if LOG_RE.match(os.path.basename(p)):
                found[os.path.basename(p)] = p
    return found


def logs(root: str) -> dict:
    src = Sources(root)
    rows = []
    for name, p in _log_paths(root).items():
        try:
            _inside(p, os.path.join(root, "out"))
            st = os.stat(p)
        except (ApiError, OSError):
            continue
        rows.append({"name": name, "bytes": st.st_size,
                     "mtime": dt.datetime.fromtimestamp(
                         st.st_mtime).astimezone().isoformat(
                             timespec="seconds")})
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return src.envelope({"logs": rows})


def log(root: str, name: str, tail=None) -> dict:
    if not LOG_RE.match(name or ""):
        raise ApiError(404, "no such log")
    p = _log_paths(root).get(name)
    if not p:
        raise ApiError(404, "no such log")
    real = _inside(p, os.path.join(root, "out"))
    cap = int(gui_cfg(root)["log_tail_lines"])
    n = _int(tail, cap, 1, cap)
    src = Sources(root)
    src.use(os.path.relpath(p, root))
    with open(real, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - 4 * 1024 * 1024))
        lines = f.read().decode("utf-8", "replace").splitlines()
    return src.envelope({"name": name, "lines": lines[-n:],
                         "truncated": len(lines) > n})


def image_path(root: str, name: str) -> str:
    if not IMAGE_RE.match(name or "") or ".." in name:
        raise ApiError(404, "not found")
    out = os.path.join(root, "out")
    real = _inside(os.path.join(out, name), out)
    if not os.path.isfile(real):
        raise ApiError(404, "not found")
    return real


# ============================================================= config, help
def _secret(path: str) -> bool:
    return any(SECRET_RE.search(part) for part in path.split("."))


def _redact(v):
    if isinstance(v, dict):
        return {k: REDACTED if SECRET_RE.search(str(k)) else _redact(x)
                for k, x in v.items()}
    if isinstance(v, list):
        return [_redact(x) for x in v]
    return v


def _dig(d: dict, dotted: str):
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = next((v for k, v in cur.items() if str(k) == part), None)
    return cur


def _type(v) -> str:
    for t, label in ((bool, "bool"), (int, "int"), (float, "float"),
                     (str, "str"), (list, "list"), (dict, "map")):
        if isinstance(v, t):
            return label
    return "null"


def _config_parts(root: str) -> tuple:
    base = config_loader.load(root, local=False)
    local = config_loader.local_overrides(root)
    example_path = os.path.join(root, "config.local.example.yaml")
    example = (config_loader.read_yaml(example_path)
               if os.path.exists(example_path) else {})
    return base, local, example


def config(root: str) -> dict:
    src = Sources(root)
    if not src.use(config_loader.TRACKED, "git checkout config.yaml"):
        return src.envelope(None)
    if os.path.exists(src.path(config_loader.LOCAL)):
        src.use(config_loader.LOCAL)
    base, local, example = _config_parts(root)
    merged = config_loader.deep_merge(base, local)
    mine = set(config_loader.dotted_keys(local))
    editable = set(config_loader.dotted_keys(example))
    keys = []
    for k in config_loader.dotted_keys(merged):
        value_, default = _dig(merged, k), _dig(base, k)
        secret = _secret(k)
        sample = default if default is not None else _dig(example, k)
        keys.append({
            "key": k,
            "value": REDACTED if secret else _redact(value_),
            "default": REDACTED if secret else _redact(default),
            "source": "local" if k in mine else "default",
            "editable": k in editable and not secret,
            "type": _type(sample if sample is not None else value_)})
    sections = config_sections(root)
    for k in keys:
        parts = k["key"].split(".")
        k["anchor"] = next(
            (s["anchor"] for n in range(len(parts), 0, -1) for s in sections
             if ".".join(parts[:n]) in s["keys"]), None)
    return src.envelope({"keys": keys, "sections": [
        {k: v for k, v in s.items() if k != "keys"} for s in sections]})


def config_sections(root: str) -> list:
    """The `### ` sections under "## config.yaml" in docs/reference.md, with
    the keys each documents, read the way docs_check reads them."""
    path = os.path.join(root, "docs", "reference.md")
    if not os.path.exists(path):
        return []
    with open(path, errors="replace") as f:
        text = f.read()
    body = re.search(r"^## config\.yaml$(.*?)(?=^## )", text, re.M | re.S)
    if not body:
        return []
    dc = module(root, "docs_check")
    out = []
    for part in re.split(r"^### ", body.group(1), flags=re.M)[1:]:
        title, _, rest = part.partition("\n")
        keys = set()
        for key, _line in dc.config_key_paths(rest):
            keys.add(key)
        out.append({"title": title.strip(),
                    "anchor": dc.github_anchor(title.strip()),
                    "text": rest.strip(), "keys": keys})
    return out


def _parse_value(raw, sample):
    """`raw` as the same type as `sample`, or ApiError(400)."""
    want = _type(sample)
    bad = ApiError(400, f"value must be a {want}")
    if want == "bool":
        if isinstance(raw, bool):
            return raw
        if str(raw).strip().lower() in ("true", "false"):
            return str(raw).strip().lower() == "true"
        raise bad
    if want in ("int", "float"):
        if isinstance(raw, bool):
            raise bad
        try:
            num = float(str(raw).strip())
        except ValueError:
            raise bad from None
        if not math.isfinite(num):
            raise bad
        if want == "int":
            if not num.is_integer():
                raise bad
            return int(num)
        return num
    if want == "str":
        if not isinstance(raw, str) or len(raw) > 500:
            raise bad
        return raw
    if want == "list":
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raise bad from None
        kinds = {_type(x) for x in sample}
        if not isinstance(raw, list) or (
                kinds and any(_type(x) not in kinds for x in raw)):
            raise bad
        return raw
    raise ApiError(400, "this key cannot be edited here")


def config_set(root: str, key: str, value_, preview=False) -> dict:
    import yaml
    base, local, example = _config_parts(root)
    if (not isinstance(key, str) or key not in
            config_loader.dotted_keys(example) or _secret(key)):
        raise ApiError(400, "only keys listed in config.local.example.yaml "
                            "can be edited here")
    sample = _dig(base, key)
    if sample is None:
        sample = _dig(example, key)
    parsed = _parse_value(value_, sample)
    path = os.path.join(root, config_loader.LOCAL)
    old = ""
    if os.path.exists(path):
        with open(path) as f:
            old = f.read()
    cur = local
    *parents, leaf = key.split(".")
    for part in parents:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = cur[part] = {}
        cur = nxt
    cur[leaf] = parsed
    new = yaml.safe_dump(local, sort_keys=False, allow_unicode=True)
    if not isinstance(preview, bool):
        raise ApiError(400, "preview must be true or false")
    if not preview:
        with _LOCK:
            if old:
                _write_atomic(path + ".bak", old)
            _write_atomic(path, new)
    diff = "".join(difflib.unified_diff(
        old.splitlines(True), new.splitlines(True),
        "config.local.yaml (before)", "config.local.yaml (after)"))
    return {"ok": True, "key": key, "value": parsed, "diff": diff,
            "saved": not preview,
            "note": "config.local.yaml was rewritten: comments in it are "
                    "lost. The previous file is config.local.yaml.bak."}


def _write_atomic(path: str, text: str, mode: int = 0o600) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def help_(root: str) -> dict:
    src = Sources(root)
    pf = module(root, "portfolio")
    term = module(root, "terminal")
    return src.envelope({
        "groups": pf.GROUPS, "commands": pf.COMMANDS,
        "cli_commands": pf.CLI_COMMANDS,
        "terminal_codes": sorted(term.COMMANDS), "ask": ask_state(term)})


def ask_state(term) -> dict:
    c = term.cfg()
    limit, used = int(c.get("ask_daily_limit", 5)), term.ask_used_today()
    return {"enabled": bool(c.get("ask_enabled")), "limit": limit,
            "used": used, "left": max(0, limit - used),
            "model": c.get("ask_model")}


# =================================================================== writes
def audit(root: str, endpoint: str, detail: str, result: str) -> None:
    """One line per write. Never headers, never the token."""
    path = os.path.join(root, "data", "gui_audit.jsonl")
    line = json.dumps({"time": _now(), "endpoint": endpoint,
                       "detail": str(detail)[:COMMAND_MAX_LEN],
                       "result": result}, ensure_ascii=False)
    with _LOCK:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = []
        if os.path.exists(path):
            with open(path, errors="replace") as f:
                lines = f.read().splitlines()
        if len(lines) < AUDIT_KEEP:
            with open(path, "a") as f:
                f.write(line + "\n")
        else:
            _write_atomic(path, "\n".join(
                (lines + [line])[-AUDIT_KEEP:]) + "\n")


_HITS: dict = {}


def _rate_limit(root: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _LOCK:
        hits = [t for t in _HITS.get(root, []) if now - t < 60]
        if len(hits) >= RATE_PER_MIN:
            raise ApiError(429, f"at most {RATE_PER_MIN} commands a minute")
        _HITS[root] = hits + [now]


_WRITE_LOCK = threading.Lock()       # one ledger change at a time


def command(root: str, text) -> dict:
    """The Telegram code path: portfolio.handle_rich()."""
    if not isinstance(text, str):
        raise ApiError(400, "text must be a string")
    text = text.strip()
    if (not text.startswith("/") or len(text) > COMMAND_MAX_LEN
            or "\n" in text or "\r" in text):
        raise ApiError(400, "send one command, starting with /")
    ro = module(root, "portfolio")
    terminal = module(root, "terminal")
    name = text.split()[0].split("@")[0][1:].lower()
    is_term = name in terminal.COMMANDS
    if not (is_term or name in ro.command_names()):
        raise ApiError(400, f"unknown command /{name}")
    writer = ro.device_role() == "writer"
    # terminal codes and help read only; a reader may run them, as on Telegram
    if not writer and not (is_term or name in ("help", "start")):
        raise ApiError(403, ro.READER_MSG, role="reader")
    _rate_limit(root)
    pf = module(root, "portfolio", "rw" if writer else "live")
    with _WRITE_LOCK:
        reply, photo = pf.handle_rich(text, writer=writer)
    name_ = None
    if photo:
        try:
            image_path(root, os.path.basename(photo))
            name_ = os.path.basename(photo)
        except ApiError:
            name_ = None
    out = {"ok": True, "html": reply, "photo": name_}
    args = text.split()[1:]
    if name_ and name == "gp" and args:
        # the file name turns . & - into _, so the screen cannot read it back
        out["ticker"] = terminal.resolve(args[0])[0]
    return out


def _number(value_, what: str, required: bool = True) -> float | None:
    if value_ in (None, "") and not required:
        return None
    try:
        if isinstance(value_, bool):
            raise ValueError
        v = float(value_)
    except (TypeError, ValueError):
        raise ApiError(400, f"{what} must be a number") from None
    if not math.isfinite(v) or v <= 0:
        raise ApiError(400, f"{what} must be above zero")
    return v


def plan(root: str, side: str, body: dict) -> dict:
    """plan.py's buy/sell preview. Read-only, so readers may run it."""
    ticker = _name(body.get("ticker"))
    price = _number(body.get("price"), "price", required=side == "sell")
    ticker, currency = module(root, "portfolio").normalize(ticker)
    pm = module(root, "plan")
    purpose = body.get("purpose") or None
    if purpose not in (None, "trade", "invest", "crypto", "ipo"):
        raise ApiError(400, "purpose is trade, invest, crypto or ipo")
    if side == "buy":
        amount = _number(body.get("amount"), "amount", required=False)
        if amount:
            p = pm.plan_buy(ticker, amount, price, currency)
        else:
            if not price:
                raise ApiError(400, "give qty and price, or amount")
            p = pm.plan_buy_qty(ticker, _number(body.get("qty"), "qty"),
                                price, currency)
    else:
        p = pm.plan_sell(ticker, _number(body.get("qty"), "qty"), price,
                         currency)
    return {"ok": True, "plan": p, "purpose": purpose}


def _entry_id(value_) -> str:
    if not isinstance(value_, str) or not ENTRY_ID_RE.match(value_.strip()):
        raise ApiError(400, "id looks like T12, C4 or I3")
    return value_.strip().upper()


def ledger_void(root: str, entry_id, confirm=False) -> dict:
    require_writer(root)
    tag = _entry_id(entry_id)
    if not isinstance(confirm, bool):
        raise ApiError(400, "confirm must be true or false")
    with _WRITE_LOCK:
        # a preview must not change anything, so it runs on the copy
        pf = module(root, "portfolio", "rw" if confirm else "ro")
        reply = pf.delete_entry(tag, confirm=confirm)
    return {"ok": True, "html": reply, "confirmed": confirm}


def ledger_restore(root: str, entry_id) -> dict:
    require_writer(root)
    tag = _entry_id(entry_id)
    with _WRITE_LOCK:
        return {"ok": True,
                "html": module(root, "portfolio", "rw").restore_entry(tag)}


def ledger_undo(root: str) -> dict:
    require_writer(root)
    with _WRITE_LOCK:
        return {"ok": True,
                "html": module(root, "portfolio", "rw").undo_last()}


# ===================================================================== jobs
def _py(script: str, *args) -> list:
    return ["python3", f"scripts/{script}", *args]


def _sh(script: str, *args) -> list:
    return ["bash", f"scripts/{script}", *args]


SPEND = "spend-pro-usage"
# argv is fixed here and nowhere else. reader: may run on a reader device.
JOBS = {
    "run_india": dict(argv=_sh("run_daily.sh", "--force"), confirm=SPEND),
    "run_us": dict(argv=_sh("run_us.sh", "--force"), confirm=SPEND),
    "run_weekly": dict(argv=_sh("run_weekly.sh"), confirm=SPEND),
    "tests": dict(argv=["python3", "tests/run_tests.py"], reader=True),
    "tests_critical": dict(argv=["python3", "tests/run_tests.py",
                                 "--critical-only"], reader=True),
    "doctor": dict(argv=_sh("doctor.sh"), reader=True),
    "docs_check": dict(argv=_py("docs_check.py"), reader=True),
    "self_update_dry": dict(argv=_sh("self_update.sh", "--dry-run")),
    "market_calendar": dict(argv=_py("market_calendar.py", "status"),
                            reader=True),
    "state_status": dict(argv=_py("state.py", "status"), reader=True),
    "official_status": dict(argv=_py("official.py", "status"), reader=True),
    "nse_mcp_status": dict(argv=_py("nse_mcp.py", "status"), reader=True),
    "prices_status": dict(argv=_py("prices.py", "status"), reader=True),
    "usage_show": dict(argv=_py("usage.py", "show"), reader=True),
    "lessons_check": dict(argv=_py("lessons.py", "check"), reader=True),
    "ipo_docs": dict(argv=_py("ipo.py", "docs")),
    "ipo_why_fetch": dict(argv=_py("ipo_doc.py", "diagnose"), name=True),
    "resend": dict(argv=_py("send_telegram.py", "resend"),
                   confirm="send-telegram"),
}


def _jobs_dir(root: str) -> str:
    return os.path.join(root, "out", "gui_jobs")


def _job_file(root: str, job_id: str) -> str:
    return os.path.join(_jobs_dir(root), f"job_{job_id}.json")


def _save_job(root: str, rec: dict) -> None:
    _write_atomic(_job_file(root, rec["id"]), json.dumps(rec))


def _read_job(root: str, path: str) -> dict | None:
    try:
        with open(path) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if rec.get("status") == "running" and not _pid_alive(root,
                                                         rec.get("pid")):
        # the server stopped before it could record the exit
        rec["status"] = "unknown"
    return rec


def _job_records(root: str) -> list:
    out = [_read_job(root, p) for p in
           glob.glob(os.path.join(_jobs_dir(root), "job_*.json"))]
    return sorted((r for r in out if r), key=lambda r: r["id"], reverse=True)


RUN_KINDS = {"run_india": "india", "run_us": "us", "run_weekly": "weekly"}


def run_estimate(runs: list, job_name: str) -> int | None:
    """Median wall time of the last 10 good runs of this kind, in minutes.
    Early and failed runs are short and understated what a run takes now."""
    kind = RUN_KINDS.get(job_name)
    walls = sorted([r["wall_s"] for r in runs
                    if kind and r.get("kind") == kind and r.get("wall_s")
                    and r.get("ok") is not False][-10:])
    if not walls:
        return None
    mid = len(walls) // 2
    median = (walls[mid] if len(walls) % 2
              else (walls[mid - 1] + walls[mid]) / 2)
    return max(1, round(median / 60))


def jobs(root: str) -> dict:
    src = Sources(root)
    writer = role(root) == "writer"
    runs = src.jsonl("out/usage.jsonl", RUN_IN) or []
    return src.envelope({
        "available": [{"job": k, "confirm": v.get("confirm"),
                       "estimate_min": run_estimate(runs, k),
                       "needs_name": bool(v.get("name")),
                       "allowed": writer or bool(v.get("reader"))}
                      for k, v in JOBS.items()],
        "jobs": _job_records(root)})


def job(root: str, job_id: str) -> dict:
    if not re.match(r"^[\w-]+$", job_id or ""):
        raise ApiError(404, "no such job")
    rec = _read_job(root, _job_file(root, job_id))
    if not rec:
        raise ApiError(404, "no such job")
    return Sources(root).envelope(rec)


def _prune_jobs(root: str) -> None:
    for rec in _job_records(root)[JOBS_KEEP:]:
        if rec.get("status") == "running":
            continue
        for p in (_job_file(root, rec["id"]),
                  os.path.join(_jobs_dir(root), f"job_{rec['id']}.log")):
            try:
                os.remove(p)
            except OSError:
                pass


def _kill(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def _watch(root: str, rec: dict, proc, timeout_s: float) -> None:
    try:
        code, state = proc.wait(timeout_s), None
    except subprocess.TimeoutExpired:
        _kill(proc)
        code, state = proc.wait(), "timeout"
    rec.update(status=state or ("ok" if code == 0 else "failed"),
               exit_code=code, ended=_now())
    with _LOCK:
        if os.path.isdir(_jobs_dir(root)):
            _save_job(root, rec)


def start_job(root: str, name, confirm=None, arg=None, popen=None) -> dict:
    spec = JOBS.get(name) if isinstance(name, str) else None
    if not spec:
        raise ApiError(400, "unknown job")
    if not spec.get("reader"):
        require_writer(root)
    if spec.get("confirm") and confirm != spec["confirm"]:
        raise ApiError(400, f"this job needs confirm: {spec['confirm']}",
                       confirm=spec["confirm"])
    argv = list(spec["argv"])
    if spec.get("name"):
        argv += [_name(arg, "name"), "--fetch"]
    with _LOCK:
        if name.startswith("run_") and run_lock(root)["alive"]:
            raise ApiError(409, "a pipeline run is in progress "
                                f"(PID {run_lock(root)['pid']})")
        if any(r["job"] == name and r["status"] == "running"
               for r in _job_records(root)):
            raise ApiError(409, f"{name} is already running")
        os.makedirs(_jobs_dir(root), exist_ok=True)
        job_id = (dt.datetime.now().strftime("%Y%m%d%H%M%S") + "-"
                  + secrets.token_hex(3))
        log_path = os.path.join(_jobs_dir(root), f"job_{job_id}.log")
        with open(log_path, "wb") as out:
            proc = (popen or subprocess.Popen)(
                argv, cwd=root, stdout=out, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
                # a file is block-buffered: without this the live log sits
                # silent for minutes and then arrives all at once
                env={**os.environ, "PYTHONUNBUFFERED": "1"})
        rec = {"id": job_id, "job": name, "argv": argv, "pid": proc.pid,
               "status": "running", "exit_code": None, "started": _now(),
               "ended": None, "log": f"job_{job_id}.log"}
        _save_job(root, rec)
    timeout_s = float(gui_cfg(root)["job_timeout_min"]) * 60
    threading.Thread(target=_watch, args=(root, dict(rec), proc, timeout_s),
                     daemon=True).start()
    _prune_jobs(root)
    return {"ok": True, "job": rec}


def follow_job(root: str, job_id: str, poll_s: float = 0.5,
               beat_s: float = 15.0):
    """Yield ("line", text), ("beat", None) and finally ("done", record)."""
    job(root, job_id)                                    # 404 when unknown
    log_path = os.path.join(_jobs_dir(root), f"job_{job_id}.log")
    real = _inside(log_path, os.path.join(root, "out"))

    def stream():
        last = time.monotonic()
        buf = b""
        with open(real, "rb") as f:
            while True:
                rec = _read_job(root, _job_file(root, job_id))
                chunk = f.read()
                if chunk:
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for ln in lines:
                        yield "line", ln.decode("utf-8", "replace")
                        last = time.monotonic()
                if not rec or rec["status"] != "running":
                    if not chunk:
                        if buf:
                            yield "line", buf.decode("utf-8", "replace")
                        yield "done", rec
                        return
                    continue
                if time.monotonic() - last >= beat_s:
                    yield "beat", None
                    last = time.monotonic()
                time.sleep(poll_s)
    return stream()
