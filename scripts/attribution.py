#!/usr/bin/env python3
"""
Attribution — separates "the system picked badly" from "I bought different
things" and from "I bought at the wrong moment".

Three questions this answers, with numbers instead of impressions:

  1. FOLLOW-THROUGH   How much of your real money is actually in names the
                      system recommended? If the answer is low, the system's
                      track record and your P&L are measuring different
                      things and cannot be compared.

  2. ATTRIBUTION      Split your P&L between positions that came from a
                      system call and positions you chose yourself. This is
                      uncomfortable by design and points at whichever side
                      is actually losing money.

  3. ENTRY TIMING     For every triggered call, how far underwater did it go
                      before it recovered (maximum adverse excursion)? This
                      is the honest test of "it always falls right after I
                      buy". A high MAE means entries are genuinely early.

  attribution.py report    full analysis -> out/attribution.json
"""
import datetime as dt
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "calls.db")
PRE_EPOCH = "pre-epoch"      # calls logged before ruleset_version existed
MIN_EPOCH_SAMPLE = 20        # below this a percentage is noise


def norm(t: str) -> str:
    """RELIANCE, RELIANCE.NS and RELIANCE.BO are the same company."""
    t = (t or "").upper().strip()
    for suf in (".NS", ".BO", "-USD"):
        if t.endswith(suf):
            return t[: -len(suf)]
    return t


# ----------------------------------------------------------------- inputs
def load_portfolio() -> list:
    p = os.path.join(OUT, "portfolio.json")
    if not os.path.exists(p):
        return []
    try:
        with open(p) as f:
            return json.load(f).get("positions", [])
    except Exception:  # noqa: BLE001
        return []


def load_calls() -> list:
    if not os.path.exists(DB):
        return []
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM calls")]
    conn.close()
    return rows


# ------------------------------------------------------- 1. follow-through
def follow_through(positions: list, calls: list) -> dict:
    ever_called = {norm(c["ticker"]) for c in calls}
    total_val = sum(p.get("market_value") or p.get("invested", 0)
                    for p in positions) or 1

    followed, self_picked = [], []
    for p in positions:
        val = p.get("market_value") or p.get("invested", 0)
        rec = {
            "ticker": p["ticker"],
            "value_inr": round(val, 2),
            "invested_inr": round(p.get("invested", 0), 2),
            "pnl_inr": round(val - p.get("invested", 0), 2),
            "unrealized_pct": p.get("unrealized_pct"),
            "weight_pct": round(100 * val / total_val, 1),
        }
        (followed if norm(p["ticker"]) in ever_called else self_picked
         ).append(rec)

    def agg(group):
        inv = sum(g["invested_inr"] for g in group)
        pnl = sum(g["pnl_inr"] for g in group)
        return {
            "count": len(group),
            "invested_inr": round(inv, 2),
            "value_inr": round(inv + pnl, 2),
            "pnl_inr": round(pnl, 2),
            "return_pct": round(100 * pnl / inv, 2) if inv else None,
            "share_of_book_pct": round(100 * (inv + pnl) / total_val, 1),
            "positions": sorted(group, key=lambda g: g["pnl_inr"]),
        }

    return {
        "followed": agg(followed),
        "self_picked": agg(self_picked),
        "follow_rate_pct": round(
            100 * len(followed) / len(positions), 1) if positions else 0,
        "follow_rate_by_value_pct": round(
            100 * sum(f["value_inr"] for f in followed) / total_val, 1),
    }


