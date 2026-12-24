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
  attribution.py diagnose  "why is my portfolio at a loss?": per holding, how
                           much was the market and how much was the pick
"""
import datetime as dt
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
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
    try:
        _tracker().db().close()      # apply migrations (timing columns)
    except Exception:  # noqa: BLE001
        pass
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    # published calls only: a near-miss was never a system recommendation, so
    # a holding in one is the owner's own pick.
    rows = [dict(r) for r in conn.execute("SELECT * FROM calls")]
    conn.close()
    return [r for r in rows if (r.get("tier") or "published") == "published"]


# ------------------------------------------------------- 1. follow-through
def follow_through(positions: list, calls: list) -> dict:
    ever_called = {norm(c["ticker"]) for c in calls}
    # rupee figures from portfolio.positions(); a snapshot written before
    # they existed only has the native ones
    def value(p):
        return p.get("value_inr",
                     p.get("market_value") or p.get("invested", 0))

    total_val = sum(value(p) for p in positions) or 1

    followed, self_picked = [], []
    for p in positions:
        val = value(p)
        cost = p.get("invested_inr", p.get("invested", 0))
        rec = {
            "ticker": p["ticker"],
            "value_inr": round(val, 2),
            "invested_inr": round(cost, 2),
            "pnl_inr": round(val - cost, 2),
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
def _tracker():
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        "tracker", os.path.join(ROOT, "scripts", "tracker.py"))
    tr = ilu.module_from_spec(spec)
    spec.loader.exec_module(tr)
    return tr


def _store_closed(call_id: int, fig: dict) -> None:
    """Default writer for a closed call's computed timing (tracker owns the
    calls table and its migrations)."""
    tr = _tracker()
    conn = tr.db()
    try:
        tr.store_timing(conn, call_id, fig)
        conn.commit()
    finally:
        conn.close()


def entry_timing(calls: list, frames_fn=None, store=None,
                 timing_fn=None) -> dict:
    """How far underwater did triggered calls go before recovering?

    MAE is computed from the fill price, which is the number that matters
    psychologically: it is exactly 'how red did this go after I bought it'.

    A CLOSED call's figures are final (window: trigger day to close day), so
    they are read from the calls table (tracker.py stores them at close).
    Only open calls, and closed calls never computed before (a one-time
    backfill, which is then stored), touch price history, in ONE batched
    read. This loop used to download every call's history separately every
    week, so the weekly run got slower with every call ever made.

    `frames_fn(symbols, start=)`, `store(call_id, figures)` and `timing_fn`
    are injectable so a test runs it on fixtures."""
    live = [c for c in calls if c.get("entry_fill") and c.get("trigger_date")]
    if not live:
        return {"available": False, "reason": "no triggered calls with fills"}
    timing_fn = timing_fn or _tracker().timing_of
    store = store or _store_closed

    def sym_of(c):
        sym = c["ticker"]
        if c["section"] == "crypto" and not sym.endswith("-USD"):
            sym += "-USD"
        return sym

    def is_short(c):
        return c["section"] == "short" or c.get("action") in ("SELL", "SHORT")

    done, todo = [], []
    for c in live:
        if c.get("close_date") and c.get("mae_pct") is not None:
            done.append((c, {"mae_pct": c["mae_pct"], "mfe_pct": c["mfe_pct"],
                             "day1_pct": c["day1_pct"],
                             "days_tracked": c.get("timing_days")}))
        else:
            todo.append(c)

    got = {}
    if todo:
        if frames_fn is None:
            import prices
            frames_fn = prices.frames
        try:
            got = frames_fn(sorted({sym_of(c) for c in todo}),
                            start=min(c["trigger_date"] for c in todo)) or {}
        except Exception:  # noqa: BLE001
            got = {}

    rows, failed, backfilled = [], [], 0
    for c in todo:
        h = got.get(sym_of(c))
        fig = (timing_fn(h, c["trigger_date"], c["entry_fill"], is_short(c),
                         c.get("close_date")) if h is not None else None)
        if not fig:
            failed.append(sym_of(c))
            continue
        if c.get("close_date") and c.get("id") is not None:
            try:
                store(c["id"], fig)
                backfilled += 1
            except Exception:  # noqa: BLE001
                pass
        done.append((c, fig))

    for c, fig in done:
        fill = float(c["entry_fill"])
        rows.append({
            "ticker": c["ticker"],
            "epoch": c.get("ruleset_version") or PRE_EPOCH,
            "setup": c.get("setup") or "general",
            "regime_state": c.get("regime_state") or "unrecorded",
            "section": c["section"],
            "trigger_date": c["trigger_date"],
            "mae_pct": fig["mae_pct"],
            "mfe_pct": fig["mfe_pct"],
            "day1_pct": fig["day1_pct"],
            "days_tracked": fig.get("days_tracked"),
            "stop_distance_pct": round(
                abs(fill - c["stop_loss"]) / fill * 100, 2)
            if c.get("stop_loss") else None,
        })
    if backfilled:
        print(f"[attribution] stored entry timing for {backfilled} closed "
              f"call(s); they are not downloaded again")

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
    # day-one red by the regime state the call was published into: the
    # evidence on whether a 0.25 ATR pullback (rising tape) was right
    out["by_regime_state"] = {
        name: _timing_stats([r for r in rows if r["regime_state"] == name])
        for name in sorted({r["regime_state"] for r in rows})}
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
        return str(load_config().get("ruleset_version", "v1"))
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



# ------------------------------------------------------------- 4. diagnose
GOLD_WORDS, SILVER_WORDS = ("GOLD",), ("SILVER", "SILV")


def benchmark_for(ticker: str, currency: str, purpose: str,
                  non_equity: set) -> tuple:
    """(yahoo symbol, label) of the yardstick that fits this holding."""
    t = (ticker or "").upper()
    if purpose == "crypto":
        return "BTC-USD", "Bitcoin"
    if t in non_equity or any(w in t for w in GOLD_WORDS + SILVER_WORDS):
        if any(w in t for w in SILVER_WORDS):
            return "SI=F", "Silver"
        return "GC=F", "Gold"
    if (currency or "INR").upper() == "USD":
        return "^GSPC", "S&P 500"
    return "^NSEI", "NIFTY 50"


def window_return(series: list, start: str, end: str | None = None):
    """% move of a [(iso_date, close)] series from the first close on or
    after `start` to the last close on or before `end` (default: the last
    point). None if the window has no two points. Pure, so it is testable."""
    pts = [(d, c) for d, c in series
           if d >= start and (end is None or d <= end) and c]
    if len(pts) < 2:
        return None
    return (pts[-1][1] / pts[0][1] - 1) * 100


def yahoo_bench_return(symbol: str, start: str):
    """Benchmark % return from `start` to now (None when no data)."""
    try:
        import prices                    # the shared price store (task 12)
        h = prices.frames([symbol], start=start).get(symbol)
        if h is None:
            return None
        c = h["Close"].dropna()
        return window_return([(i.date().isoformat(), float(v))
                              for i, v in c.items()], start)
    except Exception:  # noqa: BLE001
        return None


def beta_for(ticker: str) -> tuple:
    """(beta, how). risk.py carries no per-stock beta today, so 1.0 and it
    says so; if it ever writes a `betas` map this picks it up."""
    try:
        with open(os.path.join(OUT, "risk.json")) as f:
            b = (json.load(f).get("betas") or {}).get(ticker)
        if isinstance(b, (int, float)):
            return float(b), "risk.py"
    except Exception:  # noqa: BLE001
        pass
    return 1.0, "assumed 1.0 (risk.py has no per-stock beta)"


def diagnose_core(positions: list, lots: dict, calls: list, first_run: str,
                  bench_ret, beta=beta_for, fx: dict | None = None,
                  non_equity: set | None = None,
                  today: str | None = None) -> dict:
    """Split every holding's P&L into a market part and a stock part.

    market part = beta x (benchmark return over THE HOLDING WINDOW), applied
    lot by lot so a lot bought 30 days ago meets the index's last 30 days,
    not its move since July. stock part = P&L minus market part, so the
    rupee splits add up to the total by construction. Python computes every
    number; nothing here is a model's estimate.

    bench_ret(symbol, start_iso) -> % or None. fx maps currency -> INR."""
    fx = fx or {}
    non_equity = non_equity or set()
    system = {norm(c["ticker"]) for c in calls}
    rows = []
    for p in positions:
        ccy = (p.get("currency") or "INR").upper()
        rate = 1.0 if ccy == "INR" else float(fx.get(ccy, 1.0))
        cost = float(p.get("invested") or 0)
        value = p.get("market_value")
        priced = value is not None
        value = float(value if priced else cost)
        sym, label = benchmark_for(p["ticker"], ccy, p.get("purpose", ""),
                                   non_equity)
        b, how = beta(p["ticker"])
        plots = lots.get(p["ticker"]) or [
            {"date": p["first_buy"], "qty": 1, "price": cost}]
        lot_total = sum(l["qty"] * l["price"] for l in plots) or 1.0
        mkt_inr, unknown = 0.0, False
        for l in plots:
            lc = l["qty"] * l["price"] * (cost / lot_total) * rate
            r = bench_ret(sym, l["date"])
            if r is None:
                unknown = True
                continue
            mkt_inr += lc * b * r / 100
        pnl_inr = round((value - cost) * rate, 2)
        mkt_inr = round(mkt_inr, 2)
        first = p["first_buy"]
        rows.append({
            "ticker": p["ticker"], "bought": first,
            "before_system": first < first_run,
            "source": ("system call" if norm(p["ticker"]) in system
                       else "own pick"),
            "cost_inr": round(cost * rate, 2),
            "value_inr": round(value * rate, 2),
            "pnl_inr": pnl_inr,
            "pnl_pct": round(100 * (value - cost) / cost, 2) if cost else None,
            "benchmark": label,
            "benchmark_return_pct": bench_ret(sym, first),
            "beta": b, "beta_source": how,
            "market_part_inr": mkt_inr,
            "stock_part_inr": round(pnl_inr - mkt_inr, 2),
            "market_part_pct": round(100 * mkt_inr / (cost * rate), 2)
            if cost else None,
            "stock_part_pct": round(100 * (pnl_inr - mkt_inr) / (cost * rate), 2)
            if cost else None,
            "benchmark_missing": unknown, "price_missing": not priced,
        })
    total = round(sum(r["pnl_inr"] for r in rows), 2)
    market = round(sum(r["market_part_inr"] for r in rows), 2)
    picks = round(sum(r["stock_part_inr"] for r in rows), 2)

    def group(kind):
        g = [r for r in rows if r["source"] == kind]
        cost = sum(r["cost_inr"] for r in g)
        return {"count": len(g),
                "stock_part_inr": round(sum(r["stock_part_inr"] for r in g), 2),
                "excess_pct": round(100 * sum(r["stock_part_inr"] for r in g)
                                    / cost, 2) if cost else None}
    worst = min(rows, key=lambda r: r["pnl_inr"]) if rows else None
    return {
        "as_of": today or dt.date.today().isoformat(),
        "first_system_run": first_run, "rows": rows,
        "total_pnl_inr": total, "market_part_inr": market,
        "picks_part_inr": picks,
        "biggest_drag": ({"ticker": worst["ticker"], "bought": worst["bought"],
                          "before_system": worst["before_system"],
                          "pnl_inr": worst["pnl_inr"]} if worst else None),
        "system_picks": group("system call"), "own_picks": group("own pick"),
        "any_benchmark_missing": any(r["benchmark_missing"] for r in rows),
        "any_price_missing": any(r["price_missing"] for r in rows),
    }


def _money(x) -> str:
    n = int(round(x))
    return f"\u20b9{n:,}" if n >= 0 else f"\u20b9-{abs(n):,}"


def diagnose_summary(d: dict) -> list:
    """The three-line answer."""
    if not d.get("rows"):
        return ["No holdings to diagnose."]
    mk = "falling" if d["market_part_inr"] < 0 else "rising"
    lines = [f"Of your {_money(d['total_pnl_inr'])}: about "
             f"{_money(d['market_part_inr'])} came from the market {mk}, "
             f"{_money(d['picks_part_inr'])} from the picks."]
    w = d.get("biggest_drag")
    if w:
        when = ("before the system existed" if w["before_system"]
                else "after the system started")
        lines.append(f"Biggest drag: {w['ticker']} (bought {w['bought']}, "
                     f"{when}), {_money(w['pnl_inr'])}.")

    def g(x, name):
        if not x["count"]:
            return f"{name}: none held"
        return (f"{name} {x['count']} position(s), "
                f"{x['excess_pct']:+.1f}% vs benchmark "
                f"({_money(x['stock_part_inr'])})")
    lines.append("System picks vs your picks over the same windows: "
                 + g(d["system_picks"], "system") + "; "
                 + g(d["own_picks"], "own") + ".")
    return lines


def diagnose_text(d: dict, html: bool = False) -> str:
    """Readable report: the table, then the three-line summary."""
    out = []
    for r in d.get("rows", []):
        br = r["benchmark_return_pct"]
        pre = "pre-system" if r["before_system"] else "system era"
        out.append(
            f"{r['ticker']} | bought {r['bought']} ({pre}) | {r['source']}\n"
            f"  cost {_money(r['cost_inr'])} -> {_money(r['value_inr'])} | "
            f"P&L {_money(r['pnl_inr'])} ({r['pnl_pct']:+.1f}%)\n"
            f"  {r['benchmark']} over same window "
            + (f"{br:+.1f}%" if br is not None else "n/a")
            + f" | market {_money(r['market_part_inr'])} "
            f"({r['market_part_pct'] if r['market_part_pct'] is not None else 0:+.1f}%)"
            f" | stock {_money(r['stock_part_inr'])} "
            f"({r['stock_part_pct'] if r['stock_part_pct'] is not None else 0:+.1f}%)")
    betas = {r["beta_source"] for r in d.get("rows", [])}
    if betas:
        out.append("Beta: " + "; ".join(sorted(betas)))
    if d.get("any_benchmark_missing"):
        out.append("Some benchmark data was unavailable; that part counts "
                   "as 0 market effect.")
    if d.get("any_price_missing"):
        out.append("Some holdings had no live price and are valued at cost.")
    out.append("")
    out += diagnose_summary(d)
    text = "\n".join(out)
    if html:
        import html as _h
        text = f"<pre>{_h.escape(text)}</pre>"
    return text


def _load_lots(tickers: list) -> dict:
    """Open FIFO lots from the ledger (None-safe: a missing ledger just
    means one lot at the first buy date is assumed)."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "portfolio", os.path.join(ROOT, "scripts", "portfolio.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return {t: mod.lots_for(t) for t in tickers}
    except Exception:  # noqa: BLE001
        return {}


