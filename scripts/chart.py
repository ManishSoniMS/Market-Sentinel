#!/usr/bin/env python3
"""
Chart analysis, computed in Python (task 15).

Reads OHLCV from the price store (prices.frames), computes trend, swing
levels, volatility, breakouts and divergences deterministically, and writes
out/charts.json. The analyst interprets the labels; it never draws a level
by eye. The checks below run in SHADOW only: they are recorded per call and
reviewed weekly, and they never block, size or rank a live call.

Every function is pure over lists, so each one has a fixture test.

  python3 scripts/chart.py                 # holdings, open calls, shortlist -> out/charts.json
  python3 scripts/chart.py TCS.NS          # print one ticker's features
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402

OUT = os.path.join(ROOT, "out")
INSUFFICIENT = "insufficient history"


def ccfg(cfg: dict | None = None) -> dict:
    d = {"min_history": 200, "pivot_window": 5, "level_merge_atr": 0.5,
         "extended_atr": 2.5, "breakout_lookback": 55,
         "breakout_volume_x": 1.5, "images_max": 3}
    d.update(((cfg if cfg is not None else load_config()).get("chart")) or {})
    return d


# ---------------------------------------------------------------- basics
def sma(vals: list, n: int, end: int | None = None):
    """Mean of the n values ending at index `end` (exclusive of later bars)."""
    end = len(vals) if end is None else end
    if end < n or end > len(vals):
        return None
    return sum(vals[end - n:end]) / n


def atr14(high: list, low: list, close: list, n: int = 14):
    """Wilder's ATR from high/low/close; None without n+1 bars."""
    if len(close) < n + 1:
        return None
    tr = [max(high[i] - low[i], abs(high[i] - close[i - 1]),
              abs(low[i] - close[i - 1])) for i in range(1, len(close))]
    a = sum(tr[:n]) / n
    for t in tr[n:]:
        a = (a * (n - 1) + t) / n
    return a


def trend(close: list) -> str | None:
    """up: close > 50DMA > 200DMA and the 50DMA rose over 10 sessions;
    down: the mirror; else sideways."""
    m50, m200 = sma(close, 50), sma(close, 200)
    m50_prev = sma(close, 50, len(close) - 10)
    if None in (m50, m200, m50_prev):
        return None
    c = close[-1]
    if c > m50 > m200 and m50 > m50_prev:
        return "up"
    if c < m50 < m200 and m50 < m50_prev:
        return "down"
    return "sideways"


def swing_pivots(high: list, low: list, w: int = 5) -> tuple:
    """(highs, lows) as [(index, price)]: fractal highs/lows, w bars each
    side, strictly higher/lower than every neighbour in the window."""
    hs, ls = [], []
    for i in range(w, len(high) - w):
        if high[i] == max(high[i - w:i + w + 1]) and \
                high[i] > max(high[i - w:i] + high[i + 1:i + w + 1]):
            hs.append((i, high[i]))
        if low[i] == min(low[i - w:i + w + 1]) and \
                low[i] < min(low[i - w:i] + low[i + 1:i + w + 1]):
            ls.append((i, low[i]))
    return hs, ls


def cluster_levels(prices: list, atr: float, merge_atr: float = 0.5) -> list:
    """Pivots within merge_atr x ATR of the running cluster mean join it.
    Returns [{"price": mean, "touches": n}] ascending."""
    out, cur = [], []
    for p in sorted(prices):
        if cur and p - (sum(cur) / len(cur)) > merge_atr * atr:
            out.append(cur)
            cur = []
        cur.append(p)
    if cur:
        out.append(cur)
    return [{"price": round(sum(c) / len(c), 4), "touches": len(c)}
            for c in out]


def levels_around(close_px: float, lv: list, atr: float, keep: int = 3):
    """The `keep` nearest levels below (support) and above (resistance)."""
    sup = sorted((l for l in lv if l["price"] < close_px),
                 key=lambda l: -l["price"])[:keep]
    res = sorted((l for l in lv if l["price"] > close_px),
                 key=lambda l: l["price"])[:keep]
    for l in sup + res:
        l["atr_away"] = round((l["price"] - close_px) / atr, 2)
    return sup, res


def room_to_resistance(close_px: float, res: list, atr: float):
    """ATRs up to the nearest resistance with >= 2 touches; None if none."""
    for l in sorted(res, key=lambda l: l["price"]):
        if l["touches"] >= 2 and l["price"] > close_px:
            return round((l["price"] - close_px) / atr, 2)
    return None


