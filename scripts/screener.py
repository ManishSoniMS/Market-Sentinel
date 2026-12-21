#!/usr/bin/env python3
"""
Daily quantitative screen over the full universe.

Downloads 1y of daily OHLCV for every name (chunked), computes technical
indicators, scores each name on a TRADE score (swing setups) and an INVEST
score (accumulation candidates), and writes:

  out/shortlist.json       top candidates + their metrics (Claude's input)
  out/market_context.json  indices, world levels, FII/DII flows, crypto
                           (news.py adds the headlines)

Pure math + free data. The judgment layer (Claude) runs afterwards.
"""
import datetime as dt
import json
import os
import sys
import time
import warnings

import numpy as np
import pandas as pd
import requests

warnings.filterwarnings("ignore")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prices  # noqa: E402  (local price store; scripts/ is not a package)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)

from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
CFG = load_config()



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



# ------------------------------------------------------------------ breadth
BREADTH_SESSIONS = 40       # enough for the lookback plus the 10-day return


def above50_flags(close: pd.Series) -> pd.Series:
    """True where a name closed above ITS OWN 50-day average, for the last
    BREADTH_SESSIONS sessions that have a 50-day average."""
    close = close.dropna()
    sma = close.rolling(50).mean()
    flags = (close > sma)[sma.notna()]
    return flags.iloc[-BREADTH_SESSIONS:]


def breadth_series(flag_map: dict, min_names: int = 5) -> pd.Series:
    """% of the universe above its own 50DMA, per session. A session counts
    only when at least `min_names` names have a value, so a thin tail of
    dates cannot swing the figure."""
    if not flag_map:
        return pd.Series(dtype=float)
    df = pd.concat(flag_map, axis=1)
    ok = df.notna().sum(axis=1) >= min_names
    return (df[ok].astype(float).mean(axis=1) * 100).dropna()


def classify_regime(close: pd.Series, name: str, breadth: pd.Series | None,
                    rcfg: dict | None = None) -> dict:
    """One market's regime. BEARISH -> RECOVERY -> BULLISH, plus NEUTRAL.

    Base state is the old rule (above rising 50DMA = BULLISH, below falling
    = BEARISH, else NEUTRAL). RECOVERY overrides BEARISH and NEUTRAL when ANY
    of: (a) index above its 20DMA and 50DMA while the 50DMA is still falling,
    (b) breadth crossed above recovery_breadth_pct from below within the last
    recovery_lookback sessions and is still above it, (c) the index's
    10-session return exceeds recovery_10d_return_pct. The firing conditions
    and the breadth figure are written into the result."""
    rcfg = rcfg or {}
    b_pct = float(rcfg.get("recovery_breadth_pct", 50))
    look = int(rcfg.get("recovery_lookback", 15))
    r10 = float(rcfg.get("recovery_10d_return_pct", 5))
    close = close.dropna()
    sma50, sma20 = close.rolling(50).mean(), close.rolling(20).mean()
    last = float(close.iloc[-1])
    above50 = last > float(sma50.iloc[-1])
    above20 = last > float(sma20.iloc[-1])
    rising = float(sma50.iloc[-1]) > float(sma50.iloc[-6])
    if above50 and rising:
        state, detail = "BULLISH", f"{name} above rising 50DMA"
    elif not above50 and not rising:
        state, detail = "BEARISH", f"{name} below falling 50DMA"
    else:
        state, detail = "NEUTRAL", f"{name}/50DMA mixed"
    fired = []
    if state != "BULLISH":
        if above50 and above20 and not rising:
            fired.append("above 20DMA and 50DMA while the 50DMA still falls")
        if breadth is not None and len(breadth) > look:
            tail = breadth.iloc[-(look + 1):]
            crossed = any(tail.iloc[k - 1] < b_pct <= tail.iloc[k]
                          for k in range(1, len(tail)))
            if crossed and float(tail.iloc[-1]) >= b_pct:
                fired.append(f"breadth crossed above {b_pct:g}% within "
                             f"{look} sessions")
        if len(close) > 10:
            ret10 = (last / float(close.iloc[-11]) - 1) * 100
            if ret10 > r10:
                fired.append(f"10-session return {ret10:+.1f}% > {r10:g}%")
        if fired:
            state, detail = "RECOVERY", f"{name} recovering: " + "; ".join(fired)
    out = {"state": state, "detail": detail, "index": name,
           "pct_from_50dma": round((last / float(sma50.iloc[-1]) - 1) * 100, 2),
           "breadth_pct": (round(float(breadth.iloc[-1]), 1)
                           if breadth is not None and len(breadth) else None),
           "recovery_triggers": fired}
    return out


