#!/usr/bin/env python3
"""
Fresh results and how the market reacted — the deterministic half.

Why this exists: stocks kept rising the day after good quarterly results and
the reports never mentioned them. The screener ranks price patterns, so a
stock that was quiet before its result never reached the shortlist; a
5-session wait rule (lesson L6) blocked the ones that did; and an evening
result has not moved the price yet at 07:15. Python now finds every reporter
in the universe and measures the reaction. The analyst reads the numbers;
Python computes the growth, the stance and the gate.

  earnings.py scan     who reported in the last N sessions + the reaction
                       -> out/earnings.json
  earnings.py show     print it
  earnings.py enrich   growth %, stance and held-company coverage for the
                       "RESULTS JUST OUT" block (run after costs.py enrich)

Sources are unioned and tagged; one failing source never empties the list.
When every source for a market fails, that market is `blind` and the report
says so, the same idea as `news_blind`.
"""
from __future__ import annotations

import datetime as dt
import importlib.util as ilu
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(ROOT, "out")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, application/rss+xml, text/xml, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

DEFAULTS = {
    "enabled": True, "lookback_sessions": 3, "min_reaction_atr": 1.0,
    "min_volume_multiple": 2.0, "entry_window_sessions": [2, 10],
    "allow_in_bearish": True, "bearish_alloc_multiplier": 0.5,
    "max_ideas_per_day": 1,
}


def cfg() -> dict:
    try:
        c = load_config().get("earnings") or {}
    except Exception:  # noqa: BLE001
        c = {}
    return {**DEFAULTS, **c}


