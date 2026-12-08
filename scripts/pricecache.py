#!/usr/bin/env python3
"""
Price cache: one year of daily close and volume for every screened name.

Why this exists: the Sentinel Terminal commands (/gp, /hp, /most, /des) must
answer in seconds from local files. The screener already downloads a year of
bars for the whole universe every morning and then throws them away; this
keeps the part the terminal needs (close, volume) in out/price_cache.json,
at no extra download. A name that is not in the cache is fetched once, with
a short timeout, and merged in, so a miss costs one request and not a
rescan.

Format (compact on purpose; the phone has little storage):
  {"as_of": "2026-11-26T07:20", "tickers": {
      "RELIANCE.NS": {"d": [ordinal days], "c": [closes], "v": [volumes],
                      "t": "fetch time, only for a per-name network fetch"}}}

  python3 scripts/pricecache.py show TICKER   # print the cached tail
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "out", "price_cache.json")
KEEP = 260                       # sessions kept per name (a year plus slack)


def pack(df) -> dict | None:
    """DataFrame (Close, Volume, DatetimeIndex) -> compact dict, or None
    when there is nothing usable. Fails closed: no bars means no entry."""
    try:
        d = df[["Close", "Volume"]].dropna(subset=["Close"]).tail(KEEP)
    except Exception:  # noqa: BLE001
        return None
    if d.empty:
        return None
    vol = d["Volume"].fillna(0)
    return {"d": [x.toordinal() for x in d.index.date],
            "c": [round(float(v), 2) for v in d["Close"]],
            "v": [int(v) for v in vol]}


def save(packed: dict, path: str | None = None, as_of: str | None = None,
         merge: bool = False) -> None:
    """Write the cache from a screener scan. `merge` keeps names a one-market
    scan did not touch (the morning India run must not erase the US names the
    evening run cached). Atomic: a crash halfway must never leave a
    half-written file for the 15-second command to read."""
    path = path or PATH
    if merge:
        old = load(path).get("tickers") or {}
        old.update(packed)
        packed = old
    body = {"as_of": as_of or dt.datetime.now().isoformat(timespec="minutes"),
            "tickers": packed}
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(body, f, separators=(",", ":"))
    os.replace(tmp, path)


def load(path: str | None = None) -> dict:
    try:
        with open(path or PATH) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def bars(entry: dict | None) -> list[tuple]:
    """[(date, close, volume)] oldest first."""
    if not entry:
        return []
    return [(dt.date.fromordinal(o), c, v)
            for o, c, v in zip(entry.get("d", []), entry.get("c", []),
                               entry.get("v", []))]


def fetch(ticker: str, timeout: int = 10) -> dict:
    """One name on a cache miss, through the same price store the screener
    uses (scripts/prices.py), so a miss also warms data/prices.db. Raises on
    any failure: the caller decides what to tell the owner."""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import prices

    def dl(ts, start=None, period=None):
        return prices.yf_downloader(ts, start=start, period=period,
                                    timeout=timeout)
    got = prices.history([ticker], downloader=dl)
    h = got.get(ticker)
    p = pack(h) if h is not None else None
    if not p:
        raise ValueError(f"no price history for {ticker}")
    p["t"] = dt.datetime.now().isoformat(timespec="minutes")
    return p


def merge_one(ticker: str, packed: dict, path: str | None = None) -> None:
    """Add one fetched name to the cache without touching the others."""
    path = path or PATH
    cur = load(path) or {"as_of": packed.get("t"), "tickers": {}}
    cur.setdefault("tickers", {})[ticker] = packed
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cur, f, separators=(",", ":"))
    os.replace(tmp, path)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "show":
        e = load().get("tickers", {}).get(sys.argv[2].upper())
        for row in bars(e)[-10:]:
            print(row)
        if not e:
            print("not cached")
    else:
        print(__doc__)
