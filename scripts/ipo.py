#!/usr/bin/env python3
"""
IPO analysis — the deterministic half.

Claude researches each live IPO (financials, prospectus, peers, GMP) and
writes out/ipo_analysis.json. This script then does the arithmetic that must
NOT be left to a language model:

  * lot cost vs YOUR IPO budget (or, in percent mode, your portfolio) ->
    is this even sizeable for you?
  * ASBA funds blocked, and for how long
  * retail allotment probability from the subscription ratio
  * listing gain AFTER brokerage, STT, DP charges and 20.8% STCG
  * expected value = P(allotment) x net gain, so a 2% chance of a 30% pop
    is shown for what it is
  * sanity checks on every number Claude reports

  ipo.py docs      fetch each live issue's RHP, extract pages, find sections
                   -> out/ipo_docs/<slug>/ (see ipo_doc.py); never blocks
  ipo.py enrich    validate + compute -> out/ipo.json (checks every analyst
                   fact against the offer document first)
  ipo.py calendar  best-effort seed of upcoming IPOs (NSE/BSE often block;
                   failure is fine, Claude's web search is the real source)
  ipo.py check     print the affordability table for your current portfolio

A deliberate design choice: quality analysis NEVER overrides the
affordability gate. An excellent IPO you cannot size is still "not for you".

The gate sizes against a separate rupee budget (ipo.max_application_inr),
because a slice of a ~Rs 24k trading book can never hold a Rs 15k lot. What an
allotment would do to concentration is still printed, but it does not block:
that was the owner's decision, and the listing-day review handles the rest.
"""
import datetime as dt
import importlib.util as ilu
import json
import math
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

CFG = load_config()
C = CFG["costs"]
IPO_CFG = CFG.get("ipo", {})

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


# Open IPO applications live in a small JSON file, not the SQLite ledger:
# they are a budget lock (cash ASBA holds for days), not a position.
APPS_PATH = os.path.join(ROOT, "data", "ipo_applications.json")


