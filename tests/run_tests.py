#!/usr/bin/env python3
"""
Market Sentinel regression suite — zero dependencies, runs anywhere.

Why this exists: every bug this system has shipped was a silent one. A
cumulative counter that decreased, a geometry gate that failed open, an HTML
tag sliced in half by a message chunker, a surrogate pair that crashed the
sender at 07:15. None of them raised an exception at the point of damage;
each was found days later in a report that looked plausible.

So the rule here is: anything that touches MONEY or SAFETY gets a test, and
every past bug gets a test named after it so it cannot come back.

No pytest, no network, no database of yours is touched — each test that needs
a database builds a throwaway one in a temp directory.

  python3 tests/run_tests.py            # everything
  python3 tests/run_tests.py plan       # only tests whose name matches
  python3 tests/run_tests.py -v         # show every passing test
"""
from __future__ import annotations

import importlib.util
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")

TESTS: list[tuple[str, callable]] = []
ADVISORY: set[str] = set()


def test(fn):
    """A CRITICAL test: if it fails, the system computes wrong numbers or
    cannot deliver. The run scripts refuse to publish anything."""
    TESTS.append((fn.__name__, fn))
    return fn


def advisory(fn):
    """An ADVISORY test: hygiene, setup and environment. A failure here is
    real and must be shouted about, but it does not make today's figures
    wrong — so it must never be the reason you get no briefing at all.

    This distinction exists because the first version of this suite blocked a
    morning report over a gitignore problem. Blocking the useful output to
    report a side issue is its own kind of bug.
    """
    TESTS.append((fn.__name__, fn))
    ADVISORY.add(fn.__name__)
    return fn


