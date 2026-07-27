#!/usr/bin/env python3
"""
Cost & tax engine — turns every gross idea into net-of-everything numbers.

  costs.py enrich   add breakeven/net fields to out/report.json (run after
                    Claude writes it, before logging/sending)
  costs.py table    print a reference table of round-trip costs by ticket

All rates live in config.yaml under `costs:` so a Budget-day change is a
config edit, not a code change. Rates verified Jul 2026 (FY 2025-26/AY 26-27).
"""
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

with open(os.path.join(ROOT, "config.yaml")) as f:
    _CFG = yaml.safe_load(f)
C = _CFG["costs"]
GOV_MODE = _CFG.get("governor_mode", "advise")
MAX_OPEN = _CFG.get("max_open_positions", 10)


# ------------------------------------------------- round-trip cost models
def india_delivery_cost_pct(ticket_inr: float) -> float:
    """Total buy+sell charges as % of ticket for NSE delivery on Groww."""
    ic = C["india"]
    brokerage_one = max(min(ticket_inr * ic["brokerage_pct"] / 100,
                            ic["brokerage_cap_inr"]), ic["brokerage_min_inr"])
    stt = ticket_inr * ic["stt_delivery_pct"] / 100 * 2          # buy + sell
    stamp = ticket_inr * ic["stamp_buy_pct"] / 100               # buy only
    exch = ticket_inr * ic["exchange_txn_pct"] / 100 * 2
    sebi = ticket_inr * ic["sebi_ipft_pct"] / 100 * 2
    gst = (2 * brokerage_one + exch + sebi) * ic["gst_pct"] / 100
    dp = ic["dp_sell_inr"] * (1 + ic["gst_pct"] / 100)           # sell only
    total = 2 * brokerage_one + stt + stamp + exch + sebi + gst + dp
    return round(total / ticket_inr * 100, 3)


def india_intraday_cost_pct(ticket_inr: float) -> float:
    """Buy+sell charges as % of ticket for NSE INTRADAY (shorts)."""
    ic = C["india"]
    brokerage_one = max(min(ticket_inr * ic["brokerage_pct"] / 100,
                            ic["brokerage_cap_inr"]), ic["brokerage_min_inr"])
    stt = ticket_inr * ic["stt_intraday_sell_pct"] / 100     # sell side only
    stamp = ticket_inr * ic["stamp_intraday_buy_pct"] / 100
    exch = ticket_inr * ic["exchange_txn_pct"] / 100 * 2
    sebi = ticket_inr * ic["sebi_ipft_pct"] / 100 * 2
    gst = (2 * brokerage_one + exch + sebi) * ic["gst_pct"] / 100
    total = 2 * brokerage_one + stt + stamp + exch + sebi + gst
    return round(total / ticket_inr * 100, 3)


def crypto_cost_pct(ticket_inr: float) -> float:
    cc = C["crypto"]
    fees = cc["exchange_fee_pct"] * 2            # taker both sides
    tds = cc["tds_sell_pct"]                     # 1% TDS on sell (cash drag)
    return round(fees + tds, 3)


def us_cost_pct(ticket_inr: float) -> float:
    uc = C["us"]
    return round(uc["fx_conversion_pct"] * 2 + uc["platform_fee_pct"], 3)


def tax_pct(section: str) -> float:
    """Applicable tax on GAINS by idea type (incl. 4% cess)."""
    t = C["tax"]
    if section == "crypto":
        return t["crypto_pct"]                   # 30% flat + cess, no set-off
    if section == "short":
        return t["intraday_slab_pct"]            # speculative income @ slab
    if section == "trade":
        return t["stcg_equity_pct"]              # <12m: 20% + cess
    return t["ltcg_equity_pct"]                  # invest >12m: 12.5% + cess
    # (LTCG ₹1.25L annual exemption not modeled per-trade — conservative)


def cost_pct(section: str, ticket_inr: float) -> float:
    if section == "crypto":
        return crypto_cost_pct(ticket_inr)
    if section == "short":
        return india_intraday_cost_pct(ticket_inr)
    if section in ("invest_us", "us"):
        return us_cost_pct(ticket_inr)
    return india_delivery_cost_pct(ticket_inr)


def net_numbers(section: str, currency: str, entry: float, target: float,
                stop: float, ticket_inr: float, is_short: bool) -> dict:
    sec = "us" if currency == "USD" and section != "crypto" else section
    costs = cost_pct(sec, ticket_inr)
    if is_short:
        gross = (entry - target) / entry * 100
        gross_loss = (stop - entry) / entry * 100
    else:
        gross = (target / entry - 1) * 100
        gross_loss = (entry - stop) / entry * 100
    pre_tax = gross - costs
    tax = tax_pct(section) if pre_tax > 0 else 0.0
    net = pre_tax * (1 - tax / 100) if pre_tax > 0 else pre_tax
    net_loss = gross_loss + costs                # charges hurt both ways

    # -------- rupee illustration at the suggested ticket ------------
    charges_inr = ticket_inr * costs / 100
    profit_inr = ticket_inr * net / 100
    loss_inr = ticket_inr * net_loss / 100
    return {
        "roundtrip_cost_pct": round(costs, 2),
        "breakeven_move_pct": round(costs, 2),
        "gross_target_pct": round(gross, 2),
        "net_target_pct": round(net, 2),
        "net_loss_at_stop_pct": round(-net_loss, 2),
        "tax_rate_applied_pct": tax,
        "money": {
            "put_in_inr": round(ticket_inr),
            "total_charges_inr": round(charges_inr),
            "net_deployed_inr": round(ticket_inr - charges_inr / 2),
            "at_target_profit_inr": round(profit_inr),
            "at_stop_loss_inr": round(-loss_inr),
        },
    }


