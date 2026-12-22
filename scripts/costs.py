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


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

_CFG = load_config()
C = _CFG["costs"]
GOV_MODE = _CFG.get("governor_mode", "advise")
MAX_OPEN = _CFG.get("max_open_positions", 10)
DECISION_MODE = _CFG.get("decision_mode", "advise")
MAX_NEAR_MISSES = int(_CFG.get("max_near_misses", 3))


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
        import prices                    # the shared price store (task 12)
        sym = ticker if not ticker.upper() in ("BTC", "ETH", "SOL") \
            else ticker.upper() + "-USD"
        start = (dt.date.today() - dt.timedelta(days=92)).isoformat()
        h = prices.frames([sym], start=start).get(sym)
        if h is None:
            return None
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


REGIME_CFG = _CFG.get("regime", {})


def patient_entry_x(state: str | None = None) -> float:
    """ATRs below price a long's zone must sit, for this regime state.

    0.5 was measured on a falling tape; a rising tape (RECOVERY, BULLISH)
    has no pullback to wait for, so it asks for less. A missing or unknown
    state falls back to geometry.patient_entry_x_atr."""
    by = (REGIME_CFG.get("patient_entry_x_atr_by_state") or {})
    fallback = GEO.get("patient_entry_x_atr", 0.5)
    return float(by.get(state, fallback)) if state else float(fallback)


def patient_entry_verdict(idea: dict, entry: float,
                          atr_pct: float | None,
                          state: str | None = None) -> str:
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
    x = patient_entry_x(state)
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
    if section in ("invest", "value"):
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


def loss_tax_credit_pct(section: str, ticker: str, currency: str,
                        hold_days: int | None, loss_pct: float,
                        ticket_inr: float, realised: dict | None) -> float:
    """Tax a loss at the stop would ACTUALLY save, as % of the ticket.

    The net reward-to-risk used to tax a win and give a loss no credit.
    That is right when nothing this year can absorb the loss, and too
    pessimistic when realised gains can. The saving is the year's tax with
    and without the loss, through plan.tax_on(), so the set-off order
    (short-term loss against short-term gains, then long-term) and the
    Sec 112A allowance are the Act's, not an approximation. `realised` is
    plan.realised_this_fy()["buckets"]; None or no gains means no credit.
    Crypto losses save nothing (Sec 115BBH), nor do intraday shorts
    (speculative losses offset only speculative income)."""
    if not realised or loss_pct <= 0 or ticket_inr <= 0:
        return 0.0
    if section in ("crypto", "short"):
        return 0.0
    P = _plan_mod()
    klass = P.asset_class(ticker, currency)
    if klass == "crypto":
        return 0.0
    lt = hold_days is not None and hold_days >= P.long_term_days(klass)
    key = f"{klass}_{'lt' if lt else 'st'}"
    after = dict(realised)
    after[key] = after.get(key, 0.0) - ticket_inr * loss_pct / 100
    saved = (P.tax_on(realised)["total_tax"]
             - P.tax_on(after)["total_tax"])
    return round(max(0.0, saved) / ticket_inr * 100, 4)


def realised_buckets() -> dict | None:
    """This financial year's realised gains by tax bucket, or None when the
    book cannot be read (then no loss gets a tax credit: fail closed)."""
    try:
        return _plan_mod().realised_this_fy()["buckets"]
    except Exception:  # noqa: BLE001
        return None


def net_numbers(section: str, currency: str, entry: float, target: float,
                stop: float, ticket_inr: float, is_short: bool,
                ticker: str = "", hold_days: int | None = None,
                realised: dict | None = None) -> dict:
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
    credit = loss_tax_credit_pct(section, ticker, currency, hold_days,
                                 net_loss, ticket_inr, realised)
    net_loss -= credit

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
        "loss_tax_credit_pct": round(credit, 2),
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



# ------------------------------------------------ capital, ticket, near-miss
_PLAN = None


