#!/usr/bin/env python3
"""
Sunday scorecard: judges the SYSTEM's signals in %, R-multiples, and against
index benchmarks — never in rupees (your real position sizes are yours).

Writes out/scorecard.json consumed by send_telegram.py.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import sqlite3


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "calls.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

CFG = load_config()


def check_invariants(previous: dict, current: dict) -> list[str]:
    """Guard the one thing a scorecard must never do: lose history.

    A lifetime total that falls week over week is not a bad week, it is a
    bug — and it shipped once already, when the "all-time" figure quietly
    reused a 7-day filter. Returns a list of broken invariants (empty when
    everything is consistent) so the caller can surface them in the report
    instead of printing a prettier wrong number.
    """
    broken = []
    for key, now in current.items():
        was = previous.get(key)
        if was is None:
            continue
        try:
            if int(now) < int(was):
                broken.append(
                    f"{key} closed count fell from {was} to {now} — a "
                    f"cumulative total cannot shrink; scorecard logic is wrong")
        except (TypeError, ValueError):
            continue
    return broken


def segment_totals(sp: list) -> dict:
    """One portfolio segment in rupees: a segment can hold both currencies."""
    def cost(p):
        return p.get("invested_inr", p["invested"])

    def value(p):
        return p.get("value_inr", p.get("market_value") or p["invested"])

    inv = sum(cost(p) for p in sp)
    mv = sum(value(p) for p in sp)
    return {
        "positions": len(sp),
        "invested": round(inv, 2),
        "market_value": round(mv, 2),
        "unrealized_amt": round(mv - inv, 2),
        "unrealized_pct": round(100 * (mv - inv) / inv, 2) if inv else 0,
        "by_purpose": {
            pur: round(sum(value(p) - cost(p)
                           for p in sp if p.get("purpose") == pur), 2)
            for pur in ("trade", "invest", "crypto", "ipo")
            if any(p.get("purpose") == pur for p in sp)
        },
    }


def closed_summary(calls: list) -> dict:
    """Hit rate, average return and expectancy of the closed calls given.
    Callers pass ONE market and say which epochs; nothing is pooled here."""
    cl = [c for c in calls
          if c.get("close_date") and c.get("status") in ("WON", "LOST")]
    wins = sum(1 for c in cl if c["status"] == "WON")
    ret = [c["pct_return"] for c in cl if c.get("pct_return") is not None]
    rs = [c["r_multiple"] for c in cl if c.get("r_multiple") is not None]
    return {"calls": len(calls), "closed": len(cl), "wins": wins,
            "losses": len(cl) - wins,
            "hit_rate_pct": round(100 * wins / len(cl), 1) if cl else None,
            "avg_return_pct": round(sum(ret) / len(ret), 2) if ret else None,
            "expectancy_r": round(sum(rs) / len(rs), 2) if rs else None}


R_BUCKETS = (("below -1R", None, -1.0), ("-1R to 0R", -1.0, 0.0),
             ("0R to 1R", 0.0, 1.0), ("1R to 2R", 1.0, 2.0),
             ("2R or more", 2.0, None))


def r_distribution(calls: list) -> list:
    """Closed calls counted by R multiple, lower bound included."""
    rs = [c["r_multiple"] for c in calls
          if c.get("close_date") and c.get("status") in ("WON", "LOST")
          and c.get("r_multiple") is not None]
    return [{"label": label, "count": sum(
        1 for r in rs if (lo is None or r >= lo) and (hi is None or r < hi))}
        for label, lo, hi in R_BUCKETS]


def split_by_setup(calls: list, min_sample: int = 20) -> dict:
    """Results per setup: calls, hit rate, average R. Rows with no setup are
    'general'. `sample_small` stays true below `min_sample` closed calls so
    no one reads a trend into five trades. (Day-one red % and worst drawdown
    need price history and live in attribution.py.)"""
    groups: dict = {}
    for c in calls:
        groups.setdefault(c.get("setup") or "general", []).append(c)
    out = {}
    for name, rows in sorted(groups.items()):
        closed = [c for c in rows if c.get("close_date")]
        won = [c for c in closed if c.get("status") == "WON"]
        rs = [c["r_multiple"] for c in closed if c.get("r_multiple") is not None]
        out[name] = {
            "calls": len(rows), "closed": len(closed), "wins": len(won),
            "hit_rate_pct": round(100 * len(won) / len(closed), 1)
            if closed else None,
            "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "sample_small": len(closed) < min_sample,
        }
    return out


def compare_near_misses(published: list, near: list,
                        min_sample: int = 20) -> dict:
    """Do ideas the gates rejected (near-misses, paper-tracked) do better
    than the ones the system published? Only a closed sample of at least
    `min_sample` near-misses can say a gate is too strict; below that the
    verdict stays silent about direction, because a few calls are noise."""
    def stats(rows):
        closed = [c for c in rows if c.get("close_date")
                  and c.get("status") in ("WON", "LOST")]
        rs = [c["r_multiple"] for c in closed
              if c.get("r_multiple") is not None]
        won = [c for c in closed if c["status"] == "WON"]
        return {"calls": len(rows), "closed": len(closed),
                "hit_rate_pct": round(100 * len(won) / len(closed), 1)
                if closed else None,
                "avg_r": round(sum(rs) / len(rs), 2) if rs else None}
    p, n = stats(published), stats(near)
    out = {"published": p, "near_miss": n, "min_sample": min_sample,
           "gate_may_be_too_strict": False}
    if n["closed"] < min_sample:
        out["verdict"] = (f"near-misses: {n['closed']} closed call(s) - "
                          f"sample too small to judge the gates (needs "
                          f"{min_sample})")
    elif p["avg_r"] is None or n["avg_r"] is None:
        out["verdict"] = "near-misses: not enough R-multiples to compare"
    elif n["avg_r"] > p["avg_r"]:
        out["gate_may_be_too_strict"] = True
        out["verdict"] = (f"near-misses beat published ideas over "
                          f"{n['closed']} closed calls (avg R "
                          f"{n['avg_r']:+.2f} vs {p['avg_r']:+.2f}): a quality "
                          f"gate may be too strict - check which one failed "
                          f"most")
    else:
        out["verdict"] = (f"near-misses did not beat published ideas over "
                          f"{n['closed']} closed calls (avg R "
                          f"{n['avg_r']:+.2f} vs {p['avg_r']:+.2f}): the "
                          f"gates look right")
    return out


def _value_book() -> list:
    """Filled value tranches vs NIFTY since fill (tracker.py owns it)."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "tracker", os.path.join(ROOT, "scripts", "tracker.py"))
        tr = ilu.module_from_spec(spec)
        spec.loader.exec_module(tr)
        return tr.value_book()
    except Exception:  # noqa: BLE001
        return []


