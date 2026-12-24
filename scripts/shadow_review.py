#!/usr/bin/env python3
"""
Weekly review of the two SHADOW features of task 15. Neither ever changes a
live gate; this only reports, and only recommends once the sample is big
enough. Pure functions over rows, so both are tested on fixtures.
"""
from __future__ import annotations

MIN_GROUP = 20            # closed calls needed in EACH group to recommend

RISK_ON = {"BULLISH", "RECOVERY"}
RISK_OFF = {"BEARISH", "NEUTRAL"}


def _stats(rows: list) -> dict:
    rets = [r["pct_return"] for r in rows if r.get("pct_return") is not None]
    return {"n": len(rets),
            "hit_rate_pct": (round(100 * sum(1 for x in rets if x > 0)
                                   / len(rets), 1) if rets else None),
            "avg_return_pct": (round(sum(rets) / len(rets), 2)
                               if rets else None)}


def chart_shadow_summary(closed: list) -> dict:
    """closed: dicts with pct_return and would_block (0/1) for CLOSED calls
    that have a chart_shadow row. Compares would_block=1 against 0."""
    blk = _stats([r for r in closed if r.get("would_block") == 1])
    ok = _stats([r for r in closed if r.get("would_block") == 0])
    enough = blk["n"] >= MIN_GROUP and ok["n"] >= MIN_GROUP
    return {"would_block": blk, "would_pass": ok,
            "recommendation": (
                "enough closed calls in both groups: owner may weigh turning "
                "a check into a gate (this review never does)" if enough
                else f"keep shadowing: need {MIN_GROUP} closed calls in each "
                     f"group ({blk['n']} blocked-in-shadow, {ok['n']} not)")}


def breadth_disagreements(funnel_rows: list, closes: dict,
                          horizon: int = 10) -> dict:
    """Days where the shadow breadth regime and the live regime disagree,
    with the benchmark's next `horizon`-session return after each.
    funnel_rows: [{date, regime, breadth_regime_shadow}]; closes: {date: close}
    for NIFTY, any dates (sessions counted from this dict)."""
    dates = sorted(closes)
    out = []
    for r in funnel_rows:
        sh, live, d = r.get("breadth_regime_shadow"), r.get("regime"), r.get("date")
        if not sh or sh == "n/a" or not live or d not in closes:
            continue
        on = sh in ("firm", "thrust")
        off = sh == "weak"
        if (on and live in RISK_OFF) or (off and live == "BULLISH"):
            i = dates.index(d)
            ret = (round((closes[dates[i + horizon]] / closes[d] - 1) * 100, 2)
                   if i + horizon < len(dates) else None)
            out.append({"date": d, "live": live, "shadow": sh,
                        "next_return_pct": ret})
    return {"days": len(out), "rows": out[-10:]}


def closed_shadow_rows(conn) -> list:
    """Closed, tracked calls that have a chart_shadow row."""
    return [dict(zip(("pct_return", "would_block"), r)) for r in conn.execute(
        "SELECT c.pct_return, s.would_block FROM calls c JOIN "
        "chart_shadow s ON s.call_id=c.id WHERE c.close_date IS NOT NULL "
        "AND c.pct_return IS NOT NULL AND COALESCE(c.tracked,1)=1")]


def review(conn, funnel_rows: list, closes: dict) -> dict:
    """Both shadow reviews as one dict (scorecard.py and the GUI)."""
    return {"chart_shadow": chart_shadow_summary(closed_shadow_rows(conn)),
            "breadth_shadow": breadth_disagreements(funnel_rows, closes)}