def load(name: str):
    """Import a script by path — scripts/ is not an installed package."""
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(SCRIPTS, f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------- assertions
def eq(a, b, msg=""):
    if a != b:
        raise AssertionError(f"{msg}\n  expected: {b!r}\n  got:      {a!r}")


def close(a, b, tol=0.01, msg=""):
    if a is None or abs(a - b) > tol:
        raise AssertionError(f"{msg}\n  expected: {b} (+-{tol})\n  got: {a}")


def true(cond, msg=""):
    if not cond:
        raise AssertionError(msg or "expected true")


def dt_date(iso: str):
    import datetime as d
    return d.date.fromisoformat(iso)


def raises(fn, msg=""):
    try:
        fn()
    except Exception:
        return
    raise AssertionError(msg or "expected an exception, none raised")


# =====================================================================
#  plan.py — fees, tax, FIFO, wallet.  This is the money.
# =====================================================================
_DB_SEQ = [0]


def _temp_db(tmp: str):
    """A throwaway portfolio database, wired into plan.py's globals.

    Each call gets its own file: tests must never see each other's rows, or a
    failure in one shows up as a wrong tax figure in another.
    """
    import sqlite3
    p = load("plan")
    _DB_SEQ[0] += 1
    dbf = os.path.join(tmp, f"portfolio_{_DB_SEQ[0]}.db")
    conn = sqlite3.connect(dbf)
    conn.executescript("""
      CREATE TABLE txns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        txn_date TEXT, ticker TEXT, side TEXT, qty REAL, price REAL,
        purpose TEXT, currency TEXT, note TEXT, created TEXT, fx_rate REAL);
      CREATE TABLE cash_txns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        txn_date TEXT, currency TEXT, amount REAL, kind TEXT, note TEXT,
        created TEXT);
    """)
    conn.commit()
    p.PDB = dbf
    # never let a test reach the network for an FX quote
    p.fx_rate = lambda force_live=False: {
        "usd_inr": 89.0, "source": "test", "as_of": "test"}
    return p, conn


def _buy(conn, date, ticker, qty, price, ccy="INR", fx=None):
    conn.execute(
        "INSERT INTO txns (txn_date,ticker,side,qty,price,purpose,currency,"
        "note,created,fx_rate) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (date, ticker, "BUY", qty, price, "invest", ccy, "", date, fx))
    conn.commit()


def _sell(conn, date, ticker, qty, price, ccy="INR", fx=None):
    conn.execute(
        "INSERT INTO txns (txn_date,ticker,side,qty,price,purpose,currency,"
        "note,created,fx_rate) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (date, ticker, "SELL", qty, price, "invest", ccy, "", date, fx))
    conn.commit()


@test
def plan_fees_are_positive_and_shrink_with_size():
    p = load("plan")
    small = p.india_fees(3000, "BUY")
    big = p.india_fees(100000, "BUY")
    true(small["total"] > 0, "fees must never be zero")
    true(small["total"] / 3000 > big["total"] / 100000,
         "cost percentage must fall as the ticket grows (brokerage is capped)")
    # every itemised line is a real charge, so none may be negative
    for k, v in small.items():
        true(v >= 0, f"fee line {k} is negative: {v}")


@test
def plan_fee_lines_sum_to_total():
    p = load("plan")
    for f in (p.india_fees(50000, "SELL"), p.crypto_fees(50000, "SELL"),
              p.us_fees(50000, "BUY")):
        parts = sum(v for k, v in f.items() if k != "total")
        close(f["total"], round(parts, 2), 0.02,
              "itemised lines must sum to the stated total")


@test
def plan_buy_deploys_less_than_you_spend():
    """The whole point of the deployment block: spend != invested."""
    p, _ = _temp_db(_TMP)
    b = p.plan_buy("RELIANCE.NS", 10000, price=1420.0)
    true(b["actually_invested_inr"] < 10000, "fees must reduce the deployment")
    close(b["actually_invested_inr"] + b["fees"]["total"], 10000, 0.05,
          "invested + fees must equal what you spend, to the paisa")
    true(b["breakeven_price"] > 1420.0,
         "breakeven must sit ABOVE entry — fees are sunk on day one")


@test
def plan_buy_us_converts_before_dividing():
    """Regression: a $ price divided into rupees gave ~89x too many shares."""
    p, _ = _temp_db(_TMP)
    b = p.plan_buy("AAPL", 10000, price=200.0, currency="USD")
    # Rs 10,000 at Rs 89/$ is about $112 -> about 0.56 shares, not 50
    true(0.4 < b["quantity"] < 0.7,
         f"US quantity should be sub-1 share for Rs 10k, got {b['quantity']}")
    eq(b["fx_rate"], 89.0, "the rate used must be reported")


@test
def plan_112a_allowance_applies_only_to_indian_equity():
    """The Rs 1.25 lakh exemption is narrow. Over-applying it understates tax."""
    p = load("plan")
    t = p.tax_on({"indian_equity_lt": 100000.0})
    eq(t["total_tax"], 0.0, "Rs 1 lakh of Indian LTCG is inside the allowance")
    eq(t["allowance_left"], 25000.0)

    t2 = p.tax_on({"foreign_equity_lt": 100000.0})
    true(t2["total_tax"] > 0,
         "foreign shares fall under Sec 112 with NO allowance")
    eq(t2["allowance_used"], 0.0)

    t3 = p.tax_on({"nonequity_etf_lt": 100000.0})
    true(t3["total_tax"] > 0, "gold/silver ETFs are not equity-oriented")


@test
def plan_112a_boundary_is_exact():
    p = load("plan")
    at = p.tax_on({"indian_equity_lt": p.LTCG_112A_ALLOWANCE})
    eq(at["total_tax"], 0.0, "exactly Rs 1.25L must be fully exempt")
    over = p.tax_on({"indian_equity_lt": p.LTCG_112A_ALLOWANCE + 10000})
    close(over["total_tax"], 10000 * p.TAX["ltcg_equity_pct"] / 100, 0.01,
          "only the excess over Rs 1.25L is taxable")
    eq(over["allowance_left"], 0.0)


@test
def plan_short_term_loss_offsets_in_statutory_order():
    """STCL -> STCG first, then LTCG. LTCL -> LTCG only."""
    p = load("plan")
    t = p.tax_on({"indian_equity_st": -50000.0, "nonequity_etf_st": 50000.0})
    eq(t["total_tax"], 0.0, "ST loss must absorb ST gain before anything else")

    # a long-term loss may NOT touch a short-term gain
    t2 = p.tax_on({"indian_equity_lt": -50000.0, "nonequity_etf_st": 50000.0})
    true(t2["total_tax"] > 0,
         "LT loss cannot offset ST gain — that would understate tax")
    eq(t2["unused_lt_loss_carry"], 50000.0, "the LT loss must be carried")


@test
def plan_crypto_losses_offset_nothing():
    """Sec 115BBH: no set-off between coins, none against equity, no carry."""
    p = load("plan")
    t = p.tax_on({"crypto": 100000.0, "indian_equity_st": -100000.0})
    close(t["total_tax"], 100000 * p.TAX["crypto_pct"] / 100, 0.01,
          "an equity loss must not reduce crypto tax")
    t2 = p.tax_on({"crypto": -50000.0, "indian_equity_st": 50000.0})
    true(t2["total_tax"] > 0, "a crypto loss must not reduce equity tax")


@test
def plan_fifo_consumes_oldest_lot_first():
    p, conn = _temp_db(_TMP)
    _buy(conn, "2024-01-01", "TCS.NS", 10, 100.0)
    _buy(conn, "2025-06-01", "TCS.NS", 10, 200.0)
    lots = p.open_lots("TCS.NS")
    eq(len(lots), 2)
    eq(lots[0]["date"], "2024-01-01", "oldest lot must come first")

    _sell(conn, "2026-01-01", "TCS.NS", 10, 300.0)
    lots = p.open_lots("TCS.NS")
    eq(len(lots), 1, "the first sale must retire exactly one lot")
    eq(lots[0]["price"], 200.0, "the Rs 100 lot was the one consumed")


@test
def plan_holding_period_thresholds_differ_by_asset():
    """365 days for Indian equity, 730 for foreign shares and gold ETFs.
    Getting this wrong misclassifies the gain and the tax rate with it."""
    p = load("plan")
    eq(p.long_term_days("indian_equity"), 365)
    eq(p.long_term_days("foreign_equity"), 730)
    eq(p.long_term_days("nonequity_etf"), 730)
    eq(p.asset_class("GOLDBEES.NS"), "nonequity_etf")
    eq(p.asset_class("AAPL", "USD"), "foreign_equity")
    eq(p.asset_class("BTC-USD"), "crypto")
    eq(p.asset_class("RELIANCE.NS"), "indian_equity")
    true(not p.gets_112a_allowance("foreign_equity"))
    true(p.gets_112a_allowance("indian_equity"))


@test
def plan_sell_gain_uses_rupees_for_us_positions():
    """Regression: a $ gain was being written into a rupee tax bucket,
    understating tax on US holdings by roughly the exchange rate."""
    p, conn = _temp_db(_TMP)
    _buy(conn, "2026-01-01", "AAPL", 10, 100.0, ccy="USD", fx=85.0)
    s = p.plan_sell("AAPL", 10, 120.0, currency="USD")
    # 10 x ($120 x 89) - 10 x ($100 x 85) = 106,800 - 85,000 = 21,800
    close(s["gain_inr"], 21800.0, 1.0,
          "gain must be the RUPEE gain, including currency movement")
    close(s["gross_proceeds_inr"], 106800.0, 1.0)
    eq(s["lots_consumed"][0]["fx_at_buy"], 85.0,
       "the lot's own purchase rate must be used for its cost basis")


@test
def plan_sell_splits_short_and_long_term_correctly():
    p, conn = _temp_db(_TMP)
    import datetime as dt
    old = (dt.date.today() - dt.timedelta(days=500)).isoformat()
    new = (dt.date.today() - dt.timedelta(days=100)).isoformat()
    _buy(conn, old, "INFY.NS", 10, 1000.0)
    _buy(conn, new, "INFY.NS", 10, 1200.0)
    s = p.plan_sell("INFY.NS", 20, 1500.0)
    close(s["tax"]["long_term_gain_inr"], 5000.0, 1.0,
          "the 500-day lot is long-term")
    close(s["tax"]["short_term_gain_inr"], 3000.0, 1.0,
          "the 100-day lot is short-term")


@test
def plan_sell_net_never_exceeds_gross():
    p, conn = _temp_db(_TMP)
    _buy(conn, "2020-01-01", "ITC.NS", 100, 200.0)
    s = p.plan_sell("ITC.NS", 100, 500.0)
    true(s["net_to_wallet_inr"] < s["gross_proceeds_inr"],
         "fees and tax must always take something")
    close(s["net_to_wallet_inr"],
          s["gross_proceeds_inr"] - s["fees"]["total"]
          - s["tax"]["marginal_tax_inr"], 0.05,
          "net must equal gross minus fees minus tax, exactly")


@test
def plan_sell_refuses_more_than_held():
    p, conn = _temp_db(_TMP)
    _buy(conn, "2026-01-01", "SBIN.NS", 5, 800.0)
    s = p.plan_sell("SBIN.NS", 50, 900.0)
    true(not s["enough_held"],
         "selling more than you hold must be flagged, not silently priced")


@test
def plan_waiting_advice_only_when_it_actually_saves():
    p, conn = _temp_db(_TMP)
    import datetime as dt
    d = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    _buy(conn, d, "HDFCBANK.NS", 100, 1000.0)
    # a big gain: the allowance cannot absorb it, so waiting must save tax
    s = p.plan_sell("HDFCBANK.NS", 100, 4000.0)
    w = s["waiting_for_long_term"]
    true(w is not None, "a large short-term gain should trigger the advice")
    eq(w["days_to_wait"], 165, "365 - 200 days held")
    true(w["saving_inr"] > 0, "advice must only appear when it saves money")

    # a gain small enough to sit inside the allowance either way: no advice
    p2, conn2 = _temp_db(_TMP2)
    _buy(conn2, d, "WIPRO.NS", 1, 100.0)
    s2 = p2.plan_sell("WIPRO.NS", 1, 101.0)
    true(s2["waiting_for_long_term"] is None,
         "never nag about tax on a Rs 1 gain")


@test
def plan_marginal_tax_accounts_for_the_rest_of_the_year():
    """A flat per-trade rate is wrong once the allowance is partly used."""
    p, conn = _temp_db(_TMP)
    import datetime as dt
    today = dt.date.today()
    fy_start = dt.date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    buy = (fy_start - dt.timedelta(days=400)).isoformat()
    sell = (fy_start + dt.timedelta(days=10)).isoformat()
    if sell > today.isoformat():
        return                                   # too early in the FY to test
    _buy(conn, buy, "LT.NS", 100, 1000.0)
    _sell(conn, sell, "LT.NS", 100, 2200.0)      # Rs 1.2L LT gain booked
    r = p.realised_this_fy()
    close(r["buckets"]["indian_equity_lt"], 120000.0, 1.0)
    t = p.tax_on(r["buckets"])
    eq(t["total_tax"], 0.0, "inside the allowance, so no tax yet")
    eq(t["allowance_left"], 5000.0)
    # the next Rs 10k of LT gain is now mostly taxable: 5k free, 5k at 13%
    m = p.marginal_tax({"indian_equity_lt": 10000.0})
    close(m["marginal_tax"], 5000 * p.TAX["ltcg_equity_pct"] / 100, 0.01,
          "only the part above the remaining allowance is taxed")


@test
def plan_cash_ledger_is_arithmetic_not_opinion():
    p, _ = _temp_db(_TMP)
    p.record_cash(25000, "INR", "DEPOSIT", "test", "2026-01-01")
    p.record_cash(-10000, "INR", "BUY", "test", "2026-01-02")
    eq(round(p.cash_balance()["INR"], 2), 15000.0)
    p.record_cash(-20000, "INR", "BUY", "test", "2026-01-03")
    true(p.cash_balance()["INR"] < 0,
         "an overdrawn wallet must show negative, never clamp to zero")


# =====================================================================
#  costs.py — the gates that stopped the 0W/7L run
# =====================================================================
def _idea(**kw):
    base = {"section": "trade", "ticker": "X.NS", "action": "BUY",
            "entry_zone": [100.0, 101.0], "stop_loss": 96.0,
            "target_1": 108.0, "target_2": 112.0,
            "horizon": "2-3 weeks", "validity_days": 5,
            "alloc_pct": 8, "atr_pct": 2.0, "currency": "INR",
            "min_amount_inr": 5000}
    base.update(kw)
    return base


@test
def costs_geometry_gate_fails_closed_on_unknown_volatility():
    """Regression: with no ATR the gate used to pass everything through.
    An unknown-volatility idea is an unmeasured idea — it must be dropped."""
    c = load("costs")
    v = c.geometry_verdict(_idea(), 101.0, None)
    true(v, "no ATR must produce a rejection reason, not silence")


@test
def costs_geometry_gate_rejects_unreachable_targets():
    """The actual cause of 0W/7L: a 10% target on a 2%-ATR stock in 21 days."""
    c = load("costs")
    wish = _idea(target_1=112.0, stop_loss=96.0)     # +11% in 21 days at 2% ATR
    true(c.geometry_verdict(wish, 101.0, 2.0),
         "a target beyond 0.85 x ATR x sqrt(days) must be rejected")
    sane = _idea(target_1=106.0, stop_loss=96.0)
    eq(c.geometry_verdict(sane, 101.0, 2.0), "",
       "a reachable target with a wide-enough stop must pass")


@test
def costs_geometry_gate_rejects_stops_inside_daily_noise():
    c = load("costs")
    tight = _idea(stop_loss=100.0, target_1=104.0)   # 1% stop on a 2% ATR name
    true(c.geometry_verdict(tight, 101.0, 2.0),
         "a stop inside one day's range converts noise into losses")


def _patient(**kw):
    return _idea(current_price=100.5, **kw)


@test
def costs_patient_entry_rejects_chasing_strength():
    """Regression: 69.3% of 88 calls closed red on day one because the zone
    sat at/above price and filled on the next print."""
    c = load("costs")
    v = c.patient_entry_verdict(_patient(entry_zone=[100.0, 101.0]), 101.0, 2.0)
    true(v, "a zone whose top is above price - 0.5 ATR must be rejected")
    true("not below price" in v, "reason should name the problem: " + v)


@test
def costs_patient_entry_accepts_a_pullback_zone():
    c = load("costs")
    eq(c.patient_entry_verdict(_patient(entry_zone=[98.0, 99.0]), 99.0, 2.0),
       "", "top 99.0 <= 100.5 x 0.99 = 99.495 must pass")


@test
def costs_patient_entry_mirrors_for_shorts():
    c = load("costs")
    below = _patient(section="short", action="SELL",
                     entry_zone=[98.0, 99.0])
    true(c.patient_entry_verdict(below, 98.0, 2.0),
         "a short whose zone is below price is chasing weakness")
    above = _patient(section="short", action="SELL",
                     entry_zone=[102.0, 103.0])
    eq(c.patient_entry_verdict(above, 102.0, 2.0), "",
       "bottom 102.0 >= 100.5 x 1.01 = 101.505 must pass")


@test
def costs_patient_entry_fails_closed_on_unknown_volatility():
    c = load("costs")
    good = _patient(entry_zone=[98.0, 99.0])
    true(c.patient_entry_verdict(good, 99.0, None), "no ATR must reject")
    true(c.patient_entry_verdict(good, 99.0, 0), "zero ATR must reject")
    for bad in (None, 0, -5):
        idea = _idea(entry_zone=[98.0, 99.0])
        idea["current_price"] = bad
        true(c.patient_entry_verdict(idea, 99.0, 2.0),
             f"current_price={bad!r} must reject")
    nokey = _idea(entry_zone=[98.0, 99.0])
    nokey.pop("current_price", None)
    true(c.patient_entry_verdict(nokey, 99.0, 2.0), "missing price must reject")


@test
def costs_patient_entry_respects_the_disable_flag():
    c = load("costs")
    chasing = _patient(entry_zone=[100.0, 101.0])
    saved = dict(c.GEO)
    try:
        c.GEO["patient_entry_enabled"] = False
        eq(c.patient_entry_verdict(chasing, 101.0, 2.0), "",
           "disabled gate must pass the chasing idea")
        c.GEO["patient_entry_enabled"] = True
        c.GEO["patient_entry_skip_invest"] = True
        inv = _patient(section="invest", entry_zone=[100.0, 101.0])
        eq(c.patient_entry_verdict(inv, 101.0, 2.0), "",
           "skip_invest must exempt invest ideas")
        true(c.patient_entry_verdict(chasing, 101.0, 2.0),
             "skip_invest must not exempt trade ideas")
    finally:
        c.GEO.clear()
        c.GEO.update(saved)


@test
def costs_patient_entry_appears_in_the_funnel():
    """A gate that drops ideas anonymously is unacceptable."""
    c = load("costs")
    true("patient_entry" in c.GATE_LABELS, "GATE_LABELS needs the key")
    v = c.patient_entry_verdict(_patient(entry_zone=[100.0, 101.0]), 101.0, 2.0)
    eq(c.gate_of(f"X.NS (patient entry: {v})"), "patient_entry")


@test
def prompts_state_the_patient_entry_rule():
    for name in ("analyst_prompt_daily.md", "analyst_prompt_us.md"):
        text = open(os.path.join(SCRIPTS, name)).read()
        true("PATIENT ENTRY" in text, f"{name} lacks the rule")
        true("69.3%" in text, f"{name} lacks the evidence")
        true("0.5 x atr_pct" in text, f"{name} lacks the threshold")
        true("ACCEPTABLE" in text, f"{name} must bless unfilled ideas")


@test
def attribution_splits_entry_timing_by_epoch():
    a = load("attribution")

    def row(epoch, d1):
        return {"epoch": epoch, "day1_pct": d1, "mae_pct": -3.0,
                "mfe_pct": 2.0, "stop_distance_pct": 5.0}
    rows = ([row("pre-epoch", -1.0)] * 3 + [row("v2.5", -1.0)] * 2
            + [row("v2.5", 1.0)] + [row("v2.6", -1.0)] * 2)
    out = a.entry_timing_by_epoch(rows, "v2.6")
    eps = out["epochs"]
    eq(list(eps)[0], "pre-epoch", "NULL-version calls are kept, listed first")
    eq(eps["v2.5"]["calls_measured"], 3)
    close(eps["v2.5"]["pct_red_day1"], 66.7, 0.05)
    for k in ("calls_measured", "pct_red_day1", "avg_mae_pct",
              "pct_within_75pct_of_stop"):
        true(k in eps["v2.6"], f"missing {k}")
    true("too small" in out["verdict"], out["verdict"])
    true("%" not in out["verdict"], "small sample must not quote a percentage")
    empty = a.entry_timing_by_epoch(rows[:3], "v2.6")
    eq(empty["epochs"]["v2.6"]["calls_measured"], 0,
       "an empty current epoch is shown, not hidden")
    big = a.entry_timing_by_epoch(rows + [row("v2.6", 1.0)] * 18, "v2.6")
    true("too small" not in big["verdict"], big["verdict"])


@test
def config_carries_the_patient_entry_settings():
    import yaml
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
    geo = cfg["geometry"]
    for k in ("patient_entry_enabled", "patient_entry_x_atr",
              "patient_entry_skip_invest"):
        true(k in geo, f"geometry.{k} missing from config.yaml")
    true(0 < geo["patient_entry_x_atr"] <= 3,
         "patient_entry_x_atr outside the sane range (0, 3]")
    eq(geo["patient_entry_skip_invest"], False,
       "invest exemption is an assumption, default must stay off")


@test
def costs_classification_gate_catches_label_drift():
    """Regression: 2-week swings were labelled 'invest' to borrow the longer
    geometry window and dodge the 21-day time exit."""
    c = load("costs")
    drift = _idea(section="invest", horizon="2 weeks", validity_days=14)
    true(c.classification_verdict(drift),
         "a 2-week hold cannot be an 'invest' idea")
    honest = _idea(section="invest", horizon="6-12 months", validity_days=20)
    eq(c.classification_verdict(honest), "")
    eq(c.effective_hold_days(_idea()), 21,
       "a trade is held to the 21-day cap whatever it claims")
    true(c.effective_hold_days(honest) > 180,
         "an invest idea gets a months-long window")
    # the geometry window is capped separately, so an 'invest' label cannot
    # buy an arbitrarily distant target
    import yaml as _y
    cap = _y.safe_load(open(os.path.join(ROOT, "config.yaml")))[
        "geometry"]["expected_move_window_cap"]
    eq(cap, 90, "the sqrt window must stay capped at 90 days")


@test
def costs_round_trip_cost_falls_as_ticket_grows():
    c = load("costs")
    a = c.india_delivery_cost_pct(3000)
    b = c.india_delivery_cost_pct(25000)
    true(a > b, "small tickets must cost proportionally more")
    true(a > 1.0, "a Rs 3k round trip really does cost over 1%")


@test
def costs_tax_knows_the_holding_period_differs_by_asset():
    """Regression: a 9-month US 'invest' idea was taxed at 13% as if it were
    Indian equity. US shares need 730 days, so the real rate is the slab —
    about eighteen points of the gain, the difference between a publishable
    edge and a loss."""
    c = load("costs")
    eq(c.long_term_threshold("RELIANCE.NS", "INR"), 365)
    eq(c.long_term_threshold("MSFT", "USD"), 730)
    eq(c.long_term_threshold("GOLDBEES.NS", "INR"), 730,
       "gold ETFs are not equity-oriented: 730 days")

    t = c.C["tax"]
    eq(c.tax_pct("invest", "RELIANCE.NS", "INR", 540), t["ltcg_equity_pct"])
    eq(c.tax_pct("invest", "RELIANCE.NS", "INR", 90), t["stcg_equity_pct"],
       "a 3-month hold is short-term whatever the section says")
    eq(c.tax_pct("invest", "MSFT", "USD", 270), t["intraday_slab_pct"],
       "9 months does NOT reach long-term for a US share")
    eq(c.tax_pct("invest", "MSFT", "USD", 900),
       t["nonequity_etf_long_pct"], "30 months does, under Sec 112")
    eq(c.tax_pct("invest", "GOLDBEES.NS", "INR", 365),
       t["nonequity_etf_short_pct"], "a gold ETF at 12 months is short-term")
    eq(c.tax_pct("trade", "RELIANCE.NS", "INR", 900), t["stcg_equity_pct"],
       "a trade is never long-term, whatever its horizon")

    # and the two engines must agree on the thresholds
    p = load("plan")
    eq(c.EQUITY_LT_DAYS, p.EQUITY_LT_DAYS, "costs and plan must not drift")
    eq(c.OTHER_LT_DAYS, p.OTHER_LT_DAYS, "costs and plan must not drift")


@test
def costs_us_idea_is_taxed_harder_than_the_same_indian_idea():
    """A sanity check in the direction that matters: identical geometry on a
    US name must net LESS than on an Indian one, because of FX plus the
    730-day rule. If this ever inverts, the US section will flood."""
    c = load("costs")
    ind = c.net_numbers("invest", "INR", 100.0, 112.0, 92.0, 10000, False,
                        "RELIANCE.NS", hold_days=400)
    us = c.net_numbers("invest", "USD", 100.0, 112.0, 92.0, 10000, False,
                       "MSFT", hold_days=400)
    true(us["net_target_pct"] < ind["net_target_pct"],
         f"US net {us['net_target_pct']}% must be below India's "
         f"{ind['net_target_pct']}% at the same geometry")
    eq(us["long_term_threshold_days"], 730)
    eq(ind["long_term_threshold_days"], 365)


@test
def costs_crypto_needs_a_wider_target_than_equity():
    c = load("costs")
    eq_tax = c.tax_pct("trade")
    cr_tax = c.tax_pct("crypto")
    true(cr_tax > eq_tax,
         "31.2% crypto vs 20.8% STCG — the gate must know the difference")


@test
def costs_short_idea_net_maths_has_the_right_sign():
    """A short profits when price FALLS, so a target below entry is positive."""
    c = load("costs")
    nn = c.net_numbers("short", "INR", 100.0, 95.0, 103.0, 10000, True, "X.NS")
    true(nn["net_target_pct"] > 0,
         "a short to a lower target must show positive net return")


# =====================================================================
#  send_telegram.py — the delivery layer that silently ate messages
# =====================================================================
@test
def telegram_chunker_never_splits_an_html_tag():
    """Regression: slicing at 4000 chars cut '<b>' in half, Telegram rejected
    the message, and the sender reported success. Three days of silence."""
    t = load("send_telegram")
    chunker = t.chunk_message
    body = "\n".join(f"<b>line {i}</b> " + "x" * 120 for i in range(200))
    parts = list(chunker(body))
    true(len(parts) > 1, "this payload must actually split")
    for part in parts:
        eq(part.count("<b>"), part.count("</b>"),
           "every chunk must contain balanced tags")
        true(not part.rstrip().endswith("<"), "a chunk must not end mid-tag")
        true(len(part) <= 4096, f"chunk too long for Telegram: {len(part)}")
    joined = "".join(parts).replace("\n", "")
    eq(joined, body.replace("\n", ""),
       "chunking must not lose or duplicate a single character")


@test
def telegram_escapes_user_text_but_keeps_markup():
    t = load("send_telegram")
    esc = getattr(t, "esc", None) or getattr(t, "_esc", None)
    if esc is None:
        return
    eq(esc("P&L < 5"), "P&amp;L &lt; 5",
       "an unescaped ampersand from a company name breaks the whole message")


@test
def telegram_renders_an_idea_with_every_optional_field_missing():
    """The sender must survive a degraded report rather than crash at 07:15.
    A bare-minimum idea card is the realistic failure case: the analyst
    omitted a field and the 07:15 run has nobody watching."""
    t = load("send_telegram")
    bare = {"section": "trade", "ticker": "X.NS", "name": "X Ltd",
            "action": "BUY", "entry_zone": [100, 101], "stop_loss": 96,
            "target_1": 105}
    out = t.fmt_idea(bare, 1)
    true(isinstance(out, str) and "X.NS" in out,
         "a minimal idea must still render")
    # and the same with junk types where numbers were expected
    t.fmt_idea({"section": "invest", "ticker": "Y.NS", "name": None,
                "entry_zone": [], "stop_loss": None, "target_1": None}, 2)


@test
def telegram_shows_only_one_profit_figure_per_card():
    """Two blocks once quoted +Rs 311 and +Rs 355 for the SAME trade. A card
    that contradicts itself is worse than a card with less on it."""
    t = load("send_telegram")
    t._LIFECYCLE_CACHE = {}
    base = {"section": "invest", "ticker": "R.NS", "name": "R",
            "entry_zone": [100, 101], "stop_loss": 95, "target_1": 110,
            "money": {"put_in_inr": 5000, "total_charges_inr": 46,
                      "at_target_profit_inr": 311, "at_stop_loss_inr": -239},
            "deployment": {"you_spend_inr": 5000, "entry_fees_inr": 12,
                           "actually_invested_inr": 4988, "quantity": 3.5,
                           "breakeven_price": 101.2,
                           "at_target_gross_inr": 5391, "exit_fees_inr": 36,
                           "exit_tax_inr": 0, "net_back_inr": 5355,
                           "net_profit_inr": 355, "net_profit_pct": 7.1}}
    out = t.fmt_idea(base, 1)
    true("355" in out, "the exact figure must be shown")
    true("311" not in out,
         "the older estimate must be suppressed when the exact one exists")
    # with no exact block, the estimate is still better than nothing
    est_only = dict(base)
    est_only.pop("deployment")
    true("311" in t.fmt_idea(est_only, 1),
         "without the exact block, show the estimate")
    t._LIFECYCLE_CACHE = None


@test
def telegram_renders_the_past_present_future_block():
    t = load("send_telegram")
    t._LIFECYCLE_CACHE = {"Z.NS": {"durability": {"score": 72,
                                                  "grade": "durable"}}}
    idea = {"section": "invest", "ticker": "Z.NS", "name": "Z Ltd",
            "entry_zone": [100, 101], "stop_loss": 90, "target_1": 130,
            "lifecycle": {
                "past": {"track_record": "12% revenue CAGR",
                         "drawdown_behaviour": "fell 44% once"},
                "present": {"valuation_read": "PE 22 vs own median 19",
                            "durability_agree": "disagree",
                            "durability_comment": "leverage misread"},
                "future": {"what_must_go_right": "ARPU holds",
                           "what_would_break_it": "margins collapse"}}}
    out = t.fmt_idea(idea, 1)
    for must in ("Past:", "Now:", "Must go right:", "Breaks if:",
                 "durable 72/100", "disagree"):
        true(must in out, f"the card must show {must!r}")
    # the machine's grade and the analyst's disagreement must BOTH appear:
    # a system that hides the conflict is a system that hides its doubt
    true("leverage misread" in out,
         "when the analyst overrides the score, the reason must be shown")
    t._LIFECYCLE_CACHE = None


@test
def telegram_survives_a_lifecycle_block_full_of_holes():
    t = load("send_telegram")
    t._LIFECYCLE_CACHE = {}
    for lc in (None, {}, {"past": None, "present": None, "future": None},
               {"past": {}, "present": {}, "future": {}},
               {"data_gap": "no statements found"}):
        out = t.fmt_idea({"section": "trade", "ticker": "Q.NS",
                          "name": "Q", "entry_zone": [1, 2],
                          "stop_loss": 0.9, "target_1": 1.2,
                          "lifecycle": lc}, 1)
        true("Q.NS" in out, f"card must still render with lifecycle={lc!r}")
    t._LIFECYCLE_CACHE = None


@test
def prompt_and_renderer_agree_on_the_lifecycle_contract():
    """The analyst writes these keys and the renderer reads them. If they
    drift apart, the block silently disappears from the report — which is
    exactly the kind of quiet failure this project keeps getting bitten by."""
    prompt = open(os.path.join(SCRIPTS, "analyst_prompt_daily.md"),
                  encoding="utf-8").read()
    render = open(os.path.join(SCRIPTS, "send_telegram.py"),
                  encoding="utf-8").read()
    for key in ("track_record", "drawdown_behaviour", "valuation_read",
                "balance_sheet", "durability_agree", "flags_addressed",
                "drivers", "what_must_go_right", "what_would_break_it",
                "three_year_view", "data_gap"):
        true(f'"{key}"' in prompt, f"prompt must define {key}")
        true(f"'{key}'" in render or f'"{key}"' in render,
             f"renderer must read {key}")
    weekly = open(os.path.join(SCRIPTS, "analyst_prompt_weekly.md"),
                  encoding="utf-8").read()
    for key in ("deep_dive", "sell_condition", "what_must_go_right"):
        true(f'"{key}"' in weekly, f"weekly prompt must define {key}")
        true(key in render, f"renderer must read weekly {key}")


@test
def lifecycle_skips_assets_with_no_fundamentals():
    """An index or a coin has no income statement. Asking for one wastes the
    run and invites the analyst to invent figures."""
    lc = load("lifecycle")
    import json as _j
    out_dir = os.path.join(ROOT, "out")
    os.makedirs(out_dir, exist_ok=True)
    backup = {}
    for fn, payload in (
            # These are the REAL keys screener.py writes. The first version of
            # this test used invented names, so it passed while the code it
            # guarded was broken — a test that asserts your own assumption
            # instead of the actual contract is worse than no test.
            ("shortlist.json", {"date": "2026-10-12",
                                "india": [{"ticker": "A.NS"}],
                                "us": [{"ticker": "MSFT"}]}),
            ("portfolio.json", {"positions": [{"ticker": "^NSEI"},
                                              {"ticker": "B.NS"}]}),
            ("open_calls.json", [{"ticker": "BTC-USD"}])):
        p = os.path.join(out_dir, fn)
        if os.path.exists(p):
            backup[p] = open(p).read()
        _j.dump(payload, open(p, "w"))
    try:
        t = lc.targets()
        true("BTC-USD" not in t, "crypto has no income statement")
        true("^NSEI" not in t, "an index has no income statement")
        true("A.NS" in t and "B.NS" in t,
             "shortlist AND holdings must both be dossiered")
        true("MSFT" in t,
             "US candidates must be dossiered too — they were silently "
             "skipped, which is why US ideas kept being rejected for "
             "'no lifecycle data'")
        eq(len(t), len(set(t)), "no ticker may be fetched twice")
    finally:
        for p, text in backup.items():
            open(p, "w").write(text)


@test
def lifecycle_reads_the_screener_real_output_keys():
    """Guard the contract itself: if screener.py renames its sections, this
    fails here rather than in a month of thin US research."""
    src = open(os.path.join(SCRIPTS, "screener.py"), encoding="utf-8").read()
    true('"india": screen(' in src and '"us": screen(' in src,
         "screener must still write the india/us sections this expects")
    lc = load("lifecycle")
    # whatever the section is called, a nested ticker must be found
    found = lc._tickers_anywhere(
        {"date": "x", "india": [{"ticker": "A.NS"}],
         "us": [{"ticker": "MSFT"}],
         "someday_new_section": [{"ticker": "C.NS"}]})
    for want in ("A.NS", "MSFT", "C.NS"):
        true(want in found, f"{want} must be discovered regardless of key")


@test
def telegram_output_has_no_lone_surrogates():
    """Regression: a '\\ud83d' escape in a source string crashed the encoder."""
    for name in ("send_telegram", "portfolio", "scorecard", "plan"):
        src = open(os.path.join(SCRIPTS, f"{name}.py"), encoding="utf-8").read()
        try:
            src.encode("utf-8")
        except UnicodeEncodeError as e:
            raise AssertionError(f"{name}.py contains a lone surrogate: {e}")


# =====================================================================
#  lifecycle.py — past / present / future, on synthetic data
# =====================================================================
@test
def lifecycle_cagr_refuses_nonsense():
    lc = load("lifecycle")
    close(lc.cagr(100, 121, 2), 10.0, 0.01)
    eq(lc.cagr(-100, 50, 2), None, "growth from a loss year is meaningless")
    eq(lc.cagr(100, 0, 2), None)
    eq(lc.cagr(None, 100, 2), None)


@test
def lifecycle_trend_detection():
    lc = load("lifecycle")
    eq(lc.trend_of([10.0, 12.0, 14.0]), "expanding")
    eq(lc.trend_of([14.0, 12.0, 9.0]), "compressing")
    eq(lc.trend_of([10.0, 10.2, 10.1]), "flat")
    eq(lc.trend_of([None, None]), "unknown",
       "missing data must say unknown, never guess a trend")


@test
def lifecycle_drawdown_profile_is_honest():
    lc = load("lifecycle")
    try:
        import pandas as pd
    except ImportError:
        return
    # rise to 200, halve to 100, recover to 210
    idx = pd.date_range("2020-01-01", periods=900, freq="D")
    vals = ([100 + i * 0.2 for i in range(500)]          # 100 -> 200
            + [200 - i * 0.5 for i in range(200)]        # 200 -> 100
            + [100 + i * 0.55 for i in range(200)])      # back above 200
    s = pd.Series(vals[:900], index=idx)
    d = lc.drawdown_profile(s)
    close(d["max_drawdown_pct"], -50.0, 2.0,
          "a halving must be reported as a 50% drawdown")
    true(d["recovery_months"] and d["recovery_months"] > 0,
         "recovery time is what decides whether a holder can sit through it")


@test
def lifecycle_durability_score_is_bounded_and_transparent():
    lc = load("lifecycle")
    strong = lc.durability(
        {"revenue_cagr_pct": 20, "op_margin_trend": "expanding",
         "loss_years": 0, "profit_jump_warning": False},
        {"roe_pct": 25, "vs_own_history": "cheap vs own history"},
        {"debt_to_equity": 0.1, "interest_coverage": 20},
        {"max_drawdown_pct": -20})
    weak = lc.durability(
        {"revenue_cagr_pct": -5, "op_margin_trend": "compressing",
         "loss_years": 3, "profit_jump_warning": True},
        {"roe_pct": 2, "vs_own_history": "expensive vs own history"},
        {"debt_to_equity": 3.0, "interest_coverage": 1.0},
        {"max_drawdown_pct": -70})
    true(0 <= strong["score"] <= 100 and 0 <= weak["score"] <= 100,
         "the score must stay inside 0-100")
    true(strong["score"] > weak["score"], "ordering must be sane")
    eq(strong["grade"], "durable")
    eq(weak["grade"], "fragile")
    true(len(strong["components"]) >= 6,
         "every component must be shown so the user can disagree with it")
    # no data at all must not quietly become a passing grade
    none = lc.durability({}, {}, {}, {})
    eq(none["score"], None)
    eq(none["grade"], "unknown")


@test
def lifecycle_flags_the_one_off_profit_pattern():
    lc = load("lifecycle")
    f = lc.flags_of({"profit_jump_warning": True, "loss_years": 0,
                     "op_margin_trend": "flat", "years": ["a", "b"]},
                    {}, {}, {}, {})
    true(any("one-off" in x for x in f),
         "profit doubling on flat revenue must be flagged, not celebrated")


# =====================================================================
#  scorecard / tracker — the measurement honesty layer
# =====================================================================
@test
def scorecard_cumulative_counters_cannot_decrease():
    """Regression: 'all-time' reused a 7-day filter, so the lifetime trade
    count fell week over week. The invariant guard must exist and fire."""
    sc = load("scorecard")
    guard = sc.check_invariants
    eq(guard({"alltime_stats": 70}, {"alltime_stats": 80}), [],
       "a growing lifetime count is normal")
    true(guard({"alltime_stats": 80}, {"alltime_stats": 70}),
         "a FALLING lifetime count must raise an alarm")
    eq(guard({}, {"alltime_stats": 5}), [],
       "a first run has nothing to compare against")
    eq(guard({"alltime_stats": 5}, {"alltime_stats": 5}), [],
       "a quiet week with no closes is not a bug")


@test
def scorecard_stats_window_is_explicit():
    """Regression: 'all-time' was computed with a hard-wired 7-day filter, so
    lifetime figures silently meant 'this week'. The window must be a
    parameter, and the all-time call must pass None."""
    src = open(os.path.join(SCRIPTS, "scorecard.py"), encoding="utf-8").read()
    true("def stats_for(calls: list, since: str | None" in src,
         "stats_for must take an explicit, nullable window")
    true("since=None" in src,
         "the all-time figures must be computed with since=None")


# =====================================================================
#  whole-system guards
# =====================================================================
@test
def advisory_failures_never_block_a_report():
    """The suite's own severity contract. A setup problem must not be the
    reason you get no briefing — that mistake was made once already.

    Checked at source level because the run scripts decide on the exit code,
    and the exit code must be driven by CRITICAL failures only.
    """
    true(ADVISORY, "at least one test must be classified advisory")
    src = open(__file__, encoding="utf-8").read()
    true("return 1 if crit_failed else 0" in src,
         "the exit code must ignore advisory failures")
    for s in ("run_daily.sh", "run_weekly.sh", "run_us.sh"):
        text = open(os.path.join(SCRIPTS, s)).read()
        true("health_warnings.txt" in text,
             f"{s} must carry advisory warnings forward, not swallow them")
    render = open(os.path.join(SCRIPTS, "send_telegram.py"),
                  encoding="utf-8").read()
    true("health_warning_lines" in render,
         "advisory warnings must reach the phone, not just a log file")


# ------------------------------------------------ v3.9: silent data failures
def _fixture_dir(name):
    d = os.path.join(_TMP, name)
    os.makedirs(d, exist_ok=True)
    return d


def _write_json(d, fn, obj):
    import json
    with open(os.path.join(d, fn), "w") as f:
        json.dump(obj, f)


def _lifecycle_fixture(name, n_short=50, holdings=("ADANIENSOL.NS", "TATAGOLD.NS",
                                                   "TATSILV.NS", "TEJASNET.NS",
                                                   "HDFCBANK.NS")):
    lc = load("lifecycle")
    d = _fixture_dir(name)
    lc.OUT = d
    lc.CACHE = os.path.join(d, "cache.json")
    _write_json(d, "shortlist.json", {
        "india": [{"ticker": f"SL{i}.NS"} for i in range(n_short)]})
    _write_json(d, "portfolio.json",
                {"positions": [{"ticker": t} for t in holdings]})
    _write_json(d, "open_calls.json", [{"ticker": "OPEN1.NS"}])
    return lc, list(holdings)


@test
def lifecycle_dossiers_holdings_before_candidates():
    """Regression for the ADANIENSOL gap: shortlist.json was scanned first
    (~50 names), so build(limit=40) truncated every holding away and the
    28.6% position reached the Sunday review with no dossier."""
    lc, held = _lifecycle_fixture("lc_order")
    t = lc.targets()
    for h in held:
        true(h in t, f"holding {h} missing from targets")
    first_candidate = min(i for i, x in enumerate(t) if x.startswith("SL"))
    true(all(t.index(h) < first_candidate for h in held),
         "every holding must precede every shortlist name")
    true(t.index("OPEN1.NS") < first_candidate,
         "open calls must precede shortlist names")
    sel = lc.select(40)
    true(all(h in sel for h in held), "holdings fell out of the limited build")


@test
def lifecycle_limit_never_truncates_real_money():
    lc, held = _lifecycle_fixture("lc_limit")
    sel = lc.select(2)                      # limit below the holdings count
    true(all(h in sel for h in held), "holdings truncated by limit")
    true("OPEN1.NS" in sel, "open call truncated by limit")
    true(not any(x.startswith("SL") for x in sel),
         "no shortlist budget should remain")
    eq(len(lc.select(10)), 10, "limit still bounds the shortlist share")


@test
def lifecycle_reports_uncovered_holdings():
    import contextlib
    import io
    lc, held = _lifecycle_fixture("lc_gap", n_short=3)

    def fake(tk):
        if tk == "ADANIENSOL.NS":
            raise RuntimeError("boom")
        return {"ticker": tk, "sector": "X", "present": {}}
    lc.dossier = fake
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        doc = lc.build(limit=60)
    unc = doc["uncovered_holdings"]
    true("ADANIENSOL.NS" in unc, "failed holding must be listed")
    true("fetch failed" in unc["ADANIENSOL.NS"], "reason must say why")
    true("[lifecycle] WARN: no dossier for holding ADANIENSOL.NS"
         in buf.getvalue(), "gap must be printed loudly")
    true("HDFCBANK.NS" not in unc, "covered holdings must not be listed")


def _premium_fixture(name, rows):
    c = load("costs")
    d = _fixture_dir(name)
    if rows is not None:
        _write_json(d, "intl.json", {"etf_premiums": rows})
    c.OUT = d
    return c


@test
def costs_unknown_etf_premium_blocks_publication():
    """Regression: all three watched ETFs showed UNKNOWN and nothing stopped
    them. An unverifiable premium must drop the idea."""
    c = _premium_fixture("prem_unknown", [
        {"ticker": "MON100.NS", "premium_pct": None,
         "nav_source": "name_unmatched"}])
    v = c.intl_etf_premium_verdict(_idea(ticker="MON100.NS"))
    true(v, "unknown premium must be rejected")
    true("cannot verify" in v and "unknown" in v, "reason: " + v)
    missing = _premium_fixture("prem_nofile", None)
    true(missing.intl_etf_premium_verdict(_idea(ticker="MON100.NS")),
         "missing intl.json must be rejected")


@test
def costs_high_etf_premium_blocks_publication():
    c = _premium_fixture("prem_high", [
        {"ticker": "MON100.NS", "premium_pct": 15.3}])
    true("exceeds" in c.intl_etf_premium_verdict(_idea(ticker="MON100.NS")),
         "premium above the cap must be rejected")


@test
def costs_normal_etf_premium_passes():
    c = _premium_fixture("prem_ok", [
        {"ticker": "MON100.NS", "premium_pct": 0.8}])
    eq(c.intl_etf_premium_verdict(_idea(ticker="MON100.NS")), "",
       "premium inside the cap must pass")


@test
def costs_premium_gate_ignores_non_watchlist_tickers():
    c = _premium_fixture("prem_other", None)
    eq(c.intl_etf_premium_verdict(_idea(ticker="RELIANCE.NS")), "",
       "an ordinary equity must be unaffected, even with no intl.json")


@test
def costs_premium_gate_appears_in_the_funnel():
    c = load("costs")
    true("intl_premium" in c.GATE_LABELS, "GATE_LABELS needs the key")
    eq(c.gate_of("MON100.NS (intl premium: unknown (NAV unmatched))"),
       "intl_premium")


@test
def costs_premium_gate_respects_its_flag():
    c = _premium_fixture("prem_flag", [
        {"ticker": "MON100.NS", "premium_pct": None}])
    saved = dict(c.ICFG)
    try:
        c.ICFG["block_unknown_premium"] = False
        eq(c.intl_etf_premium_verdict(_idea(ticker="MON100.NS")), "",
           "flag off: unknown premium passes")
        c.ICFG["block_unknown_premium"] = True
        true(c.intl_etf_premium_verdict(_idea(ticker="MON100.NS")),
             "flag on: unknown premium blocks")
    finally:
        c.ICFG.clear()
        c.ICFG.update(saved)
    eq(c.ICFG.get("block_unknown_premium"), True,
       "config.yaml must default block_unknown_premium to true")


@test
def prompts_cover_unknown_etf_premium():
    for fn in ("analyst_prompt_daily.md", "analyst_prompt_us.md"):
        text = open(os.path.join(SCRIPTS, fn)).read()
        true("premium is UNKNOWN" in text and "UNAVAILABLE today" in text,
             f"{fn} must tell the analyst an UNKNOWN premium means unavailable")
        true("uncovered_holdings" in text,
             f"{fn} must describe lifecycle uncovered_holdings")


@test
def intl_parses_amfi_eight_column_rows_and_matches_names():
    """Regression: NAV was read from column 4 (the empty plan field), so zero
    NAVs loaded and every ETF was UNKNOWN while the fetch was healthy."""
    i = load("intl")
    txt = ("Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;Net Asset Value;Date\r\n"
           "114984;INF247L01AP3;-;Motilal Oswal Nasdaq 100 ETF;;;270.8682;16-Oct-2026\r\n"
           "149169;INF769K01HP3;-;Mirae Asset S&P 500 Top 50 ETF;;;67.1161;16-Oct-2026\r\n"
           "149170;INF769K01HR9;-;Mirae Asset S&P 500 Top 50 ETF Fund of Fund;Direct Plan;Growth;37.5;16-Oct-2026\r\n")
    navs = i.parse_amfi(txt)
    eq(len(navs), 3, "all three rows must parse")
    eq(i.match_nav("mirae asset s&p 500 top 50 etf", navs)[0], 67.1161,
       "must pick the ETF, not its fund-of-fund sibling")
    eq(i.match_nav("Motilal Oswal NASDAQ-100 ETF", navs)[0], 270.8682,
       "case and punctuation must not defeat the match")
    nav, near = i.match_nav("motilal oswal nasdaq 200 etf", navs)
    eq(nav, None)
    true(near, "near misses must be offered for a stale nav_name")


@test
def critical_tests_depend_only_on_code():
    """The rule that stops this suite blocking reports for the wrong reason.

    A CRITICAL test may read code and config — scripts/, config.yaml, the
    suite itself — because if those are wrong the numbers are wrong. It may
    NOT depend on a data file, on git state, on the network, or on anything
    else about the environment: those can be missing, stale or mid-upgrade
    without making today's arithmetic incorrect, and blocking the briefing
    over them is a worse failure than the thing being reported.

    This is enforced mechanically because I got it wrong twice: once on a
    gitignore check, once on a holiday CSV. A rule in a comment does not
    survive the third time.
    """
    import inspect
    SUBPROCESS_FIXTURE_TESTS = {"docs_gate_exits_clean_when_headless"}
    FORBIDDEN = (
        ('join(ROOT, "data"', "reads a data file"),
        ("load_holidays(", "reads a holiday CSV"),
        ("subprocess", "shells out — git, network or environment"),
        ("requests.", "touches the network"),
        ("urllib", "touches the network"),
    )
    offenders = []
    for name, fn in TESTS:
        if name in ADVISORY or name == "critical_tests_depend_only_on_code":
            continue      # advisory tests may do all of this; so may this one
        try:
            src = inspect.getsource(fn)
        except OSError:
            continue
        # a test is allowed to NEUTRALISE a data dependency, which is what
        # mocking load_holidays to return nothing does
        if "mc.load_holidays = lambda" in src:
            src = src.replace("load_holidays(", "")
        for needle, why in FORBIDDEN:
            # runs the hook script against a temp-dir fixture, never real data
            if needle == "subprocess" and name in SUBPROCESS_FIXTURE_TESTS:
                continue
            if needle in src:
                offenders.append(f"{name}: {why} ({needle})")
    eq(offenders, [],
       "these CRITICAL tests depend on the environment and must be marked "
       "@advisory instead")


@test
def health_warnings_render_without_a_file():
    t = load("send_telegram")
    path = os.path.join(ROOT, "out", "health_warnings.txt")
    saved = open(path).read() if os.path.exists(path) else None
    try:
        if saved is not None:
            os.remove(path)
        eq(t.health_warning_lines(), [], "no file means no noise")
        os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
        open(path, "w").write("env_file_is_not_tracked_by_git\n")
        lines = t.health_warning_lines()
        true(any("BotFather" in x for x in lines),
             "a known advisory must render its actual fix, not its test name")
        open(path, "w").write("some_future_check\n")
        true(any("some_future_check" in x for x in t.health_warning_lines()),
             "an unknown advisory must still be reported")
        open(path, "w").write("")
        eq(t.health_warning_lines(), [], "an empty file means no warnings")
    finally:
        if saved is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            open(path, "w").write(saved)


# =====================================================================
#  market_calendar.py — the US session in IST, across DST
# =====================================================================
@test
def us_open_in_ist_shifts_with_american_daylight_saving():
    """India has no DST and the US does, so the US open MOVES in IST:
    19:00 in summer, 20:00 in winter. A fixed cron line is wrong for about
    five months of the year."""
    mc = load("market_calendar")
    summer = mc.us_open_ist(dt_date("2026-10-12"))        # EDT
    winter = mc.us_open_ist(dt_date("2026-11-02"))        # EST
    eq(summer.strftime("%H:%M"), "19:00", "EDT open in IST")
    eq(winter.strftime("%H:%M"), "20:00", "EST open in IST")
    # close lands after midnight IST, i.e. the NEXT calendar day
    close = mc.us_close_ist(dt_date("2026-10-12"))
    eq(close.strftime("%H:%M"), "01:30")
    true(close.date() > dt_date("2026-10-12"),
         "the US close falls on the next IST day")


@test
def us_dst_rule_matches_the_tz_database():
    """The fallback rule exists because proot images sometimes ship without
    tzdata. If the two ever disagree, the schedule silently slips an hour."""
    mc = load("market_calendar")
    if mc.ny_tz() is None:
        return                                   # nothing to compare against
    import datetime as d
    day = dt_date("2026-01-01")
    checked = 0
    while day < dt_date("2027-12-31"):
        offset = d.datetime.combine(day, d.time(12), mc.ny_tz()).utcoffset()
        tz_says_dst = offset == d.timedelta(hours=-4)
        eq(mc._us_is_dst(day), tz_says_dst, f"DST mismatch on {day}")
        checked += 1
        day += d.timedelta(days=11)
    true(checked > 50, "the comparison must actually cover the period")


@test
def us_gate_lets_exactly_one_cron_slot_through():
    """Cron fires 17:30 and 18:30 IST; only the slot that is really ~90 min
    before the open may proceed, so the schedule self-corrects on the DST
    changeover with no edit."""
    mc = load("market_calendar")
    import datetime as d

    def at(day, hhmm):
        return d.datetime.combine(dt_date(day), d.time.fromisoformat(hhmm),
                                  mc.IST)

    # a summer trading day: the 17:30 slot runs, the 18:30 slot stands down
    ok_a, _ = mc.us_gate_decision(at("2026-10-12", "17:30"))
    ok_b, _ = mc.us_gate_decision(at("2026-10-12", "18:30"))
    true(ok_a and not ok_b, "summer: only the 17:30 slot may run")

    # a winter trading day: the other way round
    ok_a, _ = mc.us_gate_decision(at("2026-11-02", "17:30"))
    ok_b, _ = mc.us_gate_decision(at("2026-11-02", "18:30"))
    true(ok_b and not ok_a, "winter: only the 18:30 slot may run")

    # never two runs on the same day, whichever season
    for day in ("2026-10-12", "2026-11-02", "2027-03-15", "2027-01-05"):
        fired = sum(1 for t in ("17:30", "18:30")
                    if mc.us_gate_decision(at(day, t))[0])
        eq(fired, 1, f"exactly one slot must fire on {day}")


@test
def us_gate_respects_weekends_and_us_holidays():
    mc = load("market_calendar")
    import datetime as d

    def at(day, hhmm="18:30"):
        return d.datetime.combine(dt_date(day), d.time.fromisoformat(hhmm),
                                  mc.IST)
    for closed, why in (("2026-10-10", "Saturday"), ("2026-10-11", "Sunday"),
                        ("2026-11-26", "Thanksgiving"),
                        ("2026-12-25", "Christmas")):
        ok, reason = mc.us_gate_decision(at(closed))
        true(not ok, f"must not run on {why}")
        true("closed" in reason.lower(), f"reason must say why ({why})")
    # an early close is still a trading day — the pre-open run applies.
    # Computed from the rule, so this holds with no data files present.
    s = mc.us_session(dt_date("2026-11-27"))
    true(s["trading_day"], "day after Thanksgiving is a trading day")
    true(s["early_close"], "...but a 13:00 ET short session")


@test
def us_calendar_is_computed_not_looked_up():
    """The NYSE calendar follows rules, so it is derived in code. A missing,
    stale or un-upgraded CSV must never change whether a run happens — that
    exact dependency blocked a report once already."""
    mc = load("market_calendar")
    real = mc.load_holidays
    try:
        mc.load_holidays = lambda name: set()        # pretend no data files
        h26 = mc.nyse_holidays(2026)
        eq(len(h26), 10, "NYSE closes ten full days a year")
        for iso, name in (("2026-01-01", "New Year's Day"),
                          ("2026-04-03", "Good Friday"),
                          ("2026-11-26", "Thanksgiving"),
                          ("2026-12-25", "Christmas")):
            true(dt_date(iso) in h26, f"{name} must be computed")
        # weekend shifting: Jul 4 2026 is a Saturday -> observed Friday Jul 3
        true(dt_date("2026-07-03") in h26,
             "a Saturday holiday moves to the Friday")
        # and the gate still refuses to run, with no CSV anywhere
        import datetime as d
        ok, why = mc.us_gate_decision(
            d.datetime.combine(dt_date("2026-11-26"), d.time(18, 30), mc.IST))
        true(not ok and "closed" in why.lower(),
             "Thanksgiving must be caught by the computed calendar alone")
        s = mc.us_session(dt_date("2026-11-27"))
        true(s["early_close"], "early closes are computed too")
    finally:
        mc.load_holidays = real


@advisory
def holiday_csv_overrides_look_sane_if_present():
    """The CSVs are now an optional ADDITION for unscheduled closures only.
    Advisory, because the computed calendar is what the run depends on."""
    mc = load("market_calendar")
    nse = mc.load_holidays("nse_holidays.csv")
    true(len(nse) >= 10,
         f"NSE holidays cannot be computed from rules and must be "
         f"maintained — found only {len(nse)}. Verify against the NSE "
         f"circular each January.")
    hol = mc.load_holidays("us_holidays.csv")
    if hol:
        computed = {d.isoformat() for d in mc.nyse_holidays(2026)}
        extra = {x for x in hol if x.startswith("2026")} - computed
        true(not extra,
             f"us_holidays.csv adds dates the rules do not predict: "
             f"{sorted(extra)} — correct if these are unscheduled closures, "
             f"otherwise remove them")


@test
def india_and_us_have_separate_regimes():
    """The bug this fixes: ONE regime computed from NIFTY gated every market,
    so a falling Indian index silently blocked every US idea — destroying
    the diversification the LRS account exists to provide."""
    src = open(os.path.join(SCRIPTS, "screener.py"), encoding="utf-8").read()
    true('"regimes": regimes' in src,
         "market_context must carry a per-market regimes block")
    true('"^GSPC": ("us"' in src,
         "the US regime must be derived from the S&P 500, not NIFTY")
    true('"^NSEI": ("india"' in src, "the India regime comes from NIFTY")
    true('"regime_mechanical": regime' in src,
         "the old single regime stays for backward compatibility")
    prompt = open(os.path.join(SCRIPTS, "analyst_prompt_daily.md"),
                  encoding="utf-8").read()
    true("regimes.india" in prompt and "regimes.us" in prompt,
         "the daily prompt must gate each market on its own regime")
    true("NEVER block a US idea because India is bearish" in prompt,
         "the cross-market rule must be stated explicitly")


@test
def us_run_is_wired_end_to_end():
    """A second scheduled run has many moving parts; check they all exist."""
    true(os.path.exists(os.path.join(SCRIPTS, "analyst_prompt_us.md")),
         "the US prompt must exist")
    sh = open(os.path.join(SCRIPTS, "run_us.sh")).read()
    for must, why in (
            ("market_calendar.py us_gate", "the slot gate must run first"),
            ("analyst_prompt_us.md", "it must use the US prompt"),
            ("report_us.json", "it must write a separate report file"),
            ("screener.py --force", "it must rescan: morning US rows are stale"),
            ("send_telegram.py us", "it must send through the US renderer"),
            (".venv/bin/activate", "cron has no shell profile")):
        true(must in sh, f"run_us.sh: {why}")
    # the US report must never be overwritten by the India run, or vice versa
    daily_sh = open(os.path.join(SCRIPTS, "run_daily.sh")).read()
    true("report_us.json" not in daily_sh,
         "the India run must not touch the US report")
    prompt = open(os.path.join(SCRIPTS, "analyst_prompt_us.md"),
                  encoding="utf-8").read()
    true("out/report_us.json" in prompt,
         "the US prompt must name its own output file")
    for must in ("730", "Schedule FA", "long-only", "regimes.us"):
        true(must in prompt, f"the US prompt must cover {must}")
    t = load("send_telegram")
    true(hasattr(t, "us_daily"), "the US renderer must exist")
    true('"us", "us_daily"' in open(
        os.path.join(SCRIPTS, "send_telegram.py"), encoding="utf-8").read(),
        "the 'us' CLI mode must be dispatched")


@test
def enrichers_accept_an_alternate_report_file():
    """The US run reuses the same cost/tax/tracker code on a different file.
    If --report is ignored, it would silently enrich the morning report
    instead — and publish the India numbers in the US message."""
    for mod in ("costs", "plan", "tracker"):
        m = load(mod)
        true(hasattr(m, "report_path"), f"{mod} must support --report")
        saved = list(sys.argv)
        try:
            sys.argv = [mod, "enrich", "--report", "report_us.json"]
            true(m.report_path().endswith("report_us.json"),
                 f"{mod} must honour --report")
            sys.argv = [mod, "enrich"]
            true(m.report_path().endswith("report.json"),
                 f"{mod} must default to report.json")
            # a path must never escape the out/ directory
            sys.argv = [mod, "enrich", "--report", "../../etc/passwd"]
            true("etc" not in m.report_path() or
                 m.report_path().startswith(m.OUT),
                 f"{mod} must not follow a path outside out/")
        finally:
            sys.argv = saved


@test
def every_script_compiles():
    """A syntax error at 07:15 is a day with no briefing. Catch it here."""
    import py_compile
    bad = []
    for f in sorted(os.listdir(SCRIPTS)):
        if not f.endswith(".py"):
            continue
        try:
            py_compile.compile(os.path.join(SCRIPTS, f), doraise=True,
                               cfile=os.path.join(_TMP, f + "c"))
        except Exception as e:                       # noqa: BLE001
            bad.append(f"{f}: {e}")
    eq(bad, [], "scripts failed to compile")


@test
def config_rates_are_present_and_sane():
    """A typo'd rate silently corrupts every money figure downstream."""
    import yaml
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
    tax = cfg["costs"]["tax"]
    for k in ("stcg_equity_pct", "ltcg_equity_pct", "crypto_pct",
              "nonequity_etf_short_pct", "nonequity_etf_long_pct"):
        true(k in tax, f"missing tax rate: {k}")
        true(0 < tax[k] < 60, f"{k} = {tax[k]} is outside any plausible range")
    true(tax["crypto_pct"] > tax["ltcg_equity_pct"],
         "crypto must be taxed harder than equity LTCG — it is")
    geo = cfg["geometry"]
    true(0 < geo["target_max_x_expected"] <= 1.0)
    true(geo["stop_min_x_atr"] >= 1.0,
         "a stop inside 1 ATR is noise, not risk management")
    true(cfg["costs"]["fx"]["usd_inr_fallback"] > 50,
         "an FX fallback near zero would make US tax figures nonsense")


@test
def no_secrets_in_code_files():
    """A credential pasted into a script or config gets committed and stays in
    git history forever. `.env` is deliberately NOT scanned — that is where
    secrets are SUPPOSED to live, and it is gitignored. Whether git is
    actually ignoring it is checked separately, below."""
    import re
    CODE = (".py", ".sh", ".yaml", ".yml", ".txt")
    ALL = CODE + (".md",)
    patterns = [
        # A real token or key has a fixed shape, so it is unmistakable even in
        # documentation — scan everything for these.
        (re.compile(r"\d{8,10}:[A-Za-z0-9_-]{30,}"), "Telegram bot token", ALL),
        (re.compile(r"sk-ant-[A-Za-z0-9-]{20,}"), "Anthropic API key", ALL),
        # A passphrase has no shape, so only a real assignment in code or
        # config counts. Documentation must be free to SHOW the variable with
        # an example value without failing the suite — otherwise the test
        # teaches you to stop documenting things.
        (re.compile(r"STATE_PASSPHRASE\s*=\s*(?!['\"]?(<|your|xxx|\.\.\.|\$|\s*$))"
                    r"['\"]?[A-Za-z0-9!@#%^&*_+-]{8,}"), "state passphrase", CODE),
    ]
    offenders = []
    skip_dirs = {".git", ".venv", "out", "__pycache__", "node_modules"}
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fn in files:
            # .env and .env.example are excluded on purpose: the first holds
            # your real secrets by design, the second holds placeholders.
            if fn.startswith(".env") or not fn.endswith(ALL):
                continue
            path = os.path.join(dirpath, fn)
            try:
                text = open(path, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for rx, what, exts in patterns:
                if fn.endswith(exts) and rx.search(text):
                    offenders.append(f"{what} in {os.path.relpath(path, ROOT)}")
    eq(offenders, [], "credentials found in code or config")


@advisory
def env_file_is_not_tracked_by_git():
    """`.gitignore` does NOT untrack a file that was already committed. If
    `.env` went in before the ignore rule, the bot token is in git history —
    private repo or not — and the only real fix is to rotate the token."""
    import subprocess
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return                                   # no repo here, nothing to leak
    gi = os.path.join(ROOT, ".gitignore")
    true(os.path.exists(gi) and ".env" in open(gi).read(),
         ".gitignore must list .env")
    try:
        r = subprocess.run(["git", "ls-files", "--error-unmatch", ".env"],
                           cwd=ROOT, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return
    true(r.returncode != 0,
         "SECRET LEAK: .env is tracked by git. Run:\n"
         "       git rm --cached .env && git commit -m 'untrack .env'\n"
         "     then ROTATE the bot token in @BotFather — it is in history.")


@test
def api_key_is_never_set_by_our_own_code():
    """Setting ANTHROPIC_API_KEY would bill the API instead of the Pro plan."""
    offenders = []
    for dirpath, dirs, files in os.walk(SCRIPTS):
        for fn in files:
            if not fn.endswith((".py", ".sh")):
                continue
            text = open(os.path.join(dirpath, fn), encoding="utf-8",
                        errors="ignore").read()
            for line in text.splitlines():
                s = line.strip()
                if s.startswith("#"):
                    continue
                if "ANTHROPIC_API_KEY=" in s or 'ANTHROPIC_API_KEY"]' in s:
                    if "unset" in s or "del " in s:
                        continue
                    offenders.append(f"{fn}: {s[:70]}")
    eq(offenders, [], "code must never set ANTHROPIC_API_KEY")


@test
def cron_installs_both_us_slots():
    """Both DST slots must be installed, because the gate — not cron — picks
    which one runs. Installing only one breaks for five months a year."""
    sh = open(os.path.join(ROOT, "cron", "setup_cron.sh")).read()
    true("30 17 * * 1-5" in sh and "30 18 * * 1-5" in sh,
         "both 17:30 and 18:30 IST slots must be scheduled")
    true(sh.count("run_us.sh") >= 2, "both slots must call run_us.sh")
    true("15 7  * * 1-5" in sh or "15 7 * * 1-5" in sh,
         "the India 07:15 run must still be scheduled")
    true("run_weekly.sh" in sh, "the Sunday review must still be scheduled")


@test
def run_scripts_activate_their_virtualenv():
    """Regression: cron does not source .bashrc, so every run failed."""
    for s in ("run_daily.sh", "run_weekly.sh", "run_us.sh"):
        text = open(os.path.join(SCRIPTS, s)).read()
        true(".venv/bin/activate" in text,
             f"{s} must activate its venv — cron has no shell profile")


@test
def no_bsd_only_stat_flags():
    """Regression: `stat -c` is GNU-only and broke on macOS."""
    for dirpath, dirs, files in os.walk(SCRIPTS):
        for fn in files:
            if not fn.endswith(".sh"):
                continue
            text = open(os.path.join(dirpath, fn)).read()
            true("stat -c" not in text,
                 f"{fn} uses GNU-only `stat -c`; use Python getmtime instead")


# =====================================================================
#  ipo.py — separate rupee budget, open applications, /ipo commands
# =====================================================================
_IPO_ABS = {"budget_mode": "absolute", "max_application_inr": 20000,
            "max_position_pct": 25, "require_wallet_cash": True,
            "max_concurrent_applications": 1, "blocked_days": 7}


def _issue(name="ALPHA", lo=258, hi=271, lot=55, sub=None, verdict="NEUTRAL"):
    return {"name": name, "price_band_low": lo, "price_band_high": hi,
            "lot_size": lot, "retail_subscription_x": sub,
            "verdict": verdict}


def _ipo_mod(tmp: str):
    ipo = load("ipo")
    ipo.APPS_PATH = os.path.join(tmp, "ipo_applications.json")
    return ipo


@test
def ipo_absolute_budget_makes_a_15k_lot_sizeable():
    ipo = load("ipo")
    a = ipo.assess(_issue(), 24000, 25000, [], cfg=_IPO_ABS)
    eq(a["affordability"], "SIZEABLE")
    eq(a["lots_recommended"], 1)
    eq(a["lot_cost_inr"], 14905)
    true(a["affordable"], "a sizeable issue must be marked affordable")


@test
def ipo_lot_above_budget_is_not_sizeable():
    ipo = load("ipo")
    a = ipo.assess(_issue(hi=200, lot=110), 24000, 25000, [], cfg=_IPO_ABS)
    eq(a["affordability"], "NOT SIZEABLE")
    true("₹20,000" in a["affordability_reason"],
         "the reason must name the budget it was measured against")
    true(not a["affordable"])


@test
def ipo_wallet_shortfall_is_reported_in_rupees():
    ipo = load("ipo")
    a = ipo.assess(_issue(), 24000, 10000, [], cfg=_IPO_ABS)
    eq(a["affordability"], "FUND WALLET FIRST")
    eq(a["shortfall_inr"], 4905)
    true("/deposit" in a["affordability_reason"], "must hint at /deposit")


@test
def ipo_unset_wallet_does_not_block_or_pretend():
    with __import__("tempfile").TemporaryDirectory() as tmp:
        ipo = load("ipo")
        a = ipo.assess(_issue(), 24000, None, [], cfg=_IPO_ABS)
        eq(a["affordability"], "SIZEABLE",
           "an unset wallet must not block the verdict")
        true("Wallet not set" in (a["wallet_note"] or ""),
             "and must say the cash was not checked")
        # None means never deposited; a wallet drained to zero is still set
        p, _conn = _temp_db(tmp)
        ipo._load_script = lambda name: p
        eq(ipo.wallet_inr(), None, "no cash rows -> unset")
        p.record_cash(5000, "INR", "DEPOSIT")
        p.record_cash(-5000, "INR", "BUY")
        eq(ipo.wallet_inr(), 0.0, "a zeroed wallet is set, not unset")


@test
def ipo_concurrent_application_holds_the_budget():
    import datetime as d
    with __import__("tempfile").TemporaryDirectory() as tmp:
        ipo = _ipo_mod(tmp)
        ipo.record_application("ALPHA", 14905, today=d.date(2026, 10, 1))
        held = ipo.open_applications(d.date(2026, 10, 3))
        a = ipo.assess(_issue("BETA"), 24000, 25000, held, cfg=_IPO_ABS)
        eq(a["affordability"], "BUDGET IN USE")
        true("ALPHA" in a["affordability_reason"]
             and "2026-10-08" in a["affordability_reason"],
             "must say which IPO holds the cash and when it frees up")
        later = ipo.open_applications(d.date(2026, 10, 9))
        eq(later, [], "a passed release_by date counts as released")
        b = ipo.assess(_issue("BETA"), 24000, 25000, later, cfg=_IPO_ABS)
        eq(b["affordability"], "SIZEABLE")
        # re-checking the issue you already applied to is not 'another' one
        c = ipo.assess(_issue("alpha"), 24000, 25000, held, cfg=_IPO_ABS)
        eq(c["affordability"], "SIZEABLE")
        # the sweep persists the auto-release and reports it exactly once
        eq([x["name"] for x in ipo.sweep_applications(d.date(2026, 10, 9))],
           ["ALPHA"])
        ipo.mark_release_notes_reported()
        eq(ipo.sweep_applications(d.date(2026, 10, 9)), [])


@test
def ipo_recommends_one_lot_when_retail_is_oversubscribed():
    ipo = load("ipo")
    two_fit = _issue(hi=150, lot=60, sub=3.0)         # lot Rs 9,000
    a = ipo.assess(two_fit, 24000, 25000, [], cfg=_IPO_ABS)
    eq(a["max_lots"], 2)
    eq(a["lots_recommended"], 1)
    true("lottery" in a["retail_note"], "the card must explain why 1 lot")
    under = ipo.assess(_issue(hi=150, lot=60, sub=0.8), 24000, 25000, [],
                       cfg=_IPO_ABS)
    eq(under["lots_recommended"], 2, "undersubscribed: extra lots are filled")
    unknown = ipo.assess(_issue(hi=150, lot=60, sub=None), 24000, 25000, [],
                         cfg=_IPO_ABS)
    eq(unknown["lots_recommended"], 1, "unknown demand is treated as likely")


@test
def ipo_concentration_is_shown_but_does_not_block_in_absolute_mode():
    ipo = load("ipo")
    a = ipo.assess(_issue(), 24000, 25000, [], cfg=_IPO_ABS)    # 62% of book
    eq(a["affordability"], "SIZEABLE")
    true("62%" in a["concentration_note"]
         and "25% single-name cap" in a["concentration_note"]
         and "listing-day exit" in a["concentration_note"],
         "the concentration line must be present")
    small = ipo.assess(_issue(hi=100, lot=50), 100000, 25000, [],
                       cfg=_IPO_ABS)
    eq(small["concentration_note"], None, "no line when under the cap")


@test
def ipo_percent_mode_matches_old_behaviour():
    ipo = load("ipo")
    pct = dict(_IPO_ABS, budget_mode="percent")

    def old(lot_cost, capital, problems, verdict):
        if lot_cost > capital * 25 / 100:
            return "NOT SIZEABLE FOR YOU"
        return "DATA UNRELIABLE — VERIFY" if problems else verdict

    for hi, lot, problems in ((271, 55, []), (100, 50, []), (100, 50, ["x"]),
                              (271, 20, [])):
        i = _issue(hi=hi, lot=lot, verdict="AVOID")
        a = ipo.assess(i, 24000, 25000, [], problems, cfg=pct)
        eq(a["verdict_final"], old(hi * lot, 24000, problems, "AVOID"),
           f"percent mode drifted for lot {hi * lot}")
        eq(a["affordable"], hi * lot <= 6000)
        eq(a["lots_recommended"], 1)
    # an open application must not matter in percent mode
    held = [{"name": "ZED", "amount_blocked": 1, "release_by": "2099-01-01"}]
    eq(ipo.assess(_issue(hi=100, lot=50), 24000, 25000, held,
                  cfg=pct)["verdict_final"], "NEUTRAL")


@test
def ipo_upper_band_is_always_used():
    ipo = load("ipo")
    a = ipo.assess(_issue(lo=258, hi=271, lot=55), 24000, 25000, [],
                   cfg=_IPO_ABS)
    eq(a["lot_cost_inr"], 14905)
    eq(a["funds_blocked_inr"], 14905)
    true(a["lot_cost_inr"] != 14190, "lower band must never price a lot")


@test
def ipo_trading_days_skip_weekends_and_holidays():
    import datetime as d
    ipo = load("ipo")
    # Fri 2026-10-02 bought; Sat/Sun skipped; Mon Oct 5 is day 1
    eq(ipo.trading_days_since("2026-10-02", d.date(2026, 10, 5)), 1)
    eq(ipo.trading_days_since("2026-10-02", d.date(2026, 10, 16)), 10)
    eq(ipo.trading_days_since("2026-10-02", d.date(2026, 10, 16),
                              {"2026-10-07"}), 9, "holidays are not days")


@test
def portfolio_ipo_allotted_registers_a_buy():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p, conn = _temp_db(tmp)
        ipo = _ipo_mod(tmp)
        pf = load("portfolio")
        pf.DB, pf._PLAN_MOD, pf._IPO_MOD = p.PDB, p, ipo
        pf.handle("/deposit 25000")
        pf.handle("/ipo applied X 14905")
        eq(len(ipo.open_applications()), 1)
        reply = pf.handle("/ipo allotted X 55 271")
        true(reply.startswith("✅"), reply)
        row = conn.execute("SELECT * FROM txns").fetchall()
        eq(len(row), 1)
        t = conn.execute("SELECT side, purpose, qty, price FROM txns"
                         ).fetchone()
        eq(tuple(t), ("BUY", "ipo", 55.0, 271.0))
        fees = p.fees_for(p.asset_class("X.NS", "INR"), 14905, "BUY")["total"]
        close(p.cash_balance()["INR"], 25000 - 14905 - fees, 0.01,
              "wallet must move by price plus fees")
        eq(ipo.open_applications(), [], "the application must be closed")
        # a failed buy must leave the application open
        pf.handle("/ipo applied Y 9000")
        bad = pf.handle("/ipo allotted Y abc 271")
        true(not bad.startswith("✅"))
        eq([a["name"] for a in ipo.open_applications()], ["Y"])
        pf.handle("/ipo released Y")
        eq(ipo.open_applications(), [])


@test
def config_ipo_budget_keys_are_sane():
    ic = load("ipo").IPO_CFG
    true(ic.get("max_application_inr", 0) > 0, "budget must be positive")
    true(ic.get("budget_mode") in ("absolute", "percent"),
         "budget_mode must be 'absolute' or 'percent'")
    true(ic.get("max_concurrent_applications", 0) >= 1,
         "at least one application must be allowed")
    true(ic.get("max_position_pct"), "percent mode needs max_position_pct")
    true(ic.get("blocked_days", 0) > 0 and
         ic.get("listing_window_trading_days", 0) > 0)


# =====================================================================
#  portfolio.py — list / delete / restore, soft delete, help registry
# =====================================================================
def _pf_env(tmp: str):
    """portfolio.py wired to a throwaway ledger, wallet and IPO file."""
    p, conn = _temp_db(tmp)
    ipo = _ipo_mod(tmp)
    pf = load("portfolio")
    pf.DB, pf._PLAN_MOD, pf._IPO_MOD = p.PDB, p, ipo
    pf.OUT = tmp
    pf.ROLE_FILE = os.path.join(tmp, "device_role")
    return pf, p, conn, ipo


def _inr(p) -> float:
    return p.cash_balance().get("INR", 0.0)


def _live(conn, table="txns") -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE voided_at IS NULL"
                        ).fetchone()[0]


@test
def delete_trade_voids_its_cash_mirror():
    """Regression: /delete used to remove the trade and leave its cash row,
    so the wallet stayed debited for a purchase that no longer existed."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/deposit 25000")
        before = _inr(p)
        pf.handle("/buy RELIANCE 2 1400 invest")
        true(_inr(p) < before, "the buy must debit the wallet")
        link = conn.execute("SELECT txn_id FROM cash_txns WHERE kind='BUY'"
                            ).fetchone()
        eq(link[0], 1, "the cash mirror must carry the trade's id")
        reply = pf.handle("/delete T1 confirm")
        close(_inr(p), before, 0.001, "wallet must return to pre-buy")
        true("C2" in reply, "the reply must name the voided cash row")
        eq(conn.execute("SELECT COUNT(*) FROM txns").fetchone()[0], 1,
           "soft delete: the row stays on disk")


@test
def deleted_trade_is_excluded_everywhere():
    import json, tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/buy TCS 10 3500 invest")
        pf.handle("/sell TCS 4 3600")
        before = p.realised_this_fy()
        true(before["sales"] == 1 and before["buckets"]["indian_equity_st"] > 0,
             "fixture must produce a realised gain")
        pf.handle("/delete T2 confirm")                   # void the sale
        after = p.realised_this_fy()
        eq(after["sales"], 0, "a voided sale is not a sale")
        eq(after["buckets"]["indian_equity_st"], 0.0,
           "a voided sale must not count towards tax")
        eq(sum(l["qty"] for l in pf.lots_for("TCS.NS")), 10.0)
        pf.handle("/delete T1 confirm")                   # now the buy
        eq(pf.positions(with_prices=False), [], "no position")
        eq(pf.lots_for("TCS.NS"), [], "no FIFO lot")
        eq(p.open_lots("TCS.NS"), [], "plan.py sees no lot either")
        pf.export()
        with open(os.path.join(tmp, "portfolio.json")) as f:
            eq(json.load(f)["positions"], [], "not in portfolio.json")


@test
def delete_refuses_to_break_fifo():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/buy TCS 10 3500 invest")
        pf.handle("/sell TCS 6 3600")
        for text in ("/delete T1", "/delete T1 confirm"):
            r = pf.handle(text)
            true("T2" in r and "Delete T2 first" in r, r)
        eq(_live(conn), 2, "nothing may change when refused")


@test
def delete_requires_confirm():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/deposit 25000")
        pf.handle("/buy TCS 2 3500 invest")
        bal = _inr(p)
        r = pf.handle("/delete T1")
        true("/delete T1 confirm" in r, "preview must give the exact confirm")
        eq(_live(conn), 1)
        eq(_live(conn, "cash_txns"), 2)
        eq(_inr(p), bal)


@test
def restore_reverses_delete():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/deposit 25000")
        pf.handle("/buy TCS 2 3500 invest")
        pos, bal = pf.positions(with_prices=False), _inr(p)
        pf.handle("/delete T1 confirm")
        pf.handle("/delete C1 confirm")           # voided on its own, earlier
        r = pf.handle("/restore T1")
        true(r.startswith("♻️"), r)
        eq(pf.positions(with_prices=False), pos)
        # the deposit was deleted separately and must stay deleted
        close(_inr(p), bal - 25000, 0.001,
              "restore brings back the trade's own cash row only")
        pf.handle("/restore C1")
        close(_inr(p), bal, 0.001)
        true("not voided" in pf.handle("/restore T1"))


@test
def undo_voids_last_trade_and_its_cash():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/deposit 25000")
        pf.handle("/buy TCS 1 3500 invest")
        pf.handle("/buy INFY 1 1500 invest")
        r = pf.handle("/undo")
        true("T2" in r and "/restore T2" in r, r)
        eq(_live(conn), 1)
        eq(_live(conn, "cash_txns"), 2, "deposit + the first buy remain")
        # a BUY that an existing sale needs cannot be undone
        for row in (("2026-03-01", "ZED.NS", "BUY", 5), ("2026-04-01",
                    "ZED.NS", "SELL", 8), ("2026-02-01", "ZED.NS", "BUY", 3)):
            conn.execute("INSERT INTO txns (txn_date,ticker,side,qty,price,"
                         "purpose,currency,note,created) VALUES "
                         "(?,?,?,?,100,'invest','INR','',?)",
                         (row[0], row[1], row[2], row[3], row[0]))
        conn.commit()
        last = conn.execute("SELECT MAX(id) FROM txns").fetchone()[0]
        blocked = pf.handle("/undo")
        true("⛔" in blocked and "sold 8" in blocked, blocked)
        eq(conn.execute("SELECT voided_at FROM txns WHERE id=?", (last,)
                        ).fetchone()[0], None)


@test
def delete_cash_entry_and_ipo_application():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, ipo = _pf_env(tmp)
        pf.handle("/deposit 1000")
        pf.handle("/buy TCS 1 600 invest")
        r = pf.handle("/delete C1 confirm")
        true("negative" in r, "a negative wallet is allowed but must be said")
        true(_inr(p) < 0)
        eq(conn.execute("SELECT voided_at IS NOT NULL FROM cash_txns WHERE "
                        "id=1").fetchone()[0], 1)
        pf.handle("/ipo applied ALPHA 14905")
        eq(len(ipo.open_applications()), 1)
        true("I1" in pf.handle("/list ipo"))
        pf.handle("/delete I1 confirm")
        eq(ipo.open_applications(), [], "a voided application holds nothing")
        a = ipo.assess(_issue("BETA"), 24000, 25000, ipo.open_applications(),
                       cfg=_IPO_ABS)
        eq(a["affordability"], "SIZEABLE")
        true("I1" in pf.handle("/list voided"))
        pf.handle("/restore I1")
        eq(len(ipo.open_applications()), 1)


@test
def bare_number_means_trade():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/buy TCS 2 3500 invest")
        r = pf.handle("/delete 1")
        true("Delete T1?" in r, r)
        eq(pf.parse_id("12"), ("T", 12))
        eq(pf.parse_id("c5"), ("C", 5))
        eq(pf.parse_id("I3"), ("I", 3))
        eq(pf.parse_id("x9"), None)


@test
def unlinked_old_trade_warns_instead_of_guessing():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        conn.execute("INSERT INTO txns (txn_date,ticker,side,qty,price,"
                     "purpose,currency,note,created) VALUES "
                     "('2026-01-05','TCS.NS','BUY',2,3500,'invest','INR','',"
                     "'x')")
        # an old-style cash row: same amount, same day, but NO link
        conn.execute("INSERT INTO cash_txns (txn_date,currency,amount,kind,"
                     "note,created) VALUES ('2026-01-05','INR',-7000,'BUY',"
                     "'TCS.NS x2','x')")
        conn.commit()
        r = pf.handle("/delete T1 confirm")
        true("recorded before linking existed" in r, r)
        eq(_live(conn), 0)
        eq(_live(conn, "cash_txns"), 1,
           "an unlinked cash row must never be matched by amount")


@test
def cli_mutations_refuse_on_reader_device():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.handle("/buy TCS 2 3500 invest")
        open(pf.ROLE_FILE, "w").write("reader\n")
        eq(pf.cli_delete("T1", True), pf.READER_MSG)
        true("overwritten" in pf.READER_MSG and "writer" in pf.READER_MSG)
        eq(_live(conn), 1)
        true("Delete T1?" in pf.cli_delete("T1", False),
             "a preview changes nothing, so a reader may run it")
        open(pf.ROLE_FILE, "w").write("writer\n")
        pf.cli_delete("T1", True)
        eq(_live(conn), 0)
        open(pf.ROLE_FILE, "w").write("reader\n")
        eq(pf.cli_restore("T1"), pf.READER_MSG)
        eq(_live(conn), 0)


@test
def help_registry_covers_every_handled_command():
    """The test that stops /help drifting from the handler again."""
    import inspect, re as _re
    pf = load("portfolio")
    handled = set(_re.findall(r'"/([a-z_]+)"', inspect.getsource(pf.handle)))
    names = pf.command_names()
    eq(sorted(handled - names), [], "handled but missing from the registry")
    eq(sorted(names - handled), [], "in the registry but never handled")
    for c in pf.COMMANDS:
        for k in ("command", "args", "summary", "detail", "example", "group"):
            true(k in c, f"/{c['command']} lacks {k}")
        true(c["group"] in pf.GROUPS, f"/{c['command']} has an unknown group")
        true(c["example"].startswith("/" + c["command"])
             or c["command"] in c["example"])


@test
def help_fits_one_telegram_message_or_is_chunked():
    import re as _re
    pf = load("portfolio")
    t = load("send_telegram")
    for text in (pf.handle("/help"), pf.handle("/help cli"),
                 pf.handle("/help delete"), pf.handle("/help delet")):
        for chunk in t.chunk_message(text):
            true(len(chunk) < 4096, "chunk exceeds Telegram's limit")
            for tag in ("b", "code", "i"):
                eq(len(_re.findall(f"<{tag}>", chunk)),
                   len(_re.findall(f"</{tag}>", chunk)),
                   f"unbalanced <{tag}> in a help chunk")
    true("/delete" in pf.handle("/help delet"), "unknown name -> closest")
    true("terminal" in pf.handle("/help cli").lower())


@test
def set_menu_payload_is_valid():
    import re as _re
    pf = load("portfolio")
    cmds = pf.menu_payload()["commands"]
    true(cmds, "menu must not be empty")
    seen = set()
    for c in cmds:
        true(_re.fullmatch(r"[a-z0-9_]{1,32}", c["command"]),
             f"invalid command name {c['command']!r}")
        true(1 <= len(c["description"]) <= 256, c["command"])
        true(c["command"] not in seen, "duplicate menu entry")
        seen.add(c["command"])
    eq(seen, {c["command"] for c in pf.COMMANDS})


# =====================================================================
#  docs sync — CLAUDE.md modes, headless safety, docs_check.py
# =====================================================================
RUN_SCRIPTS = ("run_daily.sh", "run_us.sh", "run_weekly.sh")


@advisory
def docs_links_and_anchors_resolve():
    dc = load("docs_check")
    probs = dc.check_links(dc.md_files(ROOT))
    eq(probs, [], "broken doc links/anchors")


@advisory
def docs_cover_every_config_key():
    dc = load("docs_check")
    ref = open(os.path.join(ROOT, "docs", "reference.md")).read()
    eq(dc.check_config_keys(ref), [], "config keys missing from reference.md")


@advisory
def docs_cover_every_script_and_subcommand():
    dc = load("docs_check")
    ref = open(os.path.join(ROOT, "docs", "reference.md")).read()
    eq(dc.check_scripts(ref) + dc.check_telegram_commands(), [],
       "scripts/subcommands/Telegram commands missing from the docs")


@advisory
def docs_have_no_hard_coded_test_counts():
    dc = load("docs_check")
    eq(dc.check_counts(dc.md_files(ROOT)), [], "hard-coded test counts")


@test
def run_scripts_mark_themselves_headless():
    import re as _re
    for name in RUN_SCRIPTS:
        src = open(os.path.join(SCRIPTS, name)).read()
        m = _re.search(r"^export MS_HEADLESS=1\s*$", src, _re.M)
        true(m, f"{name} must export MS_HEADLESS=1")
        true(m.start() < src.index("claude -p"),
             f"{name}: MS_HEADLESS must be set before the first claude call")


@test
def analyst_never_gets_edit_or_bash():
    import re as _re
    for name in RUN_SCRIPTS:
        src = open(os.path.join(SCRIPTS, name)).read()
        grants = _re.findall(r'--allowedTools\s+"([^"]*)"', src)
        true(grants, f"{name} has no --allowedTools (analyst would be "
                     f"unrestricted)")
        for g in grants:
            names = {_re.split(r"[(\s]", t.strip())[0] for t in g.split(",")}
            bad = names & {"Edit", "MultiEdit", "Bash", "NotebookEdit"}
            eq(bad, set(), f"{name} grants the analyst {sorted(bad)}")
        true("--dangerously-skip-permissions" not in src,
             f"{name} bypasses permissions")


@test
def claude_md_has_both_parts_and_the_mode_switch():
    src = open(os.path.join(ROOT, "CLAUDE.md")).read()
    true("## Which part applies to you" in src, "mode switch missing")
    true("MS_HEADLESS=1" in src, "switch must name MS_HEADLESS=1")
    true("## Part A" in src and "## Part B" in src, "both parts required")
    a = src[src.index("## Part A"):src.index("## Part B")]
    true("Never edit code, config" in a,
         "Part A must still forbid editing code, config and the database")
    true("SQLite database" in a, "Part A must name the database")
    true(len(src.splitlines()) <= 220,
         "CLAUDE.md is loaded on every cron run; keep it under ~220 lines")


@test
def docs_gate_exits_clean_when_headless():
    """The analyst must never be blocked by the docs hook, even with docs
    that are deliberately broken. Also proves the hook is not simply a no-op:
    the same fixture blocks (exit 2) in a development session, and the loop
    guard lets the second identical stop through."""
    import shutil
    import subprocess
    import tempfile
    gate = os.path.join(SCRIPTS, "hooks", "docs_gate.sh")
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "scripts"))
        os.makedirs(os.path.join(t, "docs"))
        shutil.copy(os.path.join(SCRIPTS, "docs_check.py"),
                    os.path.join(t, "scripts", "docs_check.py"))
        open(os.path.join(t, "docs", "broken.md"), "w").write(
            "# Broken\n\n[gone](nowhere.md) and [bad](#no-such-anchor)\n")
        stamp = os.path.join(t, "stamp")
        base = {k: v for k, v in os.environ.items() if k != "MS_HEADLESS"}
        base.update(MS_DOCS_ROOT=t, MS_DOCS_STAMP=stamp)

        def run(extra):
            return subprocess.run(["bash", gate], env={**base, **extra},
                                  capture_output=True, text=True)

        r = run({"MS_HEADLESS": "1"})
        eq(r.returncode, 0, "headless run must never be blocked")
        r = run({})
        eq(r.returncode, 2, "development session must be sent back to fix")
        true("nowhere.md" in r.stderr, "reason must list the drift")
        r = run({})
        eq(r.returncode, 0, "same drift twice must not loop forever")


@test
def docs_check_github_anchor_rule():
    dc = load("docs_check")
    a = dc.anchors_of("## Part 1 \u2014 Prepare\n")
    true("part-1--prepare" in a, f"em dash leaves two hyphens, got {a}")
    true("part-1-prepare" not in a, "hyphens must not be collapsed")
    true("a-b-c" in dc.anchors_of("## `A` *b* [c](x.md)\n"),
         "markdown formatting is stripped from the slug")
    a2 = dc.anchors_of("# Dup\n\n# Dup\n")
    eq(a2, {"dup", "dup-1"}, "repeated headings get -1 suffixes")



# =====================================================================
#  IPO offer document — fetch, quote-check, units, gate, card
# =====================================================================
_DOC_PAGES = {
    "3": ("THE OFFER  Total Offer size INR 7,120 million. Fresh Issue INR "
          "1,000 million; Offer for Sale INR 6,120 million."),
    "4": ("Revenue from operations  5,000.5  5,500.2  6,000.0 INR million\n"
          "Profit after tax  877.0  1,097.0  1,168.0 INR million"),
    "5": "Basic EPS (INR)  6.66",
    "6": "Peer One Limited  8.10  31.2  14.5",
    "7": "Price Band: INR 258 to INR 271 per Equity Share. Lot size 55.",
    "8": "On 12 March 2026 we issued 1,000,000 shares at INR 180 per share.",
}


def _fx(**over):
    """A complete, fully verifiable analyst block against _DOC_PAGES."""
    f = lambda v, unit, pg, q: {"value": v, "unit": unit, "page": pg,  # noqa: E731
                                "quote": q}
    facts = {
        "total_issue": f(7120, "INR million", 3, "Total Offer size INR 7,120 million"),
        "fresh_issue": f(1000, "INR million", 3, "Fresh Issue INR 1,000 million"),
        "ofs": f(6120, "INR million", 3, "Offer for Sale INR 6,120 million"),
        "revenue.FY26": f(6000.0, "INR million", 4, "Revenue from operations 5,000.5 5,500.2 6,000.0"),
        "pat.FY26": f(1168.0, "INR million", 4, "Profit after tax 877.0 1,097.0 1,168.0"),
        "eps_basic": f(6.66, "INR", 5, "Basic EPS (INR) 6.66"),
        "price_band_high": f(271, "INR", 7, "Price Band: INR 258 to INR 271"),
        "lot_size": f(55, "shares", 7, "Lot size 55"),
    }
    facts.update(over)
    return {"name": "TestCo", "verdict": "APPLY (LISTING GAIN)",
            "price_band_low": 258, "price_band_high": 271, "lot_size": 55,
            "open_date": "2026-10-27", "pe_at_upper_band": 99.0,
            "doc": {"latest_fy": "FY26", "periods": ["FY26"], "facts": facts,
                    "peers": [{"name": "Peer One Limited", "eps": 8.10,
                               "pe": 31.2, "ronw": 14.5, "page": 6,
                               "quote": "Peer One Limited 8.10 31.2 14.5"}]}}


_OK = {"status": "ok", "doc_type": "RHP", "doc_date": "2026-10-19"}


@test
def ipo_quote_check_catches_a_number_not_on_the_page():
    d = load("ipo_doc")
    pages = {"4": "Profit after tax 877.0 1,097.0 119.2"}
    wrong_quote = d.verify_fact("pat.FY26", {
        "value": 116.8, "unit": "INR million", "page": 4,
        "quote": "Profit after tax 877.0 1,097.0 116.8"}, pages)
    eq(wrong_quote["status"], "unverified", "invented quote must fail")
    eq(wrong_quote["reason"], "quote not found on p.4")
    wrong_value = d.verify_fact("pat.FY26", {
        "value": 116.8, "unit": "crore", "page": 4,
        "quote": "Profit after tax 877.0 1,097.0 119.2"}, pages)
    eq(wrong_value["status"], "unverified", "value 116.8 vs page 119.2")
    true("does not appear in the quote" in wrong_value["reason"])
    nopage = d.verify_fact("pat.FY26", {
        "value": 1, "unit": "crore", "page": 99, "quote": "x"}, pages)
    eq(nopage["status"], "unverified", "a page that is not in the PDF")


@test
def ipo_quote_check_ignores_formatting():
    d = load("ipo_doc")
    pages = {"4": "Profit   after\ntax   1,168.00\n INR million",
             "9": "Net worth  Rs. 1,16,800  lakh"}
    a = d.verify_fact("pat.FY26", {
        "value": 1168, "unit": "INR million", "page": 4,
        "quote": "Profit after tax 1,168.00 INR\nmillion"}, pages)
    eq(a["status"], "verified", a.get("reason"))
    close(a["value_cr"], 116.8, 1e-6)
    b = d.verify_fact("net_worth.FY26", {
        "value": 116800, "unit": "Rs lakh", "page": 9,
        "quote": "Net worth Rs. 1,16,800 lakh"}, pages)
    eq(b["status"], "verified", "Indian digit grouping must not matter")
    close(b["value_cr"], 1168.0, 1e-6)
    c = d.verify_fact("pat.FY26", {
        "value": 116.80, "unit": "crore", "page": 4,
        "quote": "tax 1,168.00"}, pages)
    eq(c["status"], "unverified", "1,168.00 is not 116.80")


@test
def ipo_units_convert_million_lakh_crore():
    d = load("ipo_doc")
    close(d.to_crore(1168, "INR million"), 116.8, 1e-6)
    close(d.to_crore(1168, "₹ million"), 116.8, 1e-6)
    close(d.to_crore(11680, "Rs lakh"), 116.8, 1e-6)
    close(d.to_crore(116.8, "crore"), 116.8, 1e-6)
    close(d.to_crore(1168000000, "INR"), 116.8, 1e-6)
    eq(d.to_crore(1168, "furlongs"), None, "unknown unit")
    eq(d.to_crore(1168, None), None, "missing unit")
    pages = {"4": "Profit after tax 1,168"}
    v = d.verify_fact("pat.FY26", {"value": 1168, "unit": "widgets",
                                   "page": 4, "quote": "Profit after tax 1,168"},
                      pages)
    eq(v["status"], "unverified", "an unknown unit must not be guessed")
    v = d.verify_fact("pat.FY26", {"value": 1168, "page": 4,
                                   "quote": "Profit after tax 1,168"}, pages)
    eq(v["status"], "unverified", "a missing unit must not be guessed")


@test
def ipo_pe_is_computed_by_python():
    d = load("ipo_doc")
    close(d.pe_at_upper_band(271, 6.66), 40.69, 0.005)
    eq(d.pe_at_upper_band(271, 0), None, "no divide-by-zero, no negative EPS")
    eq(d.pe_at_upper_band(271, -2.0), None)
    ipo = _fx()
    dc = d.check_ipo(ipo, _OK, _DOC_PAGES)
    close(ipo["pe_at_upper_band"], 40.69, 0.005,
          "the analyst's own P/E (99.0) must be ignored")
    close(dc["pe_at_upper_band"], 40.69, 0.005)
    eq(dc["pe_analyst"], 99.0, "what the analyst said is kept for the log")


@test
def ipo_fresh_plus_ofs_must_equal_issue_size():
    d = load("ipo_doc")
    ok = d.check_ipo(_fx(), _OK, _DOC_PAGES)
    c = next(x for x in ok["checks"] if x["name"].startswith("fresh"))
    eq(c["status"], "pass", c)
    bad = _fx(ofs={"value": 5000, "unit": "INR million", "page": 3,
                   "quote": "Fresh Issue INR 1,000 million"})
    bad["doc"]["facts"]["ofs"]["quote"] = "Offer for Sale INR 6,120 million"
    bad["doc"]["facts"]["ofs"]["value"] = 6120
    bad["doc"]["facts"]["total_issue"] = {
        "value": 8000, "unit": "INR million", "page": 3,
        "quote": "Total Offer size INR 7,120 million"}
    # 8000 is not in the quote -> unverified -> the check cannot run at all
    r = d.check_ipo(bad, _OK, _DOC_PAGES)
    c = next(x for x in r["checks"] if x["name"].startswith("fresh"))
    eq(c["status"], "n/a", "an unverified input is not a pass")
    pages = dict(_DOC_PAGES)
    pages["3"] = ("Total Offer size INR 8,000 million. Fresh Issue INR 1,000 "
                  "million; Offer for Sale INR 6,120 million.")
    bad["doc"]["facts"]["total_issue"] = {
        "value": 8000, "unit": "INR million", "page": 3,
        "quote": "Total Offer size INR 8,000 million"}
    r = d.check_ipo(bad, _OK, pages)
    c = next(x for x in r["checks"] if x["name"].startswith("fresh"))
    eq(c["status"], "fail", "1,000 + 6,120 != 8,000")


@test
def ipo_pre_ipo_markup_is_flagged():
    d = load("ipo_doc")
    pages = {"8": "On 12 March 2026 we issued shares at INR 180 per share."}
    issue = {"date": "2026-03-12", "shares": 1000000, "price": 180,
             "page": 8, "quote": "we issued shares at INR 180 per share"}
    out = d.pre_ipo_flags([issue], 271, "2026-10-27", pages, 25)
    eq(len(out), 1)
    close(out[0]["markup_pct"], 50.6, 0.05)
    true(out[0]["flag"], "a 50.6% markup must be flagged")
    old = dict(issue, date="2025-01-10")
    eq(d.pre_ipo_flags([old], 271, "2026-10-27", pages, 25), [],
       "an issue older than 12 months is not a pre-IPO placement")
    fake = dict(issue, price=150)
    eq(d.pre_ipo_flags([fake], 271, "2026-10-27", pages, 25), [],
       "a price that is not in the quote is not trusted")
    mild = d.pre_ipo_flags([issue], 200, "2026-10-27", pages, 25)
    eq(mild[0]["flag"], False, "11% markup is below the 25% threshold")


@test
def ipo_apply_is_downgraded_without_the_document():
    d = load("ipo_doc")
    ipo = _fx()
    dc = d.check_ipo(ipo, {"status": "not_found"}, {})
    eq(ipo["verdict"], "NEUTRAL")
    eq(ipo["verdict_analyst"], "APPLY (LISTING GAIN)",
       "what was overruled must stay visible")
    eq(dc["verdict_original"], "APPLY (LISTING GAIN)")
    eq(dc["verdict_gated"], "NEUTRAL")
    true("offer document not read" in dc["gate_reason"])
    rec = load("ipo").log_record(dict(ipo, doc_check=dc))
    eq(rec["verdict_analyst"], "APPLY (LISTING GAIN)",
       "the log must show the original verdict")
    eq(rec["verdict"], "NEUTRAL")
    avoid = _fx()
    avoid["verdict"] = "AVOID"
    d.check_ipo(avoid, {"status": "not_found"}, {})
    eq(avoid["verdict"], "AVOID", "a cap only ever lowers an APPLY")


@test
def ipo_apply_is_downgraded_when_key_fact_unverified():
    d = load("ipo_doc")
    good = _fx()
    d.check_ipo(good, _OK, _DOC_PAGES)
    eq(good["verdict"], "APPLY (LISTING GAIN)",
       "control: with everything verified the verdict stands")
    bad = _fx(**{"pat.FY26": {"value": 1190.0, "unit": "INR million",
                              "page": 4, "quote": "Profit after tax 1,190.0"}})
    dc = d.check_ipo(bad, _OK, _DOC_PAGES)
    eq(bad["verdict"], "NEUTRAL")
    eq(dc["gate_reason"],
       "cannot apply: pat.FY26 not verified against the offer document")
    peerless = _fx()
    peerless["doc"]["peers"] = []
    dc = d.check_ipo(peerless, _OK, _DOC_PAGES)
    eq(dc["gate_reason"],
       "cannot apply: peer_table not verified against the offer document")


@test
def ipo_web_vs_document_difference_is_reported_with_both_values():
    d = load("ipo_doc")
    ipo = _fx()
    ipo["doc"]["web"] = {
        "pat.FY26": {"value": 140.0, "unit": "crore", "source": "BlogX"},
        "revenue.FY26": {"value": 601.0, "unit": "crore", "source": "BlogY"},
        "lot_size": {"value": 56, "source": "BlogZ"},
        "ebitda.FY26": {"value": 90, "unit": "crore", "source": "BlogW"},
    }
    dc = d.check_ipo(ipo, _OK, _DOC_PAGES)
    by = {r["key"]: r for r in dc["web_vs_doc"]}
    eq(by["pat.FY26"]["status"], "differs")
    eq(by["pat.FY26"]["document"], "₹116.8 Cr")
    eq(by["pat.FY26"]["web"], "₹140 Cr", "both values must be shown")
    eq(by["revenue.FY26"]["status"], "match", "601 vs 600 is inside 5%")
    eq(by["lot_size"]["status"], "differs", "lot size is exact: 55 vs 56")
    eq(by["ebitda.FY26"]["status"], "web only", "no document value to compare")
    eq(dc["differs"], 2)
    t = load("send_telegram")
    ipo["doc_check"] = dc
    card = t.fmt_ipo_card2(ipo)
    true("BlogX" in card and "140" in card and "116.8" in card,
         "the fact sheet must show document and web side by side")


@test
def ipo_card_states_which_document_and_date():
    d = load("ipo_doc")
    t = load("send_telegram")
    rhp = _fx()
    rhp["doc_check"] = d.check_ipo(rhp, _OK, _DOC_PAGES)
    card = t.fmt_ipo_card1(rhp)
    true("RHP dated 2026-10-19" in card, card)
    true("final RHP may differ" not in card)
    true("facts verified" in card and "differ from web" in card)
    drhp = _fx()
    st = {"status": "ok", "doc_type": "DRHP", "doc_date": "2026-03-02"}
    drhp["doc_check"] = d.check_ipo(drhp, st, _DOC_PAGES)
    card = t.fmt_ipo_card1(drhp)
    true("DRHP dated 2026-03-02" in card, card)
    true("final RHP may differ" in card, card)
    eq(drhp["verdict"], "APPLY (LISTING GAIN)",
       "a DRHP read and verified is allowed to support APPLY")


@test
def ipo_doc_failure_never_blocks_the_daily_run():
    d = load("ipo_doc")
    t = load("send_telegram")
    for reason in d.FAIL_REASONS + ("check_failed",):
        ipo = _fx()
        dc = d.check_ipo(ipo, {"status": reason}, {})
        ipo["doc_check"] = dc
        eq(ipo["verdict"], "NEUTRAL", reason)
        c1, c2 = t.fmt_ipo_card1(ipo), t.fmt_ipo_card2(ipo)
        true("Offer document not read" in c1, f"{reason}: {c1}")
        true("capped at NEUTRAL" in c1 and "/ipo doc" in c1, reason)
        true("nothing below is verified" in c2, reason)
    # a malformed analyst block degrades to 'unverified', never an exception
    junk = _fx()
    junk["doc"] = {"facts": ["not", "a", "dict"], "peers": "nope",
                   "web": [1], "risks": [5], "pre_ipo_issues": [None]}
    d.check_ipo(junk, _OK, _DOC_PAGES)
    junk2 = _fx()
    junk2["doc"] = "garbage"
    d.check_ipo(junk2, _OK, _DOC_PAGES)
    eq(junk2["verdict"], "NEUTRAL", "no usable facts means no APPLY")
    junk3 = _fx()
    junk3["doc"]["facts"] = {"pat.FY26": 5, "eps_basic": None,
                             "total_issue": {"value": "x"}}
    d.check_ipo(junk3, _OK, _DOC_PAGES)


@test
def ipo_section_finder_locates_standard_headings():
    d = load("ipo_doc")
    pages = {
        "1": "Red Herring Prospectus",
        "2": ("TABLE OF CONTENTS\nBASIS FOR OFFER PRICE 112\nOBJECTS OF THE "
              "OFFER 98\nCAPITAL STRUCTURE 60\nRISK FACTORS 24\n"),
        "3": "see Objects of the Offer on page 98 for the use of proceeds",
        "5": "  5\nSECTION IV - PARTICULARS\nOBJECTS  OF  THE   OFFER\nThe Offer...",
        "6": "Fresh Issue funds capex.",
        "7": "basis for offer price\nThe price band is based on...",
        "8": "Body text that mentions the Basis for Offer Price in passing.",
    }
    f = d.find_sections(pages)
    eq(f["objects"]["start"], 5, "spacing and a section prefix must not matter")
    eq(f["basis"]["start"], 7, "case must not matter")
    true(2 not in f["basis"]["pages"], "the contents page is not the section")
    true(3 != f["objects"]["start"], "a cross-reference is not a heading")
    true("litigation" not in f, "no heading means no page, not a guess")
    eq(f["objects"]["pages"][0], 5)


@test
def ipo_download_retries_a_flaky_connection():
    import tempfile
    d = load("ipo_doc")

    class Resp:
        ok, content = True, b"%PDF-1.7 body"

    calls = {"n": 0}

    def flaky(url, session=None, timeout=0):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("IncompleteRead")
        return Resp()

    d._get = flaky
    with tempfile.TemporaryDirectory() as tmp:
        dest = os.path.join(tmp, "x", "rhp.pdf")
        eq(d.download_pdf("u", dest, pause=0), "ok", "third attempt works")
        eq(calls["n"], 3)
        true(os.path.exists(dest) and not os.path.exists(dest + ".part"))
        calls["n"] = -99
        eq(d.download_pdf("u", dest + "2", pause=0), "download_failed",
           "persistent failure is a status, not an exception")
        Resp.content = b"<html>blocked</html>"
        calls["n"] = 5
        eq(d.download_pdf("u", dest + "3", pause=0), "not_a_pdf")
        true(not os.path.exists(dest + "3"), "a non-PDF is never saved")


@test
def ipo_document_is_found_under_any_spelling_of_the_name():
    import json
    import tempfile
    d = load("ipo_doc")
    for a, b in (("BLS Polymers Ltd", "BLS Polymers Limited"),
                 ("M.K. Sons Fine Jewels Ltd", "M. K. Sons Fine Jewels Limited"),
                 ("Bombay Coated & Special Steels Ltd",
                  "Bombay Coated and Special Steels Limited")):
        eq(d.match_key(a), d.match_key(b), f"{a} vs {b}")
    true(d.match_key("Alpha Ltd") != d.match_key("Alpha Beta Ltd"))
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "bls-polymers-limited"))
        json.dump({"name": "BLS Polymers Limited", "status": "ok"}, open(
            os.path.join(tmp, "bls-polymers-limited", "status.json"), "w"))
        eq(d.find_slug("BLS Polymers Ltd", tmp), "bls-polymers-limited",
           "the analyst's spelling must still reach the downloaded document")
        eq(d.find_slug("Unknown Co Ltd", tmp), "unknown-co-ltd")


@test
def ipo_doc_override_and_cleanup_are_local_and_safe():
    import datetime as dt
    import json
    import tempfile
    d = load("ipo_doc")
    with tempfile.TemporaryDirectory() as tmp:
        d.URLS_PATH = os.path.join(tmp, "ipo_doc_urls.json")
        e = d.set_override("Test Co Ltd", "https://example.test/rhp.pdf")
        eq(e["url"], "https://example.test/rhp.pdf")
        eq(d._override_for("Test Co Ltd"), "https://example.test/rhp.pdf")
        eq(d._override_for("TEST CO LIMITED"), "https://example.test/rhp.pdf",
           "'Ltd' vs 'Limited' must still find the owner's link")
        eq(d._override_for("Other Co"), None)
        root = os.path.join(tmp, "docs")
        for slug, after in (("old-co", "2026-01-01"), ("live-co", "2999-01-01")):
            os.makedirs(os.path.join(root, slug))
            open(os.path.join(root, slug, "rhp.pdf"), "wb").write(b"%PDF-")
            json.dump({"status": "ok", "delete_after": after},
                      open(os.path.join(root, slug, "status.json"), "w"))
        gone = d.cleanup(dt.date(2026, 10, 29), root)
        eq(gone, ["old-co"], "7 days after listing the PDF goes")
        true(os.path.isdir(os.path.join(root, "live-co")))
    pf = load("portfolio")
    true(any(c["command"] == "ipo" and "doc NAME URL" in c["args"]
             for c in pf.COMMANDS), "/ipo doc must be in the command registry")



# =====================================================================
#  Fresh results: reaction, post_earnings gate, stances, measurement
# =====================================================================
def _bars(n=40, close=100.0, rng=2.0, vol=1000.0, start="2026-09-01"):
    """Flat synthetic bars: every day high-low = rng, so ATR == rng."""
    import pandas as pd
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"Open": close, "High": close + rng / 2,
                         "Low": close - rng / 2, "Close": close,
                         "Volume": vol}, index=idx)


def _with_reaction(df, day, open_=None, close=None, low=None, vol=None):
    import pandas as pd
    df = df.copy()
    ts = pd.Timestamp(day)
    if open_ is not None:
        df.loc[ts, "Open"] = open_
    if close is not None:
        df.loc[ts, "Close"] = close
        df.loc[ts, "High"] = max(close, df.loc[ts, "High"])
    if low is not None:
        df.loc[ts, "Low"] = low
    if vol is not None:
        df.loc[ts, "Volume"] = vol
    return df


@test
def earnings_reaction_day_is_next_session_for_evening_results():
    import datetime as d
    e = load("earnings")
    hol = {"2026-10-26"}               # a Monday holiday fixture
    fri_eve = d.datetime(2026, 10, 23, 18, 30)
    eq(e.reaction_session(fri_eve, "india", holidays=hol),
       d.date(2026, 10, 27), "Friday evening, Monday closed -> Tuesday")
    eq(e.reaction_session(d.datetime(2026, 10, 27, 8, 0), "india",
                          holidays=hol), d.date(2026, 10, 27),
       "announced before the open reacts the same day")
    eq(e.reaction_session(d.datetime(2026, 10, 27, 11, 0), "india",
                          holidays=hol), d.date(2026, 10, 28),
       "during market hours: the first FULL session is the next one")
    eq(e.reaction_session(d.datetime(2026, 10, 24, 10, 0), "india",
                          holidays=hol), d.date(2026, 10, 27),
       "a Saturday filing reacts on the next trading day")
    eq(e.reaction_session(d.datetime(2026, 10, 28, 12, 0), "us",
                          timing="after_close", holidays=set()),
       d.date(2026, 10, 29))
    eq(e.reaction_session(d.datetime(2026, 10, 28, 12, 0), "us",
                          timing="before_open", holidays=set()),
       d.date(2026, 10, 28))
    eq(e.reaction_session(d.datetime(2026, 10, 30, 12, 0), "us",
                          timing="after_close", holidays=set()),
       d.date(2026, 11, 2), "US Friday after-hours -> Monday")


@test
def earnings_reaction_measured_against_index():
    import datetime as d
    e = load("earnings")
    df = _with_reaction(_bars(), "2026-10-06", open_=102, close=105)
    idx = _bars(rng=1.0)["Close"].copy()
    idx.loc[idx.index[idx.index == "2026-10-06"]] = 104.0   # index +4%
    r = e.compute_reaction(df, idx, d.date(2026, 10, 6))
    close(r["ret_pct"], 5.0, 0.01)
    close(r["index_ret_pct"], 4.0, 0.01)
    close(r["rel_ret_pct"], 1.0, 0.01, "stock +5%, index +4% is +1%, not +5%")
    none = e.compute_reaction(df, idx, d.date(2026, 12, 1))
    eq(none, None, "no bar for the reaction session yet -> not reacted")


@test
def earnings_reaction_in_atr_units():
    import datetime as d
    e = load("earnings")
    df = _with_reaction(_bars(rng=2.0), "2026-10-06", open_=103, close=104)
    r = e.compute_reaction(df, None, d.date(2026, 10, 6))
    close(r["atr_pct"], 2.0, 0.01)
    close(r["gap_atr"], 1.5, 0.01, "gap +3% over ATR 2% = 1.5 ATR")
    close(r["ret_atr"], 2.0, 0.01)
    close(r["rel_atr"], 2.0, 0.01, "no index: relative equals absolute")


@test
def earnings_volume_multiple():
    import datetime as d
    e = load("earnings")
    df = _with_reaction(_bars(vol=1000.0), "2026-10-06", close=104, vol=5000)
    r = e.compute_reaction(df, None, d.date(2026, 10, 6))
    close(r["volume_x"], 5.0, 0.01)
    close(r["reaction_low"], 99.0, 0.01)
    c = e.DEFAULTS
    true(e.reaction_is_real(dict(r, rel_atr=1.5, volume_x=2.5), c))
    true(not e.reaction_is_real(dict(r, rel_atr=1.5, volume_x=1.2), c),
         "a big move on thin volume is not a real reaction")
    true(not e.reaction_is_real(dict(r, rel_atr=0.4, volume_x=9), c))


_ECFG = {"enabled": True, "lookback_sessions": 3, "min_reaction_atr": 1.0,
         "min_volume_multiple": 2.0, "entry_window_sessions": [2, 10],
         "allow_in_bearish": True, "bearish_alloc_multiplier": 0.5,
         "max_ideas_per_day": 1}
_RESULT = {"ticker": "ABC.NS", "quarter": "Q2 FY27", "unit": "INR crore",
           "current": {"revenue": 1200, "op_profit": 240, "pat": 160},
           "prior": {"revenue": 1000, "op_profit": 200, "pat": 130},
           "profit_from": "operations"}


def _pe_world(**over):
    import datetime as d
    rep = {"ticker": "ABC.NS", "market": "india", "reacted": True,
           "reaction_date": "2026-10-26", "rel_atr": 2.0, "volume_x": 3.0,
           "reaction_low": 95.0}
    rep.update(over)
    idea = {"ticker": "ABC.NS", "section": "trade", "action": "BUY",
            "currency": "INR", "stop_loss": 93.0, "entry_zone": [95, 97],
            "current_price": 100, "alloc_pct": 8, "setup": "post_earnings"}
    return idea, {"reporters": [rep]}, d.date


def _verdict(idea, edata, today, results=None, state="NEUTRAL", ecfg=None):
    costs = load("costs")
    return costs.post_earnings_verdict(
        idea, edata, [_RESULT] if results is None else results, today, state,
        ecfg or _ECFG, holidays=set())


@test
def post_earnings_gate_rejects_reaction_day_entry():
    idea, ed, D = _pe_world()
    why, _m = _verdict(idea, ed, D(2026, 10, 27))      # session 1
    true("no entry" in why or "session 1" in why, why)
    why, _m = _verdict(idea, ed, D(2026, 10, 26))      # the reaction day
    true("no entry on the reaction day" in why, why)


@test
def post_earnings_gate_accepts_pullback_in_window():
    idea, ed, D = _pe_world()
    why, mult = _verdict(idea, ed, D(2026, 10, 29))    # session 3
    eq(why, "", "session 3, stop below the reaction low -> passes")
    eq(mult, 1.0)
    why, _m = _verdict(idea, ed, D(2026, 11, 20))
    true("past the entry window" in why, why)


@test
def post_earnings_gate_rejects_stop_above_reaction_low():
    idea, ed, D = _pe_world()
    idea["stop_loss"] = 96.0                           # above the 95.0 low
    why, _m = _verdict(idea, ed, D(2026, 10, 29))
    true("not below the reaction-day low" in why, why)
    idea["stop_loss"] = 95.0
    why, _m = _verdict(idea, ed, D(2026, 10, 29))
    true(why != "", "a stop AT the low is not below it")


@test
def post_earnings_gate_rejects_unconfirmed_reporter():
    idea, ed, D = _pe_world()
    idea["ticker"] = "NOPE.NS"
    why, _m = _verdict(idea, ed, D(2026, 10, 29))
    true("not confirmed as a reporter" in why, why)
    why, _m = _verdict(idea, {"reporters": [], "earnings_blind": True},
                       D(2026, 10, 29))
    true("blind" in why, "a blind feed must be named, not hidden")
    idea2, ed2, _ = _pe_world(volume_x=1.1)
    why, _m = _verdict(idea2, ed2, D(2026, 10, 29))
    true("reaction too small" in why, why)
    idea3, ed3, _ = _pe_world()
    why, _m = _verdict(idea3, ed3, D(2026, 10, 29), results=[])
    true("no result numbers" in why, why)
    bad = dict(_RESULT, current={"revenue": 1200, "op_profit": 180, "pat": 190})
    why, _m = _verdict(idea3, ed3, D(2026, 10, 29), results=[bad])
    true("result quality" in why, why)


@test
def post_earnings_gate_appears_in_the_funnel():
    costs = load("costs")
    reason = "ABC.NS (post-earnings: no entry on the reaction day)"
    eq(costs.gate_of(reason), "post_earnings")
    true("post_earnings" in costs.GATE_LABELS, "funnel needs a label")
    t = open(os.path.join(SCRIPTS, "send_telegram.py"), encoding="utf-8").read()
    true('"post_earnings"' in t, "the report's gate table must name it too")


@test
def post_earnings_bearish_alloc_is_halved():
    idea, ed, D = _pe_world()
    why, mult = _verdict(idea, ed, D(2026, 10, 29), state="BEARISH")
    eq(why, "")
    eq(mult, 0.5, "half size in a BEARISH market")
    why, _m = _verdict(idea, ed, D(2026, 10, 29), state="BEARISH",
                       ecfg=dict(_ECFG, allow_in_bearish=False))
    true("BEARISH" in why, "allow_in_bearish: false drops it")
    why, mult = _verdict(idea, ed, D(2026, 10, 29), state="NEUTRAL")
    eq(mult, 1.0, "other regimes are not scaled")


@test
def earnings_growth_computed_by_python():
    e = load("earnings")
    entry = {"unit": "INR crore",
             "current": {"revenue": 120000, "op_profit": 2400, "pat": 1600.0,
                         "unit": "INR lakh"},
             "prior": {"revenue": 1000, "op_profit": 20, "pat": 13.0,
                       "unit": "INR crore"},
             "revenue_growth_pct": 999, "pat_growth_pct": 999}
    g = e.result_growth(entry)
    close(g["revenue_growth_pct"], 20.0, 0.05,
          "120000 lakh = 1200 crore vs 1000 crore -> +20%")
    close(g["pat_growth_pct"], 23.1, 0.05)
    eq(g["op_profit_growth_pct"], 20.0)
    eq(e.growth_pct(5, -2), None, "loss-to-profit is not +X%")
    eq(e.growth_pct(None, 5), None)
    eq(e.to_abs(1, "furlongs"), None, "an unknown unit is not guessed")


@test
def earnings_one_off_profit_is_quality_concern():
    e = load("earnings")
    entry = dict(_RESULT, current={"revenue": 1100, "op_profit": 180,
                                   "pat": 182}, profit_from="one-off")
    # PAT +40% (130 -> 182) while operating profit falls (200 -> 180)
    st = e.stance_for(entry, {"rel_atr": 2.0}, has_setup=True, c=_ECFG)
    eq(st, "QUALITY CONCERN", "never SETUP, even with a post_earnings idea")
    good = e.stance_for(_RESULT, {"rel_atr": 2.0}, has_setup=True, c=_ECFG)
    eq(good, "SETUP")
    watch = e.stance_for(_RESULT, None, has_setup=False, c=_ECFG)
    eq(watch, "WATCH", "good result, price not reacted yet")
    weak = dict(_RESULT, current={"revenue": 900, "op_profit": 150, "pat": 100})
    eq(e.stance_for(weak, {"rel_atr": -1.5}, False, _ECFG), "NEGATIVE")
    quiet = e.stance_for(_RESULT, {"rel_atr": 0.2}, False, _ECFG)
    eq(quiet, "—", "good numbers, no reaction: nothing material")


@test
def earnings_failure_sets_blind_flag_not_crash():
    import json
    import tempfile
    e = load("earnings")
    with tempfile.TemporaryDirectory() as tmp:
        e.OUT = tmp
        def boom(*a, **k):
            raise RuntimeError("every feed is down")
        e.scan = boom
        d = e.safe_scan()
        eq(d["earnings_blind"], True)
        eq(d["reporters"], [])
        saved = json.load(open(os.path.join(tmp, "earnings.json")))
        eq(saved["earnings_blind"], True, "the blind flag reaches the file")
        rep = {"ideas": [], "results": []}
        blk = e.build_results_block(rep, saved, set(), _ECFG)
        eq(blk["results_block"], [])
        t = load("send_telegram")
        out = t.fmt_results_block({"earnings_blind": True}, "india")
        true(any("unreachable" in x for x in out),
             "the report must say the feeds were blind")
        held = e.build_results_block(
            {"ideas": [], "results": [], "holdings_review": []},
            {"reporters": [{"ticker": "HELD.NS", "reaction_date": "2026-10-26",
                            "rel_ret_pct": 3.0}]}, {"HELD.NS"}, _ECFG)
        eq([x["ticker"] for x in held["results_unaddressed"]], ["HELD.NS"],
           "a held company's result may never pass without a line")


@test
def lifecycle_cache_bypassed_for_fresh_reporters():
    import json
    import tempfile
    lc = load("lifecycle")
    with tempfile.TemporaryDirectory() as tmp:
        lc.OUT = tmp
        lc.CACHE = os.path.join(tmp, "lifecycle_cache.json")
        json.dump({"AAA.NS": {"cached": True}, "BBB.NS": {"cached": True}},
                  open(lc.CACHE, "w"))
        json.dump({"reporters": [{"ticker": "BBB.NS", "material": True,
                                  "rel_atr": 2.0}]},
                  open(os.path.join(tmp, "earnings.json"), "w"))
        built = []
        lc.dossier = lambda tk: built.append(tk) or {"fresh": True}
        lc.select = lambda limit: ["AAA.NS", "BBB.NS"]
        lc.sector_medians = getattr(lc, "sector_medians", None)
        eq(lc.fresh_reporters(), {"BBB.NS"})
        eq(lc.material_reporters(), ["BBB.NS"])
        try:
            lc.build(10)
        except Exception:                 # the tail of build() needs real data
            pass
        eq(built, ["BBB.NS"],
           "the reporter is rebuilt; the unrelated name stays cached")


@test
def calls_setup_column_defaults_to_general():
    import sqlite3
    import tempfile
    tr = load("tracker")
    with tempfile.TemporaryDirectory() as tmp:
        tr.DB = os.path.join(tmp, "calls.db")
        old = sqlite3.connect(tr.DB)
        old.executescript(
            "CREATE TABLE calls (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "pub_date TEXT, section TEXT, ticker TEXT, status TEXT);"
            "INSERT INTO calls (pub_date, section, ticker, status) "
            "VALUES ('2026-09-01','trade','OLD.NS','WON');")
        old.commit()
        old.close()
        conn = tr.db()
        row = conn.execute("SELECT setup FROM calls").fetchone()
        eq(row[0], "general", "pre-existing rows become 'general'")
        cols = [c[1] for c in conn.execute("PRAGMA table_info(calls)")]
        true("setup" in cols)
        conn.close()
        tr.db().close()                   # a second migration is a no-op


@test
def scorecard_splits_by_setup():
    sc = load("scorecard")
    calls = [
        {"setup": "post_earnings", "close_date": "2026-10-20",
         "status": "WON", "r_multiple": 2.0},
        {"setup": "post_earnings", "close_date": "2026-10-21",
         "status": "LOST", "r_multiple": -1.0},
        {"setup": "post_earnings", "close_date": None, "status": "PENDING",
         "r_multiple": None},
        {"setup": None, "close_date": "2026-10-19", "status": "LOST",
         "r_multiple": -1.0},
        {"setup": "general", "close_date": "2026-10-18", "status": "WON",
         "r_multiple": 1.0},
    ]
    out = sc.split_by_setup(calls)
    eq(sorted(out), ["general", "post_earnings"],
       "a missing setup counts as general")
    eq(out["post_earnings"]["calls"], 3)
    eq(out["post_earnings"]["closed"], 2)
    eq(out["post_earnings"]["hit_rate_pct"], 50.0)
    eq(out["post_earnings"]["avg_r"], 0.5)
    eq(out["general"]["closed"], 2)
    true(out["post_earnings"]["sample_small"], "2 closed calls is noise")
    t = load("send_telegram")
    line = " ".join(t.fmt_setup_lines({"by_setup": out}))
    true("sample too small" in line, line)
    eq(t.fmt_setup_lines({"by_setup": {"post_earnings": {"closed": 0}}}), [],
       "no line until there is a closed call")


@test
def prompts_state_the_l6_override_and_no_chase_rule():
    for name in ("daily", "us"):
        txt = " ".join(open(os.path.join(
            SCRIPTS, f"analyst_prompt_{name}.md"), encoding="utf-8").read().split())
        true("replaces L6 for this setup only" in txt,
             f"{name} prompt must scope L6")
        true("no entry on the reaction day" in txt.lower(),
             f"{name} prompt must forbid chasing the jump")
        true("out/earnings.json" in txt, f"{name} prompt must list the input")
        true('"setup"' in txt, f"{name} prompt must ask for a setup")
    weekly = " ".join(open(os.path.join(
        SCRIPTS, "analyst_prompt_weekly.md"), encoding="utf-8").read().split())
    true("post_earnings" in weekly and "L6" in weekly,
         "the weekly review must judge L6 against post_earnings results")
    true("Do NOT re-add a blanket wait" in weekly)


# ---------------------------------------------------------------- runner
def main() -> int:
    global _TMP, _TMP2
    import tempfile
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "-v" in sys.argv

    critical_only = "--critical-only" in sys.argv

    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        _TMP, _TMP2 = t1, t2
        selected = [(n, f) for n, f in TESTS
                    if not args or any(a in n for a in args)]
        if critical_only:
            selected = [(n, f) for n, f in selected if n not in ADVISORY]
        crit_failed, adv_failed = [], []
        for name, fn in selected:
            try:
                fn()
                if verbose:
                    print(f"  ok   {name}")
            except Exception as e:                       # noqa: BLE001
                rec = (name, e, traceback.format_exc())
                if name in ADVISORY:
                    adv_failed.append(rec)
                    print(f"  WARN {name}  (advisory)")
                else:
                    crit_failed.append(rec)
                    print(f"  FAIL {name}")

        failed = crit_failed + adv_failed
        print(f"\n{len(selected) - len(failed)}/{len(selected)} passed"
              + (f", {len(crit_failed)} FAILED" if crit_failed else "")
              + (f", {len(adv_failed)} advisory warning(s)"
                 if adv_failed else ""))

        def report(title, rows):
            print("\n" + "=" * 68)
            for name, e, tb in rows:
                print(f"\n{title}: {name}\n{'-' * 68}")
                print(str(e).strip() or tb)
            print("=" * 68)

        if crit_failed:
            report("FAIL", crit_failed)
        if adv_failed:
            report("ADVISORY (fix this, but today's numbers are still valid)",
                   adv_failed)
        # Only a CRITICAL failure is worth withholding a report over.
        return 1 if crit_failed else 0


_TMP = _TMP2 = ""

if __name__ == "__main__":
    sys.exit(main())
