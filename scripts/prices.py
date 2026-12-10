#!/usr/bin/env python3
"""
Local price store: data/prices.db, table ohlcv(ticker, date, open, high, low,
close, volume).

Why: every morning and evening the screener downloaded one year of daily bars
for ~900 tickers and threw them away. 99% of that year had not changed. Now
the first run backfills a year, and later runs fetch only the days since the
last cached one (`start=` instead of `period="1y"`), in the same chunks.

The trap, and the guard: yfinance prices are ADJUSTED, so a split or dividend
rewrites every past close. A cache that only appends would silently mix two
price scales. For each ticker the fetch starts at the last COMPLETED cached
session, so that day comes back again; if its close differs from the cached
one by more than `price_cache.adjust_tolerance_pct`, the whole year is
refetched for that ticker. A ticker whose cache is older than
`price_cache.max_age_days`, or whose overlap day cannot be found, is
refetched in full too (unverifiable means refetch, never trust).

Regenerable: gitignored, never synced, safe to delete (the next run
backfills). One function reads it for everybody: `history()`. Every other
script asks through `frames()` / `last_close()` (task 12): before them, 19
call sites downloaded straight from Yahoo, several one ticker at a time in a
loop, re-fetching what the screener had stored minutes earlier.

Freshness: table `fetched` records when each ticker was last refreshed.
`frames()` skips the network for a ticker refreshed within
`price_cache.fresh_minutes`, across processes, so the tracker, portfolio,
risk, earnings and screener stages of one run share one download per name.
MS_PRICE_FRESH_S overrides it (ab_check.sh sets 0 to measure real fetches).

  python3 scripts/prices.py status          # rows, tickers, newest date
  python3 scripts/prices.py show TICKER     # cached tail
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
DB = os.path.join(ROOT, "data", "prices.db")
CHUNK = 50
KEEP_DAYS = 400                   # rows older than this are pruned
YEAR_ROWS = 260                   # sessions returned per ticker
TOLERANCE_PCT = 0.1               # overlap close may differ by this much
MAX_AGE_DAYS = 30                 # older cache -> full refetch
COLS = ["Open", "High", "Low", "Close", "Volume"]

# What the last history() call did; the screener prints it and usage.py
# logs it, so "how much did the cache save" is a number, not a feeling.
STATS = {"requests": 0, "rows": 0, "incremental": 0, "full": 0,
         "refetched_adjusted": 0, "up_to_date": 0, "failed": 0,
         "fresh_hits": 0}


def _cfg() -> dict:
    try:
        return load_config().get("price_cache") or {}
    except Exception:  # noqa: BLE001
        return {}


def connect(path: str | None = None) -> sqlite3.Connection:
    p = path or DB
    os.makedirs(os.path.dirname(p), exist_ok=True)
    con = sqlite3.connect(p)
    con.execute("""CREATE TABLE IF NOT EXISTS ohlcv (
        ticker TEXT NOT NULL, date TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY (ticker, date))""")
    con.execute("""CREATE TABLE IF NOT EXISTS fetched (
        ticker TEXT PRIMARY KEY, at REAL)""")
    return con


def reset_stats() -> None:
    for k in STATS:
        STATS[k] = 0


# ------------------------------------------------------------- downloading
def _one_frame(data, t: str, many: bool):
    """One ticker's frame out of a yf.download result, or None."""
    try:
        df = data[t] if many else data
        if hasattr(df.columns, "levels"):
            df.columns = df.columns.get_level_values(-1)
        df = df.dropna(subset=["Close"])
        return df if len(df) else None
    except Exception:  # noqa: BLE001
        return None


def yf_downloader(tickers: list, start: str | None = None,
                  period: str | None = None, timeout: int | None = None
                  ) -> dict:
    """{ticker: DataFrame} from Yahoo. A failing chunk loses its names only.
    Counts requests and rows for usage.py."""
    import yfinance as yf
    kw = dict(interval="1d", group_by="ticker", threads=True,
              progress=False, auto_adjust=True)
    if timeout:
        kw["timeout"] = timeout
    if start:
        kw["start"] = start
    else:
        kw["period"] = period or "1y"
    out = {}
    STATS["requests"] += 1
    try:
        data = yf.download(tickers, **kw)
    except Exception as e:  # noqa: BLE001
        print(f"[prices] download failed for {len(tickers)} names: {e}")
        return out
    many = len(tickers) > 1
    for t in tickers:
        df = _one_frame(data, t, many)
        if df is not None:
            out[t] = df
            STATS["rows"] += len(df)
    return out


# ----------------------------------------------------------------- storage
def _rows(t: str, df) -> list:
    out = []
    for idx, r in df.iterrows():
        try:
            d = idx.date().isoformat()
            out.append((t, d, float(r.get("Open", r["Close"])),
                        float(r.get("High", r["Close"])),
                        float(r.get("Low", r["Close"])), float(r["Close"]),
                        float(r.get("Volume", 0) or 0)))
        except Exception:  # noqa: BLE001
            continue
    return out