# ---------------------------------------------------------------- screening
def _keep_bars(bars: dict | None, ticker: str, df) -> None:
    """Pack one name's history for out/price_cache.json (terminal reads it).
    Never lets a cache problem break the screen itself."""
    if bars is None:
        return
    try:
        from pricecache import pack
        p = pack(df)
        if p:
            bars[ticker] = p
    except Exception:  # noqa: BLE001
        pass


def screen(universe_csv: str, top_n: int, tag: str,
           breadth_flags: dict | None = None,
           bars: dict | None = None, frames_fn=None) -> list[dict]:
    """Shortlist for one universe. `breadth_flags`, when given, is filled with
    {ticker: Series[bool]} (close above its own 50DMA, last sessions) for
    every name analysed: the screener already holds all the price history,
    so market breadth costs no extra download. `bars` is filled the same way
    with the compact close/volume history the terminal commands read.

    Prices come from the local store (scripts/prices.py): a year on the first
    run, only the new days afterwards. `frames_fn(tickers)` is injectable so
    a test can run the screen on fixtures."""
    uni = pd.read_csv(os.path.join(ROOT, universe_csv))
    names = dict(zip(uni["ticker"], uni["name"]))
    tickers = list(names)
    get = frames_fn or (lambda ts: prices.history(
        ts, sleep=1, fresh_s=prices.fresh_seconds()))
    rows = []

    def take(frames: dict) -> int:
        n = 0
        for t, df in frames.items():
            try:
                m = analyze_one(df)
                if m:
                    m["ticker"] = t
                    m["name"] = names[t]
                    rows.append(m)
                    n += 1
                    if breadth_flags is not None:
                        breadth_flags[t] = above50_flags(df["Close"])
                    _keep_bars(bars, t, df)
            except Exception:  # noqa: BLE001
                continue
        return n

    take(get(tickers))

    # retry pass: some NSE symbols fail intermittently on Yahoo
    got = {r["ticker"] for r in rows}
    missing = [t for t in tickers if t not in got]
    if missing:
        print(f"[screen:{tag}] retrying {len(missing)} missing symbols...")
        time.sleep(5)
        recovered = take(get(missing))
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
def indices_snapshot(breadth: dict | None = None) -> list[dict]:
    breadth = breadth or {}
    rcfg = CFG.get("regime", {})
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
        # the shared price store (task 12): no re-download of a year the
        # store already holds; ~6 months, as the old period="6mo" read
        data = prices.frames(list(symbols), start=(
            dt.date.today() - dt.timedelta(days=183)).isoformat())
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
                    r = classify_regime(c, name, breadth.get(market), rcfg)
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
        data = prices.frames(list(symbols), start=(
            dt.date.today() - dt.timedelta(days=92)).isoformat())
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