# ----------------------------------------------------- 3. entry timing/MAE
def entry_timing(calls: list) -> dict:
    """How far underwater did triggered calls go before recovering?

    Needs price history, so it degrades gracefully offline. MAE is computed
    from the fill price, which is the number that matters psychologically:
    it is exactly 'how red did this go after I bought it'.
    """
    live = [c for c in calls if c.get("entry_fill") and c.get("trigger_date")]
    if not live:
        return {"available": False, "reason": "no triggered calls with fills"}
    try:
        import yfinance as yf
    except ImportError:
        return {"available": False, "reason": "yfinance not installed"}

    rows, failed = [], []
    for c in live:
        sym = c["ticker"]
        if c["section"] == "crypto" and not sym.endswith("-USD"):
            sym += "-USD"
        try:
            h = yf.download(sym, start=c["trigger_date"], interval="1d",
                            progress=False, auto_adjust=True)
            if hasattr(h.columns, "levels"):
                h.columns = h.columns.get_level_values(0)
            h = h.dropna()
            if len(h) < 2:
                failed.append(sym)
                continue
        except Exception:  # noqa: BLE001
            failed.append(sym)
            continue

        fill = float(c["entry_fill"])
        is_short = c["section"] == "short" or c.get("action") in ("SELL",
                                                                  "SHORT")
        lows, highs = h["Low"].astype(float), h["High"].astype(float)
        closes = h["Close"].astype(float)
        if is_short:
            mae = float((highs.max() / fill - 1) * 100)
            mfe = float((1 - lows.min() / fill) * 100)
            d1 = float((1 - closes.iloc[0] / fill) * 100)
        else:
            mae = float((1 - lows.min() / fill) * 100)      # worst drawdown
            mfe = float((highs.max() / fill - 1) * 100)     # best run-up
            d1 = float((closes.iloc[0] / fill - 1) * 100)   # day 1 close
        rows.append({
            "ticker": c["ticker"],
            "epoch": c.get("ruleset_version") or PRE_EPOCH,
            "setup": c.get("setup") or "general",
            "section": c["section"],
            "trigger_date": c["trigger_date"],
            "mae_pct": round(-abs(mae), 2),     # always negative = pain
            "mfe_pct": round(mfe, 2),
            "day1_pct": round(d1, 2),
            "days_tracked": len(h),
            "stop_distance_pct": round(
                abs(fill - c["stop_loss"]) / fill * 100, 2)
            if c.get("stop_loss") else None,
        })

    if not rows:
        n = len(failed)
        return {"available": False,
                "reason": f"no price data for {n} ticker(s)",
                "unavailable_tickers": failed}

    out = _timing_stats(rows)
    out["available"] = True
    out["worst"] = sorted(rows, key=lambda r: r["mae_pct"])[:5]
    out["unavailable_tickers"] = failed
    out["by_epoch"] = entry_timing_by_epoch(rows, current_epoch())
    out["by_setup"] = {
        name: _timing_stats([r for r in rows if r["setup"] == name])
        for name in sorted({r["setup"] for r in rows})}
    return out


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _timing_stats(rows: list) -> dict:
    red_day1 = [r for r in rows if r["day1_pct"] < 0]
    deep = [r for r in rows if r["stop_distance_pct"]
            and abs(r["mae_pct"]) > r["stop_distance_pct"] * 0.75]
    n = len(rows)
    return {
        "calls_measured": n,
        "avg_mae_pct": _avg([r["mae_pct"] for r in rows]),
        "avg_mfe_pct": _avg([r["mfe_pct"] for r in rows]),
        "avg_day1_pct": _avg([r["day1_pct"] for r in rows]),
        "pct_red_on_day1": round(100 * len(red_day1) / n, 1) if n else None,
        "near_stop_count": len(deep),
        "near_stop_pct": round(100 * len(deep) / n, 1) if n else None,
    }


def current_epoch() -> str:
    try:
        import yaml
        with open(os.path.join(ROOT, "config.yaml")) as f:
            return str(yaml.safe_load(f).get("ruleset_version", "v1"))
    except Exception:  # noqa: BLE001
        return "v1"


def entry_timing_by_epoch(rows: list, current: str) -> dict:
    """Same day-one/MAE statistics split by ruleset_version, so the patient
    entry gate (v2.6) can be judged against its own baseline. Rows with no
    version are grouped under 'pre-epoch', never dropped. The verdict is
    deliberately silent about percentages until the current epoch has
    MIN_EPOCH_SAMPLE measured calls: a rate over 5 calls is noise."""
    groups: dict = {}
    for r in rows:
        groups.setdefault(r.get("epoch") or PRE_EPOCH, []).append(r)
    epochs = {}
    for name in sorted(groups, key=lambda e: (e != PRE_EPOCH, e)):
        st = _timing_stats(groups[name])
        epochs[name] = {
            "calls_measured": st["calls_measured"],
            "pct_red_day1": st["pct_red_on_day1"],
            "avg_mae_pct": st["avg_mae_pct"],
            "pct_within_75pct_of_stop": st["near_stop_pct"],
        }
    if current not in epochs:     # show an empty epoch rather than hide it
        epochs[current] = {"calls_measured": 0, "pct_red_day1": None,
                           "avg_mae_pct": None,
                           "pct_within_75pct_of_stop": None}
    n_cur = epochs.get(current, {}).get("calls_measured", 0)
    if n_cur < MIN_EPOCH_SAMPLE:
        verdict = (f"{current}: only {n_cur} measured call(s) - sample too "
                   f"small to conclude anything (needs {MIN_EPOCH_SAMPLE})")
    else:
        base = [e for e in epochs if e != current]
        prior = [r for e in base for r in groups[e]]
        if prior:
            b = _timing_stats(prior)["pct_red_on_day1"]
            c = epochs[current]["pct_red_day1"]
            verdict = (f"{current}: {c}% red on day one over {n_cur} calls "
                       f"vs {b}% before ({c - b:+.1f} points)")
        else:
            verdict = (f"{current}: {epochs[current]['pct_red_day1']}% red on "
                       f"day one over {n_cur} calls, no earlier epoch to "
                       f"compare")
    return {"current": current, "epochs": epochs, "verdict": verdict}


