#!/usr/bin/env python3
"""
Daily quantitative screen over the full universe.

Downloads 1y of daily OHLCV for every name (chunked), computes technical
indicators, scores each name on a TRADE score (swing setups) and an INVEST
score (accumulation candidates), and writes:

  out/shortlist.json       top candidates + their metrics (Claude's input)
  out/market_context.json  indices, crypto majors, fresh news headlines

Pure math + free data. The judgment layer (Claude) runs afterwards.
"""
import datetime as dt
import json
import os
import sys
import time
import warnings

import feedparser
import numpy as np
import pandas as pd
import requests
import yaml
import yfinance as yf

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)

with open(os.path.join(ROOT, "config.yaml")) as f:
    CFG = yaml.safe_load(f)

CHUNK = 50
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


# ---------------------------------------------------------------- indicators
def rsi(series: pd.Series, period: int = 14) -> float:
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return float((100 - 100 / (1 + rs)).iloc[-1])


def atr_pct(df: pd.DataFrame, period: int = 14) -> float:
    hl = df["High"] - df["Low"]
    hc = (df["High"] - df["Close"].shift()).abs()
    lc = (df["Low"] - df["Close"].shift()).abs()
    tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1] / df["Close"].iloc[-1] * 100)


def analyze_one(df: pd.DataFrame) -> dict | None:
    df = df.dropna()
    if len(df) < 210:
        return None
    close = df["Close"]
    last = float(close.iloc[-1])
    sma50 = float(close.rolling(50).mean().iloc[-1])
    sma200 = float(close.rolling(200).mean().iloc[-1])
    hi52 = float(close.rolling(250, min_periods=200).max().iloc[-1])
    lo52 = float(close.rolling(250, min_periods=200).min().iloc[-1])
    vol20 = float(df["Volume"].rolling(20).mean().iloc[-1])
    vol_surge = float(df["Volume"].iloc[-1] / vol20) if vol20 > 0 else 0.0

    m = {
        "price": round(last, 2),
        "rsi14": round(rsi(close), 1),
        "sma50_dist_pct": round((last / sma50 - 1) * 100, 1),
        "sma200_dist_pct": round((last / sma200 - 1) * 100, 1),
        "off_52w_high_pct": round((last / hi52 - 1) * 100, 1),
        "above_52w_low_pct": round((last / lo52 - 1) * 100, 1),
        "ret_1m_pct": round((last / float(close.iloc[-21]) - 1) * 100, 1),
        "ret_3m_pct": round((last / float(close.iloc[-63]) - 1) * 100, 1),
        "ret_6m_pct": round((last / float(close.iloc[-126]) - 1) * 100, 1),
        "vol_surge_x": round(vol_surge, 2),
        "atr_pct": round(atr_pct(df), 2),
        "avg_traded_value": round(vol20 * last, 0),
    }

    # ---- TRADE score: momentum + trend + participation, RSI not exhausted
    ts = 0.0
    ts += np.clip(m["ret_1m_pct"], -10, 20) * 1.5          # near momentum
    ts += 10 if last > sma50 > sma200 else 0                # trend alignment
    ts += np.clip((m["vol_surge_x"] - 1) * 10, 0, 20)       # volume surge
    ts += 10 if 45 <= m["rsi14"] <= 65 else (-10 if m["rsi14"] > 75 else 0)
    ts += 8 if -8 <= m["off_52w_high_pct"] <= -1 else 0     # near breakout zone
    m["trade_score"] = round(ts, 1)

    # ---- INVEST score: long uptrend intact, healthy pullback, not euphoric
    iv = 0.0
    iv += np.clip(m["ret_6m_pct"], -20, 40) * 0.8
    iv += 15 if last > sma200 else -10
    iv += np.clip(-m["off_52w_high_pct"], 0, 25) * 0.6      # pullback depth
    iv += 8 if m["rsi14"] < 55 else 0
    m["invest_score"] = round(iv, 1)
    return m