def world_levels_from(data: dict, spec: list) -> list:
    """Level, 1-day and 5-day change for each world market in `spec`
    (config world_levels). A yield also gets its change in basis points,
    because +2% on a 4.2% yield means 8 bp, which is how it is quoted."""
    out = []
    for item in spec or []:
        s = item.get("symbol")
        try:
            c = data[s]["Close"].dropna()
            if len(c) < 6:
                continue
            last, d1, d5 = float(c.iloc[-1]), float(c.iloc[-2]), float(c.iloc[-6])
            row = {"name": item.get("name") or s, "symbol": s,
                   "level": round(last, 3 if item.get("kind") == "yield" else 2),
                   "as_of": str(c.index[-1])[:10],
                   "chg_1d_pct": round((last / d1 - 1) * 100, 2),
                   "chg_5d_pct": round((last / d5 - 1) * 100, 2)}
            if item.get("kind") == "yield":
                row["chg_1d_bp"] = round((last - d1) * 100, 1)
                row["chg_5d_bp"] = round((last - d5) * 100, 1)
            out.append(row)
        except Exception:  # noqa: BLE001
            continue
    return out


def world_levels() -> list:
    """The world levels through the shared price store (task 12)."""
    spec = CFG.get("world_levels") or []
    if not spec:
        return []
    try:
        data = prices.frames([x["symbol"] for x in spec], start=(
            dt.date.today() - dt.timedelta(days=40)).isoformat())
    except Exception as e:  # noqa: BLE001
        print(f"[context] world levels failed: {e}")
        return []
    return world_levels_from(data, spec)


def flows() -> dict:
    """FII/DII cash-market flows with a 20-day history (official.py). Says
    why when there are none, e.g. the source is not on the allowlist."""
    try:
        import official
        return official.flows_block(CFG)
    except Exception as e:  # noqa: BLE001
        return {"available": False, "note": f"flows failed: {e}"}


def selected_markets(argv: list, cfg: dict) -> list:
    """['india'], ['us'] or both. --markets india,us beats config
    screener.markets, which defaults to both (weekly and manual runs)."""
    raw = None
    if "--markets" in argv:
        i = argv.index("--markets")
        raw = argv[i + 1] if i + 1 < len(argv) else None
    if raw is None:
        cur = (cfg.get("screener") or {}).get("markets") or ["india", "us"]
        raw = ",".join(cur) if isinstance(cur, list) else str(cur)
    got = [m.strip().lower() for m in raw.split(",") if m.strip()]
    got = [m for m in ("india", "us") if m in got]
    return got or ["india", "us"]


def carry_regimes(regimes: dict, regime: dict, markets: list, today: str,
                  prev_path: str | None = None, max_age_days: int = 5) -> dict:
    """A market that was not screened has no breadth today, so its freshly
    computed regime would lose the breadth-based RECOVERY trigger. Carry the
    last full regime instead (up to max_age_days old) and mark it. Returns
    the back-compat India regime."""
    try:
        with open(prev_path or os.path.join(OUT, "market_context.json")) as f:
            old = json.load(f)
    except Exception:  # noqa: BLE001
        return regime
    odate = old.get("date")
    try:
        age = (dt.date.fromisoformat(today) - dt.date.fromisoformat(odate)).days
    except Exception:  # noqa: BLE001
        return regime
    for m in ("india", "us"):
        if m in markets or age > max_age_days:
            continue
        r = (old.get("regimes") or {}).get(m)
        if r and r.get("state") not in (None, "UNKNOWN"):
            regimes[m] = {**r, "carried_from": odate}
            if m == "india":
                regime = dict(regimes[m])
    return regime


def screen_markets(markets: list, prev: dict, today: str, cfg: dict,
                   flags: dict, bars: dict, frames_fn=None) -> dict:
    """The shortlist document for this run. Only the requested markets are
    downloaded and screened; the other keeps its previous list, labelled with
    its age in `carried_from`, so nothing downstream sees a market vanish."""
    shortlist = {"date": today, "markets": markets}
    carried = {}
    for m, csv_key, n_key, tag in (
            ("india", "universe_india", "shortlist_india", "IN"),
            ("us", "universe_us", "shortlist_us", "US")):
        if m in markets:
            shortlist[m] = screen(cfg[csv_key], cfg[n_key], tag, flags[m],
                                  bars, frames_fn)
        else:
            shortlist[m] = prev.get(m, [])
            # a list carried twice keeps the date it was really screened
            carried[m] = ((prev.get("carried_from") or {}).get(m)
                          or prev.get("date")) if prev.get(m) else None
    if carried:
        shortlist["carried_from"] = carried
    return shortlist