def _load_script(name: str):
    spec = ilu.spec_from_file_location(
        name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------- portfolio
def planning_capital() -> float:
    """Your planning capital, from the ONE function every module shares
    (plan.effective_capital). It used to read portfolio value here, so an
    owner with Rs 1.5 lakh available but Rs 24k invested was sized as if he
    had Rs 24k. assumed_capital_inr is only the last-resort fallback."""
    try:
        return float(_load_script("plan").effective_capital(
            IPO_CFG.get("assumed_capital_inr", 25000))["capital_inr"])
    except Exception:  # noqa: BLE001
        return float(IPO_CFG.get("assumed_capital_inr", 25000))


def wallet_inr() -> float | None:
    """INR wallet balance, or None when /deposit has never been used.

    None is not zero: an unset wallet cannot be checked, and pretending it is
    empty would block every IPO while pretending it is full would wave
    through an application the owner cannot fund."""
    try:
        plan = _load_script("plan")
        conn = plan.cash_db()
        n = conn.execute("SELECT COUNT(*) FROM cash_txns WHERE "
                         "currency='INR' AND voided_at IS NULL").fetchone()[0]
        if not n:
            return None
        return float(plan.cash_balance().get("INR", 0.0))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------ open applications
def _read_apps() -> list:
    """Entries with a stable integer id. Entries written before ids existed
    get the next free ones, persisted at once so an id never changes."""
    try:
        with open(APPS_PATH) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(d, list):
        return []
    missing = [a for a in d if not a.get("id")]
    if missing:
        nxt = max([a.get("id", 0) for a in d] + [0])
        for a in missing:
            nxt += 1
            a["id"] = nxt
        _write_apps(d)
    return d


def _write_apps(apps: list) -> None:
    os.makedirs(os.path.dirname(APPS_PATH), exist_ok=True)
    with open(APPS_PATH, "w") as f:
        json.dump(apps, f, indent=1)


def _live(a: dict) -> bool:
    return not a.get("voided_at")


def open_applications(today: dt.date | None = None) -> list:
    """Applications still holding cash. One whose release_by has passed is
    treated as released even if nobody sent /ipo released; a voided one
    (deleted by mistake) never holds anything."""
    iso = (today or dt.date.today()).isoformat()
    return [a for a in _read_apps()
            if _live(a) and a.get("status", "open") == "open"
            and a.get("release_by", "") >= iso]


def record_application(name: str, amount: float,
                       today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    apps = _read_apps()
    release_by = (today + dt.timedelta(
        days=int(IPO_CFG.get("blocked_days", 7)))).isoformat()
    for a in apps:        # re-recording an open one updates it in place
        if (_live(a) and a.get("status", "open") == "open"
                and a.get("name", "").casefold() == name.casefold()):
            a.update({"applied_on": today.isoformat(),
                      "amount_blocked": round(amount, 2),
                      "release_by": release_by})
            _write_apps(apps)
            return a
    entry = {"id": max([a.get("id", 0) for a in apps] + [0]) + 1,
             "name": name, "applied_on": today.isoformat(),
             "amount_blocked": round(amount, 2),
             "release_by": release_by, "status": "open"}
    apps.append(entry)
    _write_apps(apps)
    return entry


def close_application(name: str, status: str = "released") -> dict | None:
    """Mark the open application for `name` as released/allotted."""
    apps = _read_apps()
    hit = None
    for a in apps:
        if (_live(a) and a.get("status", "open") == "open"
                and a.get("name", "").casefold() == name.casefold()):
            a["status"] = status
            hit = a
    if hit:
        _write_apps(apps)
    return hit


def set_application_voided(app_id: int, voided: bool) -> dict | None:
    """Soft delete / restore by id. Nothing is ever removed from the file."""
    apps = _read_apps()
    for a in apps:
        if a.get("id") == app_id:
            if voided:
                a["voided_at"] = dt.datetime.now().isoformat(timespec="seconds")
            else:
                a.pop("voided_at", None)
            _write_apps(apps)
            return a
    return None


def sweep_applications(today: dt.date | None = None) -> list:
    """Persist the auto-release of expired applications, returning the ones
    not yet reported so the next report can say so once."""
    iso = (today or dt.date.today()).isoformat()
    apps = _read_apps()
    changed = False
    for a in apps:
        if (_live(a) and a.get("status", "open") == "open"
                and a.get("release_by", "") < iso):
            a["status"] = "auto_released"
            a["reported"] = False
            changed = True
    if changed:
        _write_apps(apps)
    return [a for a in apps
            if _live(a) and a.get("status") == "auto_released"
            and not a.get("reported")]


def mark_release_notes_reported() -> None:
    apps = _read_apps()
    for a in apps:
        if a.get("status") == "auto_released" and not a.get("reported"):
            a["reported"] = True
    _write_apps(apps)


def trading_days_since(start_iso: str, today: dt.date,
                       holidays: set | None = None) -> int:
    """NSE trading days after `start_iso`, up to and including today."""
    holidays = holidays or set()
    d = dt.date.fromisoformat(start_iso)
    n = 0
    while d < today:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in holidays:
            n += 1
    return n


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


# ---------------------------------------------------------------- assess
def assess(ipo: dict, capital: float, wallet: float | None,
           open_apps: list, problems: list | None = None,
           cfg: dict | None = None) -> dict:
    """The affordability verdict for one issue. Pure: no file, no clock.

    Always prices a lot at the UPPER band, because a retail bid at the cut-off
    price blocks the upper-band amount."""
    cfg = IPO_CFG if cfg is None else cfg
    problems = problems or []
    hi, lot = ipo["price_band_high"], ipo["lot_size"]
    lot_cost = lot * hi
    pct = lot_cost / capital * 100
    cap_pct = cfg.get("max_position_pct", 25)
    mode = cfg.get("budget_mode", "absolute")
    analyst = ipo.get("verdict", "REVIEW")

    if mode == "percent":
        # Old behaviour, byte for byte: a regression test pins it.
        max_lot_cost = capital * cap_pct / 100
        affordable = lot_cost <= max_lot_cost
        if not affordable:
            final = "NOT SIZEABLE FOR YOU"
        elif problems:
            final = "DATA UNRELIABLE — VERIFY"
        else:
            final = analyst
        return {"budget_mode": mode, "affordable": affordable,
                "affordability": "SIZEABLE" if affordable else "NOT SIZEABLE",
                "affordability_reason": "",
                "verdict_final": final, "lot_cost_inr": round(lot_cost),
                "lots_recommended": 1, "max_lots": None, "wallet_lots": None,
                "max_affordable_lot_cost_inr": round(max_lot_cost),
                "funds_blocked_inr": round(lot_cost),
                "pct_of_your_portfolio": round(pct, 1),
                "wallet_note": None, "retail_note": None,
                "concentration_note": None}

    budget = float(cfg.get("max_application_inr", 20000))
    max_lots = int(budget // lot_cost)
    wallet_lots = int(wallet // lot_cost) if wallet is not None else None
    enforce_wallet = bool(cfg.get("require_wallet_cash", True))
    wallet_note = None
    if wallet is None and enforce_wallet:
        wallet_note = ("Wallet not set — use /deposit so the system can "
                       "check you have the cash.")

    sub = ipo.get("retail_subscription_x")
    # Unknown subscription counts as "likely oversubscribed": mainboard retail
    # books almost always are, and extra lots then only block more cash.
    oversub = sub is None or sub > 1
    recommended = 1
    if not oversub:
        recommended = max(1, max_lots)
    if wallet_lots is not None and enforce_wallet:
        recommended = max(1, min(recommended, wallet_lots))
    recommended = min(recommended, max(1, max_lots))

    others = [a for a in open_apps
              if a.get("name", "").casefold() != ipo.get("name", "").casefold()]
    limit = int(cfg.get("max_concurrent_applications", 1))
    blocker = others[0] if len(others) >= limit and others else None

    shortfall = None
    if lot_cost > budget:
        verdict = "NOT SIZEABLE"
        reason = (f"One lot is ₹{lot_cost:,.0f} at the upper band — above "
                  f"your ₹{budget:,.0f} IPO budget.")
    elif enforce_wallet and wallet is not None and lot_cost > wallet:
        verdict = "FUND WALLET FIRST"
        shortfall = round(lot_cost - wallet)
        reason = (f"One lot is ₹{lot_cost:,.0f}; wallet holds ₹{wallet:,.0f}. "
                  f"Short by ₹{shortfall:,.0f} — /deposit {shortfall} to "
                  f"apply.")
    elif blocker:
        verdict = "BUDGET IN USE"
        reason = (f"{blocker.get('name', '?')} already holds "
                  f"₹{blocker.get('amount_blocked', 0):,.0f}; released by "
                  f"{blocker.get('release_by', '?')}.")
    else:
        verdict = "SIZEABLE"
        days = int(cfg.get("blocked_days", 7))
        reason = (f"{recommended} lot{'s' if recommended != 1 else ''} = "
                  f"₹{lot_cost * recommended:,.0f} blocked for ~{days} days "
                  f"(budget fits {max_lots}"
                  + (f", wallet fits {wallet_lots}"
                     if wallet_lots is not None else "") + ").")

    if sub is None or sub > 1:
        retail_note = ("Retail is oversubscribed or likely to be: allotment is "
                       "a lottery for one minimum lot per applicant, so "
                       "extra lots block more cash without improving your "
                       "odds. Apply for 1 lot.")
    else:
        retail_note = (f"Retail is undersubscribed ({sub}x): extra lots can be "
                       f"allotted in full. Budget fits {max_lots}.")

    conc = None
    if pct > cap_pct:
        conc = (f"If allotted, this becomes {pct:.0f}% of your book — above "
                f"your {cap_pct}% single-name cap. Decide your listing-day "
                f"exit before applying.")

    sizeable = verdict == "SIZEABLE"
    if not sizeable:
        final = verdict
    elif problems:
        final = "DATA UNRELIABLE — VERIFY"
    else:
        final = analyst
    return {"budget_mode": mode, "affordable": sizeable,
            "affordability": verdict, "affordability_reason": reason,
            "verdict_final": final, "lot_cost_inr": round(lot_cost),
            "lots_recommended": recommended, "max_lots": max_lots,
            "wallet_lots": wallet_lots, "shortfall_inr": shortfall,
            "max_affordable_lot_cost_inr": round(budget),
            "funds_blocked_inr": round(lot_cost * recommended),
            "days_blocked": int(cfg.get("blocked_days", 7)),
            "pct_of_your_portfolio": round(pct, 1),
            "wallet_note": wallet_note, "retail_note": retail_note,
            "concentration_note": conc}


def log_record(i: dict) -> dict:
    """What was known and said at the time, so a listing outcome can later be
    judged against it: the analyst's verdict AND the gated one, with the full
    fact sheet and every check."""
    return {
        "logged_on": dt.date.today().isoformat(),
        "name": i.get("name"),
        "close_date": i.get("close_date"),
        "listing_date": i.get("listing_date"),
        "price_band_high": i.get("price_band_high"),
        "verdict": i.get("verdict"),
        "verdict_analyst": i.get("verdict_analyst", i.get("verdict")),
        "verdict_final": i.get("verdict_final"),
        "gmp_at_call": i.get("gmp"),
        "pe_at_upper_band": i.get("pe_at_upper_band"),
        "affordable": i.get("affordable"),
        "doc_check": i.get("doc_check"),
    }


# ---------------------------------------------------------------- enrich
def enrich() -> None:
    src = os.path.join(OUT, "ipo_analysis.json")
    if not os.path.exists(src):
        print("[ipo] no ipo_analysis.json — nothing live, or Claude found none")
        return
    with open(src) as f:
        data = json.load(f)

    capital = planning_capital()
    cap_pct = IPO_CFG.get("max_position_pct", 25)
    mode = IPO_CFG.get("budget_mode", "absolute")
    wallet = wallet_inr()
    released = sweep_applications()
    open_apps = open_applications()
    out = []

    for ipo in data.get("ipos", []):
        _doc_check(ipo)
        problems = sanity(ipo)
        if "missing price band or lot size" in problems:
            ipo["data_problems"] = problems
            ipo["verdict_final"] = "INSUFFICIENT DATA"
            out.append(ipo)
            continue

        hi = ipo["price_band_high"]
        a = assess(ipo, capital, wallet, open_apps, problems)
        lot_cost = ipo["lot_size"] * hi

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

        # EV is on the lots we recommend, not on the most the budget allows.
        ev_inr = None
        if net_listing is not None and p_allot is not None:
            ev_inr = round(p_allot * net_listing / 100 * lot_cost
                           * a["lots_recommended"], 0)

        ipo.update(a)
        ipo.update({
            "allotment_probability": p_allot,
            "gmp_implied_gain_pct": implied_pct,
            "net_listing_gain_pct": net_listing,
            "expected_value_inr": ev_inr,
            "data_problems": problems,
        })
        out.append(ipo)

    if mode == "percent":
        max_lot_cost = capital * cap_pct / 100
    else:
        max_lot_cost = float(IPO_CFG.get("max_application_inr", 20000))

    result = {
        "as_of": dt.date.today().isoformat(),
        "your_capital_inr": round(capital),
        "max_lot_cost_inr": round(max_lot_cost),
        "concentration_cap_pct": cap_pct,
        "budget_mode": mode,
        "max_application_inr": IPO_CFG.get("max_application_inr"),
        "wallet_inr": wallet,
        "open_applications": open_apps,
        "auto_released": [{"name": a.get("name"),
                           "amount_blocked": a.get("amount_blocked"),
                           "release_by": a.get("release_by")}
                          for a in released],
        "ipos": out,
        "any_actionable": any(
            i.get("affordable") and i.get("verdict_final") in
            ("APPLY", "APPLY (LISTING GAIN)", "APPLY (LONG TERM)")
            for i in out),
    }
    with open(os.path.join(OUT, "ipo.json"), "w") as f:
        json.dump(result, f, indent=1)
    if released:
        mark_release_notes_reported()      # the report above carries the note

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
            f.write(json.dumps(log_record(i)) + "\n")

    print(f"[ipo] {len(out)} IPO(s) analysed | your capital ₹{capital:,.0f} | "
          f"max lot ₹{max_lot_cost:,.0f} ({mode})")
    for i in out:
        print(f"  {i.get('name', '?')[:28]:<28} "
              f"lot ₹{i.get('lot_cost_inr', 0):>7,} "
              f"({i.get('pct_of_your_portfolio', 0):>5.1f}% of book) "
              f"-> {i['verdict_final']}")
        for p in i.get("data_problems", []):
            print(f"      ⚠️  {p}")


# ------------------------------------------------------------------ docs
def docs() -> None:
    """Download and index the offer document of every live issue."""
    _load_script("ipo_doc").run_docs()


def _doc_check(ipo: dict) -> None:
    """Verify one issue against its offer document and gate its verdict.

    Any failure here is recorded and the issue is treated as 'document not
    read' (APPLY capped at NEUTRAL). It must never stop the 07:15 delivery."""
    original = ipo.get("verdict")
    try:
        mod = _load_script("ipo_doc")
        slug = mod.find_slug(ipo.get("name", ""))
        status = mod.load_status(slug)
        pages = mod.load_pages(slug)
        ipo["doc_check"] = mod.check_ipo(
            ipo, status, pages,
            float(IPO_CFG.get("pre_ipo_markup_flag_pct", 25)))
    except Exception as e:  # noqa: BLE001
        # even the module failing to import must leave the verdict capped
        reason = None
        if str(original or "").upper().startswith("APPLY"):
            ipo["verdict_analyst"], ipo["verdict"] = original, "NEUTRAL"
            reason = "cannot apply: offer document not read (check_failed)"
        ipo["doc_check"] = {
            "doc_status": "check_failed", "error": str(e)[:120],
            "facts": {}, "peers": [], "checks": [], "pre_ipo": [],
            "web_vs_doc": [], "risks": [], "facts_total": 0,
            "facts_verified": 0, "differs": 0, "verdict_original": original,
            "verdict_gated": ipo.get("verdict"), "gate_reason": reason}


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
    capital = planning_capital()
    cap_pct = IPO_CFG.get("max_position_pct", 25)
    mode = IPO_CFG.get("budget_mode", "absolute")
    budget = float(IPO_CFG.get("max_application_inr", 20000))
    wallet = wallet_inr()
    opened = open_applications()
    print("=" * 62)
    print(f"IPO AFFORDABILITY — your capital ₹{capital:,.0f} | mode: {mode}")
    print("=" * 62)
    if mode == "percent":
        limit = capital * cap_pct / 100
        print(f"Concentration cap {cap_pct}% -> largest lot you can take: "
              f"₹{limit:,.0f}")
    else:
        limit = budget
        print(f"IPO budget ₹{budget:,.0f} per application "
              f"(separate from the trading book)")
        print(f"Wallet: " + (f"₹{wallet:,.0f}" if wallet is not None else
                             "not set — /deposit so the cash can be checked"))
        print(f"Open applications: {len(opened)} of "
              f"{IPO_CFG.get('max_concurrent_applications', 1)} allowed"
              + "".join(f"\n  {a['name']} ₹{a['amount_blocked']:,.0f} "
                        f"until {a['release_by']}" for a in opened))
    print("\nTypical lot costs in the Indian market:")
    for label, lot in (("Mainboard (small)", 13000),
                       ("Mainboard (typical)", 15000),
                       ("Mainboard (large)", 16000),
                       ("SME (minimum)", 120000)):
        pct = lot / capital * 100
        ok = lot <= limit
        note = ("" if mode == "percent" or pct <= cap_pct else
                f"  (becomes {pct:.0f}% of book)")
        print(f"  {label:<22} ₹{lot:>7,}  "
              f"{'✅ within' if ok else '❌ over'} ₹{limit:,.0f}{note}")
    print("\nNote: ASBA blocks the full amount in your bank for ~5-7 days.")
    print("=" * 62)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "enrich"
    {"enrich": enrich, "calendar": calendar, "check": check,
     "docs": docs}[cmd]()
