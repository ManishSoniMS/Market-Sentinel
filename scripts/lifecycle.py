#!/usr/bin/env python3
"""
Asset lifecycle engine — PAST / PRESENT / FUTURE, computed, not guessed.

The system is investment-oriented as well as trade-oriented, so an idea needs
more than a chart setup: what the business has actually done (past), what the
numbers say today (present), and what has to happen next (future).

Division of labour, same as everywhere else in this repo:
  * Python computes every FACT and FIGURE here (growth rates, margins,
    drawdowns, valuation vs the asset's own history, debt, coverage).
  * The analyst LLM reads out/lifecycle.json and supplies JUDGEMENT and
    qualitative future research (order book, capex, guidance, moat) that no
    API can produce. It must never invent the numbers below.

Usage:
  lifecycle.py build            # for shortlist + holdings + open calls
  lifecycle.py one TICKER       # print one asset's dossier (debug)
  lifecycle.py universe [N]     # Sunday: dossiers for the whole India
                                # universe (value screen), 7-day cache
  lifecycle.py show             # summarise out/lifecycle.json

Output: out/lifecycle.json
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import statistics
import sys
import time
import warnings

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(ROOT, "out")
os.makedirs(OUT, exist_ok=True)

CACHE = os.path.join(OUT, "lifecycle_cache.json")
CACHE_HOURS = 20          # fundamentals move on quarters, not minutes


# --------------------------------------------------------------- helpers
def _cfg_all() -> dict:
    try:
        return load_config()
    except Exception:  # noqa: BLE001
        return {}


def _num(x):
    """yfinance returns numpy types, None, and NaN interchangeably."""
    try:
        if x is None:
            return None
        v = float(x)
        if math.isnan(v) or math.isinf(v):
            return None
        return v
    except (TypeError, ValueError):
        return None


def _r(x, nd=2):
    v = _num(x)
    return None if v is None else round(v, nd)


def cagr(first: float | None, last: float | None, years: float) -> float | None:
    """Compound growth. Returns None when a sign change makes it meaningless."""
    f, l = _num(first), _num(last)
    if f is None or l is None or years <= 0:
        return None
    if f <= 0 or l <= 0:
        return None                      # loss-making year: CAGR is nonsense
    return round(((l / f) ** (1 / years) - 1) * 100, 2)


def trend_of(series: list[float | None], tol: float = 0.5) -> str:
    """'expanding' / 'flat' / 'compressing' from oldest to newest."""
    vals = [v for v in series if v is not None]
    if len(vals) < 2:
        return "unknown"
    delta = vals[-1] - vals[0]
    if delta > tol:
        return "expanding"
    if delta < -tol:
        return "compressing"
    return "flat"


def _row(df, *names):
    """Pull a row from a yfinance statement frame, tolerating label drift."""
    if df is None or getattr(df, "empty", True):
        return None
    idx = {str(i).strip().lower(): i for i in df.index}
    for n in names:
        key = n.strip().lower()
        if key in idx:
            return df.loc[idx[key]]
    # fall back to substring match
    for n in names:
        key = n.strip().lower()
        for low, real in idx.items():
            if key in low:
                return df.loc[real]
    return None


# ------------------------------------------------------------------ PAST
def drawdown_profile(close) -> dict:
    """Worst peak-to-trough fall and how long it took to get the money back.

    This is the number that actually decides whether a retail investor can
    HOLD an asset through a bad year. A 60% drawdown that took 4 years to
    recover is a different instrument from a 20% one that recovered in 5
    months, whatever the CAGR says.
    """
    out = {"max_drawdown_pct": None, "recovery_months": None,
           "currently_down_from_peak_pct": None, "worst_year_pct": None,
           "price_cagr_5y_pct": None, "positive_years": None,
           "total_years": None}
    if close is None or len(close) < 60:
        return out

    peak = close.cummax()
        # drawdown series
    dd = (close / peak - 1.0) * 100
    trough_i = dd.idxmin()
    out["max_drawdown_pct"] = _r(dd.min())
    out["currently_down_from_peak_pct"] = _r(dd.iloc[-1])

    # recovery: first date after the trough where price regains the prior peak
    try:
        prior_peak = float(peak.loc[trough_i])
        after = close.loc[trough_i:]
        regained = after[after >= prior_peak]
        if len(regained):
            days = (regained.index[0] - trough_i).days
            out["recovery_months"] = round(days / 30.4, 1)
        else:
            days = (close.index[-1] - trough_i).days
            out["recovery_months"] = None
            out["still_underwater_months"] = round(days / 30.4, 1)
    except Exception:
        pass

    # calendar-year returns
    try:
        yearly = close.resample("YE").last()
        rets = (yearly / yearly.shift(1) - 1).dropna() * 100
        if len(rets):
            out["worst_year_pct"] = _r(rets.min())
            out["positive_years"] = int((rets > 0).sum())
            out["total_years"] = int(len(rets))
    except Exception:
        pass

    yrs = (close.index[-1] - close.index[0]).days / 365.25
    if yrs >= 1.5:
        out["price_cagr_5y_pct"] = cagr(float(close.iloc[0]),
                                        float(close.iloc[-1]), yrs)
    return out


def fundamentals_past(tk) -> dict:
    """Multi-year revenue / profit / margin trajectory from annual statements."""
    out = {"years": [], "revenue": [], "net_income": [],
           "op_margin_pct": [], "net_margin_pct": [],
           "revenue_cagr_pct": None, "profit_cagr_pct": None,
           "op_margin_trend": "unknown", "loss_years": None,
           "profit_jump_warning": False, "source": "annual statements",
           "op_cash_flow": []}
    # Operating cash flow per year, oldest -> newest (value screen: a
    # business that never turns profit into cash is not a value candidate).
    try:
        cf = tk.cashflow
        row = _row(cf, "Operating Cash Flow",
                   "Total Cash From Operating Activities")
        if row is not None:
            out["op_cash_flow"] = [_num(row.get(c))
                                   for c in sorted(list(cf.columns)[:5])]
    except Exception:
        pass
    try:
        inc = tk.income_stmt
    except Exception:
        inc = None
    if inc is None or getattr(inc, "empty", True):
        return out

    rev = _row(inc, "Total Revenue", "Operating Revenue", "Revenue")
    ni = _row(inc, "Net Income", "Net Income Common Stockholders")
    op = _row(inc, "Operating Income", "EBIT")
    if rev is None:
        return out

    cols = list(inc.columns)[:5]
    cols = sorted(cols)                              # oldest -> newest
    for c in cols:
        out["years"].append(str(c)[:10])
        r = _num(rev.get(c)) if rev is not None else None
        n = _num(ni.get(c)) if ni is not None else None
        o = _num(op.get(c)) if op is not None else None
        out["revenue"].append(r)
        out["net_income"].append(n)
        out["op_margin_pct"].append(_r(o / r * 100) if r and o else None)
        out["net_margin_pct"].append(_r(n / r * 100) if r and n else None)

    yrs = max(len(out["years"]) - 1, 1)
    out["revenue_cagr_pct"] = cagr(out["revenue"][0], out["revenue"][-1], yrs)
    out["profit_cagr_pct"] = cagr(out["net_income"][0],
                                  out["net_income"][-1], yrs)
    out["op_margin_trend"] = trend_of(out["op_margin_pct"])
    out["loss_years"] = sum(1 for v in out["net_income"]
                            if v is not None and v < 0)

    # the IPO-pattern check, applied to listed companies too: profit more
    # than doubling in the newest year while revenue barely moved is usually
    # one-off (asset sale, tax writeback), not earning power.
    ni_s = [v for v in out["net_income"] if v is not None]
    rv_s = [v for v in out["revenue"] if v is not None]
    if len(ni_s) >= 2 and len(rv_s) >= 2 and ni_s[-2] > 0:
        pj = ni_s[-1] / ni_s[-2]
        rg = rv_s[-1] / rv_s[-2] if rv_s[-2] else 1
        if pj > 2.0 and rg < 1.25:
            out["profit_jump_warning"] = True
    return out


# --------------------------------------------------------------- PRESENT
def statement_fx(info: dict) -> tuple:
    """(statement currency, quote currency) when they differ, else (None,
    None). Yahoo files some companies' statements in another currency than
    the share price: Infosys (INFY.NS) reports in USD and trades in INR."""
    fin = str(info.get("financialCurrency") or "").upper()
    cur = str(info.get("currency") or "").upper()
    if fin and cur and fin != cur:
        return fin, cur
    return None, None


def fx_history(frm: str, to: str):
    """Daily close of `to` per one `frm` (Yahoo "USDINR=X"), ten years, or
    None, through the shared price store. Only fetched for a company whose
    statements and price differ."""
    try:
        import prices
        sym = f"{frm}{to}=X"
        start = (dt.date.today() - dt.timedelta(days=3660)).isoformat()
        df = prices.frames([sym], start=start).get(sym)
        c = df["Close"].dropna() if df is not None else None
        return c if c is not None and len(c) else None
    except Exception:
        return None


def fx_at(fx, date: str) -> float | None:
    """The rate on or just before `date` (ISO), or None."""
    try:
        s = fx[:date]
        return float(s.iloc[-1]) if len(s) else None
    except Exception:
        return None


# Version of the own-history P/E method. Dossiers cached before it carry no
# marker, and value.fair_value() refuses them rather than trust a median
# that still contains depressed years.
PE_METHOD = "clean-v1"


def current_method(d: dict) -> bool:
    """False for a cached dossier whose own-history P/E predates
    PE_METHOD: it is rebuilt, never reused (a cached median could still
    contain depressed years). A dossier with no earnings history at all has
    nothing to rebuild."""
    p = (d or {}).get("present") or {}
    return p.get("pe_method") == PE_METHOD or not (d or {}).get(
        "past", {}).get("net_income")


def clean_pe_history(rows: list, min_ratio: float = 0.6,
                     min_years: int = 3) -> tuple:
    """(median P/E or None, annotated rows) from [{year, eps, price}],
    oldest first.

    A year whose EPS collapsed has a huge P/E, and the median of those years
    times today's recovered EPS overstates value. LUPIN.NS: FY23 EPS 9.4
    (P/E 67) and FY24 41.9 (P/E 38) against FY26 116.6 pulled the median to
    32.9, and the value screen published +125% upside. Years with EPS below
    `min_ratio` of the latest full-year EPS are left out, and fewer than
    `min_years` remaining means no median at all, never a guess."""
    hist = []
    latest = next((r["eps"] for r in reversed(rows)
                   if r.get("eps") is not None), None)
    for r in rows:
        eps, px = r.get("eps"), r.get("price")
        row = {"year": r.get("year"), "eps": _r(eps), "price": _r(px),
               "pe": _r(px / eps) if eps and eps > 0 and px else None,
               "used": False, "why": ""}
        if eps is None or px is None:
            row["why"] = "no data"
        elif eps <= 0:
            row["why"] = "loss year"
        elif not latest or latest <= 0:
            row["why"] = "latest year not profitable"
        elif eps < min_ratio * latest:
            row["why"] = (f"depressed: EPS below {min_ratio:g}x the latest "
                          f"full year")
        else:
            row["used"] = True
        hist.append(row)
    pes = [h["pe"] for h in hist if h["used"] and h["pe"]]
    med = statistics.median(pes) if len(pes) >= min_years else None
    return med, hist


def valuation_present(tk, info: dict, past: dict, close, fx=None) -> dict:
    """Where valuation sits versus the asset's OWN history, not just the sector.

    'PE 28' means nothing on its own. 'PE 28 against its own 5-year median of
    17' is a decision.

    `fx` is the statement-to-quote exchange-rate series, needed when the two
    currencies differ (statement_fx). Without it the historic EPS was in
    dollars and the price in rupees: INFY's own median P/E came out at 1714.5
    against a real ~20, it read as "cheap vs own history", and the value
    screen published a 5,292% upside. A mismatch with no rate now leaves the
    own-history P/E unknown, never guessed.
    """
    out = {"pe": _r(info.get("trailingPE")),
           "eps_ttm": _r(info.get("trailingEps")),
           "forward_pe": _r(info.get("forwardPE")),
           "pb": _r(info.get("priceToBook")),
           "ps": _r(info.get("priceToSalesTrailing12Months")),
           "roe_pct": _r((_num(info.get("returnOnEquity")) or 0) * 100)
           if info.get("returnOnEquity") is not None else None,
           "dividend_yield_pct": None,
           "pe_own_median_5y": None,
           "pe_method": PE_METHOD,
           "vs_own_history": "unknown",
           "pe_percentile_own": None,
           "peg": None,
           "earnings_yield_pct": None}

    dy = _num(info.get("dividendYield"))
    if dy is not None:
        out["dividend_yield_pct"] = _r(dy * 100 if dy < 1 else dy)

    # PE against its own history, built from annual EPS and the price on the
    # day each fiscal year closed. Share count drift makes this approximate,
    # so it is labelled as such and only used as a band, never as a target.
    fin, cur = statement_fx(info)
    if fin and fx is None:
        out["pe_history_note"] = (
            f"statements in {fin}, price in {cur}, and no exchange-rate "
            "history: own-history P/E not computed")
        return _finish_valuation(out, past)
    try:
        shares = _num(info.get("sharesOutstanding"))
        rows = []
        if shares and close is not None:
            for y, ni in zip(past["years"], past["net_income"]):
                rate = 1.0
                if fin:
                    rate = fx_at(fx, y)
                    if not rate:
                        continue          # no rate that year: skip, not guess
                eps = ni * rate / shares if ni is not None else None
                stamp = close[:y]
                px = float(stamp.iloc[-1]) if len(stamp) else None
                rows.append({"year": y, "eps": eps, "price": px})
        vcfg = _cfg_all().get("value") or {}
        med, hist = clean_pe_history(
            rows, float(vcfg.get("min_eps_ratio_for_pe", 0.6)),
            int(vcfg.get("min_pe_years", 3)))
        out["pe_history"] = hist
        eps_all = [r["eps"] for r in rows if r["eps"] is not None]
        # Cyclicals are valued on average earnings, not the latest (task 14)
        out["eps_normalised"] = (round(sum(eps_all) / len(eps_all), 2)
                                 if eps_all else None)
        if med is not None:
            out["pe_own_median_5y"] = round(med, 1)
            out["pe_history_note"] = ("approximate: current share count "
                                      "applied to historic earnings; years "
                                      "with depressed EPS left out"
                                      + (f"; {fin} earnings converted to "
                                         f"{cur} at each year-end rate"
                                         if fin else ""))
            now = out["pe"]
            if now and med > 0:
                ratio = now / med
                out["pe_percentile_own"] = round(ratio, 2)
                out["vs_own_history"] = (
                    "expensive vs own history" if ratio > 1.2 else
                    "cheap vs own history" if ratio < 0.8 else
                    "in line with own history")
        elif rows:
            out["pe_history_note"] = (
                "too few years with normal earnings for an own-history P/E")
    except Exception:
        pass
    return _finish_valuation(out, past)


def _finish_valuation(out: dict, past: dict) -> dict:
    g = past.get("profit_cagr_pct") or past.get("revenue_cagr_pct")
    if out["pe"] and g and g > 0:
        out["peg"] = round(out["pe"] / g, 2)
    if out["pe"] and out["pe"] > 0:
        out["earnings_yield_pct"] = round(100 / out["pe"], 2)
    return out


def balance_sheet_present(tk, info: dict) -> dict:
    out = {"debt_to_equity": None, "net_debt": None, "cash": None,
           "current_ratio": _r(info.get("currentRatio")),
           "interest_coverage": None, "equity_trend": "unknown",
           "debt_trend": "unknown"}
    de = _num(info.get("debtToEquity"))
    if de is not None:
        out["debt_to_equity"] = round(de / 100 if de > 5 else de, 2)
    out["cash"] = _num(info.get("totalCash"))
    td = _num(info.get("totalDebt"))
    if td is not None and out["cash"] is not None:
        out["net_debt"] = td - out["cash"]

    try:
        bs = tk.balance_sheet
        cols = sorted(list(bs.columns)[:4])
        eq = _row(bs, "Stockholders Equity", "Total Equity Gross Minority Interest")
        dbt = _row(bs, "Total Debt", "Long Term Debt")
        if eq is not None:
            out["equity_trend"] = trend_of(
                [_num(eq.get(c)) for c in cols], tol=0)
        if dbt is not None:
            vals = [_num(dbt.get(c)) for c in cols]
            clean = [v for v in vals if v is not None]
            if len(clean) >= 2:
                chg = (clean[-1] - clean[0]) / abs(clean[0]) * 100 \
                    if clean[0] else 0
                out["debt_trend"] = ("rising" if chg > 15 else
                                     "falling" if chg < -15 else "flat")
                out["debt_change_pct"] = round(chg, 1)
    except Exception:
        pass

    try:
        inc = tk.income_stmt
        col = sorted(list(inc.columns))[-1]
        ebit = _row(inc, "Operating Income", "EBIT")
        intr = _row(inc, "Interest Expense")
        if ebit is not None and intr is not None:
            e, i = _num(ebit.get(col)), _num(intr.get(col))
            if e and i and abs(i) > 0:
                out["interest_coverage"] = round(e / abs(i), 1)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- FUTURE
def future_inputs(tk, info: dict) -> dict:
    """Only the forward FACTS an API can give. Narrative is the analyst's job."""
    out = {"next_earnings_date": None,
           "analyst_target_mean": _r(info.get("targetMeanPrice")),
           "analyst_target_low": _r(info.get("targetLowPrice")),
           "analyst_target_high": _r(info.get("targetHighPrice")),
           "analyst_count": info.get("numberOfAnalystOpinions"),
           "recommendation": info.get("recommendationKey"),
           "implied_eps_growth_pct": None,
           "forward_vs_trailing_pe": None,
           "upside_to_consensus_pct": None}
    try:
        cal = tk.calendar
        if isinstance(cal, dict):
            d = cal.get("Earnings Date")
            if isinstance(d, list) and d:
                out["next_earnings_date"] = str(d[0])[:10]
            elif d is not None:
                out["next_earnings_date"] = str(d)[:10]
    except Exception:
        pass

    tpe, fpe = _num(info.get("trailingPE")), _num(info.get("forwardPE"))
    if tpe and fpe and fpe > 0:
        out["forward_vs_trailing_pe"] = round(fpe / tpe, 2)
        # forward PE below trailing implies the street expects EPS growth
        out["implied_eps_growth_pct"] = round((tpe / fpe - 1) * 100, 1)

    px = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice"))
    tgt = _num(info.get("targetMeanPrice"))
    if px and tgt:
        out["upside_to_consensus_pct"] = round((tgt / px - 1) * 100, 1)
    return out