def _plan_mod():
    """scripts/plan.py owns capital, wallet and the keep-it baseline."""
    global _PLAN
    if _PLAN is None:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "plan", os.path.join(ROOT, "scripts", "plan.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PLAN = mod
    return _PLAN


# Things that are never "the owner's call": a near-miss list must not become
# a back door for instruments the project forbids (CLAUDE.md invariant 9).
_LEVERAGED_TICKERS = {
    "TQQQ", "SQQQ", "SOXL", "SOXS", "UPRO", "SPXU", "SPXL", "SPXS", "TECL",
    "TECS", "FNGU", "FNGD", "LABU", "LABD", "UVXY", "SVXY", "TNA", "TZA",
    "UDOW", "SDOW", "NUGT", "DUST", "YINN", "YANG", "BOIL", "KOLD", "FAS",
    "FAZ", "TMF", "TMV", "QLD", "QID", "SSO", "SDS"}
_LEVERAGED_NAME = re.compile(
    r"\b[23]x\b|\b-[123]x\b|leverag|inverse|ultra\s?(pro|short)|"
    r"\bbear\s?\d?x\b|\bbull\s?\d?x\b|daily\s+(short|inverse)", re.I)
_FNO_TICKER = re.compile(r"\d{2}[A-Z]{3}\d{0,2}.*(FUT|CE|PE)$|(FUT|OPT)$", re.I)
_FRAUD_TEXT = re.compile(
    r"\bfraud|forensic audit|sebi (order|probe|investigation|show[- ]cause)|"
    r"regulatory action|enforcement (action|directorate)|\bED (raid|probe)|"
    r"accounting irregularit|auditor resign|ban(ned)? by sebi", re.I)


def _lifecycle_flag_text(ticker: str) -> str:
    try:
        with open(os.path.join(OUT, "lifecycle.json")) as f:
            lc = json.load(f)
        a = (lc.get("assets") or lc).get(ticker) or {}
        return " ".join(str(x) for x in (a.get("flags") or []))
    except Exception:  # noqa: BLE001
        return ""


def instrument_break(idea: dict, entry: float | None = None) -> str:
    """'' unless the instrument or trade type is one the project forbids
    outright (CLAUDE.md invariant 9). Applies to EVERY idea, published or
    near-miss. It used to run on near-misses only, so a penny stock or a 3x
    ETF that cleared the quality gates was published."""
    tk = str(idea.get("ticker", "")).upper()
    base = tk.split(".")[0]
    name = str(idea.get("name", ""))
    if _FNO_TICKER.search(base) or str(idea.get("instrument", "")).lower() in (
            "future", "futures", "option", "options", "f&o", "fno"):
        return "F&O instrument"
    if base in _LEVERAGED_TICKERS or _LEVERAGED_NAME.search(name) or \
            _LEVERAGED_NAME.search(tk):
        return "leveraged or inverse product"
    if tk.endswith(".MCX"):
        return "MCX instrument"
    section = idea.get("section")
    is_short = section == "short" or idea.get("action") in ("SELL", "SHORT")
    if section != "crypto" and entry:
        usd = (idea.get("currency") or "INR").upper() == "USD"
        if entry < (5.0 if usd else 50.0):
            return f"penny stock ({'$' if usd else 'Rs '}{entry:g})"
    if is_short and section != "crypto" and section != "short":
        return "multi-day equity short"
    return ""


def hard_invariant_break(idea: dict, entry: float | None = None,
                         flag_text: str | None = None) -> str:
    """'' if the idea may appear in YOUR CALL, else why not. Adds a fraud
    keyword match to instrument_break(). The match reads free text, where
    "no fraud concerns" also hits, so it only hides near-misses and never
    drops a published idea."""
    why = instrument_break(idea, entry)
    if why:
        return why
    text = " ".join(str(idea.get(k, "")) for k in ("risks", "sentiment"))
    text += " " + (flag_text if flag_text is not None
                   else _lifecycle_flag_text(idea.get("ticker", "")))
    if _FRAUD_TEXT.search(text):
        return "pending fraud or regulatory action"
    return ""


def price_idea(i: dict, cap: dict, entry: float, is_short: bool,
               realised: dict | None = None) -> dict:
    """Ticket from real capital x this idea's alloc_pct, then net maths at
    that ticket. Called again after alloc_pct is final, so the net figures
    always describe the money actually used."""
    P = _plan_mod()
    t = P.ticket_for(cap["capital_inr"], i.get("alloc_pct"),
                     i.get("section", "trade"), _CFG)
    ticket = max(t["ticket_inr"], i.get("min_amount_inr") or 0)
    nn = net_numbers(i["section"], i.get("currency", "INR"), entry,
                     i["target_1"], i["stop_loss"], ticket, is_short,
                     i.get("ticker", ""),
                     hold_days=horizon_days(i.get("horizon", "")),
                     realised=realised)
    i.update(nn)
    i["ticket_inr"] = ticket
    if t["capped"]:
        i["ticket_full_inr"] = t["full_inr"]
        i["alloc_flag"] = (
            f"Full size would be \u20b9{t['full_inr']:,} "
            f"({i.get('alloc_pct')}% of capital); your cap is "
            f"{t['cap_pct']:g}%, so the ticket shown is \u20b9{ticket:,}.")
    else:
        i.pop("alloc_flag", None)
        i.pop("ticket_full_inr", None)
    return nn


def _near_miss(i: dict, gate: str, rule: str, entry: float) -> dict | None:
    """A quality-gate failure worth showing as 'your call'. None when the
    idea breaks a hard invariant."""
    if hard_invariant_break(i, entry):
        return None
    keep = {k: v for k, v in i.items() if not k.startswith("_")}
    return {
        "ticker": i.get("ticker"), "name": i.get("name", ""),
        "section": i.get("section"), "action": i.get("action", "BUY"),
        "currency": i.get("currency", "INR"),
        "entry_zone": i.get("entry_zone"), "stop_loss": i.get("stop_loss"),
        "target_1": i.get("target_1"),
        "net_target_pct": i.get("net_target_pct"),
        "net_risk_reward": i.get("net_risk_reward"),
        "failed_gate": gate, "failed_rule": rule, "idea": keep,
    }



# ------------------------------------------------------------ value section
_VALUE = None


def _value_mod():
    """scripts/value.py: Python's fair value, tranche plan and screen."""
    global _VALUE
    if _VALUE is None:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "value", os.path.join(ROOT, "scripts", "value.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _VALUE = mod
    return _VALUE


def _value_dossiers() -> dict:
    return _value_mod().load_dossiers()


def _open_value_inr() -> float:
    """Rupees already committed to value names: filled plus still-pending
    tranches. Used only for the total-cap FLAG (an owner's-choice limit)."""
    try:
        import sqlite3
        conn = sqlite3.connect(os.path.join(ROOT, "data", "calls.db"))
        r = conn.execute("SELECT COALESCE(SUM(planned_inr),0) FROM "
                         "value_tranches WHERE status IN "
                         "('PENDING','FILLED') AND "
                         "COALESCE(setup,'value')='value'").fetchone()
        conn.close()
        return float(r[0] or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def value_verdict(idea: dict, dossier: dict | None, fv: dict | None,
                  vcfg: dict | None = None) -> str:
    """'' if a value idea may be published, else the reason to drop it.

    This REPLACES the swing geometry gate and stop caps for section "value":
    a 1-3 year hold bought because the business is cheap is judged on the
    business, not on whether a target is reachable in 90 days at the stock's
    own volatility. It does not look at the market regime: buying when others
    are fearful is the point, and tranches control the risk instead."""
    v = (_CFG.get("value") or {}) if vcfg is None else vcfg
    if not dossier:
        return "no lifecycle dossier for this name"
    score = (dossier.get("durability") or {}).get("score")
    need = v.get("min_durability", 65)
    if score is None or score < need:
        return f"durability {score if score is not None else 'n/a'} < {need}"
    own = (dossier.get("present") or {}).get("vs_own_history")
    if own not in ("cheap vs own history", "in line with own history"):
        return f"valuation is '{own or 'unknown'}', not cheap vs its own history"
    if fv is None:
        return "fair value cannot be computed (no EPS or own median P/E)"
    up_min = v.get("min_upside_pct", 20)
    if fv["after_tax_upside_pct"] < up_min:
        return (f"after-tax upside {fv['after_tax_upside_pct']:g}% < "
                f"{up_min:g}% minimum")
    # LUPIN +125% and NALCO +144% were published as value ideas. Upside that
    # large is far more often a distorted fair value than a gift: it goes to
    # YOUR CALL with the reason, never to the value book.
    up_max = float(v.get("max_plausible_upside_pct", 60))
    if fv["after_tax_upside_pct"] > up_max:
        return (f"fair value likely distorted "
                f"(+{fv['after_tax_upside_pct']:g}%)")
    tb = str(idea.get("thesis_break") or "").strip()
    if len(tb) < 15:
        return "no checkable thesis-break condition from the analyst"
    return ""


def price_value_idea(i: dict, d: dict, cap: dict) -> dict | None:
    """Fill a value idea's numbers from Python: fair value (original kept
    beside any analyst adjustment), staged buys in rupees, net-of-tax
    upside. Returns the fair-value dict used for the verdict."""
    V, vc = _value_mod(), (_CFG.get("value") or {})
    ltcg = float(C["tax"]["ltcg_equity_pct"])
    price = d.get("price") or i.get("current_price")
    sector_pe = ((d.get("present") or {}).get("sector_pe_median")
                 or V.sector_pe_medians(_value_dossiers()).get(d.get("sector")))
    fv = V.fair_value(d, sector_pe, price, ltcg)
    i["currency"] = i.get("currency") or "INR"
    i["horizon"] = "1-3 years"
    i["hold_days"] = 365
    i["current_price"] = price
    if fv is None:
        return None
    original = dict(fv)
    adj = i.get("fair_value_adjusted") or {}
    if adj.get("low") and adj.get("high") and str(adj.get("reason", "")
                                                   ).strip():
        lo, hi = sorted((float(adj["low"]), float(adj["high"])))
        mid = (lo + hi) / 2
        up = (mid / price - 1) * 100
        fv = {**fv, "low": round(lo, 2), "high": round(hi, 2),
              "mid": round(mid, 2), "upside_pct": round(up, 1),
              "after_tax_upside_pct": round(
                  up * (1 - ltcg / 100) if up > 0 else up, 1),
              "adjusted_by_analyst": True, "adjust_reason": adj["reason"]}
    capital = float(cap["capital_inr"])
    pct = min(float(i.get("alloc_pct") or vc.get("max_per_name_pct", 15)),
              float(vc.get("max_per_name_pct", 15)))
    planned = capital * pct / 100
    plan = V.build_plan(price, planned, vc,
                        float(_CFG.get("min_ticket_inr", 3000)))
    i["alloc_pct"] = round(pct, 1)
    i["ticket_inr"] = plan["planned_inr"]
    i["entry_zone"] = [plan["tranches"][-1]["level"], round(price, 2)]
    i["target_1"] = fv["mid"]
    i["stop_loss"] = None                 # no swing stop: exit on thesis break
    first = plan["tranches"][0]["amount_inr"]
    cost = cost_pct("invest", first)
    gross = fv["upside_pct"]
    pre = gross - cost
    tax = tax_pct("value", i.get("ticker", ""), i["currency"], 365)
    i["roundtrip_cost_pct"] = round(cost, 2)
    i["gross_target_pct"] = round(gross, 2)
    i["tax_rate_applied_pct"] = tax
    i["net_target_pct"] = round(pre * (1 - tax / 100) if pre > 0 else pre, 2)
    total_open = _open_value_inr() + plan["planned_inr"]
    cap_pct = float(vc.get("max_total_pct", 40))
    share = 100 * total_open / capital if capital else 0
    if share > cap_pct:
        i["value_cap_flag"] = (
            f"Value book would be {share:.0f}% of your capital (cap "
            f"{cap_pct:g}%). Your choice: shown anyway.")
    idx = (_CFG.get("value") or {})
    i["value"] = {
        "price": round(price, 2), "fair_low": fv["low"],
        "fair_high": fv["high"], "fair_mid": fv["mid"],
        "original_fair": {"low": original["low"], "high": original["high"]},
        "adjusted": bool(fv.get("adjusted_by_analyst")),
        "adjust_reason": fv.get("adjust_reason"),
        "own_median_pe": fv["own_median_pe"], "sector_pe": fv["sector_pe"],
        "cyclical": bool(fv.get("cyclical")),
        "eps_basis": fv.get("eps_basis", "trailing"),
        "eps_used": fv.get("eps_used"),
        "sector_missing": fv["sector_missing"],
        "upside_pct": fv["upside_pct"],
        "after_tax_upside_pct": fv["after_tax_upside_pct"],
        "durability": (d.get("durability") or {}).get("score"),
        "tranches": plan["tranches"], "tranche_days": plan["tranche_days"],
        "planned_inr": plan["planned_inr"],
        "index_alt": {"expense_ratio_pct": idx.get("index_fund_expense_pct"),
                      "amount_inr": plan["planned_inr"],
                      "tranches": len(plan["tranches"])},
    }
    i["keep_it"] = _plan_mod().keep_it_baseline(plan["planned_inr"], 365)
    return fv


# ----------------------------------------------------------------- enrich
STOP_CAPS = {"trade": 8.0, "invest": 12.0, "short": 3.0, "crypto": 10.0}
US_SECTIONS = set((_CFG.get("us") or {}).get(
    "sections_allowed", ["trade", "invest", "value", "short"]))


def net_rr(nn: dict, risk: float) -> float | None:
    """Net reward over the risk at the stop, less any tax that loss would
    really save (zero unless this year's realised gains can absorb it)."""
    eff = risk - float(nn.get("loss_tax_credit_pct") or 0.0)
    return round(nn["net_target_pct"] / eff, 2) if eff > 0 else None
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
    realised = realised_buckets()
    cap = _plan_mod().effective_capital()
    rep["capital"] = cap
    all_ideas = rep.get("ideas", [])
    value_ideas = [i for i in all_ideas if i.get("section") == "value"]
    swing_ideas = [i for i in all_ideas if i.get("section") != "value"]
    proposed_count = len(all_ideas)
    dropped = []
    kept = []
    near = []                       # quality-gate failures, shown as YOUR CALL
    ecfg = {**_earnings_mod().DEFAULTS, **(_CFG.get("earnings") or {})}
    edata = _earnings_mod().load()
    pe_kept = 0
    for i in swing_ideas:
        # every idea carries a setup so results can be split by it later
        if i.get("setup") != "post_earnings":
            i["setup"] = "general"
        is_short = i["section"] == "short" or i.get("action") in ("SELL", "SHORT")
        # conservative fill: worst end of the zone for the direction
        entry = i["entry_zone"][0] if is_short else i["entry_zone"][1]
        # forbidden instruments go first: never published, never YOUR CALL
        ib = instrument_break(i, entry)
        if ib:
            dropped.append(f"{i['ticker']} (invariant: {ib})")
            continue
        stated_days = horizon_days(i.get("horizon", ""))
        # the regime this idea was published into: recorded on the call so
        # day-one-red can be reported BY STATE (was 0.25 ATR right?)
        mstate = regime_state(market_of(i))
        i["regime_state"] = mstate
        if (mstate == "RECOVERY" and i["section"] == "trade"
                and not is_short):
            rm = float(REGIME_CFG.get("recovery_alloc_multiplier", 0.75))
            i["alloc_pct"] = round(i.get("alloc_pct", 5) * rm, 1)
            i["alloc_note"] = (f"RECOVERY market: swing long at x{rm:g} "
                               f"size")
        nn = price_idea(i, cap, entry, is_short, realised)

        def miss(gate: str, rule: str) -> None:
            """Record a QUALITY-gate failure. The owner's-choice limits
            (book full, allocation cap) never come through here: they flag
            and keep the idea."""
            nm = _near_miss(i, gate, rule, entry)
            if nm:
                near.append(nm)

        if is_short:
            i["validity_days"] = 0               # intraday only, always
        # Kill-switch: an idea whose net edge is dust is not an idea.
        risk = abs(entry - i["stop_loss"]) / entry * 100
        i["net_risk_reward"] = net_rr(nn, risk)

        # US sections the owner allows (shadow-reported weekly, task 14).
        # The default lists every section, so nothing is dropped today.
        if (market_of(i) == "us" and i["section"] != "crypto"
                and i["section"] not in US_SECTIONS):
            dropped.append(f"{i['ticker']} (us section: {i['section']} is "
                           f"not in us.sections_allowed)")
            continue

        # classification gate: does the label match the actual horizon?
        cv = classification_verdict(i)
        if cv:
            dropped.append(f"{i['ticker']} (classification: {cv})")
            miss("classification", cv)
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
                miss("post_earnings", pr)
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
            miss("geometry", gv)
            continue
        i["atr_pct"] = atr

        # patient-entry gate: buy the pullback, not the print
        pv = patient_entry_verdict(i, entry, atr, mstate)
        if pv:
            dropped.append(f"{i['ticker']} (patient entry: {pv})")
            miss("patient_entry", pv)
            continue

        # ETF premium gate: unverifiable premium is a block, not a shrug
        iv = intl_etf_premium_verdict(i)
        if iv:
            dropped.append(f"{i['ticker']} (intl premium: {iv})")
            miss("intl_premium", iv)
            continue

        # hard stop-distance cap: wide stops are wrong-sized ideas
        cap_stop = STOP_CAPS.get(i["section"], 10.0)
        if risk > cap_stop:
            i["_drop_reason"] = f"stop {risk:.1f}% > cap {cap_stop}%"
            dropped.append(f"{i['ticker']} ({i['_drop_reason']})")
            miss("stop_cap", f"stop {risk:.1f}% > cap {cap_stop:g}%")
            continue
        # risk budget: scale allocation so alloc x stop_dist <= ceiling
        if risk > 0 and i.get("alloc_pct", 0) * risk > MAX_RISK_BUDGET:
            i["alloc_pct"] = round(MAX_RISK_BUDGET / risk, 1)
            i["alloc_note"] = "alloc reduced to fit 1.2% risk budget"

        # alloc_pct is final now: re-price at the ticket it implies, so the
        # net edge below describes the money that will actually be used.
        nn = price_idea(i, cap, entry, is_short, realised)
        i["net_risk_reward"] = net_rr(nn, risk)
        i["keep_it"] = _plan_mod().keep_it_baseline(
            i["ticket_inr"], i["hold_days"])

        min_rr = GEO.get("min_net_rr", 1.2)
        if (i["net_risk_reward"] is not None
                and i["net_risk_reward"] < min_rr):
            dropped.append(f"{i['ticker']} (net R:R {i['net_risk_reward']} "
                           f"< {min_rr})")
            miss("net_rr", f"net R:R {i['net_risk_reward']} < {min_rr:g}")
            continue
        if nn["net_target_pct"] < C["min_net_target_pct"]:
            dropped.append(f"{i['ticker']} (net {nn['net_target_pct']}% < min)")
            miss("net_edge", f"net edge {nn['net_target_pct']}% < "
                 f"{C['min_net_target_pct']:g}% minimum")
        else:
            kept.append(i)

    # ---- value section: its own gate, no swing geometry, no stop ----
    value_kept = []
    if value_ideas:
        dossiers = _value_dossiers()
        max_v = int((_CFG.get("value") or {}).get("max_value_ideas", 2))
        order = []
        for i in value_ideas:
            d = dossiers.get(i.get("ticker", ""))
            fv = price_value_idea(i, d, cap) if d else None
            order.append((i, d, fv))
        order.sort(key=lambda t: (t[2] or {}).get("after_tax_upside_pct", -99),
                   reverse=True)
        for i, d, fv in order:
            i["setup"] = "value"
            i["regime_state"] = regime_state(market_of(i))
            ventry = i.get("current_price") or 0
            ib = instrument_break(i, ventry)
            if ib:
                dropped.append(f"{i.get('ticker')} (invariant: {ib})")
                continue
            why = value_verdict(i, d, fv)
            if not why and len(value_kept) >= max_v:
                why = f"daily cap of {max_v} value idea(s) reached"
            if why:
                dropped.append(f"{i.get('ticker')} (value: {why})")
                nm = _near_miss(i, "value", why, ventry)
                if nm:
                    near.append(nm)
                continue
            value_kept.append(i)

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

    rep["ideas"] = kept + value_kept
    # YOUR CALL: best near-misses by net R:R, never a duplicate of a
    # published idea, never more than max_near_misses. strict mode hides them.
    shown = {k["ticker"] for k in kept + value_kept}
    nm_out, seen = [], set()
    for nm in sorted(near, key=lambda x: (x.get("net_risk_reward")
                                          if x.get("net_risk_reward")
                                          is not None else -99),
                     reverse=True):
        if nm["ticker"] in shown or nm["ticker"] in seen:
            continue
        seen.add(nm["ticker"])
        nm_out.append(nm)
    rep["near_misses"] = (nm_out[:MAX_NEAR_MISSES]
                          if DECISION_MODE == "advise" else [])
    rep["decision_mode"] = DECISION_MODE
    if dropped:
        rep.setdefault("cost_filtered_out", []).extend(dropped)
    if not kept and not value_kept:
        rep["no_trade_day"] = True

    rep["funnel"] = build_funnel(rep, proposed_count, dropped,
                                 len(kept) + len(value_kept),
                                 published_value=len(value_kept))
    rep["funnel"]["near_misses"] = len(rep["near_misses"])
    save_funnel(rep["funnel"])

    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    print(f"[costs] enriched {len(kept)} ideas; "
          f"cost-filtered: {dropped or 'none'}")


GATE_LABELS = {
    "pre_gate": "no setup could pass the gates at this volatility",
    "classification": "label didn't match holding period",
    "geometry": "target unreachable / stop inside noise",
    "patient_entry": "entry not patient enough (chasing strength)",
    "post_earnings": "post-earnings setup rules not met",
    "intl_premium": "ETF premium unverified or above cap",
    "stop_cap": "stop too far away",
    "net_rr": "reward too small vs risk after costs",
    "net_edge": "profit too small after costs & tax",
    "portfolio_full": "book already full",
    "value": "value rules not met (durable, cheap vs own history, upside, "
             "thesis-break)",
    "us_section": "US section not in us.sections_allowed",
    "invariant": "forbidden instrument or trade type",
    "other": "other",
}


def gate_of(reason: str) -> str:
    r = reason.lower()
    if "pre-gate:" in r:
        return "pre_gate"
    if "(invariant:" in r:
        return "invariant"
    if "classification:" in r:
        return "classification"
    if "geometry:" in r:
        return "geometry"
    if "patient entry:" in r:
        return "patient_entry"
    if "post-earnings:" in r:
        return "post_earnings"
    if "(value:" in r:
        return "value"
    if "us section:" in r:
        return "us_section"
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


def build_funnel(rep: dict, proposed: int, dropped: list, published: int,
                 published_value: int = 0) -> dict:
    """Where did today's ideas die? Separates 'the market offered nothing'
    from 'my own filters removed everything' — which look identical in a
    plain 'no setups today' message."""
    screened = 0
    try:
        with open(os.path.join(OUT, "shortlist.json")) as f:
            sl = json.load(f)
        # only markets screened this run: a carried-over list is not today's
        screened = sum(len(sl.get(m, [])) for m in
                       (sl.get("markets") or ["india", "us"]))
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
    shadow = None
    # candidates the pre-gate removed BEFORE the analyst saw them: they are
    # part of the funnel (screened -> pre_gate -> considered), not invisible
    mkt = "us" if "us_regime" in rep else "india"
    try:
        with open(os.path.join(OUT, "pre_gate.json")) as f:
            pg = json.load(f)
        sec = (pg.get("markets") or {}).get(mkt) or {}
        if sec.get("date") == dt.date.today().isoformat() and sec.get(
                "dropped"):
            by_gate["pre_gate"] = len(sec["dropped"])
        if sec.get("date") == dt.date.today().isoformat():
            shadow = sec.get("shadow_trade_long")
    except Exception:  # noqa: BLE001
        pass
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
        # SHADOW (task 15): breadth-based regime beside the live one; it
        # never feeds a gate. None for the US run and when NSE data is off.
        "breadth_regime_shadow": _breadth_shadow(mkt),
        "screened": screened,
        "considered": proposed + len(rejected),
        "rejected_by_analyst": len(rejected),
        "rejected_by_stage": by_stage,
        "proposed": proposed,
        "dropped_by_gate": by_gate,
        "published": published,
        # value ideas are a separate book: counted, and labelled as such,
        # so "1 published" is never read as a swing call (task 14)
        "published_value": published_value,
        "published_calls": published - published_value,
        "cause": cause,
        # SHADOW (task 14): trade feasibility at 21 vs 40 days; never used
        # for selection, summed in the weekly for the owner's decision
        "shadow_trade_long": ({k: shadow.get(k) for k in (
            "window_live", "window_long", "checked", "feasible_live",
            "feasible_long")} if isinstance(shadow, dict) else None),
    }


def _breadth_shadow(mkt: str):
    if mkt != "india":
        return None
    try:
        with open(os.path.join(OUT, "market_context.json")) as f:
            return (json.load(f).get("nse") or {}).get(
                "breadth_regime_shadow")
    except Exception:  # noqa: BLE001
        return None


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
