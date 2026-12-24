#!/usr/bin/env python3
"""
International diversification — route comparison and premium safety check.

The question "what is the cheapest, safest way for an Indian retail investor
to buy global equity" has a different answer at Rs 5,000 than at Rs 5,00,000,
because some routes carry FLAT costs and others carry a hidden one: the
premium that India-listed international ETFs trade at when SEBI's overseas
investment cap is full.

  intl.py routes [amount]   all-in cost of every route for that amount
  intl.py premium           live premium check on India-listed global ETFs
  intl.py analyse           full picture -> out/intl.json for the report

THE PREMIUM TRAP (why this module exists)
  SEBI caps the mutual fund industry at $7bn of overseas investment and $1bn
  for overseas ETFs. Both have been full since 2022, so AMCs cannot create
  new ETF units to meet demand. The ETF price then detaches from the value of
  what it owns. Buy at a 20% premium and you lose 20% when it normalises,
  even if Nasdaq rises. A fund of funds bought at NAV cannot do this.
"""
import datetime as dt
import difflib
import json
import os
import re
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

CFG = load_config()
C = CFG["costs"]
ICFG = CFG.get("intl", {})

USDINR = 89.0   # approximate; only caps the brokerage figure
HEADERS = {"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                         "AppleWebKit/537.36 Chrome/124.0 Safari/537.36")}
AMFI_NAV = "https://www.amfiindia.com/spages/NAVAll.txt"


# ------------------------------------------------------------ route costs
def route_costs(amount: float) -> list:
    """All-in first-year cost of each route, in rupees and percent.

    Flat costs are what decide this at small sizes: a Rs 1,000 wire fee is
    0.2% on Rs 5 lakh but 20% on Rs 5,000.
    """
    r = ICFG.get("rates", {})
    out = []

    # --- A: India-listed international ETF (premium risk is the headline) --
    ic = C["india"]
    brok = max(min(amount * ic["brokerage_pct"] / 100,
                   ic["brokerage_cap_inr"]), ic["brokerage_min_inr"])
    exch = amount * ic["exchange_txn_pct"] / 100
    gst = (brok + exch) * ic["gst_pct"] / 100
    etf_txn = brok + exch + gst
    etf_ter = amount * r.get("etf_expense_ratio_pct", 0.6) / 100
    prem = r.get("observed_etf_premium_pct", 18.0)
    out.append({
        "route": "India-listed global ETF",
        "example": "MON100, MAFANG (bought on Groww like a stock)",
        "txn_cost_inr": round(etf_txn),
        "annual_cost_inr": round(etf_ter),
        "premium_risk_inr": round(amount * prem / 100),
        "total_first_year_inr": round(etf_txn + etf_ter + amount * prem / 100),
        "lrs_needed": False, "tcs": False, "schedule_fa": False,
        "min_investment_inr": 1,
        "tax": "12.5% LTCG after 24 months; slab if sold sooner",
        "warning": (f"Trades at a premium to NAV ({prem}% typical while the "
                    f"SEBI cap is full). That premium is a potential loss, "
                    f"not a cost — it can vanish overnight."),
    })

    # --- B: International fund of funds / index fund, bought at NAV --------
    fof_ter = amount * r.get("fof_expense_ratio_pct", 1.0) / 100
    out.append({
        "route": "International FoF / index fund (direct plan)",
        "example": "Edelweiss US Tech FoF, Franklin US Opportunities FoF",
        "txn_cost_inr": 0,
        "annual_cost_inr": round(fof_ter),
        "premium_risk_inr": 0,
        "total_first_year_inr": round(fof_ter),
        "lrs_needed": False, "tcs": False, "schedule_fa": False,
        "min_investment_inr": r.get("fof_min_sip_inr", 100),
        "tax": "12.5% LTCG after 24 months; slab if sold sooner",
        "warning": ("Units are created at NAV, so there is no premium to "
                    "lose. Catch: SEBI's cap means subscriptions open and "
                    "close without notice — verify the fund is accepting "
                    "money before you plan around it."),
    })

    # --- C: Direct US stocks/ETFs under LRS, through YOUR broker ----------
    b = ICFG.get("broker", {})
    bname = b.get("name", "your LRS broker")
    fx = amount * b.get("fx_markup_pct", r.get("fx_markup_pct", 1.0)) / 100
    wire = b.get("wire_fee_inr", r.get("swift_fee_inr", 1000))
    brok = amount * b.get("brokerage_pct", 0) / 100
    cap_inr = b.get("brokerage_cap_usd", 35) * USDINR
    brok = min(brok, cap_inr)
    tcs_rate = r.get("tcs_pct", 2.0)
    tcs_threshold = r.get("tcs_threshold_inr", 1000000)
    tcs = amount * tcs_rate / 100 if amount > tcs_threshold else 0
    us_ter = amount * r.get("us_etf_expense_ratio_pct", 0.05) / 100
    frac = b.get("fractional_shares", False)
    us_min = b.get("min_investment_inr", r.get("lrs_sensible_min_inr", 50000))
    warn = (f"FX markup is the real cost here \u2014 "
            f"{b.get('fx_markup_pct', 1.0)}% each way, so a round trip costs "
            f"about {b.get('fx_markup_pct', 1.0) * 2:.1f}% before anything "
            f"else. Requires Schedule FA disclosure in your ITR every year, "
            f"and US estate tax applies above $60,000 of US-situated assets.")
    if frac:
        warn += (" Fractional shares mean any rupee amount works, so the "
                 "old minimum no longer applies.")
    if b.get("brokerage_pct", 0) > 0:
        warn += (f" Brokerage of {b['brokerage_pct']}% per order is "
                 f"disputed between sources \u2014 verify it in the app.")
    out.append({
        "route": f"Direct US stocks/ETFs ({bname}, LRS)",
        "example": "VOO, QQQ, individual US names \u2014 fractional from ~$1"
                   if frac else "VOO, QQQ via your LRS broker",
        "txn_cost_inr": round(fx + wire + brok + tcs),
        "annual_cost_inr": round(us_ter),
        "premium_risk_inr": 0,
        "total_first_year_inr": round(fx + wire + brok + tcs + us_ter),
        "lrs_needed": True, "tcs": tcs > 0, "schedule_fa": True,
        "min_investment_inr": us_min,
        "tax": ("12.5% LTCG after 24 months; slab if sooner. US dividends "
                "withheld at 25%, creditable under DTAA"),
        "warning": warn,
    })

    # --- D: GIFT City IFSC funds ------------------------------------------
    gift_min = r.get("gift_min_inr", 430000)
    out.append({
        "route": "GIFT City (IFSC) outbound fund",
        "example": "PPFAS GIFT City index FoF ($5,000 minimum)",
        "txn_cost_inr": 0,
        "annual_cost_inr": round(amount * r.get("gift_expense_pct", 0.5) / 100),
        "premium_risk_inr": 0,
        "total_first_year_inr": round(
            amount * r.get("gift_expense_pct", 0.5) / 100),
        "lrs_needed": True, "tcs": False, "schedule_fa": True,
        "min_investment_inr": gift_min,
        "tax": "12.5% LTCG after 24 months; slab if sooner",
        "warning": (f"Minimum is about Rs {gift_min:,.0f} (USD 5,000), so it "
                    f"is simply unavailable below that."),
    })

    for o in out:
        o["affordable"] = amount >= o["min_investment_inr"]
        o["total_first_year_pct"] = round(
            100 * o["total_first_year_inr"] / amount, 2) if amount else 0
        # One-off costs are paid once; expense ratios are paid every year.
        # Comparing only year one flatters whichever route front-loads least.
        o["cost_by_year_pct"] = {
            y: round(100 * (o["txn_cost_inr"] + o["premium_risk_inr"]
                            + o["annual_cost_inr"] * y) / amount, 2)
            for y in (1, 3, 5, 10)
        } if amount else {}
    return out


def crossover_year(a: dict, b: dict, amount: float) -> int | None:
    """First holding year at which route `a` becomes cheaper than `b`."""
    for y in range(1, 31):
        ca = a["txn_cost_inr"] + a["premium_risk_inr"] + a["annual_cost_inr"] * y
        cb = b["txn_cost_inr"] + b["premium_risk_inr"] + b["annual_cost_inr"] * y
        if ca < cb:
            return y
    return None


# --------------------------------------------------------- premium check
def _norm(name: str) -> str:
    """Case-fold and drop everything but letters and digits, so 'S&P 500' and
    'S&P500', or 'FANG+ ETF' and 'FANG + ETF', compare equal."""
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def parse_amfi(text: str) -> dict:
    """NAVAll.txt -> {scheme name (lowercase): NAV}.

    Root cause of the all-UNKNOWN premiums: AMFI's file has EIGHT columns
    (code;ISIN;ISIN;name;plan;option;NAV;date) but this read the NAV from
    column 4, which is the plan field and is empty for ETFs. Every float()
    failed, zero NAVs loaded, and every ETF showed UNKNOWN while the fetch
    itself was healthy (HTTP 200, 1.5 MB). NAV is the second-to-last field,
    whatever columns are added in between.
    """
    navs = {}
    for line in text.splitlines():
        parts = line.split(";")
        if len(parts) < 6:
            continue
        name, nav = parts[3].strip(), parts[-2].strip()
        try:
            navs[name.lower()] = float(nav)
        except ValueError:
            continue
    return navs


def fetch_amfi_navs() -> tuple:
    """AMFI publishes every scheme's NAV daily as plain text. Free, official,
    and the only reliable way to know what an ETF unit is actually worth.

    Returns (navs, status). status is "amfi" or "fetch_failed", so a dead
    network is never confused with a name that failed to match.
    """
    last = ""
    for attempt in range(1, 4):
        try:
            r = requests.get(AMFI_NAV, headers=HEADERS, timeout=40)
            r.raise_for_status()
            navs = parse_amfi(r.text)
            if navs:
                print(f"[intl] AMFI: {len(navs)} scheme NAVs loaded")
                return navs, "amfi"
            last = "fetched but no NAV rows parsed (format changed?)"
        except Exception as e:  # noqa: BLE001
            last = str(e)[:80]
        print(f"[intl] AMFI NAV fetch attempt {attempt}/3 failed: {last}")
        time.sleep(2 * attempt)
    return {}, "fetch_failed"


def match_nav(nav_name: str, navs: dict) -> tuple:
    """(nav, near_misses). Exact on the normalised name first, then the
    SHORTEST containing name. Shortest matters: 'mirae asset s&p 500 top 50
    etf' is also a prefix of its '... etf fund of fund' sibling, which has a
    different NAV and would silently report the wrong premium."""
    key = _norm(nav_name)
    if not key:
        return None, []
    by_norm = {}
    for k, v in navs.items():
        by_norm.setdefault(_norm(k), (k, v))
    if key in by_norm:
        return by_norm[key][1], []
    hits = sorted((n for n in by_norm if key in n), key=len)
    if hits:
        return by_norm[hits[0]][1], []
    near = difflib.get_close_matches(key, list(by_norm), n=2, cutoff=0.6)
    return None, [by_norm[n][0] for n in near]


def check_premiums() -> list:
    """Compare each watched ETF's market price with its NAV.

    premium% = (market price - NAV) / NAV. Anything above ~2% means you are
    paying more than the underlying holdings are worth.
    """
    watch = ICFG.get("etf_watchlist", [])
    if not watch:
        return []
    navs, nav_status = fetch_amfi_navs()
    results = []
    # one batched read through the shared price store (task 12), not one
    # download per ETF
    try:
        import prices
        last = prices.last_close([w.get("ticker") for w in watch])
    except Exception as e:  # noqa: BLE001
        print(f"[intl] cannot price ETFs: {e}")
        last = {}

    for item in watch:
        ticker, nav_key = item.get("ticker"), item.get("nav_name", "").lower()
        row = {"ticker": ticker, "name": item.get("name", ticker)}
        px = last.get(ticker)
        row["market_price"] = round(px, 2) if px is not None else None

        nav, near = (match_nav(nav_key, navs) if nav_key else (None, []))
        row["nav"] = round(nav, 2) if nav else None
        row["nav_source"] = ("amfi" if nav else
                             "fetch_failed" if nav_status == "fetch_failed"
                             else "name_unmatched")
        if row["nav_source"] == "name_unmatched":
            print(f"[intl] {ticker}: no NAV match for '{nav_key}'; "
                  f"closest: {near or 'none'} (fix nav_name in config.yaml)")

        if row["market_price"] and row["nav"]:
            prem = (row["market_price"] / row["nav"] - 1) * 100
            row["premium_pct"] = round(prem, 2)
            cap = ICFG.get("max_acceptable_premium_pct", 2.0)
            row["verdict"] = (
                "SAFE — near NAV" if prem <= cap else
                "CAUTION — paying above asset value" if prem <= 10 else
                "AVOID — large premium, this is a potential loss")
            row["loss_if_premium_closes_pct"] = round(
                -(prem / (100 + prem)) * 100, 2)
        else:
            row["premium_pct"] = None
            why = ("AMFI fetch failed" if row["nav_source"] == "fetch_failed"
                   else "NAV unmatched" if row["nav_source"] == "name_unmatched"
                   else "no market price")
            row["verdict"] = f"UNKNOWN — {why}; check manually"
        results.append(row)
    return results


# ---------------------------------------------------------------- analyse
def capital() -> float:
    """Planning capital from plan.effective_capital (the one shared number);
    assumed_capital_inr is only the fallback when nothing can be computed."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "plan", os.path.join(ROOT, "scripts", "plan.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return float(mod.effective_capital(
            ICFG.get("assumed_capital_inr", 25000))["capital_inr"])
    except Exception:  # noqa: BLE001
        return float(ICFG.get("assumed_capital_inr", 25000))


def analyse() -> None:
    cap = capital()
    planned = ICFG.get("planned_allocation_pct", 15)
    amount = max(round(cap * planned / 100), ICFG.get("min_test_amount", 2000))
    routes = route_costs(amount)
    affordable = [r for r in routes if r["affordable"]]
    best = min(affordable, key=lambda r: r["total_first_year_inr"]) \
        if affordable else None
    premiums = check_premiums()

    direct = next((r for r in routes if r["route"].startswith("Direct US")),
                  None)
    fof = next((r for r in routes
                if r["route"].startswith("International FoF")), None)
    cross = (crossover_year(direct, fof, amount)
             if direct and fof and direct["affordable"] else None)

    result = {
        "as_of": dt.date.today().isoformat(),
        "direct_beats_fof_from_year": cross,
        "your_capital_inr": round(cap),
        "planned_allocation_pct": planned,
        "amount_modelled_inr": amount,
        "routes": routes,
        "recommended_route": best["route"] if best else None,
        "etf_premiums": premiums,
        "premium_blocked": [p["ticker"] for p in premiums
                            if (p.get("premium_pct") or 0) >
                            ICFG.get("max_acceptable_premium_pct", 2.0)],
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "intl.json"), "w") as f:
        json.dump(result, f, indent=1)
    print(f"[intl] modelled Rs {amount:,} ({planned}% of Rs {cap:,.0f}) | "
          f"best route: {best['route'] if best else 'none affordable'}")
    for p in premiums:
        print(f"[intl] {p['ticker']}: premium "
              f"{p.get('premium_pct', 'n/a')}% — {p['verdict']}")


def ranked_routes(amount: float) -> list:
    """Affordable routes first, cheapest first: the CLI and the GUI order."""
    return sorted(route_costs(amount), key=lambda x: (
        not x["affordable"], x["total_first_year_inr"]))


def print_routes(amount: float) -> None:
    rows = ranked_routes(amount)
    print("=" * 76)
    print(f"GLOBAL EXPOSURE — all-in first-year cost of Rs {amount:,.0f}")
    print("=" * 76)
    for r in rows:
        tag = "" if r["affordable"] else "  ❌ BELOW MINIMUM"
        print(f"\n{r['route']}{tag}")
        print(f"  {r['example']}")
        print(f"  one-off Rs {r['txn_cost_inr']:,} | yearly Rs "
              f"{r['annual_cost_inr']:,}"
              + (f" | premium risk Rs {r['premium_risk_inr']:,}"
                 if r["premium_risk_inr"] else ""))
        print(f"  TOTAL first year: Rs {r['total_first_year_inr']:,} "
              f"({r['total_first_year_pct']}%)")
        cby = r.get("cost_by_year_pct") or {}
        if cby:
            print("  Cumulative cost if held: " + " · ".join(
                f"{y}y {v}%" for y, v in cby.items()))
        extras = []
        if r["lrs_needed"]:
            extras.append("needs LRS")
        if r["schedule_fa"]:
            extras.append("Schedule FA filing every year")
        if extras:
            print(f"  Compliance: {', '.join(extras)}")
        print(f"  Tax: {r['tax']}")
        print(f"  ⚠️  {r['warning']}")
    print("=" * 76)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "analyse"
    if cmd == "routes":
        print_routes(float(sys.argv[2]) if len(sys.argv) > 2 else capital())
    elif cmd == "premium":
        for p in check_premiums():
            print(f"{p['ticker']:<14} price {p.get('market_price')} vs NAV "
                  f"{p.get('nav')} -> premium {p.get('premium_pct')}% "
                  f"| {p['verdict']}")
    else:
        analyse()