# ------------------------------------------------------- durability score
def durability(past: dict, val: dict, bs: dict, dd: dict) -> dict:
    """A transparent, component-wise score. Not a prediction — a checklist.

    Every component is named and shown so the analyst (and the user) can see
    exactly why an asset scored what it did, and disagree with any part.
    """
    comp = {}

    g = past.get("revenue_cagr_pct")
    comp["revenue_growth"] = (
        None if g is None else
        2 if g >= 12 else 1 if g >= 5 else 0 if g >= 0 else -1)

    comp["margin_trend"] = {"expanding": 2, "flat": 1,
                            "compressing": -1}.get(past.get("op_margin_trend"))

    ly = past.get("loss_years")
    comp["profit_consistency"] = None if ly is None else (
        2 if ly == 0 else 0 if ly == 1 else -2)

    de = bs.get("debt_to_equity")
    comp["leverage"] = None if de is None else (
        2 if de <= 0.3 else 1 if de <= 0.8 else 0 if de <= 1.5 else -2)

    ic = bs.get("interest_coverage")
    if ic is not None:
        comp["interest_cover"] = 2 if ic >= 8 else 1 if ic >= 3 else -2

    roe = val.get("roe_pct")
    comp["return_on_equity"] = None if roe is None else (
        2 if roe >= 18 else 1 if roe >= 12 else 0 if roe >= 6 else -1)

    vh = val.get("vs_own_history")
    comp["valuation_vs_own"] = {"cheap vs own history": 2,
                                "in line with own history": 1,
                                "expensive vs own history": -1}.get(vh)

    mdd = dd.get("max_drawdown_pct")
    comp["drawdown_behaviour"] = None if mdd is None else (
        2 if mdd > -30 else 1 if mdd > -50 else 0 if mdd > -65 else -1)

    if past.get("profit_jump_warning"):
        comp["one_off_profit_flag"] = -2

    scored = {k: v for k, v in comp.items() if v is not None}
    if not scored:
        return {"score": None, "grade": "unknown", "components": comp,
                "coverage": 0}
    # normalise to 0-100 over the components we could actually compute
    raw = sum(scored.values())
    lo, hi = -2 * len(scored), 2 * len(scored)
    score = round((raw - lo) / (hi - lo) * 100)
    grade = ("durable" if score >= 70 else
             "mixed" if score >= 45 else "fragile")
    return {"score": score, "grade": grade, "components": comp,
            "coverage": len(scored), "components_possible": len(comp)}


