#!/usr/bin/env python3
"""
Cost & tax engine — turns every gross idea into net-of-everything numbers.

  costs.py enrich   add breakeven/net fields to out/report.json (run after
                    Claude writes it, before logging/sending)
  costs.py table    print a reference table of round-trip costs by ticket

All rates live in config.yaml under `costs:` so a Budget-day change is a
config edit, not a code change. Rates verified Jul 2026 (FY 2025-26/AY 26-27).
"""
import datetime as dt
import json
import os
import re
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


NON_EQUITY_ETFS = set(C.get("non_equity_etfs", []))
GEO = _CFG.get("geometry", {})
ICFG = _CFG.get("intl", {})
HOLD = _CFG.get("max_hold_days",
                {"trade": 21, "invest": 365, "short": 1, "crypto": 30})


def _atr_lookup() -> dict:
    """ATR% per ticker from today's shortlist (the analyst may omit it)."""
    out = {}
    try:
        with open(os.path.join(OUT, "shortlist.json")) as f:
            sl = json.load(f)
        for group in ("india", "us"):
            for r in sl.get(group, []):
                if r.get("atr_pct"):
                    out[r["ticker"]] = float(r["atr_pct"])
    except Exception:  # noqa: BLE001
        pass
    return out


HORIZON_UNITS = {"day": 1, "week": 7, "month": 30, "year": 365}


def horizon_days(text: str) -> int | None:
    """'1-3 weeks' -> 21, '6-12 months' -> 365, 'intraday' -> 1."""
    t = (text or "").lower()
    if "intraday" in t or "same day" in t:
        return 1
    unit = next((v for k, v in HORIZON_UNITS.items() if k in t), None)
    if not unit:
        return None
    nums = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)", t)]
    return int(max(nums) * unit) if nums else None


def classification_verdict(idea: dict) -> str:
    """Catch swing setups wearing an 'invest' label.

    The loophole: geometry is checked over a 90-day window for invest but
    21 for trade, and max_hold_days is 365 for invest. Labelling a 2-week
    swing as 'invest' therefore passed a 9% target AND made the time-exit
    unreachable, which is why 14 of 21 open calls were stranded past their
    own validity date.
    """
    sec = idea["section"]
    hd = horizon_days(idea.get("horizon", ""))
    val = idea.get("validity_days")
    if sec == "invest":
        if hd is not None and hd < 90:
            return (f"labelled invest but horizon is {idea.get('horizon')} "
                    f"(~{hd}d) — publish it as a trade")
        if val is not None and val < 10:
            return (f"labelled invest but entry validity is {val}d — an "
                    f"investment thesis does not expire in a week")
    if sec == "trade" and hd is not None and hd > 60:
        return (f"labelled trade but horizon is {idea.get('horizon')} "
                f"(~{hd}d) — publish it as an investment")
    return ""


def effective_hold_days(idea: dict) -> int:
    """Hold window actually applied: the stated horizon, capped by section."""
    hd = horizon_days(idea.get("horizon", ""))
    cap = HOLD.get(idea["section"], 21)
    return min(hd, cap) if hd else cap


def fetch_atr_pct(ticker: str) -> float | None:
    """Volatility for a ticker that wasn't in today's shortlist (e.g. one the
    analyst found through its own research)."""
    try:
        import yfinance as yf
        sym = ticker if not ticker.upper() in ("BTC", "ETH", "SOL") \
            else ticker.upper() + "-USD"
        h = yf.download(sym, period="3mo", interval="1d", progress=False,
                        auto_adjust=True)
        if hasattr(h.columns, "levels"):
            h.columns = h.columns.get_level_values(0)
        h = h.dropna()
        if len(h) < 20:
            return None
        tr = (h["High"] - h["Low"]).combine(
            (h["High"] - h["Close"].shift()).abs(), max).combine(
            (h["Low"] - h["Close"].shift()).abs(), max)
        return round(float(tr.rolling(14).mean().iloc[-1]
                           / h["Close"].iloc[-1] * 100), 2)
    except Exception:  # noqa: BLE001
        return None