# ---------------------------------------------------------------- screening
def screen(universe_csv: str, top_n: int, tag: str) -> list[dict]:
    uni = pd.read_csv(os.path.join(ROOT, universe_csv))
    names = dict(zip(uni["ticker"], uni["name"]))
    tickers = list(names)
    rows = []
    for i in range(0, len(tickers), CHUNK):
        chunk = tickers[i : i + CHUNK]
        try:
            data = yf.download(
                chunk, period="1y", interval="1d", group_by="ticker",
                threads=True, progress=False, auto_adjust=True,
            )
        except Exception as e:  # noqa: BLE001
            print(f"[screen:{tag}] chunk {i} failed: {e}")
            time.sleep(5)
            continue
        for t in chunk:
            try:
                df = data[t] if len(chunk) > 1 else data
                m = analyze_one(df)
                if m:
                    m["ticker"] = t
                    m["name"] = names[t]
                    rows.append(m)
            except Exception:  # noqa: BLE001
                continue
        time.sleep(1)

    # retry pass: some NSE symbols fail intermittently on Yahoo
    got = {r["ticker"] for r in rows}
    missing = [t for t in tickers if t not in got]
    if missing:
        print(f"[screen:{tag}] retrying {len(missing)} missing symbols...")
        time.sleep(5)
        recovered = 0
        for i in range(0, len(missing), 25):
            sub = missing[i:i + 25]
            try:
                data = yf.download(sub, period="1y", interval="1d",
                                   group_by="ticker", threads=True,
                                   progress=False, auto_adjust=True)
            except Exception:  # noqa: BLE001
                continue
            for t in sub:
                try:
                    df = data[t] if len(sub) > 1 else data
                    m = analyze_one(df)
                    if m:
                        m["ticker"] = t
                        m["name"] = names[t]
                        rows.append(m)
                        recovered += 1
                except Exception:  # noqa: BLE001
                    continue
            time.sleep(2)
        print(f"[screen:{tag}] recovered {recovered}/{len(missing)}")

    # liquidity floor: skip illiquid names (bottom decile by traded value)
    if rows:
        floor = np.percentile([r["avg_traded_value"] for r in rows], 10)
        rows = [r for r in rows if r["avg_traded_value"] >= floor]

    trade = sorted(rows, key=lambda r: r["trade_score"], reverse=True)[:top_n]
    invest = sorted(rows, key=lambda r: r["invest_score"], reverse=True)[:top_n]
    seen, merged = set(), []
    for r in trade + invest:
        if r["ticker"] not in seen:
            seen.add(r["ticker"])
            r["bucket_hint"] = "trade" if r in trade else "invest"
            merged.append(r)
    print(f"[screen:{tag}] scanned={len(rows)} shortlisted={len(merged)}")
    return merged