def flags_of(past: dict, val: dict, bs: dict, dd: dict, fut: dict) -> list[str]:
    """Plain-language warnings the analyst must address or reject in writing."""
    f = []
    if past.get("op_margin_trend") == "compressing":
        f.append("operating margin compressing across the statement years")
    if past.get("loss_years"):
        f.append(f"{past['loss_years']} loss-making year(s) in the last "
                 f"{len(past.get('years') or [])}")
    if past.get("profit_jump_warning"):
        f.append("latest-year profit more than doubled on flat revenue — "
                 "check for one-offs before trusting the PE")
    if bs.get("debt_trend") == "rising":
        f.append(f"debt rising ({bs.get('debt_change_pct')}% across years)")
    de = bs.get("debt_to_equity")
    if de is not None and de > 1.5:
        f.append(f"leverage high: D/E {de}")
    ic = bs.get("interest_coverage")
    if ic is not None and ic < 3:
        f.append(f"thin interest coverage: {ic}x")
    if val.get("vs_own_history") == "expensive vs own history":
        f.append(f"PE {val.get('pe')} vs own median {val.get('pe_own_median_5y')}"
                 " — paying up versus its own history")
    mdd = dd.get("max_drawdown_pct")
    if mdd is not None and mdd < -50:
        f.append(f"has fallen {abs(mdd):.0f}% peak-to-trough before — size "
                 "for that, not for the average year")
    if dd.get("still_underwater_months"):
        f.append(f"still below its old peak after "
                 f"{dd['still_underwater_months']} months")
    up = fut.get("upside_to_consensus_pct")
    if up is not None and up < 0:
        f.append(f"trading ABOVE consensus target by {abs(up):.0f}%")
    return f