def geometry_verdict(idea: dict, entry: float, atr_pct: float | None) -> str:
    """'' if the idea is geometrically sound, else the reason to drop it.

    Root cause of the 0W/7L swing record: targets sat 3x further away than
    stops with no reference to how far the stock actually travels in the
    hold window, so noise hit the stop long before the target was reachable.
    """
    if not atr_pct or atr_pct <= 0:
        # Fail CLOSED. This used to return "" (pass), so any idea outside the
        # shortlist skipped the check that exists to verify its levels.
        return "volatility unknown — levels cannot be verified"
    section = idea["section"]
    is_short = section == "short" or idea.get("action") in ("SELL", "SHORT")
    tgt = abs(idea["target_1"] - entry) / entry * 100
    stop = abs(entry - idea["stop_loss"]) / entry * 100
    days = min(effective_hold_days(idea),
               GEO.get("expected_move_window_cap", 90))
    expected = atr_pct * (days ** 0.5)
    max_tgt = expected * GEO.get("target_max_x_expected", 0.85)
    min_stop = atr_pct * GEO.get("stop_min_x_atr", 1.8)
    if tgt > max_tgt:
        return (f"target {tgt:.1f}% unreachable in {days}d "
                f"(ATR {atr_pct:.1f}% implies max {max_tgt:.1f}%)")
    if stop < min_stop and not is_short:
        return (f"stop {stop:.1f}% inside daily noise "
                f"(ATR {atr_pct:.1f}% needs >= {min_stop:.1f}%)")
    return ""


def patient_entry_verdict(idea: dict, entry: float,
                          atr_pct: float | None) -> str:
    """'' if the entry zone is patient enough, else the reason to drop it.

    Root cause of the 69.3% day-one-red record (88 calls): the analyst placed
    zones at or above the current price, so the call filled on the next print
    and mean-reverted underwater before the thesis could be right or wrong.
    `entry` is the conservative end of the zone: the top for a long, the
    bottom for a short (same convention as enrich()).
    """
    if not GEO.get("patient_entry_enabled", True):
        return ""
    if (idea.get("section") == "invest"
            and GEO.get("patient_entry_skip_invest", False)):
        return ""
    price = idea.get("current_price")
    if not atr_pct or atr_pct <= 0:
        # Fail CLOSED, same as geometry_verdict.
        return "volatility unknown — entry placement cannot be verified"
    if not isinstance(price, (int, float)) or price <= 0:
        return "current price unknown — entry placement cannot be verified"
    x = GEO.get("patient_entry_x_atr", 0.5)
    gap = x * atr_pct / 100
    is_short = (idea.get("section") == "short"
                or idea.get("action") in ("SELL", "SHORT"))
    if is_short:
        need = price * (1 + gap)
        if entry < need:
            return (f"entry {entry:g} not above price {price:g} by "
                    f"{x:g}x ATR (needs >= {need:.4g})")
    else:
        need = price * (1 - gap)
        if entry > need:
            return (f"entry {entry:g} not below price {price:g} by "
                    f"{x:g}x ATR (needs <= {need:.4g})")
    return ""