def target_vs_resistance(entry_mid, target, all_levels: list):
    """'blocked' when a level with >= 3 touches lies between entry and
    target, 'clear' otherwise; None without a plan."""
    if not entry_mid or not target:
        return None
    lo, hi = sorted((entry_mid, target))
    for l in all_levels:
        if l["touches"] >= 3 and lo < l["price"] < hi:
            return "blocked"
    return "clear"


def extension(close: list, atr: float):
    m20 = sma(close, 20)
    return None if m20 is None or not atr else round((close[-1] - m20) / atr, 2)


def breakout(close: list, volume: list, lookback: int = 55,
             vol_x: float = 1.5) -> bool:
    """Close above the highest close of the prior `lookback` sessions AND
    volume >= vol_x times its 50-day average."""
    if len(close) < lookback + 1 or len(volume) < 51:
        return False
    avg_v = sum(volume[-51:-1]) / 50
    return (close[-1] > max(close[-lookback - 1:-1]) and avg_v > 0
            and volume[-1] >= vol_x * avg_v)


def squeeze(close: list, n: int = 20, year: int = 252, pct: float = 0.2):
    """Today's 20-day Bollinger bandwidth is in the lowest `pct` of its last
    `year` values. None without n + 60 bars."""
    if len(close) < n + 60:
        return None
    bw = []
    for end in range(n, len(close) + 1):
        w = close[end - n:end]
        m = sum(w) / n
        sd = (sum((x - m) ** 2 for x in w) / n) ** 0.5
        bw.append(4 * sd / m if m else 0)
    ref = bw[-year:]
    below = sum(1 for v in ref if v < bw[-1])
    return below / len(ref) <= pct


def rsi14(close: list, n: int = 14) -> list:
    """Wilder RSI series aligned to `close` (None before bar n)."""
    out = [None] * len(close)
    if len(close) <= n:
        return out
    gains = [max(close[i] - close[i - 1], 0) for i in range(1, len(close))]
    loss = [max(close[i - 1] - close[i], 0) for i in range(1, len(close))]
    ag, al = sum(gains[:n]) / n, sum(loss[:n]) / n

    def val(a, b):
        return 100.0 if b == 0 else 100 - 100 / (1 + a / b)
    out[n] = val(ag, al)
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + loss[i]) / n
        out[i + 1] = val(ag, al)
    return out


def divergence(high: list, low: list, close: list, w: int = 5):
    """'bearish' when the last two swing highs make a higher price high on a
    lower RSI; 'bullish' for lows (lower price low, higher RSI); else None."""
    r = rsi14(close)
    hs, ls = swing_pivots(high, low, w)
    if len(hs) >= 2:
        (i1, p1), (i2, p2) = hs[-2], hs[-1]
        if r[i1] is not None and r[i2] is not None and p2 > p1 \
                and r[i2] < r[i1]:
            return "bearish"
    if len(ls) >= 2:
        (i1, p1), (i2, p2) = ls[-2], ls[-1]
        if r[i1] is not None and r[i2] is not None and p2 < p1 \
                and r[i2] > r[i1]:
            return "bullish"
    return None


def volume_balance(close: list, volume: list, n: int = 20):
    """Up-day volume / down-day volume over the last n sessions."""
    if len(close) < n + 1:
        return None
    up = sum(volume[i] for i in range(-n, 0) if close[i] > close[i - 1])
    dn = sum(volume[i] for i in range(-n, 0) if close[i] < close[i - 1])
    return round(up / dn, 2) if dn else None


def rel_strength(close: list, bench: list, n: int):
    """n-session return minus the benchmark's, in percentage points."""
    if len(close) <= n or len(bench) <= n or not close[-n - 1] \
            or not bench[-n - 1]:
        return None
    return round(((close[-1] / close[-n - 1])
                  - (bench[-1] / bench[-n - 1])) * 100, 2)


def pos_52w(high: list, low: list, close: list):
    h, l = max(high[-252:]), min(low[-252:])
    return None if h == l else round((close[-1] - l) / (h - l), 2)


def setup_label(tr, ext, is_breakout, close_px, sup: list, atr) -> str:
    """First match wins: downtrend, extended, breakout, pullback, range."""
    if tr == "down":
        return "downtrend"
    if ext is not None and ext > 2.5:
        return "extended"
    if is_breakout:
        return "breakout"
    if tr == "up" and atr:
        for l in sup:
            if l["touches"] >= 2 and 0 <= (close_px - l["price"]) <= atr:
                return "pullback"
    if tr == "sideways":
        return "range"
    return "none"