def _script(name: str):
    spec = ilu.spec_from_file_location(
        name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ============================================================== calendars
def is_trading_day(day: dt.date, market: str, holidays=None) -> bool:
    """`holidays` (a set of ISO dates) overrides the real calendar so tests
    can pin one; otherwise NSE uses calendar/nse_holidays.csv and NYSE the
    rule-computed holiday set."""
    if day.weekday() >= 5:
        return False
    if holidays is None:
        mc = _script("market_calendar")
        holidays = (mc.us_holiday_set(day.year) if market == "us"
                    else mc.load_holidays("nse_holidays.csv"))
    return day.isoformat() not in holidays


def next_session(day: dt.date, market: str, holidays=None) -> dt.date:
    """The first trading day strictly after `day`."""
    d = day + dt.timedelta(days=1)
    for _ in range(14):
        if is_trading_day(d, market, holidays):
            return d
        d += dt.timedelta(days=1)
    return d


def sessions_between(start: dt.date, end: dt.date, market: str,
                     holidays=None) -> int:
    """Trading days in (start, end]: how many sessions after `start` the
    `end` date is. Reaction on Monday, `end` Tuesday -> 1."""
    n, d = 0, start
    while d < end:
        d += dt.timedelta(days=1)
        if is_trading_day(d, market, holidays):
            n += 1
    return n


def india_timing(ann: dt.datetime, holidays=None) -> str:
    """Where in the NSE day an announcement landed."""
    if not is_trading_day(ann.date(), "india", holidays):
        return "non_trading_day"
    t = ann.time()
    if t < dt.time(9, 15):
        return "before_open"
    if t <= dt.time(15, 30):
        return "during_hours"
    return "after_close"


def reaction_session(ann: dt.datetime, market: str, timing: str | None = None,
                     holidays=None) -> dt.date:
    """First session that could react: the same day when the result was out
    before the open, otherwise the next session. A result during market hours
    is treated as next-session too, so the measured reaction is the first
    FULL session that saw it."""
    day = ann.date()
    if market == "india":
        timing = timing or india_timing(ann, holidays)
        if timing == "before_open":
            return day
        return next_session(day, "india", holidays)
    # US: Nasdaq labels each release pre-market / after-hours / unknown
    if timing == "before_open" and is_trading_day(day, "us", holidays):
        return day
    return next_session(day, "us", holidays)


# ============================================================== reaction
def _true_range(df):
    import pandas as pd
    hl = df["High"] - df["Low"]
    hc = (df["High"] - df["Close"].shift()).abs()
    lc = (df["Low"] - df["Close"].shift()).abs()
    return pd.concat([hl, hc, lc], axis=1).max(axis=1)


def compute_reaction(df, idx, reaction_date: dt.date, period: int = 14):
    """Reaction of one stock on `reaction_date`, from daily bars.

    `df` has Open/High/Low/Close/Volume on a date index, `idx` the Close of
    its benchmark index. Returns None when that session has no bar yet (the
    result is out, the price has not reacted). Everything is Python's
    arithmetic: gap and return in % and in ATR units, return relative to the
    index (a rising market must not make every stock look like a winner),
    volume against the 20-session average, and the reaction-day low."""
    import pandas as pd
    df = df.dropna(subset=["Close"])
    dates = [pd.Timestamp(x).date() for x in df.index]
    if reaction_date not in dates:
        return None
    i = dates.index(reaction_date)
    if i < 2:
        return None
    prev_close = float(df["Close"].iloc[i - 1])
    row = df.iloc[i]
    tr = _true_range(df).iloc[:i]            # only bars BEFORE the reaction
    atr_abs = float(tr.tail(period).mean())
    if not atr_abs or atr_abs != atr_abs or prev_close <= 0:
        return None
    atr_pct = atr_abs / prev_close * 100
    gap_pct = (float(row["Open"]) / prev_close - 1) * 100
    ret_pct = (float(row["Close"]) / prev_close - 1) * 100

    idx_ret = None
    if idx is not None and len(idx):
        ic = idx.dropna()
        idates = [pd.Timestamp(x).date() for x in ic.index]
        if reaction_date in idates:
            j = idates.index(reaction_date)
            if j >= 1:
                idx_ret = (float(ic.iloc[j]) / float(ic.iloc[j - 1]) - 1) * 100
    rel_pct = ret_pct - (idx_ret or 0.0)

    base = df["Volume"].iloc[max(0, i - 20):i]
    avg_vol = float(base.mean()) if len(base) else 0.0
    vol_x = (float(row["Volume"]) / avg_vol) if avg_vol > 0 else None

    return {
        "reaction_date": reaction_date.isoformat(),
        "prev_close": round(prev_close, 4),
        "gap_pct": round(gap_pct, 2),
        "gap_atr": round(gap_pct / atr_pct, 2),
        "ret_pct": round(ret_pct, 2),
        "ret_atr": round(ret_pct / atr_pct, 2),
        "index_ret_pct": None if idx_ret is None else round(idx_ret, 2),
        "rel_ret_pct": round(rel_pct, 2),
        "rel_atr": round(rel_pct / atr_pct, 2),
        "atr_pct": round(atr_pct, 2),
        "volume_x": None if vol_x is None else round(vol_x, 2),
        "reaction_low": round(float(row["Low"]), 4),
        "price": round(float(df["Close"].iloc[-1]), 4),
        "price_vs_low_pct": round(
            (float(df["Close"].iloc[-1]) / float(row["Low"]) - 1) * 100, 2),
    }


def is_material(r: dict | None, c: dict) -> bool:
    return bool(r) and abs(r.get("rel_atr") or 0) >= c["min_reaction_atr"]


def reaction_is_real(r: dict | None, c: dict) -> bool:
    """The post_earnings test: beat the index by enough ATRs on real volume."""
    return (bool(r) and (r.get("rel_atr") or 0) >= c["min_reaction_atr"]
            and (r.get("volume_x") or 0) >= c["min_volume_multiple"])


# ========================================================= result numbers
_ABS = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5,
        "lac": 1e5, "lacs": 1e5, "million": 1e6, "millions": 1e6, "mn": 1e6,
        "m": 1e6, "billion": 1e9, "billions": 1e9, "bn": 1e9, "b": 1e9,
        "thousand": 1e3, "thousands": 1e3, "k": 1e3}