def _upsert(con, t: str, df) -> None:
    con.executemany(
        "INSERT OR REPLACE INTO ohlcv VALUES (?,?,?,?,?,?,?)", _rows(t, df))


def _state(con, tickers: list, today: str) -> dict:
    """ticker -> (ref_date, ref_close, last_date): ref is the newest cached
    COMPLETED session (before today). A bar dated today may be a partial
    intraday print and is never trusted as the overlap check."""
    st = {}
    for t in tickers:
        last = con.execute(
            "SELECT MAX(date) FROM ohlcv WHERE ticker=?", (t,)).fetchone()[0]
        if not last:
            continue
        ref = con.execute(
            "SELECT date, close FROM ohlcv WHERE ticker=? AND date<? "
            "ORDER BY date DESC LIMIT 1", (t, today)).fetchone()
        st[t] = (ref[0], ref[1], last) if ref else (None, None, last)
    return st


def read(con, ticker: str, rows: int = YEAR_ROWS):
    import pandas as pd
    cur = con.execute(
        "SELECT date, open, high, low, close, volume FROM ohlcv "
        "WHERE ticker=? ORDER BY date DESC LIMIT ?", (ticker, rows))
    got = cur.fetchall()
    if not got:
        return None
    df = pd.DataFrame(got[::-1], columns=["Date"] + COLS)
    df.index = pd.to_datetime(df.pop("Date"))
    return df


# ----------------------------------------------------------------- history
def fresh_seconds() -> float:
    """How long a refreshed ticker is trusted without asking Yahoo again."""
    env = os.environ.get("MS_PRICE_FRESH_S")
    if env not in (None, ""):
        try:
            return max(0.0, float(env))
        except ValueError:
            pass
    return 60.0 * float(_cfg().get("fresh_minutes", 20))


def _recent(con, tickers: list, fresh_s: float, now: float) -> set:
    if fresh_s <= 0 or not tickers:
        return set()
    got = set()
    for i in range(0, len(tickers), 500):
        sub = tickers[i:i + 500]
        q = ",".join("?" * len(sub))
        for t, at in con.execute(
                f"SELECT ticker, at FROM fetched WHERE ticker IN ({q})", sub):
            if at is not None and now - float(at) < fresh_s:
                got.add(t)
    return got


def history(tickers: list, downloader=None, path: str | None = None,
            today: str | None = None, tolerance_pct: float | None = None,
            max_age_days: int | None = None, rows: int = YEAR_ROWS,
            chunk: int = CHUNK, sleep: float = 0.0, fresh_s: float = 0.0,
            now: float | None = None) -> dict:
    """{ticker: DataFrame of up to `rows` sessions} for every ticker that has
    data. The ONE function everything reads prices through.

    `downloader(tickers, start=None, period=None)` is injectable so tests
    run on fixtures with no network. `fresh_s` > 0 skips the network for
    tickers refreshed that recently (see the module docstring)."""
    cfg = _cfg()
    tol = float(cfg.get("adjust_tolerance_pct", TOLERANCE_PCT)
                if tolerance_pct is None else tolerance_pct)
    max_age = int(cfg.get("max_age_days", MAX_AGE_DAYS)
                  if max_age_days is None else max_age_days)
    dl = downloader or yf_downloader
    today = today or dt.date.today().isoformat()
    tdate = dt.date.fromisoformat(today)
    con = connect(path)
    now = time.time() if now is None else now
    try:
        skip = _recent(con, list(tickers), float(fresh_s or 0), now)
        STATS["fresh_hits"] = STATS.get("fresh_hits", 0) + len(skip)
        need = [t for t in tickers if t not in skip]
        for i in range(0, len(need), chunk):
            sub = need[i:i + chunk]
            _refresh(con, sub, dl, today, tdate, tol, max_age, now)
            con.commit()
            if sleep:
                time.sleep(sleep)
        out = {}
        for t in tickers:
            df = read(con, t, rows)
            if df is not None and len(df):
                out[t] = df
        return out
    finally:
        con.close()


def _mark(con, t: str, now: float) -> None:
    con.execute("INSERT OR REPLACE INTO fetched VALUES (?,?)", (t, now))