# ----------------------------------------------------------------- enrich
STOP_CAPS = {"trade": 8.0, "invest": 12.0, "short": 3.0, "crypto": 10.0}
MAX_RISK_BUDGET = 120.0        # alloc_pct x stop_dist_pct ceiling (~1.2%)


def enrich() -> None:
    path = os.path.join(OUT, "report.json")
    with open(path) as f:
        rep = json.load(f)

    # portfolio governor: hard cap on simultaneous open calls
    open_path = os.path.join(OUT, "open_calls.json")
    open_count = 0
    if os.path.exists(open_path):
        with open(open_path) as f:
            open_count = len(json.load(f))
    slots = max(0, MAX_OPEN - open_count)

    dropped = []
    kept = []
    for i in rep.get("ideas", []):
        is_short = i["section"] == "short" or i.get("action") in ("SELL", "SHORT")
        # conservative fill: worst end of the zone for the direction
        entry = i["entry_zone"][0] if is_short else i["entry_zone"][1]
        ticket = max(i.get("min_amount_inr", 0), C["assumed_ticket_inr"])
        nn = net_numbers(i["section"], i.get("currency", "INR"),
                         entry, i["target_1"], i["stop_loss"],
                         ticket, is_short)
        i.update(nn)
        if is_short:
            i["validity_days"] = 0               # intraday only, always
        # Kill-switch: an idea whose net edge is dust is not an idea.
        risk = abs(entry - i["stop_loss"]) / entry * 100
        i["net_risk_reward"] = round(nn["net_target_pct"] / risk, 2) \
            if risk > 0 else None

        # hard stop-distance cap: wide stops are wrong-sized ideas
        cap = STOP_CAPS.get(i["section"], 10.0)
        if risk > cap:
            i["_drop_reason"] = f"stop {risk:.1f}% > cap {cap}%"
            dropped.append(f"{i['ticker']} ({i['_drop_reason']})")
            continue
        # risk budget: scale allocation so alloc x stop_dist <= ceiling
        if risk > 0 and i.get("alloc_pct", 0) * risk > MAX_RISK_BUDGET:
            i["alloc_pct"] = round(MAX_RISK_BUDGET / risk, 1)
            i["alloc_note"] = "alloc reduced to fit 1.2% risk budget"

        if nn["net_target_pct"] < C["min_net_target_pct"]:
            dropped.append(f"{i['ticker']} (net {nn['net_target_pct']}% < min)")
        else:
            kept.append(i)

    # portfolio governor
    kept.sort(key=lambda x: (x.get("net_risk_reward") or 0), reverse=True)
    if GOV_MODE == "enforce" and len(kept) > slots:
        for cut in kept[slots:]:
            dropped.append(f"{cut['ticker']} (portfolio full: "
                           f"{open_count} open, {slots} slots)")
        kept = kept[:slots]
    else:  # advise: full information always, honest flags on overflow
        for n, i in enumerate(kept):
            if n >= slots:
                i["governor_flag"] = (
                    f"BOOK FULL: {open_count} open vs cap {MAX_OPEN}. "
                    f"Fund this only by exiting an open position"
                    + (f" — suggested swap: {i['swap_suggestion']}"
                       if i.get("swap_suggestion") else ""))
    rep["governor"] = {"open_count": open_count, "cap": MAX_OPEN,
                       "mode": GOV_MODE}

    rep["ideas"] = kept
    if dropped:
        rep.setdefault("cost_filtered_out", []).extend(dropped)
    if not kept:
        rep["no_trade_day"] = True
    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    print(f"[costs] enriched {len(kept)} ideas; "
          f"cost-filtered: {dropped or 'none'}")


def table() -> None:
    print("Round-trip cost as % of ticket (India delivery):")
    for t in (2000, 5000, 10000, 15000, 25000, 50000, 100000):
        print(f"  ₹{t:>7,} : {india_delivery_cost_pct(t):>5.2f}%")
    print(f"Crypto round-trip (fees + 1% TDS): {crypto_cost_pct(50000):.2f}%")
    print(f"US round-trip (fx + platform):     {us_cost_pct(50000):.2f}%")


if __name__ == "__main__":
    {"enrich": enrich, "table": table}[
        sys.argv[1] if len(sys.argv) > 1 else "table"
    ]()