# ------------------------------------------------------------------- main
if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    today = dt.date.today().isoformat()

    # skip a duplicate scan if today's shortlist is < 4h old (pass --force
    # to override). Saves ~10 min when the screener was already run manually.
    sl_path = os.path.join(OUT, "shortlist.json")
    want = selected_markets(sys.argv, CFG)
    if "--force" not in sys.argv and os.path.exists(sl_path):
        age_h = (time.time() - os.path.getmtime(sl_path)) / 3600
        try:
            prev_sl = json.load(open(sl_path))
        except Exception:  # noqa: BLE001
            prev_sl = {}
        # a shortlist that skipped a market is not "already done" for it
        have = prev_sl.get("markets") or ["india", "us"]
        if (prev_sl.get("date") == today and age_h < 4
                and all(m in have for m in want)):
            print(f"[screen] shortlist is {age_h:.1f}h old and from today "
                  f"— skipping rescan (use --force to rescan)")
            sys.exit(0)

    # Which markets to screen. The morning India run does not need US prices
    # (the evening US run owns them), and the evening run does not need
    # India's, so each asks for its own: `--markets india` / `--markets us`.
    markets = selected_markets(sys.argv, CFG)
    prev = {}
    try:
        with open(sl_path) as f:
            prev = json.load(f)
    except Exception:  # noqa: BLE001
        pass

    # Screen FIRST: market breadth is computed from the same price history,
    # and the regime (which needs it) goes into market_context.json.
    flags = {"india": {}, "us": {}}
    bars = {}
    shortlist = screen_markets(markets, prev, today, CFG, flags, bars)
    print(f"[screen] markets={markets} prices: {prices.summary()}")
    try:
        import usage
        usage.note(requests=prices.STATS["requests"],
                   rows=prices.STATS["rows"])
    except Exception:  # noqa: BLE001
        pass
    if bars:                       # terminal price cache, from the same scan
        try:
            import pricecache
            pricecache.save(bars, merge=len(markets) < 2)
            print(f"[screen] price cache: {len(bars)} names")
        except Exception as e:  # noqa: BLE001
            print(f"[screen] price cache not written: {e}")
    breadth = {"india": breadth_series(flags["india"]),
               "us": breadth_series(flags["us"])}
    indices, regime, regimes = indices_snapshot(breadth)
    regime = carry_regimes(regimes, regime, markets, today)
    # News is collected by news.py, which runs after this and fills
    # `headlines` and data_quality. Until it does, the context says blind,
    # so a failed news stage is reported, never silently "no news".
    context = {
        "date": today,
        "data_quality": {
            "headline_count": 0,
            "news_blind": True,
            "news_note": "filled by scripts/news.py",
        },
        "regime_mechanical": regime,        # India — kept for back-compat
        "regimes": regimes,                 # per market: india / us / crypto
        "indices": indices,
        "world": world_levels(),            # yields, dollar, oil, gold, VIX, INR
        "flows": flows(),                   # FII/DII net, 20-day history
        "commodities": commodities_snapshot(),
        "crypto": crypto_snapshot(),
        "headlines": [],
    }
    with open(os.path.join(OUT, "market_context.json"), "w") as f:
        json.dump(context, f, indent=1)
    print(f"[context] indices={len(context['indices'])} "
          f"world={len(context['world'])} crypto={len(context['crypto'])} "
          f"flows={'yes' if context['flows'].get('available') else 'no'}"
          + (f" ({context['flows'].get('note')})"
             if context['flows'].get('note') else ""))
    print(f"[context] regimes: " + " | ".join(
        f"{m}={r.get('state')}" for m, r in regimes.items()))

    with open(os.path.join(OUT, "shortlist.json"), "w") as f:
        json.dump(shortlist, f, indent=1)
    print("[screen] done.")