def to_abs(value, unit):
    """Value in absolute currency units, or None for an unknown unit. The
    two sides of a growth figure may be quoted in different units (a filing
    in lakh, last year's quarter restated in crore)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    u = re.sub(r"[^a-z]", "", str(unit or "").lower())
    for pre in ("inr", "rs", "usd", "us", "dollars", "in"):
        if u.startswith(pre) and len(u) > len(pre):
            u = u[len(pre):]
            break
    if u in ("inr", "rs", "usd", "rupees", "dollars", "us"):
        return v
    f = _ABS.get(u)
    return None if f is None else v * f


def growth_pct(cur, prior):
    """Year-on-year growth in %. None when it is not meaningful: a missing
    figure, or a base of zero or less (a loss-to-profit swing is not +X%)."""
    if cur is None or prior is None or prior <= 0:
        return None
    return round((cur / prior - 1) * 100, 1)


def result_growth(entry: dict) -> dict:
    """Growth for revenue / operating profit / PAT from the analyst's raw
    quarter and year-ago values. The analyst's own percentages, if any, are
    ignored. Each side carries its own unit (falling back to the block's)."""
    out = {}
    base_unit = entry.get("unit")
    for k_out, k_in in (("revenue_growth_pct", "revenue"),
                        ("op_profit_growth_pct", "op_profit"),
                        ("pat_growth_pct", "pat")):
        cur_b = entry.get("current") or {}
        pri_b = entry.get("prior") or {}
        cur = to_abs(cur_b.get(k_in), cur_b.get("unit") or base_unit)
        pri = to_abs(pri_b.get(k_in), pri_b.get("unit") or base_unit)
        out[k_out] = growth_pct(cur, pri)
    return out


def result_quality(entry: dict) -> tuple:
    """(ok, reason). Good means revenue AND operating profit grew year on
    year and the profit did not come mainly from one-offs."""
    g = result_growth(entry)
    rev, op = g["revenue_growth_pct"], g["op_profit_growth_pct"]
    if rev is None or op is None:
        return False, "revenue or operating-profit growth not computable"
    if rev <= 0:
        return False, f"revenue {rev:+g}% year on year"
    if op <= 0:
        return False, f"operating profit {op:+g}% year on year"
    if str(entry.get("profit_from", "")).lower() in ("one-off", "one_off",
                                                      "oneoff"):
        return False, "profit growth is mainly one-off"
    return True, ""


STANCES = ("WATCH", "SETUP", "QUALITY CONCERN", "NEGATIVE", "—")


def stance_for(entry: dict, reaction: dict | None, has_setup: bool,
               c: dict) -> str:
    """Python's call on a reporter. SETUP needs a surviving post_earnings
    idea AND clean quality; headline profit without operating strength is a
    QUALITY CONCERN, never a setup."""
    g = result_growth(entry)
    pat, op, rev = (g["pat_growth_pct"], g["op_profit_growth_pct"],
                    g["revenue_growth_pct"])
    ok, _why = result_quality(entry)
    one_off = str(entry.get("profit_from", "")).lower() in (
        "one-off", "one_off", "oneoff")
    if pat is not None and pat > 0 and not ok and (
            one_off or (op is not None and op <= 0)
            or (rev is not None and rev <= 0)):
        return "QUALITY CONCERN"
    weak = ((pat is not None and pat < 0) and
            ((op is not None and op < 0) or (rev is not None and rev < 0)))
    if weak or (reaction and (reaction.get("rel_atr") or 0)
                <= -c["min_reaction_atr"] and not ok):
        return "NEGATIVE"
    if ok and pat is not None and pat > 0:
        if has_setup:
            return "SETUP"
        if reaction is None or is_material(reaction, c):
            return "WATCH"
    return "—"


# ================================================================ sources
def _get(url: str, **kw):
    import requests
    return requests.get(url, headers=HEADERS, timeout=kw.pop("timeout", 30),
                        **kw)


_RESULT_DESC = ("outcome of board meeting", "financial result",
                "integrated filing")
_RESULT_TEXT = re.compile(
    r"(un-?audited|audited)?\s*(standalone|consolidated)?\s*financial results"
    r"|results for the (quarter|period|half)", re.I)


def nse_results(today: dt.date, calendar_days: int = 7) -> list:
    """NSE corporate announcements for the window, filtered to result
    filings. Needs only a browser User-Agent; BSE refuses scripts."""
    frm = (today - dt.timedelta(days=calendar_days)).strftime("%d-%m-%Y")
    to = today.strftime("%d-%m-%Y")
    r = _get("https://www.nseindia.com/api/corporate-announcements"
             f"?index=equities&from_date={frm}&to_date={to}", timeout=60)
    if not r.ok:
        raise RuntimeError(f"NSE HTTP {r.status_code}")
    data = r.json()
    if not isinstance(data, list):
        raise RuntimeError("NSE returned no list")
    out = []
    for a in data:
        desc = (a.get("desc") or "").lower()
        text = a.get("attchmntText") or ""
        if "intimation" in desc or "newspaper" in desc:
            continue                       # a FUTURE meeting, or a reprint
        if not (desc.startswith(_RESULT_DESC) and _RESULT_TEXT.search(text)):
            continue
        try:
            ann = dt.datetime.strptime(a["sort_date"], "%Y-%m-%d %H:%M:%S")
        except (KeyError, ValueError):
            continue
        out.append({"symbol": a.get("symbol"), "name": a.get("sm_name"),
                    "announced": ann, "source": "nse"})
    return out


def _core(name: str) -> str:
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"\b(limited|ltd|private|pvt|inc|corp|corporation)\b\.?", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def gnews_results(universe: dict, quarter: int) -> list:
    """Second India source: Google News headlines about results, matched to
    universe company names. Weaker timing (the headline time, not the
    filing time) so it only ever ADDS reporters."""
    import email.utils
    import feedparser
    names = {_core(n): t for t, n in universe.items() if len(_core(n)) >= 6}
    queries = [f"Q{quarter} results when:1d", f"Q{quarter} results when:3d",
               "quarterly results net profit when:1d"]
    out, ok = [], False
    for q in queries:
        url = ("https://news.google.com/rss/search?q="
               + q.replace(" ", "+") + "&hl=en-IN&gl=IN&ceid=IN:en")
        try:
            feed = feedparser.parse(_get(url).content)
        except Exception:  # noqa: BLE001
            continue
        ok = True
        for e in feed.entries:
            title = " " + _core(e.get("title", "")) + " "
            for core, tk in names.items():
                if f" {core} " in title:
                    try:
                        ts = email.utils.parsedate_to_datetime(e.get("published"))
                        ann = ts.astimezone(
                            dt.timezone(dt.timedelta(hours=5, minutes=30))
                        ).replace(tzinfo=None)
                    except Exception:  # noqa: BLE001
                        continue
                    out.append({"symbol": tk, "name": universe[tk],
                                "announced": ann, "source": "gnews"})
    if not ok:
        raise RuntimeError("Google News unreachable")
    return out


def nasdaq_results(day: dt.date) -> list:
    r = _get(f"https://api.nasdaq.com/api/calendar/earnings?date={day}")
    if not r.ok:
        raise RuntimeError(f"Nasdaq HTTP {r.status_code}")
    rows = ((r.json().get("data") or {}).get("rows")) or []
    out = []
    for x in rows:
        t = (x.get("time") or "")
        timing = ("before_open" if "pre-market" in t else
                  "after_close" if "after-hours" in t else "unknown")
        out.append({"symbol": x.get("symbol"), "name": x.get("name"),
                    "date": day, "timing": timing, "eps": x.get("eps"),
                    "eps_est": x.get("epsForecast"), "source": "nasdaq"})
    return out


def _num(s):
    try:
        return float(str(s).replace("$", "").replace(",", "").replace("(", "-")
                     .replace(")", ""))
    except (TypeError, ValueError):
        return None


def eps_surprise_pct(eps, est):
    """(reported - consensus) / |consensus|, computed here: the feed's own
    surprise column is often 'N/A' on the day itself."""
    e, f = _num(eps), _num(est)
    if e is None or f is None or f == 0:
        return None
    return round((e - f) / abs(f) * 100, 1)


# ================================================================== scan
def _universe(name: str) -> dict:
    import csv
    p = os.path.join(ROOT, "data", name)
    try:
        with open(p, newline="", encoding="utf-8") as f:
            return {r["ticker"]: r["name"] for r in csv.DictReader(f)}
    except OSError:
        return {}


def _download(tickers: list, days: int = 183) -> dict:
    """{ticker: DataFrame} of the last ~6 months, from the shared price
    store (task 12). The screener stored these same names minutes earlier,
    so this is normally no network at all; it used to re-download six months
    of the whole universe and cost about 30 s of every morning run."""
    import prices as _prices
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    try:
        got = _prices.frames(tickers, start=start)
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for t, d in got.items():
        d = d.dropna(subset=["Close"])
        if len(d) > 30:
            out[t] = d
    return out


def must_have_tickers() -> set:
    t = set()
    for fn in ("portfolio.json", "open_calls.json"):
        try:
            with open(os.path.join(OUT, fn)) as f:
                d = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        rows = d if isinstance(d, list) else (d.get("positions") or [])
        for r in rows:
            if isinstance(r, dict) and r.get("ticker"):
                t.add(r["ticker"])
    return t


def scan(today: dt.date | None = None) -> dict:
    c = cfg()
    today = today or dt.date.today()
    errors, counts = [], {}
    result = {"as_of": today.isoformat(), "config": {
        k: c[k] for k in ("lookback_sessions", "min_reaction_atr",
                          "min_volume_multiple", "entry_window_sessions")},
        "earnings_blind": False, "blind": {"india": False, "us": False},
        "sources": counts, "errors": errors, "reporters": [],
        "upcoming": [], "pending_top": []}
    if not c["enabled"]:
        result["disabled"] = True
        _write(result)
        return result

    india, us = _universe("universe_india.csv"), _universe("universe_us.csv")
    raw = {"india": {}, "us": {}}        # ticker -> merged record

    # ---------------- India: NSE filings (primary) + Google News (second)
    got_india = False
    try:
        rows = nse_results(today)
        got_india = True
        counts["nse"] = len({r["symbol"] for r in rows})
        for r in rows:
            tk = f"{r['symbol']}.NS"
            if tk in india:
                rec = raw["india"].setdefault(tk, {
                    "name": india[tk], "sources": set(), "announced": None})
                rec["sources"].add("nse")
                if rec["announced"] is None or r["announced"] < rec["announced"]:
                    rec["announced"] = r["announced"]
                    rec["timing_source"] = "nse"
    except Exception as e:  # noqa: BLE001
        errors.append(f"nse: {str(e)[:80]}")
    try:
        q = {7: 1, 8: 1, 9: 2, 10: 2, 11: 2, 12: 3, 1: 3, 2: 3}.get(
            today.month, 4)
        rows = gnews_results(india, q)
        got_india = True
        counts["gnews"] = len({r["symbol"] for r in rows})
        for r in rows:
            rec = raw["india"].setdefault(r["symbol"], {
                "name": r["name"], "sources": set(), "announced": None})
            rec["sources"].add("gnews")
            if rec["announced"] is None:
                rec["announced"] = r["announced"]
                rec["timing_source"] = "gnews"
    except Exception as e:  # noqa: BLE001
        errors.append(f"gnews: {str(e)[:80]}")
    result["blind"]["india"] = not got_india

    # ---------------- US: Nasdaq earnings calendar (whole market per day)
    got_us = False
    for back in range(0, c["lookback_sessions"] + 4):
        day = today - dt.timedelta(days=back)
        if day.weekday() >= 5:
            continue
        try:
            rows = nasdaq_results(day)
            got_us = True
        except Exception as e:  # noqa: BLE001
            errors.append(f"nasdaq {day}: {str(e)[:60]}")
            continue
        for r in rows:
            if r["symbol"] in us:
                rec = raw["us"].setdefault(r["symbol"], {
                    "name": us[r["symbol"]], "sources": set(),
                    "announced": None})
                rec["sources"].add("nasdaq")
                rec.update(date=day, timing=r["timing"],
                           eps=r["eps"], eps_est=r["eps_est"])
    counts["nasdaq"] = len(raw["us"])
    result["blind"]["us"] = not got_us
    result["earnings_blind"] = any(result["blind"].values())

    # upcoming (next 5 sessions): US from the calendar, India by intimation
    d, ahead = today, 0
    while ahead < 5:
        d += dt.timedelta(days=1)
        if not is_trading_day(d, "us"):
            continue
        ahead += 1
        try:
            for r in nasdaq_results(d):
                if r["symbol"] in us:
                    result["upcoming"].append({
                        "ticker": r["symbol"], "name": us[r["symbol"]],
                        "date": d.isoformat(), "market": "us",
                        "timing": r["timing"]})
        except Exception:  # noqa: BLE001
            break

    # ---------------- prices and reaction for every reporter
    tick = {"india": list(raw["india"]), "us": list(raw["us"])}
    idx_sym = {"india": "^NSEI", "us": "^GSPC"}
    prices = _download(tick["india"] + tick["us"] + list(idx_sym.values()))
    must = must_have_tickers()
    window_floor = {}
    for m in ("india", "us"):
        d, n = today, 0
        while n < c["lookback_sessions"]:
            d -= dt.timedelta(days=1)
            if is_trading_day(d, m):
                n += 1
        window_floor[m] = d
    pending = []
    for m in ("india", "us"):
        idx = prices.get(idx_sym[m])
        idx_close = idx["Close"] if idx is not None else None
        for tk, rec in raw[m].items():
            if m == "india":
                ann = rec["announced"]
                if ann is None:
                    continue
                timing = india_timing(ann)
                rdate = reaction_session(ann, "india", timing)
            else:
                timing = rec["timing"]
                ann = dt.datetime.combine(rec["date"], dt.time(12, 0))
                rdate = reaction_session(ann, "us", timing)
            if rdate < window_floor[m]:
                continue                          # older than the window
            df = prices.get(tk)
            react = compute_reaction(df, idx_close, rdate) if df is not None \
                else None
            entry = {
                "ticker": tk, "name": rec["name"], "market": m,
                "sources": sorted(rec["sources"]),
                "announced": ann.isoformat(timespec="minutes"),
                "timing": timing, "timing_source": rec.get("timing_source"),
                "reaction_date": rdate.isoformat(),
                "reacted": react is not None,
                "sessions_since": sessions_between(rdate, today, m),
                "held_or_open": tk in must,
            }
            if m == "us":
                entry["eps"], entry["eps_est"] = rec.get("eps"), rec.get("eps_est")
                entry["eps_surprise_pct"] = eps_surprise_pct(
                    rec.get("eps"), rec.get("eps_est"))
            if react:
                entry.update(react)
                entry["material"] = is_material(react, c)
                entry["reaction_real"] = reaction_is_real(react, c)
            else:
                entry["material"] = False
                entry["reaction_real"] = False
                if df is not None and len(df):
                    entry["avg_traded_value"] = round(float(
                        (df["Close"] * df["Volume"]).tail(20).mean()), 0)
                    pending.append(entry)
            result["reporters"].append(entry)
    result["pending_top"] = [
        {k: p[k] for k in ("ticker", "name", "market", "announced")}
        for p in sorted(pending, key=lambda p: -p.get("avg_traded_value", 0))
        if not p["reacted"]][:15]
    counts["reporters"] = len(result["reporters"])
    _write(result)
    return result


def _write(d: dict) -> None:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "earnings.json"), "w") as f:
        json.dump(d, f, indent=1, default=str)


