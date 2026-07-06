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
                if s == "^NSEI" and len(c) > 55:
                    sma50 = c.rolling(50).mean()
                    above = float(c.iloc[-1]) > float(sma50.iloc[-1])
                    rising = float(sma50.iloc[-1]) > float(sma50.iloc[-6])
                    if above and rising:
                        regime = {"state": "BULLISH",
                                  "detail": "NIFTY above rising 50DMA"}
                    elif not above and not rising:
                        regime = {"state": "BEARISH",
                                  "detail": "NIFTY below falling 50DMA"}
                    else:
                        regime = {"state": "NEUTRAL",
                                  "detail": "NIFTY/50DMA mixed"}
            except Exception:  # noqa: BLE001
                continue
    except Exception as e:  # noqa: BLE001
        print(f"[context] indices failed: {e}")
    return out, regime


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


def news_headlines(max_age_hours: int = 26, per_feed: int = 15) -> list[dict]:
    cutoff = dt.datetime.utcnow() - dt.timedelta(hours=max_age_hours)
    items = []
    for feed in CFG["news_feeds"]:
        try:
            parsed = feedparser.parse(feed)
            for e in parsed.entries[:per_feed]:
                ts = e.get("published_parsed") or e.get("updated_parsed")
                if ts and dt.datetime(*ts[:6]) < cutoff:
                    continue
                items.append(
                    {
                        "source": parsed.feed.get("title", feed)[:40],
                        "title": e.get("title", "")[:200],
                    }
                )
        except Exception:  # noqa: BLE001
            continue
    return items[:60]


# ------------------------------------------------------------------- main
if __name__ == "__main__":
    today = dt.date.today().isoformat()

    indices, regime = indices_snapshot()
    context = {
        "date": today,
        "regime_mechanical": regime,
        "indices": indices,
        "commodities": commodities_snapshot(),
        "crypto": crypto_snapshot(),
        "headlines": news_headlines(),
    }
    with open(os.path.join(OUT, "market_context.json"), "w") as f:
        json.dump(context, f, indent=1)
    print(f"[context] indices={len(context['indices'])} "
          f"crypto={len(context['crypto'])} headlines={len(context['headlines'])}")

    shortlist = {
        "date": today,
        "india": screen(CFG["universe_india"], CFG["shortlist_india"], "IN"),
        "us": screen(CFG["universe_us"], CFG["shortlist_us"], "US"),
    }
    with open(os.path.join(OUT, "shortlist.json"), "w") as f:
        json.dump(shortlist, f, indent=1)
    print("[screen] done.")
