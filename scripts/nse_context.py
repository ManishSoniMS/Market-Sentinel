#!/usr/bin/env python3
"""
What the pipeline takes from NSE's own MCP servers (task 15), India run only.
Called from official.run(); no cron step of its own.

Pure parsers and arithmetic live here so they test on recorded fixtures
(tests/fixtures/nse_mcp/). Python computes every number; the analyst reads
the results in the brief and never has MCP tools.

Features, each off (with a one-line note) when config nse_mcp.tools has no
mapping for it:
  bulk_quote        official previous closes -> official.close_mismatches()
  corporate_actions splits/bonus/dividends -> dossiers + tracker rescaling
  breadth, index_valuation, market_mood -> the `nse` block of market_context
  stock_history     cross-check of final candidates against prices.db
FII/DII and delivery data are NOT offered by either server (checked Dec
2026), so flows stay unavailable.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MIN_PCT_DAYS = 60            # a percentile needs this much of our own history
MAX_BULK = 50                # get_bulk_quote limit


def base(ticker: str) -> str:
    return re.sub(r"\.(NS|BO)$", "", ticker or "", flags=re.I).upper()


# ------------------------------------------------------------- parsers
def parse_quotes(res) -> dict:
    """{SYMBOL: close} from get_bulk_quote."""
    out = {}
    for q in (res or {}).get("quotes") or []:
        try:
            c = float(q.get("close"))
        except (TypeError, ValueError):
            continue
        if q.get("symbol") and c > 0:
            out[str(q["symbol"]).upper()] = c
    return out


def dividend_amount(purpose: str) -> float | None:
    m = re.search(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)", purpose or "", re.I)
    try:
        return float(m.group(1).replace(",", "")) if m else None
    except ValueError:
        return None


def parse_actions(res) -> list:
    """Corporate actions as {ex_date, type, purpose, factor, amount}. An
    answer with an 'error' is a failed lookup, never 'no actions'."""
    if not isinstance(res, dict) or res.get("error"):
        return []
    out = []
    for a in res.get("actions") or []:
        typ = str(a.get("actionType") or "").upper()
        try:
            fac = float(a.get("adjustmentFactor"))
        except (TypeError, ValueError):
            fac = None
        out.append({"ex_date": a.get("exDate"), "type": typ,
                    "purpose": a.get("purpose"), "factor": fac,
                    "amount": dividend_amount(a.get("purpose"))
                    if typ == "DIVIDEND" else None})
    return out


def action_flags(actions: list, price: float | None, today: str,
                 horizon_days: int = 30, div_pct: float = 1.0) -> list:
    """Dossier flags: an upcoming split/bonus, and a dividend of div_pct of
    price or more inside the horizon. Dividends are never scaled into calls."""
    flags = []
    end = (dt.date.fromisoformat(today)
           + dt.timedelta(days=horizon_days)).isoformat()
    for a in actions:
        d = a.get("ex_date") or ""
        if not (today <= d <= end):
            continue
        if a["type"] in ("SPLIT", "BONUS"):
            flags.append(f"{a['type'].lower()} ex {d}: {a.get('purpose')}")
        elif a["type"] == "DIVIDEND" and a.get("amount") and price:
            pct = a["amount"] / price * 100
            if pct >= div_pct:
                flags.append(f"dividend {pct:.1f}% of price ex {d} "
                             f"(not scaled into any call)")
    return flags


RECENT_DAYS = 5


def history_check(rows: list, ours: dict, tol_pct: float) -> list:
    """Close differences above tol_pct between get_stock_history rows and our
    own {date: close}, on the newest RECENT_DAYS sessions only. Yahoo's
    history is dividend-adjusted and NSE's is the raw close, so older bars
    differ by the dividends since (a live run flagged 0.6-0.7% on bars three
    months back that were not errors). Returns [(date, nse, ours, diff)]."""
    bad = []
    rows = sorted(rows or [], key=lambda r: r.get("date") or "")[-RECENT_DAYS:]
    for r in rows:
        d, c = r.get("date"), r.get("close")
        o = ours.get(d)
        if not (d and c and o):
            continue
        diff = (o / float(c) - 1) * 100
        if abs(diff) > tol_pct:
            bad.append((d, float(c), float(o), round(diff, 2)))
    return bad


# --------------------------------------------------- history and shadow
def load_history(path: str) -> list:
    rows = []
    try:
        for ln in open(path):
            if ln.strip():
                rows.append(json.loads(ln))
    except (OSError, ValueError):
        pass
    return sorted(rows, key=lambda r: r.get("date") or "")


def append_history(path: str, row: dict) -> list:
    """One row per date; a re-run replaces that date's row. Never invents
    history: the file only grows by real days."""
    rows = [r for r in load_history(path) if r.get("date") != row.get("date")]
    rows.append(row)
    rows.sort(key=lambda r: r["date"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(path + ".tmp", path)
    return rows


def adv_share(row: dict):
    a, d = row.get("advances"), row.get("declines")
    return a / (a + d) if a is not None and d is not None and (a + d) else None


def _avg(vals: list):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def breadth_regime(history: list) -> str:
    """SHADOW regime from advancers / (advancers + decliners).
    thrust: the 10-day average rose from below 0.40 to above 0.615 within
    10 sessions; else firm >= 0.55, weak <= 0.45, neutral between. 'n/a'
    with fewer than 10 days. Logged next to the live regime; it never
    changes the live regime or any gate."""
    sh = [adv_share(r) for r in history]
    if len([s for s in sh if s is not None]) < 10:
        return "n/a"
    avgs = [_avg(sh[i - 9:i + 1]) for i in range(9, len(sh))]
    last = avgs[-1]
    window = avgs[-10:]
    if last is not None and last > 0.615 and min(
            a for a in window if a is not None) < 0.40:
        return "thrust"
    if last >= 0.55:
        return "firm"
    if last <= 0.45:
        return "weak"
    return "neutral"


def percentile(vals: list, cur: float) -> float | None:
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return round(sum(1 for v in vals if v < cur) / len(vals) * 100, 1)


def nse_block(breadth, mood, valuation, history: list) -> dict:
    """The `nse` block of market_context.json. `history` already holds
    today's row. Percentiles stay None until MIN_PCT_DAYS of our own days."""
    hist = history
    n = len(hist)
    ad = (breadth or {}).get("ad_ratio")
    ratios = [r.get("ad_ratio") for r in hist]
    pe = ((valuation or {}).get("pe") or {}).get("current")
    pb = ((valuation or {}).get("pb") or {}).get("current")
    blk = {
        "date": (breadth or {}).get("date") or (valuation or {}).get("date"),
        "advances": (breadth or {}).get("advances"),
        "declines": (breadth or {}).get("declines"),
        "ad_ratio": ad,
        "ad_5d": _round(_avg(ratios[-5:]), 2) if n >= 5 else None,
        "ad_10d": _round(_avg(ratios[-10:]), 2) if n >= 10 else None,
        "nifty_pe": pe, "nifty_pb": pb,
        "nifty_div_yield": ((valuation or {}).get("div_yield_pct")
                            or {}).get("current"),
        "history_days": n,
        "pe_percentile": (percentile([r.get("pe") for r in hist], pe)
                          if n >= MIN_PCT_DAYS and pe else None),
        "ad_percentile": (percentile(ratios, ad)
                          if n >= MIN_PCT_DAYS and ad else None),
        "breadth_regime_shadow": breadth_regime(hist),
    }
    if mood:
        v = (mood.get("india_vix") or {})
        blk["vix"] = v.get("level")
        blk["stock_breadth_reading"] = (mood.get("stock_breadth")
                                        or {}).get("reading")
    # NSE's own percentile, with its stated window, kept apart from ours
    if valuation and (valuation.get("pe") or {}).get("percentile") is not None:
        blk["nse_pe_percentile"] = {
            "value": valuation["pe"]["percentile"],
            "window": f"{valuation.get('window_from')}..{valuation.get('window_to')}"}
    return blk