def _earnings_mod():
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        "earnings", os.path.join(ROOT, "scripts", "earnings.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def market_of(idea: dict) -> str:
    """Which market's regime and calendar govern this idea."""
    if (idea.get("currency") or "INR") == "USD":
        return "us"
    return "india"


def regime_state(market: str) -> str:
    try:
        with open(os.path.join(OUT, "market_context.json")) as f:
            return (json.load(f).get("regimes") or {}).get(
                market, {}).get("state", "UNKNOWN")
    except Exception:  # noqa: BLE001
        return "UNKNOWN"


def post_earnings_verdict(idea: dict, edata: dict, results: list,
                          today, state: str, ecfg: dict,
                          holidays=None) -> tuple:
    """(reason, alloc_multiplier). '' means the idea may go on to the usual
    geometry / patient-entry / stop-cap gates, which are NOT loosened.

    The setup buys the pullback AFTER a real reaction, never the jump:
    no entry on the reaction day or the session after it, a stop below the
    reaction-day low (below it the market has rejected the result), and
    result numbers that are good on revenue AND operating profit."""
    ea = _earnings_mod()
    tk = idea.get("ticker", "")
    if not ecfg.get("enabled", True):
        return "setup disabled in config", 1.0
    if idea.get("section") == "short" or idea.get("action") in ("SELL", "SHORT"):
        return "post_earnings is a long-only setup", 1.0
    rep = next((r for r in (edata or {}).get("reporters", [])
                if r.get("ticker") == tk), None)
    if rep is None:
        blind = " (earnings data blind today)" if (
            edata or {}).get("earnings_blind") else ""
        return f"{tk} not confirmed as a reporter in the window{blind}", 1.0
    if not rep.get("reacted"):
        return "reaction not measured yet — nothing to pull back from", 1.0
    if not ea.reaction_is_real(rep, ecfg):
        return (f"reaction too small (vs index {rep.get('rel_atr')} ATR, "
                f"volume {rep.get('volume_x')}x; needs >= "
                f"{ecfg['min_reaction_atr']} ATR and "
                f"{ecfg['min_volume_multiple']}x)"), 1.0
    market = rep.get("market") or market_of(idea)
    rdate = dt.date.fromisoformat(rep["reaction_date"])
    sess = ea.sessions_between(rdate, today, market, holidays)
    lo, hi = ecfg["entry_window_sessions"]
    if sess < lo:
        why = ("no entry on the reaction day" if sess <= 0 else
               f"session {sess} after the reaction")
        return (f"{why} — entry window is sessions {lo}-{hi}"), 1.0
    if sess > hi:
        return f"session {sess} is past the entry window ({lo}-{hi})", 1.0
    low = rep.get("reaction_low")
    if low is None or not isinstance(idea.get("stop_loss"), (int, float)) \
            or idea["stop_loss"] >= low:
        return (f"stop {idea.get('stop_loss')} not below the reaction-day low "
                f"{low}"), 1.0
    res = next((r for r in results or [] if isinstance(r, dict)
                and r.get("ticker") == tk), None)
    if res is None:
        return "no result numbers in the report to check quality", 1.0
    ok, why = ea.result_quality(res)
    if not ok:
        return f"result quality: {why}", 1.0
    mult = 1.0
    if state == "BEARISH":
        if not ecfg.get("allow_in_bearish", True):
            return f"{market} regime is BEARISH and allow_in_bearish is off", 1.0
        mult = float(ecfg.get("bearish_alloc_multiplier", 0.5))
    return "", mult


def intl_etf_premium_verdict(idea: dict) -> str:
    """'' if safe to publish, else the reason to drop it.

    India-listed global ETFs trade above NAV while SEBI's overseas cap is
    full (15-20% common). Buying at +18% loses about 15% on normalisation
    even if the Nasdaq rises. The cap used to be checked only where a premium
    could be computed, so an unmatched NAV blocked nothing and all three
    watched ETFs shipped as UNKNOWN. Fail CLOSED: unknown premium = no idea.
    """
    ticker = idea.get("ticker", "")
    watched = {w.get("ticker") for w in ICFG.get("etf_watchlist", [])}
    if ticker not in watched:
        return ""
    block_unknown = ICFG.get("block_unknown_premium", True)
    try:
        with open(os.path.join(OUT, "intl.json")) as f:
            rows = json.load(f).get("etf_premiums") or []
    except Exception:  # noqa: BLE001
        rows = None
    if rows is None:
        return ("unknown (out/intl.json missing) — cannot verify NAV "
                "premium, refusing to publish") if block_unknown else ""
    row = next((r for r in rows if r.get("ticker") == ticker), {})
    prem = row.get("premium_pct")
    if not isinstance(prem, (int, float)):
        cause = {"fetch_failed": "AMFI fetch failed",
                 "name_unmatched": "NAV unmatched"}.get(
                     row.get("nav_source"), "NAV unmatched")
        return (f"unknown ({cause}) — cannot verify NAV premium, "
                f"refusing to publish") if block_unknown else ""
    cap = ICFG.get("max_acceptable_premium_pct", 2.0)
    if prem > cap:
        return f"{prem:.1f}% above NAV exceeds the {cap:g}% cap"
    return ""


EQUITY_LT_DAYS = 365        # Indian listed equity, Sec 112A
OTHER_LT_DAYS = 730         # foreign shares and non-equity ETFs, Sec 112


def long_term_threshold(ticker: str = "", currency: str = "INR") -> int:
    """Days to long-term status. NOT the same for every asset."""
    if ticker.upper() in NON_EQUITY_ETFS:
        return OTHER_LT_DAYS
    if (currency or "INR").upper() == "USD":
        return OTHER_LT_DAYS
    return EQUITY_LT_DAYS


def tax_pct(section: str, ticker: str = "", currency: str = "INR",
            hold_days: int | None = None) -> float:
    """Applicable tax on GAINS by idea type (incl. 4% cess).

    The holding period that earns the long-term rate is NOT 12 months for
    everything: foreign shares and non-equity ETFs need 730 days, Indian
    listed equity needs 365. Treating a 9-month US "invest" idea as
    long-term understated its tax by roughly eighteen points of the gain,
    which is the difference between a publishable edge and a loss.
    """
    t = C["tax"]
    threshold = long_term_threshold(ticker, currency)
    if section == "crypto":
        return t["crypto_pct"]                   # 30% flat + cess, no set-off
    if section == "short":
        return t["intraday_slab_pct"]            # speculative income @ slab

    # Does the stated horizon actually reach long-term for THIS asset?
    if section == "invest":
        if hold_days is None:
            is_long = threshold <= EQUITY_LT_DAYS   # unknown: assume 12m+
        else:
            is_long = hold_days >= threshold
    else:
        is_long = False                           # a trade never is

    if ticker.upper() in NON_EQUITY_ETFS:
        return (t.get("nonequity_etf_long_pct", 12.5) if is_long
                else t.get("nonequity_etf_short_pct", 31.2))
    if (currency or "INR").upper() == "USD":
        # Foreign shares: Sec 112 long-term (no Sec 112A allowance), or the
        # user's slab when short-term.
        return (t.get("nonequity_etf_long_pct", 12.5) if is_long
                else t.get("intraday_slab_pct", 31.2))
    return (t["ltcg_equity_pct"] if is_long else t["stcg_equity_pct"])
    # (the ₹1.25L Sec 112A allowance is applied by plan.py against the real
    #  realised book — it cannot be modelled honestly per-idea)


def cost_pct(section: str, ticket_inr: float) -> float:
    if section == "crypto":
        return crypto_cost_pct(ticket_inr)
    if section == "short":
        return india_intraday_cost_pct(ticket_inr)
    if section in ("invest_us", "us"):
        return us_cost_pct(ticket_inr)
    return india_delivery_cost_pct(ticket_inr)


def net_numbers(section: str, currency: str, entry: float, target: float,
                stop: float, ticket_inr: float, is_short: bool,
                ticker: str = "", hold_days: int | None = None) -> dict:
    sec = "us" if currency == "USD" and section != "crypto" else section
    costs = cost_pct(sec, ticket_inr)
    if ticker.upper() in NON_EQUITY_ETFS:
        costs -= C["india"]["stt_delivery_pct"] * 2   # no equity STT
    if is_short:
        gross = (entry - target) / entry * 100
        gross_loss = (stop - entry) / entry * 100
    else:
        gross = (target / entry - 1) * 100
        gross_loss = (entry - stop) / entry * 100
    pre_tax = gross - costs
    tax = (tax_pct(section, ticker, currency, hold_days)
           if pre_tax > 0 else 0.0)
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
        "long_term_threshold_days": long_term_threshold(ticker, currency),
        "money": {
            "put_in_inr": round(ticket_inr),
            "total_charges_inr": round(charges_inr),
            "net_deployed_inr": round(ticket_inr - charges_inr / 2),
            "at_target_profit_inr": round(profit_inr),
            "at_stop_loss_inr": round(-loss_inr),
        },
    }