def _shadow_sum(days: list) -> dict | None:
    """Trade feasibility at the live vs the longer window, summed over the
    funnel days that recorded it (SHADOW, task 14)."""
    sh = [d["shadow_trade_long"] for d in days
          if isinstance(d.get("shadow_trade_long"), dict)]
    if not sh:
        return None
    return {"days": len(sh),
            "window_live": sh[-1].get("window_live"),
            "window_long": sh[-1].get("window_long"),
            "checked": sum(x.get("checked") or 0 for x in sh),
            "feasible_live": sum(x.get("feasible_live") or 0 for x in sh),
            "feasible_long": sum(x.get("feasible_long") or 0 for x in sh)}


def value_summary(book: list, pending: int = 0) -> dict:
    """One line for the value book beside the swing record. The weekly
    health line said "0 calls, too early to judge" while five value names
    were bought: the value book was invisible to the scorecard (task 14).
    `book` = tracker.value_book() rows. Judged against NIFTY, not a hit
    rate."""
    def avg(vals):
        vals = [x for x in vals if x is not None]
        return round(sum(vals) / len(vals), 2) if vals else None
    return {"names": len({r["ticker"] for r in book}),
            "tranches_filled": len(book),
            "tranches_pending": int(pending),
            "avg_return_pct": avg([r.get("return_pct") for r in book]),
            "avg_nifty_pct": avg([r.get("nifty_pct") for r in book]),
            "avg_vs_nifty_pts": avg([r.get("vs_nifty_pts") for r in book])}


def us_by_section(calls: list, min_trade: int = 20) -> dict:
    """Closed US calls by section, and the recommendation the weekly must
    make once the trade record is large enough and still losing. Shadow
    only: us.sections_allowed is the owner's to change, never the code's."""
    # crypto is priced in USD but belongs to the India run: not a US call
    us = [c for c in calls if (c.get("currency") or "INR") == "USD"
          and c.get("section") != "crypto"
          and (c.get("tier") or "published") == "published"
          and c.get("close_date") and c.get("pct_return") is not None]
    out: dict = {"sections": {}, "recommendation": None}
    for sec in sorted({c.get("section") or "?" for c in us}):
        rows = [c for c in us if (c.get("section") or "?") == sec]
        wins = [c for c in rows if c.get("status") == "WON"]
        out["sections"][sec] = {
            "closed": len(rows), "wins": len(wins),
            "hit_rate_pct": round(100 * len(wins) / len(rows), 1),
            "avg_return_pct": round(sum(c["pct_return"] for c in rows)
                                    / len(rows), 2)}
    t = out["sections"].get("trade")
    if t and t["closed"] >= min_trade and t["avg_return_pct"] < 0:
        out["recommendation"] = (
            f"Restrict US to invest and value: {t['closed']} closed US trade "
            f"calls average {t['avg_return_pct']:+.2f}% with a "
            f"{t['hit_rate_pct']:g}% hit rate, against ~2% FX cost per round "
            f"trip. To do it, set us.sections_allowed: [invest, value].")
    return out


