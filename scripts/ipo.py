#!/usr/bin/env python3
"""
IPO analysis — the deterministic half.

Claude researches each live IPO (financials, prospectus, peers, GMP) and
writes out/ipo_analysis.json. This script then does the arithmetic that must
NOT be left to a language model:

  * lot cost vs YOUR portfolio -> is this even sizeable for you?
  * ASBA funds blocked, and for how long
  * retail allotment probability from the subscription ratio
  * listing gain AFTER brokerage, STT, DP charges and 20.8% STCG
  * expected value = P(allotment) x net gain, so a 2% chance of a 30% pop
    is shown for what it is
  * sanity checks on every number Claude reports

  ipo.py enrich    validate + compute -> out/ipo.json
  ipo.py calendar  best-effort seed of upcoming IPOs (NSE/BSE often block;
                   failure is fine, Claude's web search is the real source)
  ipo.py check     print the affordability table for your current portfolio

A deliberate design choice: quality analysis NEVER overrides the
affordability gate. An excellent IPO you cannot size is still "not for you".
"""
import datetime as dt
import json
import os
import sys

import requests
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

with open(os.path.join(ROOT, "config.yaml")) as f:
    CFG = yaml.safe_load(f)
C = CFG["costs"]
IPO_CFG = CFG.get("ipo", {})

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


# --------------------------------------------------------------- portfolio
def portfolio_value() -> float:
    """Your real deployable base. Falls back to the configured assumption."""
    p = os.path.join(OUT, "portfolio.json")
    if os.path.exists(p):
        try:
            with open(p) as f:
                d = json.load(f)
            v = d.get("market_value_total") or d.get("invested_total")
            if v:
                return float(v)
        except Exception:  # noqa: BLE001
            pass
    return float(IPO_CFG.get("assumed_capital_inr", 25000))


# ------------------------------------------------------------------ costs
def listing_sale_costs_pct(ticket: float) -> float:
    """Charges to SELL on listing day (the buy leg has no brokerage in an
    IPO — you pay the issue price). Delivery sell on Groww."""
    ic = C["india"]
    brokerage = max(min(ticket * ic["brokerage_pct"] / 100,
                        ic["brokerage_cap_inr"]), ic["brokerage_min_inr"])
    stt = ticket * ic["stt_delivery_pct"] / 100          # sell side
    exch = ticket * ic["exchange_txn_pct"] / 100
    sebi = ticket * ic["sebi_ipft_pct"] / 100
    gst = (brokerage + exch + sebi) * ic["gst_pct"] / 100
    dp = ic["dp_sell_inr"] * (1 + ic["gst_pct"] / 100)
    return round((brokerage + stt + exch + sebi + gst + dp) / ticket * 100, 3)


def allotment_probability(retail_sub: float | None, lots_applied: int = 1
                          ) -> float | None:
    """SEBI allots retail by lottery when oversubscribed: roughly 1/x per
    application. Under 1x, everyone gets full allotment."""
    if retail_sub is None or retail_sub <= 0:
        return None
    if retail_sub <= 1:
        return 1.0
    return round(min(1.0, lots_applied / retail_sub), 4)


# ----------------------------------------------------------------- checks
def sanity(ipo: dict) -> list:
    """Catch numbers a language model can get wrong."""
    problems = []
    lo, hi = ipo.get("price_band_low"), ipo.get("price_band_high")
    lot = ipo.get("lot_size")
    if not (lo and hi and lot):
        problems.append("missing price band or lot size")
        return problems
    if lo > hi:
        problems.append(f"price band inverted ({lo} > {hi})")
    if hi / max(lo, 1) > 1.25:
        problems.append(f"price band unusually wide ({lo}-{hi})")
    if lot <= 0 or lot > 100000:
        problems.append(f"implausible lot size {lot}")
    lot_cost = lot * hi
    # SEBI retail bid ceiling is ₹2,00,000; mainboard lots sit near ₹15k
    if lot_cost > 200000:
        problems.append(f"lot cost ₹{lot_cost:,.0f} exceeds the ₹2L retail "
                        f"limit — this is an HNI/SME-sized lot")
    if lot_cost < 1000:
        problems.append(f"lot cost ₹{lot_cost:,.0f} implausibly small")
    gmp = ipo.get("gmp")
    if gmp is not None and abs(gmp) > hi:
        problems.append(f"GMP {gmp} exceeds the issue price — likely a "
                        f"misread (GMP is a premium, not a price)")
    return problems