# ------------------------------------------------------------------ build
def dossier(ticker: str) -> dict:
    import yfinance as yf
    tk = yf.Ticker(ticker)
    try:
        info = tk.info or {}
    except Exception:
        info = {}
    try:
        hist = tk.history(period="10y", interval="1d", auto_adjust=True)
        close = hist["Close"].dropna() if len(hist) else None
    except Exception:
        close = None

    past_f = fundamentals_past(tk)
    fin, cur = statement_fx(info)
    # revenue and profit figures stay in the statement currency: say which
    past_f["statement_currency"] = (
        str(info.get("financialCurrency") or info.get("currency") or "")
        .upper() or None)
    dd = drawdown_profile(close)
    val = valuation_present(tk, info, past_f, close,
                            fx_history(fin, cur) if fin else None)
    bs = balance_sheet_present(tk, info)
    fut = future_inputs(tk, info)

    px = None
    if close is not None and len(close):
        px = round(float(close.iloc[-1]), 2)

    d = {
        "ticker": ticker,
        "name": info.get("longName") or info.get("shortName") or ticker,
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "market_cap": _num(info.get("marketCap")),
        "price": px,
        "past": {**past_f, **dd},
        "present": {**val, **bs,
                    "pct_from_52w_high": _r(
                        (px / _num(info.get("fiftyTwoWeekHigh")) - 1) * 100)
                    if px and _num(info.get("fiftyTwoWeekHigh")) else None},
        "future_inputs": fut,
    }
    d["durability"] = durability(past_f, val, bs, dd)
    d["flags"] = flags_of(past_f, val, bs, dd, fut)
    d["data_coverage"] = {
        "statement_years": len(past_f.get("years") or []),
        "price_years": round((close.index[-1] - close.index[0]).days / 365.25, 1)
        if close is not None and len(close) > 1 else 0,
        "has_valuation": val.get("pe") is not None,
    }
    return d