def load() -> dict:
    try:
        with open(os.path.join(OUT, "earnings.json")) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def safe_scan() -> dict:
    """scan() that can never raise: a crash becomes earnings_blind, so the
    run goes on and says so."""
    try:
        return scan()
    except Exception as e:  # noqa: BLE001
        d = {"as_of": dt.date.today().isoformat(), "earnings_blind": True,
             "blind": {"india": True, "us": True},
             "errors": [f"scan crashed: {type(e).__name__}: {str(e)[:80]}"],
             "reporters": [], "upcoming": [], "pending_top": [], "sources": {}}
        _write(d)
        return d


# ================================================================== enrich
def report_path() -> str:
    argv = sys.argv
    if "--report" in argv and argv.index("--report") + 1 < len(argv):
        return os.path.join(OUT, os.path.basename(argv[argv.index("--report") + 1]))
    return os.path.join(OUT, "report.json")


def filed_flags(entry: dict, filed: dict | None, tol_pct: float = 2.0) -> list:
    """Where the analyst's reported quarter differs from the figures the
    company filed with the exchange (official.py, XBRL) by more than tol_pct.
    The filed numbers are the company's own; a web figure that disagrees is
    the one to distrust. No filed quarter: nothing to check."""
    if not filed:
        return []
    import official
    cur = entry.get("current") or {}
    unit = cur.get("unit") or entry.get("unit")
    other = {k: to_abs(cur.get(k), unit) for k in ("revenue", "op_profit",
                                                   "pat")}
    return official.compare_results(filed, other, tol_pct,
                                    other_label="Reported")