# ------------------------------------------------------------- one ticker
def analyse(bars: dict, bench_close: list | None = None,
            cfg: dict | None = None) -> dict:
    """bars: {"high": [...], "low": [...], "close": [...], "volume": [...]}
    oldest first. Short history is reported, not guessed."""
    c = ccfg(cfg)
    close = [float(x) for x in bars.get("close") or []]
    if len(close) < int(c["min_history"]):
        return {"setup": INSUFFICIENT, "sessions": len(close)}
    high = [float(x) for x in bars["high"]]
    low = [float(x) for x in bars["low"]]
    vol = [float(x or 0) for x in bars["volume"]]
    atr = atr14(high, low, close)
    if not atr:
        return {"setup": INSUFFICIENT, "sessions": len(close)}
    last = close[-1]
    hs, ls = swing_pivots(high, low, int(c["pivot_window"]))
    allv = cluster_levels([p for _, p in hs] + [p for _, p in ls], atr,
                          float(c["level_merge_atr"]))
    sup, res = levels_around(last, [dict(l) for l in allv], atr)
    tr = trend(close)
    ext = extension(close, atr)
    bo = breakout(close, vol, int(c["breakout_lookback"]),
                  float(c["breakout_volume_x"]))
    rsi = rsi14(close)[-1]
    return {
        "sessions": len(close), "close": round(last, 2),
        "atr": round(atr, 2), "trend": tr,
        "support": sup, "resistance": res, "all_levels": allv,
        "room_to_resistance_atr": room_to_resistance(last, res, atr),
        "extension_atr": ext, "breakout": bo, "squeeze": squeeze(close),
        "rsi": None if rsi is None else round(rsi, 1),
        "divergence": divergence(high, low, close, int(c["pivot_window"])),
        "volume_balance": volume_balance(close, vol),
        "rs20": rel_strength(close, bench_close or [], 20),
        "rs60": rel_strength(close, bench_close or [], 60),
        "pos_52w": pos_52w(high, low, close),
        "setup": setup_label(tr, ext, bo, last, sup, atr),
    }


def shadow_checks(ch: dict, entry_lo, entry_hi, target) -> dict:
    """The three recorded-never-blocking checks for a plan. would_block is
    1 when any fires; nothing reads it except the weekly review."""
    if not ch or ch.get("setup") == INSUFFICIENT:
        return {}
    mid = (entry_lo + entry_hi) / 2 if entry_lo and entry_hi else None
    checks = {
        "target_blocked": target_vs_resistance(
            mid, target, ch.get("all_levels") or []) == "blocked",
        "extended_entry": (ch.get("extension_atr") or 0) > 2.5,
        "against_trend": ch.get("trend") == "down",
    }
    return {"checks": checks, "would_block": int(any(checks.values())),
            "setup": ch.get("setup")}


# ------------------------------------------------------------------ brief
def _n(v, nd=0):
    return f"{v:,.{nd}f}"


def line(ticker: str, ch: dict) -> str:
    if not ch or ch.get("setup") == INSUFFICIENT:
        return f"CHART {ticker}: {INSUFFICIENT}"
    s = ch["support"][0] if ch.get("support") else None
    r = ch["resistance"][0] if ch.get("resistance") else None
    dec = 2 if (ch.get("close") or 0) < 100 else 0
    parts = [ch.get("trend") or "n/a", ch["setup"]]
    if s:
        parts.append(f"S {_n(s['price'], dec)} ({s['touches']}x, "
                     f"{s['atr_away']:+.1f} ATR)")
    if r:
        parts.append(f"R {_n(r['price'], dec)} ({r['touches']}x, "
                     f"{r['atr_away']:+.1f} ATR)")
    if ch.get("rsi") is not None:
        parts.append(f"RSI {ch['rsi']:.0f}")
    if ch.get("rs20") is not None:
        parts.append(f"RS20 {ch['rs20']:+.1f}%")
    if ch.get("volume_balance") is not None:
        parts.append(f"vol {ch['volume_balance']}")
    if ch.get("divergence"):
        parts.append(f"{ch['divergence']} divergence")
    return f"CHART {ticker}: " + " · ".join(parts)


# ------------------------------------------------------------------- run
def bench_for(ticker: str) -> str:
    return "^NSEI" if ticker.upper().endswith((".NS", ".BO")) else "^GSPC"


def _bars(df) -> dict:
    d = df.dropna(subset=["Close"])
    return {"high": d["High"].tolist(), "low": d["Low"].tolist(),
            "close": d["Close"].tolist(), "volume": d["Volume"].fillna(0).tolist()}