def _round(v, nd):
    return None if v is None else round(v, nd)


def brief_line(blk: dict | None, notes: list | None = None) -> str:
    if not blk:
        return "NSE: unavailable" + (f" ({'; '.join(notes)})" if notes else "")
    n = blk.get("history_days") or 0
    pct = (f"pct {blk['pe_percentile']:.0f}" if blk.get("pe_percentile")
           is not None else f"pct n/a, {n}/{MIN_PCT_DAYS} d")
    a5 = blk.get("ad_5d")
    return (f"NSE breadth: A/D {blk.get('ad_ratio')} "
            f"(5d {a5 if a5 is not None else 'n/a'}) · NIFTY PE "
            f"{blk.get('nifty_pe')} ({pct}) · shadow breadth regime "
            f"{blk.get('breadth_regime_shadow')}"
            + (f" · {'; '.join(notes)}" if notes else ""))


# ------------------------------------------------------------- the stage
def run(cfg: dict, doc: dict, watch: dict, today: dt.date,
        yahoo_closes, client=None, out_dir: str | None = None,
        history_path: str | None = None, ours_fn=None) -> dict:
    """Fill `doc` (official.json) from the MCP servers. Returns the notes.
    Every failure degrades to a note; nothing here may stop the run."""
    import nse_mcp
    import official
    mc = nse_mcp.mcfg(cfg)
    out_dir = out_dir or os.path.join(ROOT, "out")
    notes = []
    if not mc.get("enabled", True):
        doc["nse"] = {"status": "disabled"}
        return {"notes": ["NSE MCP disabled"]}
    cl = client or nse_mcp.Client(cfg)
    iso = today.isoformat()
    india = [t for t in watch if t.upper().endswith(".NS")]
    roles = lambda t: set((watch.get(t) or {}).get("roles") or [])  # noqa: E731
    owned = [t for t in india if roles(t) & {"holding", "open_call"}]
    others = [t for t in india if t not in owned]
    nse = doc.setdefault("nse", {"status": "ok"})

    def need(name, args=None):
        res, note = nse_mcp.need(cl, cfg, name, args)
        if note:
            notes.append(note)
        return res

    # 1. official previous closes -> existing close_mismatches() handling
    closes = {}
    syms = [base(t) for t in owned + others]
    for i in range(0, len(syms), MAX_BULK):
        r = need("bulk_quote", {"symbols": syms[i:i + MAX_BULK]})
        if r is None:
            break
        closes.update(parse_quotes(r))
    if closes:
        doc["close_check"] = official.close_mismatches(
            closes, yahoo_closes(india),
            float((cfg.get("official") or {}).get("close_diff_pct", 0.5)))
        doc["close_check_date"] = next(
            (q.get("date") for q in (r or {}).get("quotes") or []), iso)
        doc["sources"]["bulk_quote_mcp"] = {"status": "ok"}

    # 2. corporate actions: last 5 + next 30 days, holdings/open calls first
    frm = (today - dt.timedelta(days=5)).isoformat()
    to = (today + dt.timedelta(days=30)).isoformat()
    cands = [t for t in others if "shortlist" in roles(t)][:10]
    # keep room for breadth/valuation/mood (3) and the candidate histories
    room = cl.max_calls - 3 - len(cands)
    actions = {}
    for t in owned + others:
        if cl.calls >= room and t in others:
            break
        r = need("corporate_actions", {"symbol": base(t), "fromDate": frm,
                                       "toDate": to})
        if r is None:
            break
        a = parse_actions(r)
        if a:
            actions[t] = a
    doc["corporate_actions"] = actions
    px = yahoo_closes(india)
    doc["action_flags"] = {t: fl for t, a in actions.items()
                           if (fl := action_flags(a, px.get(t), iso))}

    # 3. breadth, valuation, mood -> nse block + own history
    br = need("breadth", {"date": "today"})
    va = need("index_valuation", {"indexName": "Nifty 50", "months": 0,
                                  "date": "today"})
    mo = need("market_mood", {"date": "today"})
    hp = history_path or os.path.join(
        ROOT, (mc.get("history_file") or "data/nse_history.jsonl"))
    if br and br.get("date"):
        hist = append_history(hp, {
            "date": br["date"], "advances": br.get("advances"),
            "declines": br.get("declines"), "ad_ratio": br.get("ad_ratio"),
            "pe": ((va or {}).get("pe") or {}).get("current"),
            "pb": ((va or {}).get("pb") or {}).get("current")})
        blk = nse_block(br, mo, va, hist)
    else:
        blk = None
    nse["context"] = blk
    nse["notes"] = notes

    # 4. final candidates: cross-check three months against our own store
    flagged = {}
    for t in cands:
        r = need("stock_history", {"symbol": base(t), "months": 3,
                                   "endDate": "today"})
        if r is None:
            break
        ours = ours_fn(t) if ours_fn else {}
        bad = history_check(r.get("data") or [], ours,
                            float((cfg.get("official") or {}).get(
                                "close_diff_pct", 0.5)))
        if bad:
            flagged[t] = [{"date": d, "nse": a, "ours": b, "diff_pct": c}
                          for d, a, b, c in bad[:5]]
    doc["history_check"] = flagged
    nse["calls"] = cl.calls
    nse["cache_hits"] = cl.cache_hits
    return {"notes": notes, "block": blk}


def merge_into_context(blk: dict | None, notes: list, out_dir: str) -> None:
    """Write the `nse` block (and its one brief line) into market_context.json
    so the brief and the funnel read it from the file they already use."""
    p = os.path.join(out_dir, "market_context.json")
    try:
        with open(p) as f:
            ctx = json.load(f)
    except (OSError, ValueError):
        return
    ctx["nse"] = {**(blk or {}), "line": brief_line(blk, notes),
                  "date_written": dt.date.today().isoformat()}
    with open(p + ".tmp", "w") as f:
        json.dump(ctx, f, indent=1)
    os.replace(p + ".tmp", p)