# ---------------------------------------------------------------- enrich
def enrich() -> None:
    src = os.path.join(OUT, "ipo_analysis.json")
    if not os.path.exists(src):
        print("[ipo] no ipo_analysis.json — nothing live, or Claude found none")
        return
    with open(src) as f:
        data = json.load(f)

    capital = portfolio_value()
    cap_pct = IPO_CFG.get("max_position_pct", 25)
    max_lot_cost = capital * cap_pct / 100
    out = []

    for ipo in data.get("ipos", []):
        problems = sanity(ipo)
        if "missing price band or lot size" in problems:
            ipo["data_problems"] = problems
            ipo["verdict_final"] = "INSUFFICIENT DATA"
            out.append(ipo)
            continue

        hi = ipo["price_band_high"]
        lot = ipo["lot_size"]
        lot_cost = lot * hi
        pct = lot_cost / capital * 100

        # --- allotment odds ---
        p_allot = allotment_probability(ipo.get("retail_subscription_x"))

        # --- net listing gain after charges and tax ---
        gmp = ipo.get("gmp")
        implied_pct = round(gmp / hi * 100, 2) if gmp else None
        net_listing = None
        if implied_pct is not None:
            sell_costs = listing_sale_costs_pct(lot_cost)
            pre_tax = implied_pct - sell_costs
            tax = C["tax"]["stcg_equity_pct"] if pre_tax > 0 else 0
            net_listing = round(pre_tax * (1 - tax / 100), 2)

        ev_inr = None
        if net_listing is not None and p_allot is not None:
            ev_inr = round(p_allot * net_listing / 100 * lot_cost, 0)

        # --- affordability gate: quality never overrides this ---
        affordable = lot_cost <= max_lot_cost
        if not affordable:
            final = "NOT SIZEABLE FOR YOU"
        elif problems:
            final = "DATA UNRELIABLE — VERIFY"
        else:
            final = ipo.get("verdict", "REVIEW")

        ipo.update({
            "lot_cost_inr": round(lot_cost),
            "pct_of_your_portfolio": round(pct, 1),
            "max_affordable_lot_cost_inr": round(max_lot_cost),
            "affordable": affordable,
            "funds_blocked_inr": round(lot_cost),
            "allotment_probability": p_allot,
            "gmp_implied_gain_pct": implied_pct,
            "net_listing_gain_pct": net_listing,
            "expected_value_inr": ev_inr,
            "data_problems": problems,
            "verdict_final": final,
        })
        out.append(ipo)

    result = {
        "as_of": dt.date.today().isoformat(),
        "your_capital_inr": round(capital),
        "max_lot_cost_inr": round(max_lot_cost),
        "concentration_cap_pct": cap_pct,
        "ipos": out,
        "any_actionable": any(
            i.get("affordable") and i.get("verdict_final") in
            ("APPLY", "APPLY (LISTING GAIN)", "APPLY (LONG TERM)")
            for i in out),
    }
    with open(os.path.join(OUT, "ipo.json"), "w") as f:
        json.dump(result, f, indent=1)

    # Accountability: append each verdict once, so listing outcomes can be
    # checked against what was said at the time.
    log = os.path.join(ROOT, "data", "ipo_log.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    seen = set()
    if os.path.exists(log):
        for line in open(log):
            try:
                r = json.loads(line)
                seen.add((r.get("name"), r.get("close_date")))
            except Exception:  # noqa: BLE001
                continue
    with open(log, "a") as f:
        for i in out:
            key = (i.get("name"), i.get("close_date"))
            if key in seen or not i.get("name"):
                continue
            f.write(json.dumps({
                "logged_on": dt.date.today().isoformat(),
                "name": i.get("name"),
                "close_date": i.get("close_date"),
                "listing_date": i.get("listing_date"),
                "price_band_high": i.get("price_band_high"),
                "verdict": i.get("verdict"),
                "verdict_final": i.get("verdict_final"),
                "gmp_at_call": i.get("gmp"),
                "pe_at_upper_band": i.get("pe_at_upper_band"),
                "affordable": i.get("affordable"),
            }) + "\n")

    print(f"[ipo] {len(out)} IPO(s) analysed | your capital ₹{capital:,.0f} | "
          f"max lot ₹{max_lot_cost:,.0f}")
    for i in out:
        print(f"  {i.get('name', '?')[:28]:<28} "
              f"lot ₹{i.get('lot_cost_inr', 0):>7,} "
              f"({i.get('pct_of_your_portfolio', 0):>5.1f}% of book) "
              f"-> {i['verdict_final']}")
        for p in i.get("data_problems", []):
            print(f"      ⚠️  {p}")


# --------------------------------------------------------------- calendar
def calendar() -> None:
    """Best-effort seed. NSE/BSE block automated access often; Claude's web
    search is the authoritative source, so failure here is not fatal."""
    found = []
    sources = [
        ("BSE", "https://api.bseindia.com/BseIndiaAPI/api/GetIPODetails/w"
                "?Fdate=&Tdate=&scripcode=&status=A"),
    ]
    for name, url in sources:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.ok:
                found.append({"source": name, "raw": r.json()})
                print(f"[ipo] {name}: ok")
            else:
                print(f"[ipo] {name}: HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            print(f"[ipo] {name}: unreachable ({str(e)[:60]})")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "ipo_raw.json"), "w") as f:
        json.dump({"as_of": dt.date.today().isoformat(), "sources": found}, f)
    if not found:
        print("[ipo] no direct feed — Claude will source the calendar by "
              "web search (this is the normal path)")


# ------------------------------------------------------------------ check
def check() -> None:
    capital = portfolio_value()
    cap_pct = IPO_CFG.get("max_position_pct", 25)
    print("=" * 62)
    print(f"IPO AFFORDABILITY — your capital ₹{capital:,.0f}")
    print("=" * 62)
    print(f"Concentration cap {cap_pct}% -> largest lot you can take: "
          f"₹{capital * cap_pct / 100:,.0f}")
    print("\nTypical lot costs in the Indian market:")
    for label, lot in (("Mainboard (small)", 13000),
                       ("Mainboard (typical)", 15000),
                       ("Mainboard (large)", 16000),
                       ("SME (minimum)", 120000)):
        pct = lot / capital * 100
        print(f"  {label:<22} ₹{lot:>7,}  = {pct:>6.1f}% of your book  "
              f"{'✅' if pct <= cap_pct else '❌ breaches cap'}")
    print("\nNote: ASBA blocks the full amount in your bank for ~5-7 days.")
    print("=" * 62)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "enrich"
    {"enrich": enrich, "calendar": calendar, "check": check}[cmd]()