def _refresh(con, sub: list, dl, today: str, tdate, tol: float,
             max_age: int, now: float | None = None) -> None:
    now = time.time() if now is None else now
    state = _state(con, sub, today)
    full, inc = [], []
    for t in sub:
        s = state.get(t)
        if not s or s[0] is None:
            full.append(t)
            continue
        age = (tdate - dt.date.fromisoformat(s[2])).days
        (full if age > max_age else inc).append(t)

    if inc:
        start = min(state[t][0] for t in inc)
        got = dl(inc, start=start)
        for t in inc:
            df = got.get(t)
            ref_date, ref_close, last = state[t]
            if df is None:
                STATS["failed"] += 1       # keep what we have, say nothing new
                continue
            ds = [x.date().isoformat() for x in df.index]
            if ref_date not in ds:
                full.append(t)             # cannot verify the overlap
                continue
            new_close = float(df["Close"].iloc[ds.index(ref_date)])
            if ref_close and abs(new_close / ref_close - 1) * 100 > tol:
                STATS["refetched_adjusted"] += 1
                full.append(t)             # split/dividend rewrote the past
                continue
            _upsert(con, t, df)
            _mark(con, t, now)
            if len(df) <= 1 or ds[-1] == ref_date:
                STATS["up_to_date"] += 1
            else:
                STATS["incremental"] += 1

    if full:
        for j in range(0, len(full), 25):
            part = full[j:j + 25]
            got = dl(part, period="1y")
            for t in part:
                df = got.get(t)
                if df is None:
                    STATS["failed"] += 1
                    continue
                con.execute("DELETE FROM ohlcv WHERE ticker=?", (t,))
                _upsert(con, t, df)
                _mark(con, t, now)
                STATS["full"] += 1
    cutoff = (tdate - dt.timedelta(days=KEEP_DAYS)).isoformat()
    con.execute("DELETE FROM ohlcv WHERE date<?", (cutoff,))


# ------------------------------------------------------ consumer entry point
ALL_ROWS = 100000                 # "everything stored" (KEEP_DAYS bounds it)
COVER_SLACK_DAYS = 5              # weekend + holiday between start and bar 1


def frames(tickers: list, start: str | None = None, downloader=None,
           path: str | None = None, today: str | None = None,
           fresh_s: float | None = None, rows: int | None = None,
           retry: bool = True, now: float | None = None) -> dict:
    """{ticker: DataFrame (Open/High/Low/Close/Volume, DatetimeIndex)} for
    every daily price read outside the screener. One batched request per 50
    names, none at all for names refreshed within the freshness window.

    `start` (ISO date) trims each frame to bars on or after it. When the
    store does not reach back that far (a call opened 13 months ago, a
    holding bought before the cache existed), those names are fetched once
    from `start` directly, so a short cache can never silently shorten a
    window. `retry` repeats one batched request for names that came back
    empty (Yahoo drops NSE symbols intermittently)."""
    import pandas as pd
    tickers = list(dict.fromkeys(t for t in tickers if t))
    if not tickers:
        return {}
    fs = fresh_seconds() if fresh_s is None else fresh_s
    n = rows or (ALL_ROWS if start else YEAR_ROWS)
    kw = dict(downloader=downloader, path=path, today=today, rows=n, now=now)
    got = history(tickers, fresh_s=fs, **kw)
    missing = [t for t in tickers if t not in got]
    if missing and retry:
        got.update(history(missing, fresh_s=0, **kw))
    if not start:
        return got
    s0 = pd.Timestamp(start)
    late = [t for t, df in got.items()
            if (df.index[0] - s0).days > COVER_SLACK_DAYS]
    if late:
        dl = downloader or yf_downloader
        try:
            extra = dl(late, start=start)
        except Exception:  # noqa: BLE001
            extra = {}
        for t, df in (extra or {}).items():
            if df is not None and len(df):
                got[t] = df[[c for c in COLS if c in df.columns]]
    return {t: df[df.index >= s0] for t, df in got.items()
            if len(df[df.index >= s0])}


def last_close(tickers: list, max_age_days: int | None = 7, **kw) -> dict:
    """{ticker: newest close} for the tickers that have one no older than
    `max_age_days` calendar days. The callers used to ask Yahoo for "5d": a
    name with no bar in that window (suspended, delisted) got NO price and
    fell through to the manual price or UNRESOLVED. A year-deep store must
    not quietly turn that into a months-old close, hence the age limit."""
    import pandas as pd
    today = kw.get("today") or dt.date.today().isoformat()
    oldest = pd.Timestamp(today) - pd.Timedelta(days=max_age_days or 0)
    out = {}
    for t, df in frames(tickers, **kw).items():
        c = df["Close"].dropna()
        if not len(c):
            continue
        if max_age_days is not None and c.index[-1] < oldest:
            continue
        out[t] = float(c.iloc[-1])
    return out


def summary() -> str:
    s = STATS
    return (f"requests={s['requests']} rows={s['rows']} "
            f"incremental={s['incremental']} full={s['full']} "
            f"adjusted_refetch={s['refetched_adjusted']} "
            f"up_to_date={s['up_to_date']} failed={s['failed']} "
            f"fresh_hits={s.get('fresh_hits', 0)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "show" and len(sys.argv) > 2:
        c = connect()
        for r in c.execute("SELECT * FROM ohlcv WHERE ticker=? "
                           "ORDER BY date DESC LIMIT 10",
                           (sys.argv[2].upper(),)):
            print(r)
    else:
        c = connect()
        n, tk, newest = c.execute(
            "SELECT COUNT(*), COUNT(DISTINCT ticker), MAX(date) "
            "FROM ohlcv").fetchone()
        print(f"prices.db: {n} rows, {tk} tickers, newest {newest}")