def build_results_block(rep: dict, earn: dict, held: set, c: dict,
                        filed: dict | None = None,
                        filed_tol_pct: float = 2.0) -> dict:
    """The RESULTS JUST OUT lines, computed. Adds growth %, stance, the
    reaction numbers, and a line for every held reporter the analyst
    skipped. `filed` is {ticker: quarter as filed} from out/official.json;
    a reported figure that differs from it gets a flag."""
    filed = filed or {}
    by_tk = {r["ticker"]: r for r in earn.get("reporters") or []}
    setups = {i.get("ticker") for i in rep.get("ideas") or []
              if i.get("setup") == "post_earnings"}
    lines, seen = [], set()
    for e in rep.get("results") or []:
        if not isinstance(e, dict) or not e.get("ticker"):
            continue
        tk = e["ticker"]
        seen.add(tk)
        r = by_tk.get(tk) or {}
        react = r if r.get("reacted") else None
        g = result_growth(e)
        st = stance_for(e, react, tk in setups, c)
        lines.append({
            "ticker": tk, "quarter": e.get("quarter"), **g,
            "profit_from": e.get("profit_from"),
            "guidance": e.get("guidance"), "source_url": e.get("source_url"),
            "reacted": bool(react), "ret_pct": r.get("ret_pct"),
            "rel_ret_pct": r.get("rel_ret_pct"), "ret_atr": r.get("ret_atr"),
            "rel_atr": r.get("rel_atr"), "volume_x": r.get("volume_x"),
            "sessions_since": r.get("sessions_since"),
            "held": tk in held, "stance": st,
            "quality_reason": result_quality(e)[1],
            "filed_flags": filed_flags(e, filed.get(tk), filed_tol_pct),
        })
    unaddressed = []
    reviewed = {h.get("ticker") for h in rep.get("holdings_review") or []}
    for tk in sorted(held):
        r = by_tk.get(tk)
        if r and tk not in seen and tk not in reviewed:
            unaddressed.append({"ticker": tk, "reaction_date": r.get("reaction_date"),
                                "rel_ret_pct": r.get("rel_ret_pct")})
    # a held company with a NEGATIVE result gets an exit review row
    review_rows = []
    for ln in lines:
        if ln["held"] and ln["stance"] == "NEGATIVE" and ln["ticker"] not in reviewed:
            review_rows.append({
                "ticker": ln["ticker"], "verdict": "REVIEW",
                "reason": (f"Weak result ({ln['quarter']}: PAT "
                           f"{ln['pat_growth_pct']}%, op. profit "
                           f"{ln['op_profit_growth_pct']}%). Decide hold, trim "
                           f"or exit today.")})
    return {"results_block": lines, "results_unaddressed": unaddressed,
            "_review_rows": review_rows}