def report_path(default: str = "report.json") -> str:
    """Which report file to operate on.

    The India pre-open run writes out/report.json; the US pre-open run writes
    out/report_us.json. Everything downstream is identical, so the filename
    is a CLI argument rather than a second copy of the code.
    """
    argv = sys.argv
    if "--report" in argv:
        i = argv.index("--report")
        if i + 1 < len(argv):
            name = os.path.basename(argv[i + 1])
            return os.path.join(OUT, name)
    return os.path.join(OUT, default)


# ----------------------------------------------------------------- enrich
STOP_CAPS = {"trade": 8.0, "invest": 12.0, "short": 3.0, "crypto": 10.0}
MAX_RISK_BUDGET = 120.0        # alloc_pct x stop_dist_pct ceiling (~1.2%)


def enrich() -> None:
    path = report_path()
    with open(path) as f:
        rep = json.load(f)

    # portfolio governor: hard cap on simultaneous open calls
    open_path = os.path.join(OUT, "open_calls.json")
    open_count = 0
    if os.path.exists(open_path):
        with open(open_path) as f:
            open_count = len(json.load(f))
    slots = max(0, MAX_OPEN - open_count)

    ATR_MAP = _atr_lookup()
    proposed_count = len(rep.get("ideas", []))
    dropped = []
    kept = []
    ecfg = {**_earnings_mod().DEFAULTS, **(_CFG.get("earnings") or {})}
    edata = _earnings_mod().load()
    pe_kept = 0
    for i in rep.get("ideas", []):
        # every idea carries a setup so results can be split by it later
        if i.get("setup") != "post_earnings":
            i["setup"] = "general"
        is_short = i["section"] == "short" or i.get("action") in ("SELL", "SHORT")
        # conservative fill: worst end of the zone for the direction
        entry = i["entry_zone"][0] if is_short else i["entry_zone"][1]
        ticket = max(i.get("min_amount_inr", 0), C["assumed_ticket_inr"])
        stated_days = horizon_days(i.get("horizon", ""))
        nn = net_numbers(i["section"], i.get("currency", "INR"),
                         entry, i["target_1"], i["stop_loss"],
                         ticket, is_short, i.get("ticker", ""),
                         hold_days=stated_days)
        i.update(nn)
        if is_short:
            i["validity_days"] = 0               # intraday only, always
        # Kill-switch: an idea whose net edge is dust is not an idea.
        risk = abs(entry - i["stop_loss"]) / entry * 100
        i["net_risk_reward"] = round(nn["net_target_pct"] / risk, 2) \
            if risk > 0 else None

        # classification gate: does the label match the actual horizon?
        cv = classification_verdict(i)
        if cv:
            dropped.append(f"{i['ticker']} (classification: {cv})")
            continue
        i["hold_days"] = effective_hold_days(i)

        # post-earnings setup gate (its own timing rule replaces lesson L6
        # for this setup only; geometry, patient entry and stop caps below
        # still apply in full)
        if i["setup"] == "post_earnings":
            pr, mult = post_earnings_verdict(
                i, edata, rep.get("results"), dt.date.today(),
                regime_state(market_of(i)), ecfg)
            if not pr and pe_kept >= int(ecfg.get("max_ideas_per_day", 1)):
                pr = (f"daily cap of {ecfg.get('max_ideas_per_day', 1)} "
                      f"post-earnings idea(s) reached")
            if pr:
                dropped.append(f"{i['ticker']} (post-earnings: {pr})")
                continue
            pe_kept += 1
            if mult != 1.0:
                i["alloc_pct"] = round(i.get("alloc_pct", 5) * mult, 1)
                i["alloc_note"] = (f"post-earnings in a BEARISH market: "
                                   f"allocation x{mult:g}")

        # geometry gate: is this target reachable, is this stop outside noise?
        atr = i.get("atr_pct") or ATR_MAP.get(i.get("ticker", ""))
        if not atr:
            atr = fetch_atr_pct(i.get("ticker", ""))
        gv = geometry_verdict(i, entry, atr)
        if gv:
            dropped.append(f"{i['ticker']} (geometry: {gv})")
            continue
        i["atr_pct"] = atr

        # patient-entry gate: buy the pullback, not the print
        pv = patient_entry_verdict(i, entry, atr)
        if pv:
            dropped.append(f"{i['ticker']} (patient entry: {pv})")
            continue

        # ETF premium gate: unverifiable premium is a block, not a shrug
        iv = intl_etf_premium_verdict(i)
        if iv:
            dropped.append(f"{i['ticker']} (intl premium: {iv})")
            continue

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

        if (i["net_risk_reward"] is not None
                and i["net_risk_reward"] < GEO.get("min_net_rr", 1.2)):
            dropped.append(f"{i['ticker']} (net R:R {i['net_risk_reward']} "
                           f"< {GEO.get('min_net_rr', 1.2)})")
            continue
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

    rep["funnel"] = build_funnel(rep, proposed_count, dropped, len(kept))
    save_funnel(rep["funnel"])

    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    print(f"[costs] enriched {len(kept)} ideas; "
          f"cost-filtered: {dropped or 'none'}")


