#!/usr/bin/env python3
"""
Pre-gate: drop shortlist candidates that NO setup could ever pass.

Today the analyst researches candidates (WebSearch turns are the expensive
part of a run) that the code gates in costs.py are certain to drop
afterwards. Python can tell in advance. For each candidate it builds the most
favourable setup the gates would still allow and asks whether even THAT
passes:

  * the target as far away as geometry lets it sit
        (target_max_x_expected x ATR% x sqrt(window), window = the longest
         the gates allow, so a trade relabelled invest is covered),
  * the stop as tight as geometry lets it sit (stop_min_x_atr x ATR%),
  * the lowest tax rate (a hold that reaches long-term status),
  * the largest ticket the allocation caps allow (the cheapest cost %).

If that best case still fails the stop-distance cap, min_net_target_pct or
min_net_rr, no level the analyst could choose passes, and researching the name
is wasted Pro usage. The pre-gate uses the SAME functions and the SAME config
as costs.enrich, so it can only be wrong in the safe direction (keeping a
name). Missing data keeps the name: this gate never fails closed on
unknowns, because dropping on missing data would be a new rule, not a saving.

Never applied to holdings, open calls, value candidates or fresh-results
names: they are judged on other grounds.

  python3 scripts/pregate.py [india|us|both]    # writes out/pre_gate.json
"""
from __future__ import annotations

import datetime as dt
import importlib.util as ilu
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(ROOT, "out")
SCRIPTS = os.path.join(ROOT, "scripts")
LONG_HOLD_DAYS = 730            # reaches long-term status for every asset