def enrich() -> None:
    path = report_path()
    try:
        with open(path) as f:
            rep = json.load(f)
    except Exception as e:  # noqa: BLE001
        print(f"[earnings] no report to enrich ({e})")
        return
    earn = load()
    held = set()
    try:
        with open(os.path.join(OUT, "portfolio.json")) as f:
            held = {p["ticker"] for p in json.load(f).get("positions", [])}
    except Exception:  # noqa: BLE001
        pass
    filed, tol = {}, 2.0
    try:
        import official
        from config_loader import load as _load_cfg
        filed = official.load().get("results") or {}
        tol = float((_load_cfg().get("official") or {}).get(
            "results_diff_pct", 2.0))
    except Exception:  # noqa: BLE001
        pass
    block = build_results_block(rep, earn, held, cfg(), filed, tol)
    rows = block.pop("_review_rows")
    rep.update(block)
    if rows:
        rep.setdefault("holdings_review", []).extend(rows)
    rep["earnings_blind"] = bool(earn.get("earnings_blind", not earn))
    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    print(f"[earnings] {len(block['results_block'])} result line(s), "
          f"{len(block['results_unaddressed'])} held reporter(s) unaddressed"
          + (", EARNINGS BLIND" if rep["earnings_blind"] else ""))


def show() -> None:
    d = load()
    if not d:
        print("no out/earnings.json — run: python3 scripts/earnings.py scan")
        return
    print(f"as of {d.get('as_of')} | sources {d.get('sources')} | "
          f"blind {d.get('blind')}")
    for e in d.get("errors") or []:
        print(f"  ! {e}")
    rows = sorted(d.get("reporters") or [],
                  key=lambda r: -abs(r.get("rel_atr") or 0))
    print(f"{len(rows)} reporter(s) in the window")
    for r in rows[:40]:
        if r.get("reacted"):
            print(f"  {r['ticker']:<14} {r['market']:<5} react {r['reaction_date']} "
                  f"ret {r['ret_pct']:+.1f}% rel {r['rel_ret_pct']:+.1f}% "
                  f"({r['rel_atr']:+.1f} ATR) vol {r['volume_x']}x "
                  f"day {r['sessions_since']} {'*' if r.get('reaction_real') else ''}"
                  f" {','.join(r['sources'])}")
        else:
            print(f"  {r['ticker']:<14} {r['market']:<5} announced "
                  f"{r['announced']} — reacts {r['reaction_date']} (pending)")
    if d.get("upcoming"):
        print("Reporting in the next 5 sessions:",
              ", ".join(f"{u['ticker']} {u['date']}" for u in d["upcoming"][:25]))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "scan":
        d = safe_scan()
        print(f"[earnings] {len(d['reporters'])} reporter(s) | sources "
              f"{d['sources']} | blind {d['blind']}"
              + "".join(f"\n  ! {e}" for e in d.get("errors") or []))
    elif cmd == "enrich":
        enrich()
    else:
        show()