# --------------------------------------------------- parallel fetching
# Each dossier costs about five Yahoo requests (info, 10y history, three
# statements), and they used to run one company at a time: the Sunday
# whole-universe build took most of an hour on the phone. A small pool with
# a polite pause per worker cuts that; a 429 or a block drops back to ONE
# worker after a pause, because being banned for the day is far worse than
# being slow. Results are assembled in input order, so the output files are
# identical to a sequential build.
RATE_LIMIT_HINTS = ("429", "too many requests", "rate limit", "ratelimit",
                    "yfratelimit", "blocked")


def _is_rate_limit(e: Exception) -> bool:
    txt = f"{type(e).__name__} {e}".lower()
    return any(h in txt for h in RATE_LIMIT_HINTS)


def fetch_dossiers(tickers: list, fetcher=None, workers: int | None = None,
                   pause: float | None = None, backoff_s: float = 30.0,
                   sleep=time.sleep) -> tuple:
    """({ticker: dossier}, ["TICKER: ErrorName", ...]) in input order.
    `fetcher` is injectable so a test can compare parallel and sequential
    builds on fixtures."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    fetcher = fetcher or dossier
    lc = _cfg_all().get("lifecycle") or {}
    workers = max(1, int(lc.get("workers", 4) if workers is None else workers))
    if pause is None:
        # politeness is for Yahoo: a fixture fetcher (tests) needs no pause
        pause = (float(lc.get("request_pause_s", 0.3))
                 if fetcher is _NETWORK_DOSSIER else 0.0)
    limited = threading.Event()

    def one(tk):
        if limited.is_set():
            return tk, None, "deferred"
        try:
            return tk, fetcher(tk), None
        except Exception as e:  # noqa: BLE001  one bad ticker never kills it
            if _is_rate_limit(e):
                limited.set()
                return tk, None, "deferred"
            return tk, None, type(e).__name__
        finally:
            if pause:
                sleep(pause)

    if workers == 1:
        res = [one(tk) for tk in tickers]
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            res = list(ex.map(one, tickers))
    got = {tk: d for tk, d, err in res if err is None}
    errs = {tk: err for tk, d, err in res if err not in (None, "deferred")}
    deferred = [tk for tk, d, err in res if err == "deferred"]
    if deferred:
        print(f"[lifecycle] Yahoo rate-limited us: pausing {backoff_s:.0f}s, "
              f"then {len(deferred)} name(s) one at a time")
        sleep(backoff_s)
        for tk in deferred:
            try:
                got[tk] = fetcher(tk)
            except Exception as e:  # noqa: BLE001
                errs[tk] = type(e).__name__
            if pause:
                sleep(pause * 2)
    return ({tk: got[tk] for tk in tickers if tk in got},
            [f"{tk}: {errs[tk]}" for tk in tickers if tk in errs])


_NETWORK_DOSSIER = dossier          # the real fetcher, before any test mock


def _load(path):
    try:
        with open(os.path.join(OUT, path)) as f:
            return json.load(f)
    except Exception:
        return None


def _tickers_anywhere(obj, depth: int = 0) -> list[str]:
    """Pull every ticker out of a JSON document, whatever it is shaped like.

    This is deliberately structure-agnostic. The first version of this file
    looked for hard-coded section names ("local", "global") that the screener
    does not use — it writes "india" and "us" — so the dossier silently
    covered NOTHING from the shortlist, and the analyst kept reporting "no
    lifecycle data" for exactly the candidates it was built to research.
    A key name is a contract between two files, and this one broke quietly.
    """
    found: list[str] = []
    if depth > 4:
        return found
    if isinstance(obj, dict):
        tk = obj.get("ticker") or obj.get("symbol")
        if isinstance(tk, str) and tk.strip():
            found.append(tk.strip())
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found += _tickers_anywhere(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            found += _tickers_anywhere(v, depth + 1)
    return found


def _clean(tickers: list[str]) -> list[str]:
    seen, uniq = set(), []
    for x in tickers:
        if not x or x in seen:
            continue
        # crypto and indices have no income statement; skip the fundamentals
        if x.endswith("-USD") or x.startswith("^"):
            continue
        seen.add(x)
        uniq.append(x)
    return uniq


def holdings() -> list[str]:
    """Tickers the owner actually holds, from portfolio.json positions."""
    doc = _load("portfolio.json") or {}
    return [p.get("ticker") for p in (doc.get("positions") or [])
            if isinstance(p, dict) and p.get("ticker")]


def must_have() -> list[str]:
    """Real money first: holdings, then calls already published."""
    t: list[str] = []
    for fn in ("portfolio.json", "open_calls.json"):
        doc = _load(fn)
        if doc is not None:
            t += _tickers_anywhere(doc)
    return _clean(t)


def fresh_reporters() -> set:
    """Tickers that reported in the earnings window. Their cached dossier
    predates the result, so build() must not reuse it."""
    doc = _load("earnings.json") or {}
    return {r["ticker"] for r in doc.get("reporters") or []
            if r.get("ticker")}


def material_reporters() -> list:
    """Reporters whose price reacted materially: the analyst must see them
    even if the screener did not shortlist them (a stock that was quiet
    before its result never reaches the shortlist)."""
    doc = _load("earnings.json") or {}
    rows = [r for r in doc.get("reporters") or [] if r.get("material")]
    rows.sort(key=lambda r: -abs(r.get("rel_atr") or 0))
    return [r["ticker"] for r in rows]


def targets() -> list[str]:
    """Every asset the analyst will have to form a view on today.

    Order is priority: holdings, open calls, then screener candidates. This
    used to scan shortlist.json FIRST; it holds ~50 names, so `build(limit)`
    truncated every holding away and the Sunday review of a 28.6% position
    had no dossier and no valuation against its own history.
    """
    t = list(must_have())
    # before the shortlist: build(limit) truncates from the end, and a
    # material reporter is exactly what the shortlist missed
    t += material_reporters()[:15]
    doc = _load("shortlist.json")
    if doc is not None:
        t += _tickers_anywhere(doc)
    return _clean(t)


def select(limit: int) -> list[str]:
    """Never truncate the money: `limit` only budgets the shortlist names."""
    musts = must_have()
    rest = [x for x in targets() if x not in set(musts)]
    return musts + rest[:max(0, limit - len(musts))]


def cache_ttl_hours(ticker: str, musts: set, candidate_days: float,
                    holding_hours: float | None = None) -> float:
    """How long a cached dossier may be reused: holdings and open calls are
    rebuilt daily (20h); other candidates are fundamentals that change a
    quarter at a time, so they keep `candidate_days`. A name that just
    reported bypasses this (see fresh_reporters)."""
    h = CACHE_HOURS if holding_hours is None else holding_hours
    return h if ticker in musts else 24.0 * candidate_days


def _load_cache() -> tuple:
    """(dossiers, built_at) from the cache file. `built_at` is per ticker, so
    a candidate keeps its own age; entries from an older cache file with no
    stamp take the file's modification time."""
    try:
        with open(CACHE) as f:
            raw = json.load(f)
    except Exception:  # noqa: BLE001
        return {}, {}
    if not isinstance(raw, dict):
        return {}, {}
    built = raw.pop("__built__", None) or {}
    mtime = dt.datetime.fromtimestamp(os.path.getmtime(CACHE))
    out = {}
    for tk, d in raw.items():
        try:
            built[tk] = dt.datetime.fromisoformat(built[tk])
        except Exception:  # noqa: BLE001
            built[tk] = mtime
        out[tk] = d
    return out, built