def run(tickers: list | None = None, cfg: dict | None = None,
        frames_fn=None, out_dir: str | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    out_dir = out_dir or OUT
    if tickers is None:
        import news
        tickers = list(news.watch_names(out_dir))
    if frames_fn is None:
        import prices
        frames_fn = prices.frames
    benches = sorted({bench_for(t) for t in tickers})
    fr = frames_fn(list(tickers) + benches)
    charts, lines = {}, {}
    for t in tickers:
        df = fr.get(t)
        if df is None or not len(df):
            charts[t] = {"setup": INSUFFICIENT, "sessions": 0}
        else:
            b = fr.get(bench_for(t))
            charts[t] = analyse(_bars(df), b["Close"].dropna().tolist()
                                if b is not None and len(b) else None, cfg)
        lines[t] = line(t, charts[t])
    doc = {"date": dt.date.today().isoformat(), "charts": charts,
           "lines": lines}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "charts.json.tmp"), "w") as f:
        json.dump(doc, f, indent=1)
    os.replace(os.path.join(out_dir, "charts.json.tmp"),
               os.path.join(out_dir, "charts.json"))
    return doc


def load(out_dir: str | None = None) -> dict:
    try:
        with open(os.path.join(out_dir or OUT, "charts.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ----------------------------------------------------------------- images
def render_plan_chart(ticker: str, df, entry_lo, entry_hi, stop, target,
                      out_dir: str | None = None):
    """One PNG with entry band, stop and target, or None without matplotlib
    (a chart must never fail a report)."""
    import terminal
    plt = terminal._matplotlib()
    if plt is None:
        print("[chart] matplotlib missing: chart images skipped")
        return None
    try:
        d = df.dropna(subset=["Close"]).tail(126)
        fig, ax = plt.subplots(figsize=(6, 3.2))
        ax.plot(d.index, d["Close"], color="#1f2937", linewidth=1.4)
        if entry_lo and entry_hi:
            ax.axhspan(entry_lo, entry_hi, color="#2563eb", alpha=0.18)
        if stop:
            ax.axhline(stop, color="#dc2626", linestyle="--", linewidth=1)
        if target:
            ax.axhline(target, color="#16a34a", linestyle="--", linewidth=1)
        ax.set_title(f"{ticker}: entry band, stop, target", fontsize=9)
        ax.tick_params(labelsize=6)
        fig.autofmt_xdate()
        import re
        path = os.path.join(out_dir or OUT, "chart_" + re.sub(
            r"[^A-Z0-9]", "_", ticker.upper()) + ".png")
        for dpi in (80, 60, 45):
            fig.savefig(path, dpi=dpi)
            if os.path.getsize(path) <= terminal.PHOTO_MAX_BYTES:
                break
        plt.close(fig)
        return path
    except Exception as e:  # noqa: BLE001
        print(f"[chart] image for {ticker} failed: {e}")
        return None


def send_images(report_path: str, cfg: dict | None = None) -> int:
    """After the report: one PNG per final published pick, up to images_max.
    Best effort; never raises."""
    try:
        cfg = cfg if cfg is not None else load_config()
        with open(report_path) as f:
            rep = json.load(f)
        import prices
        import portfolio
        n = 0
        for i in (rep.get("ideas") or [])[:int(ccfg(cfg)["images_max"])]:
            t = i.get("ticker")
            df = prices.frames([t]).get(t)
            if df is None:
                continue
            ez = i.get("entry_zone") or [None, None]
            p = render_plan_chart(t, df, ez[0], ez[1], i.get("stop_loss"),
                                  i.get("target_1"))
            if p:
                portfolio.send_photo(p, f"{t} entry {ez[0]}-{ez[1]} stop "
                                        f"{i.get('stop_loss')} target "
                                        f"{i.get('target_1')}")
                n += 1
        return n
    except Exception as e:  # noqa: BLE001
        print(f"[chart] images skipped: {e}")
        return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] not in ("run",):
        import prices
        t = sys.argv[1]
        fr = prices.frames([t, bench_for(t)])
        if t not in fr:
            print(f"no price history for {t}")
            sys.exit(1)
        b = fr.get(bench_for(t))
        ch = analyse(_bars(fr[t]), b["Close"].dropna().tolist()
                     if b is not None else None)
        ch.pop("all_levels", None)
        print(json.dumps(ch, indent=1))
        print(line(t, ch))
    else:
        d = run()
        print(f"[chart] {len(d['charts'])} tickers -> out/charts.json")