# ------------------------------------------------------------------ report
def report() -> None:
    positions = load_portfolio()
    calls = load_calls()
    if not positions:
        print("[attribution] no portfolio registered — nothing to attribute")
        return

    ft = follow_through(positions, calls)
    et = entry_timing(calls)
    result = {
        "as_of": dt.date.today().isoformat(),
        "follow_through": ft,
        "entry_timing": et,
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "attribution.json"), "w") as f:
        json.dump(result, f, indent=1)

    # ---------------------------- readable output -------------------------
    print("=" * 70)
    print("WHERE YOUR MONEY ACTUALLY CAME FROM")
    print("=" * 70)
    print(f"Positions following a system call : {ft['followed']['count']}"
          f"  ({ft['follow_rate_pct']}% of positions, "
          f"{ft['follow_rate_by_value_pct']}% of value)")
    print(f"Positions you chose yourself      : "
          f"{ft['self_picked']['count']}")
    print()
    for label, key in (("FROM SYSTEM CALLS", "followed"),
                       ("YOUR OWN PICKS", "self_picked")):
        g = ft[key]
        if not g["count"]:
            continue
        ret = f"{g['return_pct']:+.2f}%" if g["return_pct"] is not None else "n/a"
        print(f"{label}: {g['count']} positions, "
              f"Rs {g['invested_inr']:,.0f} invested -> "
              f"Rs {g['pnl_inr']:+,.0f} ({ret})")
        for p in g["positions"]:
            up = (f"{p['unrealized_pct']:+.1f}%"
                  if p["unrealized_pct"] is not None else "   n/a")
            print(f"    {p['ticker']:<16} {up:>8}  "
                  f"Rs {p['pnl_inr']:>+8,.0f}  ({p['weight_pct']}% of book)")
        print()

    print("=" * 70)
    print("ENTRY TIMING — does it really fall right after you buy?")
    print("=" * 70)
    if not et.get("available"):
        print(f"  Not available: {et.get('reason')}")
    else:
        print(f"Calls measured          : {et['calls_measured']}")
        print(f"Red on day one          : {et['pct_red_on_day1']}% "
              f"(coin-flip would be ~50%)")
        print(f"Average day-1 move      : {et['avg_day1_pct']:+.2f}%")
        print(f"Average worst drawdown  : {et['avg_mae_pct']:+.2f}%  "
              f"(how red it got before recovering)")
        print(f"Average best run-up     : {et['avg_mfe_pct']:+.2f}%")
        print(f"Came within 75% of stop : {et['near_stop_count']} "
              f"({et['near_stop_pct']}%)")
        be = et.get("by_epoch") or {}
        for name, e in (be.get("epochs") or {}).items():
            if not e["calls_measured"]:
                print(f"  {name:<10}: no measured calls yet")
                continue
            print(f"  {name:<10}: {e['pct_red_day1']}% red day one, "
                  f"avg MAE {e['avg_mae_pct']:+.2f}%, "
                  f"{e['pct_within_75pct_of_stop']}% within 75% of stop "
                  f"({e['calls_measured']} calls)")
        if be.get("verdict"):
            print(f"  Verdict   : {be['verdict']}")
        for name, st in (et.get("by_setup") or {}).items():
            print(f"  setup {name:<14}: {st['pct_red_on_day1']}% red day one, "
                  f"avg worst drawdown {st['avg_mae_pct']:+.2f}% "
                  f"({st['calls_measured']} calls)")
        if et["worst"]:
            print("\nDeepest drawdowns after entry:")
            for w in et["worst"]:
                print(f"    {w['ticker']:<16} went {w['mae_pct']:+.1f}% "
                      f"(best {w['mfe_pct']:+.1f}%) over "
                      f"{w['days_tracked']}d")
    print("=" * 70)


if __name__ == "__main__":
    report() if (len(sys.argv) < 2 or sys.argv[1] == "report") else report()