def _with_official_safe(assets: dict) -> dict:
    """with_official, or the plain dossiers when official data is absent or
    broken: a missing exchange file degrades one block, never the build."""
    try:
        import official
        doc = official.load()
        if not (doc.get("results") or doc.get("shareholding")):
            return assets
        return with_official(assets, doc, _cfg_all())
    except Exception as e:  # noqa: BLE001
        print(f"[lifecycle] official data not attached: {e}")
        return assets


def build(limit: int = 60) -> dict:
    tickers = select(limit)
    cache, built_at = _load_cache()
    musts = set(must_have())
    cand_days = float((_cfg_all().get("lifecycle") or {}).get(
        "candidate_cache_days", 7))
    now = dt.datetime.now()

    assets, fresh, cached, failed = {}, 0, 0, []
    stale = fresh_reporters()
    stamps = {}
    use_cache = set()
    for tk in tickers:
        age_h = ((now - built_at[tk]).total_seconds() / 3600
                 if tk in built_at else 1e9)
        if (tk in cache and tk not in stale and current_method(cache[tk])
                and age_h < cache_ttl_hours(tk, musts, cand_days)):
            use_cache.add(tk)
    # the names that need a fetch go through the pool; assets are then laid
    # out in the original order, cached or fresh
    got, failed = fetch_dossiers([tk for tk in tickers if tk not in use_cache])
    for tk in tickers:
        if tk in use_cache:
            assets[tk] = cache[tk]
            stamps[tk] = built_at[tk]
            cached += 1
        elif tk in got:
            assets[tk] = got[tk]
            stamps[tk] = now
            fresh += 1

    # sector PE medians across whatever we could price — context the analyst
    # would otherwise have to guess at
    buckets: dict[str, list[float]] = {}
    for a in assets.values():
        s, pe = a.get("sector"), (a.get("present") or {}).get("pe")
        if s and pe and 0 < pe < 200:
            buckets.setdefault(s, []).append(pe)
    sector_pe = {s: round(statistics.median(v), 1)
                 for s, v in buckets.items() if len(v) >= 3}
    for a in assets.values():
        s, pe = a.get("sector"), (a.get("present") or {}).get("pe")
        med = sector_pe.get(s)
        if not med and a.get("present") is not None:
            # say WHY, so "not available" never arrives unexplained
            a["present"]["sector_pe_median"] = None
            a["present"]["sector_pe_note"] = (
                f"only {len(buckets.get(s, []))} priced names in {s} "
                f"— median needs 3" if s else "sector unknown")
        if med and pe:
            a["present"]["sector_pe_median"] = med
            a["present"]["vs_sector"] = (
                "premium to sector" if pe > med * 1.15 else
                "discount to sector" if pe < med * 0.85 else "in line")

    # Coverage gap, loud: a holding with no dossier is the one the owner
    # most needs the analyst to see properly.
    skipped = {x for x in holdings() if x.endswith("-USD") or x.startswith("^")}
    failed_why = {f.split(":")[0]: f for f in failed}
    uncovered = {}
    for tk in dict.fromkeys(holdings()):
        if tk in assets:
            continue
        if tk in skipped:
            why = "classified as having no fundamentals (crypto/index)"
        elif tk in failed_why:
            why = f"fetch failed ({failed_why[tk].split(': ', 1)[-1]})"
        elif tk not in tickers:
            why = "truncated by limit"
        else:
            why = "no dossier produced"
        uncovered[tk] = why
        print(f"[lifecycle] WARN: no dossier for holding {tk} ({why})")

    doc = {
        "as_of": dt.datetime.now().isoformat(timespec="seconds"),
        "asset_count": len(assets),
        "uncovered_holdings": uncovered,
        "fresh": fresh, "from_cache": cached, "failed": failed,
        "sector_pe_median": sector_pe,
        "assets": _with_official_safe(assets),
        "how_to_read": (
            "PAST = what the business and the price actually did. "
            "PRESENT = valuation vs its own history and the sector, plus "
            "balance-sheet health. FUTURE_INPUTS = only the forward facts an "
            "API can supply; the analyst must research order book, capex, "
            "guidance and competitive position by search. Durability is a "
            "component-wise checklist, not a forecast."),
    }
    with open(os.path.join(OUT, "lifecycle.json"), "w") as f:
        json.dump(doc, f, indent=1, default=str)
    # keep today's names plus any other entry still inside its window, so
    # a candidate that drops off the shortlist for a day keeps its dossier
    keep = dict(assets)
    keepst = dict(stamps)
    for tk, d in cache.items():
        if tk not in keep and tk in built_at and (
                (now - built_at[tk]).total_seconds() / 3600
                < 24.0 * cand_days):
            keep[tk], keepst[tk] = d, built_at[tk]
    keep["__built__"] = {k: v.isoformat(timespec="seconds")
                         for k, v in keepst.items()}
    with open(CACHE, "w") as f:
        json.dump(keep, f, default=str)
    print(f"[lifecycle] {len(assets)} assets "
          f"({fresh} fresh, {cached} cached), {len(failed)} failed")
    if failed:
        print(f"[lifecycle] failed: {', '.join(failed[:6])}")
    return doc


