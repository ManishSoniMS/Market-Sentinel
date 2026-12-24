#!/usr/bin/env python3
"""
Value screen — a good business bought below what it is normally worth.

Division of labour, same as everywhere else here:
  * Python screens the universe, computes the fair-value range, the
    after-tax upside, the staged-buying plan and the metals rebalance.
  * The analyst judges what no API can: why it is cheap, whether that reason
    is temporary (value) or permanent (trap), moat, management, and the
    checkable sentence that would make the thesis wrong.

Value ideas have no swing stop. They are held 1-3 years and exited when the
reason for owning them breaks. The BEARISH regime does not block them:
buying when others are fearful is the point, and staged entries plus the
per-name cap do the risk control.

  value.py             screen -> out/value.json
  value.py show        print the candidates

Inputs: dossiers from lifecycle.py (the Sunday run builds the whole India
universe with a 7-day cache; daily runs add holdings, the shortlist and fresh
reporters). Nothing here fetches from the network.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import statistics
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

CFG = load_config()
VCFG = CFG.get("value", {})

# Ordered: the first failing rule is the one named. Test 8 pins every one.
RULES = ["no_dossier", "durability", "roe", "debt_equity", "cash_flow",
         "loss_making", "profit_jump", "own_pe_implausible",
         "pe_history_stale", "valuation_history", "discount", "no_eps", "upside"]

RULE_LABELS = {
    "no_dossier": "no dossier",
    "durability": "durability below the minimum",
    "roe": "return on equity too low",
    "debt_equity": "too much debt",
    "cash_flow": "operating cash flow not positive in each of the last 3 years",
    "loss_making": "loss-making",
    "profit_jump": "latest profit jump looks one-off",
    "own_pe_implausible": "own-history P/E implausible (bad data)",
    "pe_history_stale": "own-history P/E not yet rebuilt without depressed "
                        "years (next Sunday universe build)",
    "valuation_history": "not cheap or in line with its own history",
    "discount": "neither far below its 52-week high nor a low PEG",
    "no_eps": "no earnings per share, or too few normal years for an "
              "own-history P/E",
    "upside": "after-tax upside below the minimum",
}


# ---------------------------------------------------------------- helpers
def is_lender(d: dict) -> bool:
    """Banks and NBFCs: leverage is the business, so the debt/equity test
    does not apply to them."""
    ind = str(d.get("industry") or "").lower()
    sec = str(d.get("sector") or "").lower()
    if "bank" in ind or "credit services" in ind or "mortgage" in ind:
        return True
    return sec.startswith("financial") and any(
        w in ind for w in ("nbfc", "lending", "consumer finance",
                           "finance"))


def sector_pe_medians(dossiers: dict, min_names: int = 3) -> dict:
    buckets: dict = {}
    for d in dossiers.values():
        pe = (d.get("present") or {}).get("pe")
        s = d.get("sector")
        if s and pe and 0 < pe < 200:
            buckets.setdefault(s, []).append(pe)
    return {s: round(statistics.median(v), 1) for s, v in buckets.items()
            if len(v) >= min_names}


# Must match lifecycle.PE_METHOD. A dossier without it was cached before
# depressed years were cleaned out of the own-history P/E (task 14).
PE_METHOD = "clean-v1"
PE_METHOD_SINCE = "2026-12-11"      # the date the corrected method shipped


def is_cyclical(d: dict, vcfg: dict | None = None) -> bool:
    """Earnings that follow a commodity price: trailing EPS near a cycle
    peak times a multiple says nothing about what the business normally
    earns (NATIONALUM.NS follows aluminium)."""
    v = VCFG if vcfg is None else vcfg
    sec = str(d.get("sector") or "").lower()
    ind = str(d.get("industry") or "").lower()
    if sec in {str(x).lower() for x in v.get(
            "cyclical_sectors", ["Basic Materials", "Energy"])}:
        return True
    return any(str(w).lower() in ind for w in v.get(
        "cyclical_industry_words",
        ["metal", "mining", "aluminum", "steel", "copper", "coal"]))


def fair_value(d: dict, sector_pe: float | None, price: float | None,
               ltcg_pct: float, vcfg: dict | None = None) -> dict | None:
    """Fair-value range: EPS x own 5-year median P/E (low) and x the sector
    median P/E (high). When the sector median is missing the range
    collapses to the own-history figure and says so. Upside is measured from
    the current price to the midpoint, then taxed at the long-term rate.

    EPS is the trailing figure, except for cyclicals, which use the average
    EPS of the years on file. None when the own-history P/E was built
    before depressed years were excluded: an old median is not trusted."""
    p = d.get("present") or {}
    own = p.get("pe_own_median_5y")
    if p.get("pe_method") != PE_METHOD:
        return None
    cyc = is_cyclical(d, vcfg)
    eps = p.get("eps_normalised") if cyc else p.get("eps_ttm")
    if not eps or eps <= 0 or not own or own <= 0 or not price:
        return None
    a = eps * own
    b = eps * sector_pe if sector_pe and sector_pe > 0 else a
    low, high = min(a, b), max(a, b)
    mid = (low + high) / 2
    up = (mid / price - 1) * 100
    return {"low": round(low, 2), "high": round(high, 2),
            "mid": round(mid, 2), "eps_ttm": p.get("eps_ttm"),
            "eps_used": eps,
            "eps_basis": "normalised" if cyc else "trailing",
            "cyclical": cyc,
            "own_median_pe": own, "sector_pe": sector_pe,
            "sector_missing": not (sector_pe and sector_pe > 0),
            "upside_pct": round(up, 1),
            # long-term capital gains tax on the gain; only a gain is taxed
            "after_tax_upside_pct": round(up * (1 - ltcg_pct / 100), 1)
            if up > 0 else round(up, 1)}


def screen_one(d: dict | None, sector_pe: float | None = None,
               vcfg: dict | None = None, ltcg_pct: float = 13.0) -> dict:
    """{"passed", "failed": [rule ids], "metrics", "fair_value"} for one
    dossier. Every rule is evaluated so the analyst and the tests see ALL of
    them, not just the first."""
    v = VCFG if vcfg is None else vcfg
    if not d:
        return {"passed": False, "failed": ["no_dossier"], "metrics": {},
                "fair_value": None}
    p, past = d.get("present") or {}, d.get("past") or {}
    price = d.get("price")
    failed = []
    score = (d.get("durability") or {}).get("score")
    if score is None or score < v.get("min_durability", 65):
        failed.append("durability")
    roe = p.get("roe_pct")
    if roe is None or roe < v.get("min_roe_pct", 15):
        failed.append("roe")
    if not is_lender(d):
        de = p.get("debt_to_equity")
        if de is None or de > v.get("max_de", 0.7):
            failed.append("debt_equity")
    ocf = [x for x in (past.get("op_cash_flow") or []) if x is not None]
    if len(ocf) >= 3 and any(x <= 0 for x in ocf[-3:]):
        failed.append("cash_flow")
    ni = [x for x in (past.get("net_income") or []) if x is not None]
    pe = p.get("pe")
    if (ni and ni[-1] <= 0) or (pe is not None and pe <= 0):
        failed.append("loss_making")
    if past.get("profit_jump_warning"):
        failed.append("profit_jump")
    # A corrupt own-history P/E (INFY: dollar earnings against a rupee
    # price gave 1714.5) both reads as "cheap vs own history" and makes the
    # fair value absurd. Fail closed on it, whatever the dossier's age.
    own = p.get("pe_own_median_5y")
    implausible = own is not None and own > float(
        v.get("max_own_median_pe", 200))
    if implausible:
        failed.append("own_pe_implausible")
    # A dossier cached before task 14 still has depressed years in its
    # median (LUPIN +125%): no fair value from it until it is rebuilt.
    stale = not implausible and p.get("pe_method") != PE_METHOD
    if stale:
        failed.append("pe_history_stale")
    if implausible or stale or p.get("vs_own_history") not in (
            "cheap vs own history", "in line with own history"):
        failed.append("valuation_history")
    off = p.get("pct_from_52w_high")
    peg = p.get("peg")
    deep = off is not None and off <= -float(v.get("min_below_52w_high_pct", 15))
    low_peg = peg is not None and 0 < peg < float(v.get("max_peg", 1.2))
    if not (deep or low_peg):
        failed.append("discount")
    fv = None if implausible else fair_value(d, sector_pe, price,
                                             ltcg_pct, v)
    if fv is None and not (implausible or stale):
        failed.append("no_eps")
    elif fv is not None and fv["after_tax_upside_pct"] < float(
            v.get("min_upside_pct", 20)):
        failed.append("upside")
    return {"passed": not failed, "failed": failed, "fair_value": fv,
            "metrics": {"durability": score, "roe_pct": roe,
                        "debt_to_equity": p.get("debt_to_equity"),
                        "lender": is_lender(d), "pe": pe,
                        "vs_own_history": p.get("vs_own_history"),
                        "pct_from_52w_high": off, "peg": peg}}


def method_alerts(pubs: list, dossiers: dict, ltcg_pct: float, today: str,
                  vcfg: dict | None = None, window_days: int = 14) -> list:
    """Weekly lines for value names already in the book that the corrected
    fair-value method no longer passes. `pubs` = [{ticker, ref_price,
    fair_mid}], one per name (its first tranche). Shown only in the weeks
    right after the correction; existing tranches stay tracked either way."""
    v = VCFG if vcfg is None else vcfg
    since = dt.date.fromisoformat(PE_METHOD_SINCE)
    if not (since <= dt.date.fromisoformat(today)
            <= since + dt.timedelta(days=window_days)):
        return []
    sect = sector_pe_medians(dossiers)
    up_max = float(v.get("max_plausible_upside_pct", 60))
    out = []
    for p in pubs:
        tk = p.get("ticker")
        d = dossiers.get(tk)
        r = screen_one(d, sect.get((d or {}).get("sector")), v, ltcg_pct)
        fv = r.get("fair_value")
        now = fv["after_tax_upside_pct"] if fv else None
        if r["passed"] and now is not None and now <= up_max:
            continue
        was = None
        if p.get("ref_price") and p.get("fair_mid"):
            up = (p["fair_mid"] / p["ref_price"] - 1) * 100
            was = up * (1 - ltcg_pct / 100) if up > 0 else up
        was_t = f"{was:+.0f}%" if was is not None else "n/a"
        now_t = f"{now:+.0f}%" if now is not None else "no fair value"
        out.append({"ticker": tk, "was_pct": None if was is None
                    else round(was, 1), "now_pct": now,
                    "failed": r["failed"],
                    "line": (f"Fair-value method corrected on "
                             f"{PE_METHOD_SINCE}: {tk} no longer meets the "
                             f"value test (was {was_t}, now {now_t}). Review "
                             f"before adding tranches.")})
    return out


def margin_of_safety_pct(price, fair_mid) -> float | None:
    """How far the price sits below the fair-value midpoint, as a share of
    that midpoint. Negative when the price is above it."""
    if not price or not fair_mid or fair_mid <= 0:
        return None
    return round((1 - price / fair_mid) * 100, 1)


def tranche_state(rows: list, plan: dict | None) -> dict:
    """Tranches bought against planned, and what triggers the next one.
    rows: value_tranches rows of ONE name; plan: the screen's plan, used when
    nothing has been published yet."""
    live = sorted((r for r in rows if r.get("status") != "CANCELLED"),
                  key=lambda r: (r.get("pub_date") or "",
                                 r.get("tranche_no") or 0))
    if live:
        waiting = next((r for r in live if r.get("status") == "PENDING"), None)
        return {"bought": sum(1 for r in live if r.get("status") == "FILLED"),
                "planned": len(live),
                "next": None if waiting is None else {
                    "level": waiting.get("level_price"),
                    "deadline": waiting.get("deadline"),
                    "amount_inr": waiting.get("planned_inr")}}
    steps = (plan or {}).get("tranches") or []
    return {"bought": 0, "planned": len(steps),
            "next": None if not steps else {
                "level": steps[0].get("level"), "deadline": None,
                "amount_inr": steps[0].get("amount_inr")}}


# ----------------------------------------------------------- staged buying
def build_plan(price: float, planned_inr: float, vcfg: dict | None = None,
               min_ticket: float = 0.0) -> dict:
    """The staged buy: how many rupees at which price, or after N days.

    Amounts follow `tranches`; a tranche below the ticket floor is merged
    into the previous one (an order of Rs 900 costs ~1.5% round trip). The
    last tranche takes the rounding remainder, so the parts always sum to
    exactly the planned amount."""
    v = VCFG if vcfg is None else vcfg
    weights = list(v.get("tranches", [0.4, 0.3, 0.3]))
    drops = list(v.get("tranche_drops_pct", [0, 5, 10]))
    drops = (drops + [drops[-1]] * len(weights))[:len(weights)]
    tot_w = sum(weights) or 1.0
    planned = round(planned_inr)
    amts = [round(planned * w / tot_w) for w in weights]
    amts[-1] = planned - sum(amts[:-1])
    parts = list(zip(amts, drops))
    while len(parts) > 1 and any(a < min_ticket for a, _ in parts):
        k = min(range(1, len(parts)), key=lambda j: parts[j][0])
        # fold the smallest later tranche into the one before it
        parts[k - 1] = (parts[k - 1][0] + parts[k][0], parts[k - 1][1])
        parts.pop(k)
    tr = []
    for n, (a, drop) in enumerate(parts, 1):
        tr.append({"n": n, "amount_inr": int(a), "drop_pct": drop,
                   "level": round(price * (1 - drop / 100), 2)})
    return {"planned_inr": planned, "tranches": tr,
            "tranche_days": int(v.get("tranche_days", 30))}


# --------------------------------------------------------- metals rebalance
def metal_of(ticker: str) -> str | None:
    t = (ticker or "").upper()
    if "SILV" in t:
        return "silver"
    if "GOLD" in t:
        return "gold"
    return None


def rebalance_lines(positions: list, capital_inr: float, target: dict,
                    band_pct: float) -> list:
    """A line per metal whose share of planning capital sits more than
    `band_pct` points from its target. Gold and silver have no earnings, so
    there is no fair value to invent; the only honest instrument is a target
    weight. Rupees are Python's. Shows nothing inside the band."""
    if not capital_inr:
        return []
    held = {"gold": 0.0, "silver": 0.0}
    for p in positions or []:
        m = metal_of(p.get("ticker"))
        if m:
            # capital is in rupees; a US holding's market_value is not
            held[m] += float(p.get("value_inr", p.get("market_value")
                                   or p.get("invested")) or 0)
    out = []
    for metal, tgt in (target or {}).items():
        cur = 100 * held.get(metal, 0.0) / capital_inr
        drift = cur - float(tgt)
        if abs(drift) <= band_pct:
            continue
        rupees = round(abs(drift) / 100 * capital_inr)
        out.append({
            "metal": metal, "current_pct": round(cur, 1),
            "target_pct": float(tgt), "drift_pts": round(drift, 1),
            "action": "reduce" if drift > 0 else "add", "amount_inr": rupees,
            "line": (f"{metal.capitalize()} is {cur:.1f}% of your capital "
                     f"vs a {float(tgt):g}% target: "
                     f"{'reduce' if drift > 0 else 'add'} about "
                     f"₹{rupees:,}.")})
    return out