def _mod(name: str):
    spec = ilu.spec_from_file_location(name, os.path.join(SCRIPTS,
                                                          f"{name}.py"))
    m = ilu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _load(name: str, out: str | None = None):
    try:
        with open(os.path.join(out or OUT, name)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def exempt_tickers(out: str | None = None) -> set:
    """Names that are never pre-gated: holdings, open calls, value
    candidates and fresh-results names."""
    t: set = set()
    pf = _load("portfolio.json", out) or {}
    t |= {p.get("ticker") for p in pf.get("positions") or []}
    t |= {c.get("ticker") for c in (_load("open_calls.json", out) or [])
          if isinstance(c, dict)}
    t |= {c.get("ticker") for c in (_load("value.json", out) or {}).get(
        "candidates") or []}
    ea = _load("earnings.json", out) or {}
    t |= {r.get("ticker") for r in ea.get("reporters") or []}
    return {x for x in t if x}


def could_pass(cand: dict, currency: str, costs, capital_inr: float,
               cfg: dict, realised: dict | None = None) -> tuple:
    """(True, "") when some setup might pass, else (False, reason)."""
    atr = cand.get("atr_pct")
    if not isinstance(atr, (int, float)) or atr <= 0:
        return True, ""            # unknown volatility: keep, never guess
    geo = costs.GEO
    window = min(max(costs.HOLD.get("invest", 365),
                     costs.HOLD.get("trade", 21)),
                 geo.get("expected_move_window_cap", 90))
    max_tgt = atr * (window ** 0.5) * geo.get("target_max_x_expected", 0.85)
    min_stop = atr * geo.get("stop_min_x_atr", 1.8)
    stop_cap = max(costs.STOP_CAPS.get("trade", 8.0),
                   costs.STOP_CAPS.get("invest", 12.0))
    if min_stop > stop_cap:
        return False, (f"tightest allowed stop {min_stop:.1f}% is beyond "
                       f"the {stop_cap:g}% stop cap (ATR {atr:g}%)")
    P = costs._plan_mod()
    floor = float(cfg.get("min_ticket_inr", 3000))
    cap_pct = max(float(cfg.get("max_alloc_pct_per_trade", 10)),
                  float(cfg.get("max_alloc_pct_per_invest", 15)))
    ticket = max(floor, float(capital_inr or 0) * cap_pct / 100)
    ticket = max(ticket, float(cand.get("min_amount_inr") or 0))
    nn = costs.net_numbers("invest", currency, 100.0, 100.0 * (1 + max_tgt / 100),
                           100.0 * (1 - min_stop / 100), ticket, False,
                           cand.get("ticker", ""), hold_days=LONG_HOLD_DAYS,
                           realised=realised)
    net = nn["net_target_pct"]
    rr = costs.net_rr(nn, min_stop) if min_stop > 0 else None
    min_net = costs.C["min_net_target_pct"]
    min_rr = geo.get("min_net_rr", 1.2)
    if net < min_net:
        return False, (f"best case nets {net:.2f}% (< {min_net:g}% minimum) "
                       f"at ATR {atr:g}%")
    if rr is not None and rr < min_rr:
        return False, (f"best case net R:R {rr:.2f} (< {min_rr:g}) at "
                       f"ATR {atr:g}%")
    return True, ""


def trade_feasible(cand: dict, currency: str, costs, capital_inr: float,
                   cfg: dict, window: int,
                   realised: dict | None = None) -> bool | None:
    """Could ANY trade-section setup pass over a `window`-day hold? None
    when volatility is unknown. Same best case as could_pass(), but with the
    trade stop cap, trade ticket cap and short-term tax: the 21-day trade
    window caps the target at ~3.9x the daily range, so a calm stock cannot
    reach 1.2 net R:R however good the idea."""
    atr = cand.get("atr_pct")
    if not isinstance(atr, (int, float)) or atr <= 0:
        return None
    geo = costs.GEO
    days = min(window, geo.get("expected_move_window_cap", 90))
    max_tgt = atr * (days ** 0.5) * geo.get("target_max_x_expected", 0.85)
    min_stop = atr * geo.get("stop_min_x_atr", 1.8)
    if min_stop > costs.STOP_CAPS.get("trade", 8.0):
        return False
    ticket = max(float(cfg.get("min_ticket_inr", 3000)),
                 float(capital_inr or 0)
                 * float(cfg.get("max_alloc_pct_per_trade", 10)) / 100,
                 float(cand.get("min_amount_inr") or 0))
    nn = costs.net_numbers("trade", currency, 100.0,
                           100.0 * (1 + max_tgt / 100),
                           100.0 * (1 - min_stop / 100), ticket, False,
                           cand.get("ticker", ""), hold_days=days,
                           realised=realised)
    rr = costs.net_rr(nn, min_stop)
    return (nn["net_target_pct"] >= costs.C["min_net_target_pct"]
            and rr is not None and rr >= geo.get("min_net_rr", 1.2))


def shadow_trade_long(shortlist: dict, markets: list, costs,
                      capital_inr: float, cfg: dict,
                      realised: dict | None = None) -> dict:
    """SHADOW ONLY (task 14): how many shortlist names a trade could work
    for at the live window versus max_hold_days.trade_long. Recorded for the
    owner's decision; nothing here keeps, drops or sizes an idea."""
    hold = cfg.get("max_hold_days") or {}
    live = int(hold.get("trade", 21))
    long_ = int(hold.get("trade_long", 40))
    out = {}
    for m in markets:
        cur = "USD" if m == "us" else "INR"
        n = a = b = 0
        gained = []
        for c in shortlist.get(m) or []:
            f_live = trade_feasible(c, cur, costs, capital_inr, cfg, live,
                                    realised)
            if f_live is None:
                continue
            f_long = trade_feasible(c, cur, costs, capital_inr, cfg, long_,
                                    realised)
            n += 1
            a += bool(f_live)
            b += bool(f_long)
            if f_long and not f_live:
                gained.append(c.get("ticker"))
        out[m] = {"window_live": live, "window_long": long_, "checked": n,
                  "feasible_live": a, "feasible_long": b,
                  "only_at_long": gained}
    return out


def evaluate(shortlist: dict, markets: list, exempt: set, costs,
             capital_inr: float, cfg: dict,
             realised: dict | None = None) -> dict:
    """{market: {"checked": n, "kept": [...], "dropped": [{ticker, why}]}}"""
    out = {}
    for m in markets:
        cur = "USD" if m == "us" else "INR"
        kept, dropped = [], []
        for c in shortlist.get(m) or []:
            tk = c.get("ticker")
            if tk in exempt:
                kept.append(tk)
                continue
            ok, why = could_pass(c, cur, costs, capital_inr, cfg, realised)
            if ok:
                kept.append(tk)
            else:
                dropped.append({"ticker": tk, "why": why})
        out[m] = {"checked": len(kept) + len(dropped), "kept": kept,
                  "dropped": dropped}
    return out


def run(markets: list | None = None, out: str | None = None,
        costs=None, capital_inr: float | None = None,
        cfg: dict | None = None, write: bool = True) -> dict:
    out = out or OUT
    markets = markets or ["india", "us"]
    cfg = cfg if cfg is not None else load_config()
    if not (cfg.get("pre_gate") or {}).get("enabled", True):
        return {"enabled": False}
    costs = costs or _mod("costs")
    if capital_inr is None:
        try:
            capital_inr = costs._plan_mod().effective_capital()["capital_inr"]
        except Exception:  # noqa: BLE001
            capital_inr = 0
    sl = _load("shortlist.json", out) or {}
    today = dt.date.today().isoformat()
    realised = costs.realised_buckets()
    res = evaluate(sl, markets, exempt_tickers(out), costs, capital_inr, cfg,
                   realised)
    shadow = shadow_trade_long(sl, markets, costs, capital_inr, cfg,
                               realised)
    prev = _load("pre_gate.json", out) or {}
    doc = {"date": today, "enabled": True,
           "markets": {**{k: v for k, v in (prev.get("markets") or {}).items()
                          if k not in res}, **{
               k: {**v, "date": today,
                   "shadow_trade_long": shadow.get(k)}
               for k, v in res.items()}}}
    if write:
        tmp = os.path.join(out, "pre_gate.json.tmp")
        with open(tmp, "w") as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, os.path.join(out, "pre_gate.json"))
    for m, r in res.items():
        print(f"[pre_gate] {m}: {len(r['dropped'])} of {r['checked']} "
              f"candidates cannot pass any gate"
              + (": " + ", ".join(d["ticker"] for d in r["dropped"][:8])
                 if r["dropped"] else ""))
        sh = shadow.get(m) or {}
        print(f"[pre_gate] {m} shadow: a trade could work for "
              f"{sh.get('feasible_live')} of {sh.get('checked')} names at "
              f"{sh.get('window_live')}d, {sh.get('feasible_long')} at "
              f"{sh.get('window_long')}d (not used for selection)")
    return doc


def dropped_for(market: str, out: str | None = None,
                date: str | None = None) -> list:
    """Tickers dropped for `market` today (empty if the file is stale)."""
    doc = _load("pre_gate.json", out) or {}
    sec = (doc.get("markets") or {}).get(market) or {}
    if date and sec.get("date") != date:
        return []
    return list(sec.get("dropped") or [])


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "both"
    run(["india", "us"] if arg == "both" else [arg])