# ------------------------------------------------------------ market context
def indices_snapshot() -> list[dict]:
    symbols = {
        "^NSEI": "NIFTY 50", "^NSEBANK": "BANK NIFTY", "^BSESN": "SENSEX",
        "^GSPC": "S&P 500", "^IXIC": "NASDAQ", "INR=X": "USD/INR",
    }
    out = []
    regime = {"state": "UNKNOWN", "detail": ""}
    # One regime per market. A falling NIFTY says nothing about whether to
    # buy a US stock, and using it to block US ideas defeats the entire
    # purpose of diversifying away from India — which is why the India bear
    # tape was silently suppressing every US candidate.
    regimes = {}
    REGIME_OF = {"^NSEI": ("india", "NIFTY"), "^GSPC": ("us", "S&P 500")}
    try:
        data = yf.download(
            list(symbols), period="6mo", interval="1d",
            group_by="ticker", progress=False, auto_adjust=True,
        )
        for s, label in symbols.items():
            try:
                c = data[s]["Close"].dropna()
                out.append(
                    {
                        "index": label,
                        "last": round(float(c.iloc[-1]), 2),
                        "chg_1d_pct": round(float(c.iloc[-1] / c.iloc[-2] - 1) * 100, 2),
                        "chg_1w_pct": round(float(c.iloc[-1] / c.iloc[-6] - 1) * 100, 2),
                    }
                )
                if s in REGIME_OF and len(c) > 55:
                    market, name = REGIME_OF[s]
                    sma50 = c.rolling(50).mean()
                    above = float(c.iloc[-1]) > float(sma50.iloc[-1])
                    rising = float(sma50.iloc[-1]) > float(sma50.iloc[-6])
                    if above and rising:
                        r = {"state": "BULLISH",
                             "detail": f"{name} above rising 50DMA"}
                    elif not above and not rising:
                        r = {"state": "BEARISH",
                             "detail": f"{name} below falling 50DMA"}
                    else:
                        r = {"state": "NEUTRAL",
                             "detail": f"{name}/50DMA mixed"}
                    r["index"] = name
                    r["pct_from_50dma"] = round(
                        (float(c.iloc[-1]) / float(sma50.iloc[-1]) - 1) * 100, 2)
                    regimes[market] = r
                    if market == "india":
                        regime = dict(r)      # back-compat: the India regime
            except Exception:  # noqa: BLE001
                continue
    except Exception as e:  # noqa: BLE001
        print(f"[context] indices failed: {e}")
    for m in ("india", "us"):
        regimes.setdefault(m, {"state": "UNKNOWN", "detail": "no data"})
    regimes["crypto"] = {"state": "UNKNOWN",
                         "detail": "crypto regime is judged on BTC in context"}
    return out, regime, regimes


def commodities_snapshot() -> list[dict]:
    """Global commodity prices as MACRO CONTEXT (drivers of equity ideas),
    not directly tradeable on Groww without F&O."""
    symbols = {
        "GC=F": "Gold", "SI=F": "Silver", "CL=F": "Crude (WTI)",
        "BZ=F": "Brent", "NG=F": "Nat Gas", "HG=F": "Copper",
    }
    out = []
    try:
        data = yf.download(
            list(symbols), period="3mo", interval="1d",
            group_by="ticker", progress=False, auto_adjust=True,
        )
        for s, label in symbols.items():
            try:
                c = data[s]["Close"].dropna()
                out.append(
                    {
                        "commodity": label,
                        "last_usd": round(float(c.iloc[-1]), 2),
                        "chg_1d_pct": round(float(c.iloc[-1] / c.iloc[-2] - 1) * 100, 2),
                        "chg_1w_pct": round(float(c.iloc[-1] / c.iloc[-6] - 1) * 100, 2),
                        "chg_1m_pct": round(float(c.iloc[-1] / c.iloc[-22] - 1) * 100, 2),
                    }
                )
            except Exception:  # noqa: BLE001
                continue
    except Exception as e:  # noqa: BLE001
        print(f"[context] commodities failed: {e}")
    return out


def crypto_snapshot() -> list[dict]:
    ids = ",".join(CFG["crypto_majors"])
    url = (
        "https://api.coingecko.com/api/v3/coins/markets"
        f"?vs_currency=usd&ids={ids}"
        "&price_change_percentage=24h,7d,30d"
    )
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        return [
            {
                "coin": c["symbol"].upper(),
                "name": c["name"],
                "price_usd": c["current_price"],
                "chg_24h_pct": round(c.get("price_change_percentage_24h") or 0, 2),
                "chg_7d_pct": round(
                    c.get("price_change_percentage_7d_in_currency") or 0, 2
                ),
                "chg_30d_pct": round(
                    c.get("price_change_percentage_30d_in_currency") or 0, 2
                ),
                "mcap_rank": c["market_cap_rank"],
            }
            for c in r.json()
        ]
    except Exception as e:  # noqa: BLE001
        print(f"[context] coingecko failed: {e}")
        return []