def _value_alerts() -> list:
    """Value names in the book that the corrected fair-value method no
    longer passes (value.method_alerts), for the weekly."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "value", os.path.join(ROOT, "scripts", "value.py"))
        V = ilu.module_from_spec(spec)
        spec.loader.exec_module(V)
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        pubs = [dict(r) for r in conn.execute(
            "SELECT ticker, ref_price, fair_mid FROM value_tranches "
            "WHERE COALESCE(setup,'value')='value' AND tranche_no=1 "
            "AND status IN ('PENDING','FILLED') ORDER BY pub_date")]
        conn.close()
        return V.method_alerts(
            pubs, V.load_dossiers(),
            float(CFG["costs"]["tax"]["ltcg_equity_pct"]),
            dt.date.today().isoformat())
    except Exception as e:  # noqa: BLE001
        print(f"[scorecard] value method check failed: {e}")
        return []


def _value_pending() -> int:
    try:
        conn = sqlite3.connect(DB)
        n = conn.execute("SELECT COUNT(*) FROM value_tranches WHERE "
                         "status='PENDING' AND "
                         "COALESCE(setup,'value')='value'").fetchone()[0]
        conn.close()
        return int(n or 0)
    except Exception:  # noqa: BLE001
        return 0


def bench_perf(symbol: str, since: str, frames: dict | None = None) -> dict:
    """Week and since-inception return. `frames` is the batched read main()
    makes for every benchmark at once (the shared price store, task 12)."""
    if frames is None:
        import prices
        frames = prices.frames([symbol], start=since)
    hist = frames.get(symbol)
    if hist is None:
        return {"week_pct": None, "inception_pct": None}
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

    every_call = [dict(r) for r in conn.execute("SELECT * FROM calls")]
    # Near-misses are paper calls reported separately below; they must never
    # leak into the published record or the model portfolio.
    all_calls = [c for c in every_call
                 if (c.get("tier") or "published") == "published"]
    near_calls = [c for c in every_call if c.get("tier") == "near_miss"]
    EPOCH = CFG.get("ruleset_version", "v1")
    epoch_calls = [c for c in all_calls
                   if (c.get("ruleset_version") or "v1") == EPOCH]
    roll_from = (dt.date.today() - dt.timedelta(days=28)).isoformat()
    rolling_calls = [c for c in all_calls if c["pub_date"] >= roll_from]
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
        if not c.get("tracked", 1):
            return 0.0        # advisory-only call: never in the model book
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

    # -------- segmentation: judge each market where the money actually is
    COMMODITY_TICKERS = {
        "GOLDBEES.NS", "SILVERBEES.NS", "HDFCGOLD.NS",
        "SILVERIETF.NS", "GOLDIETF.NS",
    }

    def segment_of(c) -> str:
        if c["section"] == "crypto":
            return "crypto"
        if c["ticker"] in COMMODITY_TICKERS:
            return "commodities"
        if (c["currency"] or "INR") == "USD":
            return "global"
        return "local"

    def stats_for(calls: list, since: str | None = week_ago) -> dict:
        """Closed-call stats. since=None means cumulative (no date filter).

        Bug fixed in v2.9: this used to hard-filter to the last 7 days, so the
        'current ruleset', '28 days' and 'all-time' lines silently showed
        only this week's closures, and a cumulative count could go DOWN.
        """
        cl = [c for c in calls
              if c["close_date"] and (since is None or c["close_date"] >= since)]
        w = [c for c in cl if c["status"] == "WON"]
        l = [c for c in cl if c["status"] == "LOST"]
        return {
            "published_week": len(
                [c for c in calls if c["pub_date"] >= week_ago]),
            "closed": len(cl),
            "wins": len(w),
            "losses": len(l),
            "hit_rate_pct": round(100 * len(w) / len(cl), 1) if cl else None,
            "avg_win_pct": avg([c["pct_return"] for c in w]),
            "avg_loss_pct": avg([c["pct_return"] for c in l]),
            "expectancy_r": avg([c["r_multiple"] for c in cl
                                 if c["r_multiple"] is not None]),
            "model_week_pct": round(
                sum(contrib(c) for c in calls
                    if (c["close_date"] or c["updated"] or "") >= week_ago), 2),
            "model_inception_pct": round(
                sum(contrib(c) for c in calls), 2),
            "realized_pct": round(
                sum(contrib(c) for c in calls
                    if c["status"] in ("WON", "LOST")), 2),
            "unrealized_pct": round(
                sum(contrib(c) for c in calls
                    if c["status"] == "TRIGGERED"), 2),
            "open": len([c for c in calls
                         if c["status"] in ("PENDING", "TRIGGERED")]),
        }

    segments = {}
    for seg in ("local", "global", "commodities", "crypto"):
        seg_calls = [c for c in all_calls if segment_of(c) == seg]
        s = stats_for(seg_calls)
        s["strategies"] = {
            strat: stats_for(
                [c for c in seg_calls if c["section"] == strat])
            for strat in ("trade", "invest", "short")
            if any(c["section"] == strat for c in seg_calls)
        }
        segments[seg] = s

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
    try:
        import prices
        bench_frames = prices.frames([b["symbol"] for b in CFG["benchmarks"]],
                                     start=inception)
    except Exception:  # noqa: BLE001
        bench_frames = {}
    for b in CFG["benchmarks"]:
        try:
            p = bench_perf(b["symbol"], inception, bench_frames)
        except Exception:  # noqa: BLE001
            p = {"week_pct": None, "inception_pct": None}
        benchmarks.append({"name": b["name"],
                           "segment": b.get("segment", ""), **p})

    r_all = [c["r_multiple"] for c in closed_week if c["r_multiple"] is not None]
    # ---------- YOUR REAL PORTFOLIO (equal billing with signals) ----------
    portfolio = None
    pf_path = os.path.join(OUT, "portfolio.json")
    if os.path.exists(pf_path):
        with open(pf_path) as f:
            pf = json.load(f)
        pos = pf.get("positions", [])
        if pos:
            def pseg(p) -> str:
                if p.get("purpose") == "crypto" or p["ticker"] in (
                        "BTC", "ETH", "SOL", "XRP", "BNB", "ADA"):
                    return "crypto"
                if p["ticker"] in COMMODITY_TICKERS:
                    return "commodities"
                return "global" if p.get("currency") == "USD" else "local"

            pf_segments = {}
            for seg in ("local", "global", "commodities", "crypto"):
                sp = [p for p in pos if pseg(p) == seg]
                if not sp:
                    continue
                pf_segments[seg] = segment_totals(sp)

            winners = [p for p in pos if (p.get("unrealized_pct") or 0) > 0]
            losers = [p for p in pos if (p.get("unrealized_pct") or 0) < 0]
            tax_soon = [
                {"ticker": p["ticker"], "days": p["days_to_ltcg"],
                 "unrealized_pct": p.get("unrealized_pct")}
                for p in pos
                if p.get("purpose") == "invest" and p.get("days_to_ltcg")
                and p["days_to_ltcg"] <= 60
                and (p.get("unrealized_pct") or 0) > 0
            ]
            near_stop = []
            for p in pos:
                call = next((c for c in all_calls
                             if c["ticker"] == p["ticker"]
                             and c["status"] in ("PENDING", "TRIGGERED")), None)
                if call and p.get("last_price") and call["stop_loss"]:
                    dist = (p["last_price"] / call["stop_loss"] - 1) * 100
                    if 0 < dist <= 4:
                        near_stop.append({"ticker": p["ticker"],
                                          "pct_above_stop": round(dist, 1),
                                          "stop": call["stop_loss"]})
            portfolio = {
                "invested_total": pf.get("invested_total"),
                "market_value_total": pf.get("market_value_total"),
                "unrealized_total": pf.get("unrealized_total"),
                "unrealized_pct": pf.get("unrealized_pct"),
                "realized": pf.get("realized", {}),
                "position_count": len(pos),
                "winners": len(winners),
                "losers": len(losers),
                "biggest_winner": max(
                    pos, key=lambda p: p.get("unrealized_pct") or -999
                )["ticker"] if winners else None,
                "biggest_loser": min(
                    pos, key=lambda p: p.get("unrealized_pct") or 999
                )["ticker"] if losers else None,
                "concentration_top_pct": pf.get("concentration_top"),
                "unresolved": pf.get("unresolved_prices", []),
                "segments": pf_segments,
                "tax_opportunities": sorted(tax_soon,
                                            key=lambda x: x["days"]),
                "near_stop": near_stop,
            }

    scorecard = {
        "week_ending": dt.date.today().isoformat(),
        "portfolio": portfolio,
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
        "epoch": EPOCH,
        "epoch_stats": stats_for(epoch_calls, since=None),
        "rolling_28d": stats_for(all_calls, since=roll_from),
        "alltime_stats": stats_for(all_calls, since=None),
        "exit_reasons": {
            k: len([c for c in closed_week if (c["exit_reason"] or "?") == k])
            for k in ("STOP", "TARGET", "TIME", "SQUAREOFF")
        },
        "fast_stopouts": fast_stopouts,
        "segments": segments,
        "by_setup": split_by_setup(all_calls),
        "near_misses": compare_near_misses(all_calls, near_calls),
        "value_book": _value_book(),
        "us_by_section": us_by_section(
            all_calls, int((CFG.get("us") or {}).get(
                "min_closed_trade_calls_to_judge", 20))),
        "value_alerts": _value_alerts(),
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
    # ---- idea funnel over the last 7 days: market vs system silence ----
    funnel_week = None
    fpath = os.path.join(ROOT, "data", "funnel.jsonl")
    if os.path.exists(fpath):
        days = []
        for line in open(fpath):
            try:
                d = json.loads(line)
                if (d.get("date") or "") >= week_ago:
                    days.append(d)
            except Exception:  # noqa: BLE001
                continue
        if days:
            gates, stages, causes = {}, {}, {}
            for d in days:
                for k, v in (d.get("dropped_by_gate") or {}).items():
                    gates[k] = gates.get(k, 0) + v
                for k, v in (d.get("rejected_by_stage") or {}).items():
                    stages[k] = stages.get(k, 0) + v
                c = d.get("cause", "empty")
                causes[c] = causes.get(c, 0) + 1
            funnel_week = {
                "days": len(days),
                "screened": sum(d.get("screened", 0) for d in days),
                "considered": sum(d.get("considered", 0) for d in days),
                "proposed": sum(d.get("proposed", 0) for d in days),
                "published": sum(d.get("published", 0) for d in days),
                "published_value": sum(d.get("published_value", 0) or 0
                                       for d in days),
                "shadow_trade_long": _shadow_sum(days),
                "dropped_by_gate": dict(sorted(gates.items(),
                                               key=lambda x: -x[1])),
                "rejected_by_stage": dict(sorted(stages.items(),
                                                 key=lambda x: -x[1])),
                "day_causes": causes,
                "regimes": sorted({d.get("regime", "?") for d in days}),
            }
    scorecard["funnel_week"] = funnel_week
    # SHADOW reviews (task 15): report only, never a gate
    try:
        import shadow_review
        # set first: a failed NIFTY fetch below must not lose this review
        scorecard["chart_shadow"] = shadow_review.chart_shadow_summary(
            shadow_review.closed_shadow_rows(conn))
        rows = []
        if os.path.exists(fpath):
            rows = [json.loads(l) for l in open(fpath) if l.strip()]
        import prices
        nf = prices.frames(["^NSEI"]).get("^NSEI")
        closes = ({i.strftime("%Y-%m-%d"): float(v)
                   for i, v in nf["Close"].dropna().items()}
                  if nf is not None else {})
        scorecard["breadth_shadow"] = shadow_review.breadth_disagreements(
            rows, closes)
    except Exception as e:  # noqa: BLE001
        print(f"[scorecard] shadow review failed: {e}")
    scorecard["value_summary"] = value_summary(scorecard["value_book"],
                                               _value_pending())

    # ---- invariant: cumulative closed counts can only grow ----
    warnings = []
    for key in ("epoch_stats", "alltime_stats"):
        cur = scorecard[key]["closed"]
        mk = f"last_{key}_closed_{EPOCH}" if key == "epoch_stats" \
            else f"last_{key}_closed"
        prev = conn.execute("SELECT v FROM meta WHERE k=?", (mk,)).fetchone()
        w = check_invariants({key: int(prev["v"])} if prev else {},
                             {key: cur})
        if w:
            warnings.extend(w)
            for line in w:
                print(f"[scorecard] ⚠️  INVARIANT BROKEN: {line}")
        conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (mk, str(cur)))
    conn.commit()
    scorecard["integrity_warnings"] = warnings

    with open(os.path.join(OUT, "scorecard.json"), "w") as f:
        json.dump(scorecard, f, indent=1)
    print("[scorecard] written")


if __name__ == "__main__":
    main()