def yahoo_quarter(ticker: str, tk=None) -> dict | None:
    """Yahoo's newest quarter, in rupees, for the cross-check against the
    exchange filing: {period_end, revenue, op_profit, pat}. Called only for
    a ticker that HAS a filed quarter, so it costs nothing on most days."""
    try:
        if tk is None:
            import yfinance as yf
            tk = yf.Ticker(ticker)
        # the filed figures are in rupees; a company whose Yahoo statements
        # are in dollars (Infosys) is converted at the quarter-end rate, or
        # not compared at all
        info = tk.info or {}
        fin = str(info.get("financialCurrency") or "INR").upper()
        q = tk.quarterly_income_stmt
        if q is None or getattr(q, "empty", True):
            return None
        col = sorted(q.columns)[-1]

        rate = 1.0
        if fin != "INR":
            rate = fx_at(fx_history(fin, "INR"), str(col)[:10])
            if not rate:
                return None

        def val(*names):
            r = _row(q, *names)
            v = _num(r.get(col)) if r is not None else None
            return v * rate if v is not None else None
        return {"period_end": str(col)[:10],
                "revenue": val("Total Revenue", "Operating Revenue"),
                "op_profit": val("Operating Income", "EBIT"),
                "pat": val("Net Income", "Net Income Common Stockholders")}
    except Exception:  # noqa: BLE001
        return None