def news_headlines(max_age_hours: int = 30, per_feed: int = 15) -> list[dict]:
    """Fetch RSS headlines.

    Two failure modes killed this before:
    1. feedparser's default User-Agent is blocked (403) by several Indian
       finance sites -> zero entries, silently swallowed. We now fetch with
       requests + a browser UA and log every feed's result.
    2. The age filter could empty a feed entirely. Now, if filtering leaves
       a feed with nothing but it did return entries, we keep its newest
       few rather than dropping the source completely.
    """
    cutoff = dt.datetime.utcnow() - dt.timedelta(hours=max_age_hours)
    items: list[dict] = []
    for feed in CFG["news_feeds"]:
        try:
            r = requests.get(feed, headers=HEADERS, timeout=25)
            parsed = feedparser.parse(r.content)
            entries = parsed.entries[:per_feed]
            src = (parsed.feed.get("title") or feed.split("/")[2])[:40]
            fresh = []
            for e in entries:
                ts = e.get("published_parsed") or e.get("updated_parsed")
                if ts and dt.datetime(*ts[:6]) < cutoff:
                    continue
                fresh.append({"source": src,
                              "title": (e.get("title") or "")[:200]})
            if not fresh and entries:      # keep the source alive
                fresh = [{"source": src,
                          "title": (e.get("title") or "")[:200]}
                         for e in entries[:3]]
            items += fresh
            print(f"[news] {src}: http {r.status_code}, "
                  f"{len(entries)} entries -> {len(fresh)} used")
        except Exception as e:  # noqa: BLE001
            print(f"[news] FAILED {feed}: {e}")
    if not items:
        print("[news] ⚠️  WARNING: zero headlines fetched — the news/"
              "sentiment layer is BLIND today. Check network/feeds.")
    return items[:60]


# ------------------------------------------------------------------- main
if __name__ == "__main__":
    today = dt.date.today().isoformat()

    # skip a duplicate scan if today's shortlist is < 4h old (pass --force
    # to override). Saves ~10 min when the screener was already run manually.
    sl_path = os.path.join(OUT, "shortlist.json")
    if "--force" not in sys.argv and os.path.exists(sl_path):
        age_h = (time.time() - os.path.getmtime(sl_path)) / 3600
        try:
            prev_date = json.load(open(sl_path)).get("date")
        except Exception:  # noqa: BLE001
            prev_date = None
        if prev_date == today and age_h < 4:
            print(f"[screen] shortlist is {age_h:.1f}h old and from today "
                  f"— skipping rescan (use --force to rescan)")
            sys.exit(0)

    indices, regime, regimes = indices_snapshot()
    heads = news_headlines()
    context = {
        "date": today,
        "data_quality": {
            "headline_count": len(heads),
            "news_blind": len(heads) == 0,
        },
        "regime_mechanical": regime,        # India — kept for back-compat
        "regimes": regimes,                 # per market: india / us / crypto
        "indices": indices,
        "commodities": commodities_snapshot(),
        "crypto": crypto_snapshot(),
        "headlines": heads,
    }
    with open(os.path.join(OUT, "market_context.json"), "w") as f:
        json.dump(context, f, indent=1)
    print(f"[context] indices={len(context['indices'])} "
          f"crypto={len(context['crypto'])} headlines={len(context['headlines'])}")
    print(f"[context] regimes: " + " | ".join(
        f"{m}={r.get('state')}" for m, r in regimes.items()))

    shortlist = {
        "date": today,
        "india": screen(CFG["universe_india"], CFG["shortlist_india"], "IN"),
        "us": screen(CFG["universe_us"], CFG["shortlist_us"], "US"),
    }
    with open(os.path.join(OUT, "shortlist.json"), "w") as f:
        json.dump(shortlist, f, indent=1)
    print("[screen] done.")
