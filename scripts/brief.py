#!/usr/bin/env python3
"""
Analyst brief: one compact file with only the fields the prompts use.

The analyst used to open a dozen large files (every indicator for every
candidate, the whole lifecycle.json, all of market_context.json) and spend
turns and tokens reading them. Python assembles out/analyst_brief.json
instead: regimes, the trimmed candidate list, holdings with a dossier
summary and flags, open calls, results and value candidates, IPO facts and
the active lessons, and the world block (levels, FII/DII flows, news
clusters from news.py, events ahead). The prompts say: read the brief first, open a full file
only when a field you need is missing. Every original file is still written;
they are the debugging record.

  python3 scripts/brief.py build india|us   # writes out/analyst_brief.json
  python3 scripts/brief.py lite  india|us   # exit 0 = quiet day (lite run)

Lite run: when, after the pre-gate, nothing needs full research (no viable
candidates, no value candidates, no holding with news, results or an alert,
no live IPO), the run script asks Claude for a holdings-only review with
`lite_max_turns`. A report is ALWAYS sent and says it is a lite run. The
decision fails toward the FULL run on any doubt (stale or empty screen,
missing context), because a full run costs usage but a wrongly skipped one
costs a missed idea.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
BASE = os.path.dirname(ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(BASE, "out")

CAND_FIELDS = ("ticker", "name", "price", "bucket_hint", "atr_pct", "rsi14",
               "trade_score", "invest_score", "ret_1m_pct", "ret_3m_pct",
               "off_52w_high_pct", "vol_surge_x", "sma50_dist_pct",
               "sma200_dist_pct")
HOLD_FIELDS = ("ticker", "qty", "avg_cost", "last_price", "weight_pct",
               "unrealized_pct", "days_held", "days_to_ltcg", "purpose",
               "currency")
CALL_FIELDS = ("id", "ticker", "name", "section", "action", "currency",
               "pub_date", "status", "entry_lo", "entry_hi", "stop_loss",
               "target_1", "target_2", "validity_days", "last_price",
               "trigger_date", "entry_fill", "setup")


def _load(name: str, out: str | None = None, default=None):
    try:
        with open(os.path.join(out or OUT, name)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def _cfg() -> dict:
    try:
        return load_config(BASE)
    except Exception:  # noqa: BLE001
        return {}


def _pick(d: dict, keys) -> dict:
    return {k: d[k] for k in keys if k in d and d[k] is not None}


def _dossier_summary(d: dict | None) -> dict:
    if not d:
        return {}
    dur = d.get("durability") or {}
    pres = d.get("present") or {}
    return {k: v for k, v in {
        "name": d.get("name"), "sector": d.get("sector"), "durability": dur.get("score"),
        "grade": dur.get("grade"), "flags": d.get("flags") or [],
        "pe": pres.get("pe"), "vs_sector": pres.get("vs_sector"),
        "market_cap": d.get("market_cap")}.items() if v not in (None, [])}


def world_block(ctx: dict, news: dict, market: str,
                max_clusters: int | None = None) -> dict:
    """The world inputs for the WORLD step: levels and flows from
    market_context.json, story clusters, GDELT tone and the events ahead
    from news.json. Each cluster keeps only this run's market's sectors and
    one link (news.json has up to three), so the brief stays small."""
    side = "us_sectors" if market == "us" else "india_sectors"
    clusters = []
    for c in (news or {}).get("clusters") or []:
        row = {k: c[k] for k in ("headline", "sources", "channels",
                                 "holdings", "candidates", "age_h")
               if c.get(k) not in (None, [])}
        if c.get(side):
            row["sectors"] = c[side]
        if c.get("links"):
            row["link"] = c["links"][0].get("url")
        clusters.append(row)
    if max_clusters:
        clusters = clusters[:max_clusters]
    return {
        "levels": (ctx or {}).get("world") or [],
        "flows": {k: v for k, v in ((ctx or {}).get("flows") or {}).items()
                  if k != "history"},
        "flows_history": ((ctx or {}).get("flows") or {}).get("history")
        or [],
        "news_date": (news or {}).get("date"),
        "news": clusters,
        "geopolitics": (news or {}).get("geopolitics") or {},
        "events_ahead": (news or {}).get("events_ahead") or {},
    }


def active_lessons(root: str | None = None) -> list:
    """The lesson paragraphs the analyst must obey (L# and C# lines)."""
    p = os.path.join(root or BASE, "data", "lessons.md")
    try:
        with open(p, encoding="utf-8") as f:
            return [ln.strip() for ln in f
                    if re.match(r"^[LC]\d+ \[", ln.strip())]
    except OSError:
        return []


def build(kind: str, out: str | None = None, root: str | None = None,
          cfg: dict | None = None, today: str | None = None,
          pre_gate_dropped: list | None = None) -> dict:
    cfg = cfg if cfg is not None else _cfg()
    out = out or OUT
    today = today or dt.date.today().isoformat()
    market = "us" if kind == "us" else "india"
    sl = _load("shortlist.json", out, {})
    ctx = _load("market_context.json", out, {})
    lc = (_load("lifecycle.json", out, {}) or {}).get("assets") or {}
    pf = _load("portfolio.json", out, {}) or {}
    ea = _load("earnings.json", out, {}) or {}

    if pre_gate_dropped is None:
        import pregate
        pre_gate_dropped = pregate.dropped_for(market, out, today)
    gone = {d["ticker"] for d in pre_gate_dropped}

    try:
        import research
        notes = research.index(out)
    except Exception:  # noqa: BLE001
        notes = {}

    cands = []
    for c in sl.get(market) or []:
        if c.get("ticker") in gone:
            continue
        row = _pick(c, CAND_FIELDS)
        row.update(_dossier_summary(lc.get(c["ticker"])))
        if c["ticker"] in notes:
            row["research_note"] = notes[c["ticker"]]
        cands.append(row)
    cap = int(cfg.get("brief", {}).get("max_candidates", 0) or 0)
    if cap:
        cands = cands[:cap]

    holdings = []
    for p in pf.get("positions") or []:
        row = _pick(p, HOLD_FIELDS)
        row.update(_dossier_summary(lc.get(p.get("ticker"))))
        if p.get("ticker") in notes:
            row["research_note"] = notes[p["ticker"]]
        holdings.append(row)

    calls = [_pick(c, CALL_FIELDS) for c in (_load("open_calls.json", out, [])
                                              or []) if isinstance(c, dict)]
    reporters = [
        _pick(r, ("ticker", "name", "market", "announced", "reaction_date",
                  "reacted", "ret_pct", "rel_atr", "volume_x", "material",
                  "held_or_open", "reaction_low"))
        for r in ea.get("reporters") or []
        if r.get("market") in (None, market)]
    val = _load("value.json", out, {}) or {}
    value = []
    if market == "india":
        for v in val.get("candidates") or []:
            value.append({**_pick(v, ("ticker", "name", "sector", "price",
                                      "durability")),
                          "fair_value": v.get("fair_value"),
                          "metrics": v.get("metrics")})
    ipo = _load("ipo.json", out, {}) or {}
    # CHART lines (scripts/chart.py): computed levels the analyst must quote
    # from; only for names this brief carries
    ch_lines = (_load("charts.json", out, {}) or {}).get("lines") or {}
    want = ([c.get("ticker") for c in cands] + [h.get("ticker") for h in holdings]
            + [c.get("ticker") for c in calls])
    charts = [ch_lines[t] for t in dict.fromkeys(want) if t in ch_lines]
    nse_line = ((ctx.get("nse") or {}).get("line")
                if market == "india" else None)
    brief = {
        "as_of": dt.datetime.now().isoformat(timespec="minutes"),
        "date": today, "market": market,
        "regimes": ctx.get("regimes") or {},
        "nse": nse_line,
        "charts": charts,
        "indices": ctx.get("indices") or [],
        "data_quality": ctx.get("data_quality") or {},
        "candidates": cands,
        "pre_gate": pre_gate_dropped,
        "holdings": holdings,
        "open_calls": calls,
        "results": {"reporters": reporters,
                    "upcoming": ea.get("upcoming") or [],
                    "earnings_blind": bool(ea.get("earnings_blind"))},
        "value_candidates": value,
        "ipo": ({"ipos": ipo.get("ipos") or [],
                 "open_applications": ipo.get("open_applications") or [],
                 "any_actionable": bool(ipo.get("any_actionable"))}
                if market == "india" else {}),
        "world": world_block(ctx, _load("news.json", out, {}) or {},
                             market),
        "capital": _load("capital.json", out, {}),
        "lessons": active_lessons(root),
        "research_notes": notes,
        "screen": {"date": sl.get("date"), "markets": sl.get("markets"),
                   "carried_from": sl.get("carried_from") or {}},
    }
    return brief


# ---------------------------------------------------------------- lite run
def _mentions(headlines: list, ticker: str, name: str = "") -> bool:
    base = re.sub(r"\.(NS|BO)$", "", ticker or "", flags=re.I)
    pats = []
    if len(base) >= 3:
        pats.append(re.escape(base))
    first = (name or "").split(" ")[0] if name else ""
    if len(first) >= 5:
        pats.append(re.escape(first))
    if not pats:
        return False
    rx = re.compile(r"\b(" + "|".join(pats) + r")\b", re.I)
    return any(rx.search(h.get("title", "")) for h in headlines)


def lite_blockers(brief: dict, headlines: list, cfg: dict) -> list:
    """Reasons this day needs the FULL run. Empty list = a quiet day."""
    why = []
    scr = brief.get("screen") or {}
    market = brief.get("market")
    if scr.get("date") != brief.get("date") or market not in (
            scr.get("markets") or []):
        why.append("today's screen for this market is missing or stale")
    if not brief.get("regimes", {}).get(market):
        why.append("market regime missing")
    n = len(brief.get("candidates") or [])
    if n:
        why.append(f"{n} viable candidate(s)")
    if brief.get("value_candidates"):
        why.append(f"{len(brief['value_candidates'])} value candidate(s)")
    ipo = brief.get("ipo") or {}
    if ipo.get("ipos") or ipo.get("open_applications") or ipo.get(
            "any_actionable"):
        why.append("an IPO is live")
    res = brief.get("results") or {}
    rep = {r.get("ticker") for r in res.get("reporters") or []}
    up = {u.get("ticker") for u in res.get("upcoming") or []
          if isinstance(u, dict)}
    prox = float(cfg.get("lite_alert_proximity_pct", 3))
    owned = []
    for h in brief.get("holdings") or []:
        owned.append((h.get("ticker"), h.get("name", "")))
        if h.get("ticker") in rep or h.get("ticker") in up:
            why.append(f"{h.get('ticker')} has results")
        elif _mentions(headlines, h.get("ticker", ""), h.get("name", "")):
            why.append(f"{h.get('ticker')} is in the news")
    for c in brief.get("open_calls") or []:
        t = c.get("ticker")
        owned.append((t, c.get("name", "")))
        px = c.get("last_price")
        if t in rep or t in up:
            why.append(f"{t} has results")
        elif _mentions(headlines, t or "", c.get("name", "")):
            why.append(f"{t} is in the news")
        for lvl in ("stop_loss", "target_1"):
            v = c.get(lvl)
            if (isinstance(px, (int, float)) and isinstance(v, (int, float))
                    and px > 0 and abs(px - v) / px * 100 <= prox):
                why.append(f"{t} is within {prox:g}% of its {lvl}")
    seen, out = set(), []
    for w in why:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def lite_decision(brief: dict, headlines: list, cfg: dict) -> tuple:
    """(is_lite, reasons). Reasons are why it is quiet (lite) or why it
    needs the full run."""
    if not cfg.get("lite_mode", False):
        return False, ["lite_mode is off"]
    block = lite_blockers(brief, headlines, cfg)
    if block:
        return False, block
    return True, ["no viable candidates, no value candidates, no holding "
                  "with news, results or an alert, no live IPO"]


def write(kind: str) -> dict:
    b = build(kind)
    tmp = os.path.join(OUT, "analyst_brief.json.tmp")
    with open(tmp, "w") as f:
        json.dump(b, f, indent=1, default=str)
    os.replace(tmp, os.path.join(OUT, "analyst_brief.json"))
    return b


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    kind = sys.argv[2] if len(sys.argv) > 2 else "india"
    cfg = _cfg()
    b = write(kind)
    size = os.path.getsize(os.path.join(OUT, "analyst_brief.json"))
    print(f"[brief] {kind}: {len(b['candidates'])} candidates, "
          f"{len(b['holdings'])} holdings, {size // 1024} KB")
    if cmd == "lite":
        heads = (_load("market_context.json", OUT, {}) or {}).get(
            "headlines") or []
        is_lite, reasons = lite_decision(b, heads, cfg)
        print(f"[brief] lite={is_lite}: {'; '.join(reasons)}")
        if is_lite:
            with open(os.path.join(OUT, "lite_run.json"), "w") as f:
                json.dump({"kind": kind, "date": b["date"],
                           "reasons": reasons}, f)
            sys.exit(0)
        try:
            os.remove(os.path.join(OUT, "lite_run.json"))
        except OSError:
            pass
        sys.exit(1)