def with_official(assets: dict, official_doc: dict, cfg: dict,
                  yahoo_quarter_fn=None) -> dict:
    """A COPY of the dossiers with filed results, shareholding and their
    flags attached (official.py). A copy, because the dossiers are also the
    20-hour cache: attaching in place would add the same flag again every
    day the cache is reused."""
    import copy
    import official
    out = copy.deepcopy(assets)
    official.attach_to_dossiers(out, official_doc, cfg,
                                yahoo_quarter_fn or yahoo_quarter)
    return out


# ------------------------------------------------- whole-universe dossiers
UNIVERSE_CACHE = os.path.join(OUT, "lifecycle_universe.json")


def universe_tickers(csv_path: str | None = None) -> list[str]:
    import csv
    if csv_path is None:
        csv_path = load_config()["universe_india"]
    with open(os.path.join(ROOT, csv_path)) as f:
        return [r["ticker"] for r in csv.DictReader(f) if r.get("ticker")]


def universe(limit: int | None = None) -> dict:
    """Dossiers for the whole India universe, for the value screen.

    ~440 names is too heavy for the phone every morning, so the Sunday run
    builds them and each entry is reused for `value.universe_cache_days`
    (7). Daily runs never call this; they refresh only holdings, the
    shortlist and fresh reporters through build(). Resumable: entries still
    inside the cache window are skipped, and progress is saved as it goes."""
    vcfg = load_config().get("value") or {}
    ttl_h = 24 * float(vcfg.get("universe_cache_days", 7))
    store = _load("lifecycle_universe.json") or {}
    now = dt.datetime.now()
    tickers = universe_tickers()[:limit] if limit else universe_tickers()
    built = skipped = 0
    failed = []
    todo = []
    for tk in tickers:
        old = store.get(tk)
        if old and old.get("_built") and current_method(old):
            try:
                age = (now - dt.datetime.fromisoformat(old["_built"])
                       ).total_seconds() / 3600
                if age < ttl_h:
                    skipped += 1
                    continue
            except ValueError:
                pass
        todo.append(tk)
    # batches of 25 through the pool, saved after each: still resumable
    for i in range(0, len(todo), 25):
        part = todo[i:i + 25]
        got, bad = fetch_dossiers(part)
        for tk in part:
            if tk in got:
                d = got[tk]
                d["_built"] = now.isoformat(timespec="seconds")
                store[tk] = d
                built += 1
        failed += bad
        with open(UNIVERSE_CACHE, "w") as f:
            json.dump(store, f, default=str)
        print(f"[lifecycle] universe {skipped + i + len(part)}/{len(tickers)} "
              f"({built} built, {skipped} cached, {len(failed)} failed)")
    with open(UNIVERSE_CACHE, "w") as f:
        json.dump(store, f, default=str)
    print(f"[lifecycle] universe done: {built} built, {skipped} cached, "
          f"{len(failed)} failed, {len(store)} on disk")
    return store



def show() -> None:
    doc = _load("lifecycle.json")
    if not doc:
        print("no out/lifecycle.json — run: lifecycle.py build")
        return
    print(f"as of {doc['as_of']}  ({doc['asset_count']} assets)\n")
    rows = sorted(doc["assets"].values(),
                  key=lambda a: (a.get("durability", {}).get("score") or -1),
                  reverse=True)
    print(f"{'TICKER':<16}{'GRADE':<10}{'SCR':>4}  {'PE':>7} {'vs OWN':<26}FLAGS")
    for a in rows:
        d = a.get("durability", {})
        p = a.get("present", {})
        print(f"{a['ticker']:<16}{d.get('grade','?'):<10}"
              f"{str(d.get('score') or '-'):>4}  {str(p.get('pe') or '-'):>7} "
              f"{(p.get('vs_own_history') or '-'):<26}"
              f"{len(a.get('flags') or [])}")
    print("\nsector PE medians:", doc.get("sector_pe_median") or "n/a")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        build()
    elif cmd == "one":
        print(json.dumps(dossier(sys.argv[2]), indent=1, default=str))
    elif cmd == "universe":
        universe(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    elif cmd == "show":
        show()
    else:
        print(__doc__)
