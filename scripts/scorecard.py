#!/usr/bin/env python3
"""
Sunday scorecard: judges the SYSTEM's signals in %, R-multiples, and against
index benchmarks — never in rupees (your real position sizes are yours).

Writes out/scorecard.json consumed by send_telegram.py.
"""
import datetime as dt
import json
import os
import sqlite3

import yaml
import yfinance as yf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "calls.db")

with open(os.path.join(ROOT, "config.yaml")) as f:
    CFG = yaml.safe_load(f)


def bench_perf(symbol: str, since: str) -> dict:
    hist = yf.download(symbol, start=since, interval="1d",
                       progress=False, auto_adjust=True)
    if hasattr(hist.columns, "levels"):
        hist.columns = hist.columns.get_level_values(0)
    c = hist["Close"].dropna()
    if len(c) < 2:
        return {"week_pct": None, "inception_pct": None}
    week = c.iloc[-6:] if len(c) >= 6 else c
    return {
        "week_pct": round(float(week.iloc[-1] / week.iloc[0] - 1) * 100, 2),
        "inception_pct": round(float(c.iloc[-1] / c.iloc[0] - 1) * 100, 2),
    }


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    inception = conn.execute(
        "SELECT v FROM meta WHERE k='inception'"
    ).fetchone()
    inception = inception["v"] if inception else dt.date.today().isoformat()
    week_ago = (dt.date.today() - dt.timedelta(days=7)).isoformat()

    all_calls = [dict(r) for r in conn.execute("SELECT * FROM calls")]
    week_pub = [c for c in all_calls if c["pub_date"] >= week_ago]
    closed_week = [
        c for c in all_calls
        if c["close_date"] and c["close_date"] >= week_ago
    ]
    wins = [c for c in closed_week if c["status"] == "WON"]
    losses = [c for c in closed_week if c["status"] == "LOST"]
    open_calls = [
        c for c in all_calls if c["status"] in ("PENDING", "TRIGGERED")
    ]

    def avg(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    # Model portfolio: alloc-weighted return of every idea ever closed,
    # plus open TRIGGERED marked to market. One normalized number.
    def contrib(c):
        if c["status"] in ("WON", "LOST") and c["pct_return"] is not None:
            return c["alloc_pct"] / 100 * c["pct_return"]
        if c["status"] == "TRIGGERED" and c["last_price"] and c["entry_fill"]:
            mtm = (c["last_price"] / c["entry_fill"] - 1) * 100
            return c["alloc_pct"] / 100 * mtm
        return 0.0

    model_inception = round(sum(contrib(c) for c in all_calls), 2)
    model_week = round(
        sum(contrib(c) for c in all_calls
            if (c["close_date"] or c["updated"] or "") >= week_ago), 2)

    # failure-mode buckets: fast stop-outs hint at stops-too-tight
    def days_between(a, b):
        import datetime as _d
        try:
            return (_d.date.fromisoformat(b) - _d.date.fromisoformat(a)).days
        except Exception:
            return None
    fast_stopouts = len([
        c for c in losses
        if c["trigger_date"] and c["close_date"]
        and (days_between(c["trigger_date"], c["close_date"]) or 99) <= 2
    ])

    worst = None
    if losses:
        w = min(losses, key=lambda c: c["pct_return"] or 0)
        worst = {"ticker": w["ticker"], "pct": w["pct_return"],
                 "pub_date": w["pub_date"]}

    benchmarks = []
    for b in CFG["benchmarks"]:
        try:
            p = bench_perf(b["symbol"], inception)
        except Exception:  # noqa: BLE001
            p = {"week_pct": None, "inception_pct": None}
        benchmarks.append({"name": b["name"], **p})

    r_all = [c["r_multiple"] for c in closed_week if c["r_multiple"] is not None]
    scorecard = {
        "week_ending": dt.date.today().isoformat(),
        "inception": inception,
        "published_this_week": len(week_pub),
        "triggered_this_week": len(
            [c for c in week_pub if c["status"] != "PENDING"
             and c["status"] != "EXPIRED"]
        ),
        "expired_untriggered": len(
            [c for c in week_pub if c["status"] == "EXPIRED"]
        ),
        "closed": len(closed_week),
        "wins": len(wins),
        "losses": len(losses),
        "hit_rate_pct": round(100 * len(wins) / len(closed_week), 1)
        if closed_week else None,
        "avg_win_pct": avg([c["pct_return"] for c in wins]),
        "avg_loss_pct": avg([c["pct_return"] for c in losses]),
        "expectancy_r": avg(r_all),
        "fast_stopouts": fast_stopouts,
        "model_week_pct": model_week,
        "model_inception_pct": model_inception,
        "benchmarks": benchmarks,
        "worst_call": worst,
        "open_positions": [
            {
                "ticker": c["ticker"], "status": c["status"],
                "entry": c["entry_fill"] or f"{c['entry_lo']}-{c['entry_hi']}",
                "last": c["last_price"], "stop": c["stop_loss"],
                "target": c["target_1"],
                "unrealized_pct": round(
                    (c["last_price"] / c["entry_fill"] - 1) * 100, 2
                ) if c["status"] == "TRIGGERED" and c["entry_fill"]
                and c["last_price"] else None,
            }
            for c in open_calls
        ],
    }
    with open(os.path.join(OUT, "scorecard.json"), "w") as f:
        json.dump(scorecard, f, indent=1)
    print("[scorecard] written")


if __name__ == "__main__":
    main()
