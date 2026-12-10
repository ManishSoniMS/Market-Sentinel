#!/usr/bin/env python3
"""
Research cache: one short note per ticker, shared between runs.

The evening US run and the next morning's India run used to repeat the same
WebSearch turns for names both look at. The analyst now writes
out/research_cache/<TICKER>.json after researching a name:

  {"as_of": "2026-11-26T17:45", "summary": "...", "key_facts": ["..."],
   "sources": ["https://..."]}

and the prompts tell it to reuse a note younger than `research_cache_hours`
(default 18) and to search only for news AFTER its as_of. Python owns the
housekeeping: notes older than `research_cache_prune_days` (3) and malformed
notes are deleted, so a bad file can never feed a stale or broken "fact" to a
later run. The cache is local and regenerable, never synced.

  python3 scripts/research.py prune     # delete old / malformed notes
  python3 scripts/research.py list      # what is cached and how old
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(ROOT, "out")
HOURS = 18
PRUNE_DAYS = 3
REQUIRED = ("as_of", "summary", "key_facts", "sources")


def _dir(out: str | None = None) -> str:
    return os.path.join(out or OUT, "research_cache")


def filename(ticker: str) -> str:
    """Tickers hold '.', '^', '-' and '=': keep it one flat, safe filename."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", ticker.strip()) + ".json"


def _cfg() -> dict:
    try:
        return load_config()
    except Exception:  # noqa: BLE001
        return {}


def valid(note) -> bool:
    if not isinstance(note, dict) or any(k not in note for k in REQUIRED):
        return False
    if not isinstance(note["summary"], str) or not note["summary"].strip():
        return False
    if not isinstance(note["key_facts"], list) or not isinstance(
            note["sources"], list):
        return False
    return _when(note["as_of"]) is not None


def _when(s):
    try:
        return dt.datetime.fromisoformat(str(s))
    except Exception:  # noqa: BLE001
        return None


def load(ticker: str, out: str | None = None):
    try:
        with open(os.path.join(_dir(out), filename(ticker))) as f:
            n = json.load(f)
        return n if valid(n) else None
    except Exception:  # noqa: BLE001
        return None


def age_hours(note: dict, now: dt.datetime | None = None) -> float:
    t = _when(note["as_of"])
    return ((now or dt.datetime.now()) - t).total_seconds() / 3600


def is_fresh(note, hours: float = HOURS, now: dt.datetime | None = None
             ) -> bool:
    """A note from the FUTURE is not fresh: a clock error must not make a
    note immortal."""
    if not valid(note):
        return False
    a = age_hours(note, now)
    return 0 <= a < hours


def prune(out: str | None = None, days: float | None = None,
          now: dt.datetime | None = None) -> dict:
    """Delete notes older than `days` and any file that is not a valid note.
    Returns counts."""
    days = float((_cfg().get("research_cache_prune_days", PRUNE_DAYS))
                 if days is None else days)
    d = _dir(out)
    res = {"kept": 0, "expired": 0, "malformed": 0}
    if not os.path.isdir(d):
        return res
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        if not fn.endswith(".json"):
            continue
        try:
            with open(p) as f:
                n = json.load(f)
        except Exception:  # noqa: BLE001
            n = None
        if not valid(n):
            os.remove(p)
            res["malformed"] += 1
        elif abs(age_hours(n, now)) > days * 24 or age_hours(n, now) < 0:
            os.remove(p)
            res["expired"] += 1
        else:
            res["kept"] += 1
    return res


def index(out: str | None = None, hours: float | None = None,
          now: dt.datetime | None = None) -> dict:
    """{ticker: {as_of, age_h, fresh}} for the analyst brief."""
    hours = float((_cfg().get("research_cache_hours", HOURS))
                  if hours is None else hours)
    d = _dir(out)
    got = {}
    if not os.path.isdir(d):
        return got
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                n = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if valid(n):
            got[fn[:-5]] = {"as_of": n["as_of"],
                            "age_h": round(age_hours(n, now), 1),
                            "fresh": is_fresh(n, hours, now),
                            "file": f"out/research_cache/{fn}"}
    return got


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "prune":
        r = prune()
        print(f"[research] kept {r['kept']}, expired {r['expired']}, "
              f"malformed {r['malformed']}")
    else:
        for t, v in index().items():
            print(f"{t:<14} {v['age_h']:>6.1f}h  "
                  f"{'fresh' if v['fresh'] else 'stale'}")