def _plan():
    """scripts/plan.py. A function so the GUI can hand in its offline copy."""
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        "plan", os.path.join(ROOT, "scripts", "plan.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def diagnose(print_out: bool = True) -> dict:
    positions = load_portfolio()
    if not positions:
        d = {"rows": [], "available": False}
        if print_out:
            print("[diagnose] no portfolio registered — nothing to diagnose")
        return d
    calls_all = []
    if os.path.exists(DB):
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        calls_all = [dict(r) for r in conn.execute("SELECT * FROM calls")]
        conn.close()
    published = [c for c in calls_all
                 if (c.get("tier") or "published") == "published"]
    first_run = min((c["pub_date"] for c in calls_all),
                    default=dt.date.today().isoformat())
    fx, non_eq = {}, set()
    try:
        pm = _plan()
        fx = {"USD": pm.rate_for("USD")}
        non_eq = {t.upper() for t in
                  load_config()["costs"].get("non_equity_etfs", [])}
    except Exception:  # noqa: BLE001
        pass
    cache: dict = {}

    def bench(sym, start):
        k = (sym, start)
        if k not in cache:
            cache[k] = yahoo_bench_return(sym, start)
        return cache[k]
    d = diagnose_core(positions, _load_lots([p["ticker"] for p in positions]),
                      published, first_run, bench, fx=fx, non_equity=non_eq)
    d["available"] = True
    if print_out:
        print("=" * 70)
        print("WHY IS MY PORTFOLIO AT A LOSS?")
        print("=" * 70)
        print(diagnose_text(d))
        print("=" * 70)
    return d


# ------------------------------------------------------------------ report
def report() -> None:
    positions = load_portfolio()
    calls = load_calls()
    if not positions:
        print("[attribution] no portfolio registered — nothing to attribute")
        return

    ft = follow_through(positions, calls)
    et = entry_timing(calls)
    try:
        dg = diagnose(print_out=False)
    except Exception as e:  # noqa: BLE001
        dg = {"available": False, "reason": str(e)[:120]}
    result = {
        "as_of": dt.date.today().isoformat(),
        "follow_through": ft,
        "entry_timing": et,
        "diagnose": dg,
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
    if len(sys.argv) > 1 and sys.argv[1] == "diagnose":
        diagnose()
    else:
        report()