# ------------------------------------------------------------------- run
def _load(path: str):
    try:
        with open(os.path.join(OUT, path)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def load_dossiers() -> dict:
    """Whole-universe dossiers from the Sunday build, overridden by today's
    fresher ones (holdings, shortlist, fresh reporters) from lifecycle.json."""
    out = dict(_load("lifecycle_universe.json") or {})
    out.update(((_load("lifecycle.json") or {}).get("assets")) or {})
    return out


def run() -> dict:
    if not VCFG.get("enabled", True):
        print("[value] disabled in config")
        return {}
    ltcg = float(CFG["costs"]["tax"]["ltcg_equity_pct"])
    dossiers = load_dossiers()
    if not VCFG.get("include_us", False):
        dossiers = {k: v for k, v in dossiers.items()
                    if (v.get("ticker") or k).endswith((".NS", ".BO"))}
    sect = sector_pe_medians(dossiers)
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "plan", os.path.join(ROOT, "scripts", "plan.py"))
        plan = ilu.module_from_spec(spec)
        spec.loader.exec_module(plan)
        cap = plan.effective_capital()
    except Exception:  # noqa: BLE001
        cap = {"capital_inr": 0}
    capital = float(cap.get("capital_inr") or 0)
    planned = capital * float(VCFG.get("max_per_name_pct", 15)) / 100
    floor = float(CFG.get("min_ticket_inr", 3000))

    cands, fails = [], {}
    for tk, d in dossiers.items():
        r = screen_one(d, sect.get(d.get("sector")), VCFG, ltcg)
        for rule in r["failed"]:
            fails[rule] = fails.get(rule, 0) + 1
        if not r["passed"]:
            continue
        fv, price = r["fair_value"], d.get("price")
        cands.append({
            "ticker": tk, "name": d.get("name"), "sector": d.get("sector"),
            "price": price, "durability": r["metrics"]["durability"],
            "fair_value": fv, "metrics": r["metrics"],
            "flags": d.get("flags") or [],
            "plan": build_plan(price, planned, VCFG, floor) if capital else None,
        })
    cands.sort(key=lambda c: c["fair_value"]["after_tax_upside_pct"],
               reverse=True)

    positions = (_load("portfolio.json") or {}).get("positions") or []
    doc = {
        "as_of": dt.date.today().isoformat(),
        "coverage": {"dossiers_screened": len(dossiers),
                     "universe_file_present":
                     os.path.exists(os.path.join(OUT,
                                                 "lifecycle_universe.json")),
                     "passed": len(cands), "failed_by_rule": fails},
        "capital_inr": round(capital),
        "planned_per_name_inr": round(planned),
        "candidates": cands[:15],
        "rebalance": rebalance_lines(
            positions, capital, VCFG.get("target_alloc") or {},
            float(VCFG.get("rebalance_band_pct", 5))),
        "index_alternative": {
            "name": "NIFTY 50 index fund",
            "expense_ratio_pct": VCFG.get("index_fund_expense_pct"),
            "note": "single stocks add company risk; an index fund bought "
                    "in the same tranches is the lowest-risk way to own a "
                    "market recovery"},
        "how_to_read": (
            "Every number here is Python's. fair_value is latest EPS x the "
            "name's own 5-year median P/E (low) and x its sector median P/E "
            "(high); upside is to the midpoint, taxed at the long-term rate. "
            "Years with depressed EPS are left out of the own median; "
            "cyclicals (fair_value.cyclical) use average EPS, not the "
            "latest. Above the plausible-upside cap an idea goes to YOUR "
            "CALL, not the value book. "
            "You judge why it is cheap, whether that is a trap, moat, "
            "management and the thesis-break condition. You may adjust the "
            "range only with a stated reason; Python keeps the original."),
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "value.json"), "w") as f:
        json.dump(doc, f, indent=1, default=str)
    cov = "whole universe" if doc["coverage"]["universe_file_present"] \
        else "today's dossiers only (no Sunday universe build yet)"
    print(f"[value] {len(dossiers)} dossiers ({cov}) -> {len(cands)} pass; "
          f"{len(doc['rebalance'])} rebalance line(s)")
    return doc


def show() -> None:
    d = _load("value.json")
    if not d:
        print("no out/value.json — run: python3 scripts/value.py")
        return
    print(f"{d['coverage']['passed']} of {d['coverage']['dossiers_screened']}"
          f" dossiers pass. Failed by rule: {d['coverage']['failed_by_rule']}")
    for c in d["candidates"]:
        fv = c["fair_value"]
        print(f"  {c['ticker']:<14} dur {c['durability']:>3}  "
              f"₹{c['price']:,.0f} -> fair ₹{fv['low']:,.0f}-"
              f"{fv['high']:,.0f}  after-tax {fv['after_tax_upside_pct']:+.0f}%")
    for r in d["rebalance"]:
        print("  " + r["line"])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "show":
        show()
    else:
        run()
        show()