GATE_LABELS = {
    "classification": "label didn't match holding period",
    "geometry": "target unreachable / stop inside noise",
    "patient_entry": "entry not patient enough (chasing strength)",
    "post_earnings": "post-earnings setup rules not met",
    "intl_premium": "ETF premium unverified or above cap",
    "stop_cap": "stop too far away",
    "net_rr": "reward too small vs risk after costs",
    "net_edge": "profit too small after costs & tax",
    "portfolio_full": "book already full",
    "other": "other",
}


def gate_of(reason: str) -> str:
    r = reason.lower()
    if "classification:" in r:
        return "classification"
    if "geometry:" in r:
        return "geometry"
    if "patient entry:" in r:
        return "patient_entry"
    if "post-earnings:" in r:
        return "post_earnings"
    if "intl premium:" in r:
        return "intl_premium"
    if "> cap" in r:
        return "stop_cap"
    if "net r:r" in r:
        return "net_rr"
    if "< min" in r:
        return "net_edge"
    if "portfolio full" in r:
        return "portfolio_full"
    return "other"


def build_funnel(rep: dict, proposed: int, dropped: list, published: int) -> dict:
    """Where did today's ideas die? Separates 'the market offered nothing'
    from 'my own filters removed everything' — which look identical in a
    plain 'no setups today' message."""
    screened = 0
    try:
        with open(os.path.join(OUT, "shortlist.json")) as f:
            sl = json.load(f)
        screened = len(sl.get("india", [])) + len(sl.get("us", []))
    except Exception:  # noqa: BLE001
        pass
    regime = "UNKNOWN"
    try:
        with open(os.path.join(OUT, "market_context.json")) as f:
            regime = json.load(f).get("regime_mechanical", {}).get(
                "state", "UNKNOWN")
    except Exception:  # noqa: BLE001
        pass
    by_gate: dict = {}
    for d in dropped:
        g = gate_of(d)
        by_gate[g] = by_gate.get(g, 0) + 1
    rejected = rep.get("rejected_candidates") or []
    by_stage: dict = {}
    for r in rejected:
        st = (r.get("stage") or "other").lower()
        by_stage[st] = by_stage.get(st, 0) + 1

    if published > 0:
        cause = "published"
    elif proposed > 0:
        cause = "filter"      # analyst found ideas, code removed them all
    elif rejected:
        cause = "judgment"    # analyst considered candidates, rejected all
    else:
        cause = "empty"       # nothing even reached consideration
    return {
        "date": rep.get("date"),
        "regime": regime,
        "screened": screened,
        "considered": proposed + len(rejected),
        "rejected_by_analyst": len(rejected),
        "rejected_by_stage": by_stage,
        "proposed": proposed,
        "dropped_by_gate": by_gate,
        "published": published,
        "cause": cause,
    }


def save_funnel(f: dict) -> None:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "funnel.json"), "w") as fh:
        json.dump(f, fh, indent=1)
    hist = os.path.join(ROOT, "data", "funnel.jsonl")
    os.makedirs(os.path.dirname(hist), exist_ok=True)
    lines = []
    if os.path.exists(hist):
        lines = [l for l in open(hist) if l.strip()
                 and json.loads(l).get("date") != f.get("date")]
    lines.append(json.dumps(f) + "\n")
    with open(hist, "w") as fh:
        fh.writelines(lines[-120:])      # keep ~6 months of trading days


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
