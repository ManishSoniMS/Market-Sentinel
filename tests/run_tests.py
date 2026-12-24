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
  python3 tests/run_tests.py --profile  # also print the slowest tests
"""
from __future__ import annotations

import importlib.util
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
# Critical tests see the TRACKED config only. A device's config.local.yaml
# (its tax slab, its capital) must never change what the suite asserts, or
# the phone and the Mac would disagree about whether the code is correct.
os.environ["MS_IGNORE_LOCAL_CONFIG"] = "1"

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
    true('shortlist[m] = screen(' in src
         and '("india", "universe_india"' in src
         and '("us", "universe_us"' in src,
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
    # these shell out only against temp-dir fixtures (a throwaway git
    # origin/clone, a reaped `true` process), never this repo or the network
    SUBPROCESS_FIXTURE_TESTS = {
        "docs_gate_exits_clean_when_headless",
        "run_lock_blocks_concurrent_update_and_clears_stale_locks"}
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
    # the TRACKED list alone: a fresh clone has no data/ copy
    nse = mc.load_holidays("nse_holidays.csv", dirs=("calendar",))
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
    handled |= set(pf._terminal().COMMANDS)      # routed to terminal.py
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
        ok, content, status_code, headers = True, b"%PDF-1.7 body", 200, {}

        def iter_content(self, _n):
            yield self.content

    calls = {"n": 0}

    def flaky(url, session=None, timeout=0, **_kw):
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


# ---------------------------------------------- offer-document lookup (v3.24)
# Fixtures are trimmed rows of SEBI's own pages (23 Dec 2026). No network.
def _sebi_fixture(name):
    with open(os.path.join(ROOT, "tests", "fixtures", "sebi", name),
              encoding="utf-8") as f:
        return f.read()


def _sebi_row(slug, title, date="Dec 16, 2026"):
    """A row in SEBI's markup, for names the saved pages do not contain."""
    return (f"<tr role='row'><td>{date}</td><td><a href=\"https://www.sebi.gov"
            f".in/filings/public-issues/dec-2026/{slug}\"  target=\"_blank\" "
            f"title=\"{title}\" class=\"points\"> {title}</a></td></tr>")


class _Web:
    """A fake requests session: routes by substring, records every request."""

    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def _answer(self, url, headers):
        self.seen.append(url)
        for part, reply in self.routes.items():
            if part in url:
                status, body, extra = (reply(headers) if callable(reply)
                                       else reply)
                break
        else:
            status, body, extra = 404, b"", {}
        data = body.encode() if isinstance(body, str) else body

        class R:
            status_code, ok, content = status, status < 400, data
            headers = extra
            text = data.decode("utf-8", "replace")

            def iter_content(self, n):
                for i in range(0, len(data), n):
                    yield data[i:i + n]
        return R()

    def get(self, url, headers=None, **_kw):
        return self._answer(url, headers or {})

    def post(self, url, data=None, headers=None, **_kw):
        return self._answer(url, headers or {})


def _sandbox(tmp):
    """ipo_doc with every path inside tmp, no gaps and a stub extractor."""
    d = load("ipo_doc")
    d.OUT = tmp
    d.DOCS_DIR = os.path.join(tmp, "ipo_docs")
    d.CACHE_ROOT = os.path.join(tmp, "cache")
    d.URLS_PATH = os.path.join(tmp, "data", "ipo_doc_urls.json")
    d.PAGE_GAP_S = 0
    d.extract_pages = lambda _p: ({"1": "x" * 6000}, "ok")
    return d


_PDF = (200, b"%PDF-1.7 body", {})


def _site(rows, **extra):
    """SEBI as a fake: one listing, a filing page per row, one PDF."""
    routes = {".pdf": _PDF, ".PDF": _PDF,
              "smid=11": (200, rows, {}), "getnewslistinfo": (200, "", {}),
              "smid=10": (200, _sebi_fixture("listing_draft.html"), {}),
              "/filings/public-issues/": (200, _sebi_fixture(
                  "filing_ksh.html"), {})}
    routes.update(extra)
    return _Web(routes)


def _dec(day=23):
    import datetime as dt
    return dt.date(2026, 12, day)


@test
def rhp_listing_row_without_rhp_in_slug_is_an_rhp():
    d = load("ipo_doc")
    rows = d.parse_listing(_sebi_row("ksh-international-limited_98375.html",
                                     "KSH International Limited"), 11)
    eq(rows[0]["kind"], "rhp", "the listing decides, not the slug")


@test
def addendum_and_corrigendum_rows_are_addenda():
    d = load("ipo_doc")
    rows = {x["company"]: x["kind"] for x in
            d.parse_listing(_sebi_fixture("listing_rhp.html"), 11)}
    eq(rows["Atomberg Technologies Limited"], "addendum")
    eq(rows["Swara Baby Products Limited"], "addendum")
    eq(rows["Social Worth Technologies Limited"], "addendum",
       "a corrigendum linking straight to a PDF must not be dropped")
    eq(rows["Supreet Chemicals Limited"], "rhp",
       "an 'Abridged Prospectus' side link must not make the row an addendum")


@test
def udrhp_from_draft_listing_is_drhp_and_only_used_without_rhp():
    import tempfile
    d = load("ipo_doc")
    drafts = d.parse_listing(_sebi_fixture("listing_draft.html"), 10)
    kinds = {x["slug"].rsplit("_", 1)[0]: x["kind"] for x in drafts}
    eq(kinds["chandan-steel-limited-udrhp-1"], "drhp")
    eq(kinds["sagar-defence-engineering-limited-udrhp-i"], "drhp")
    eq(kinds["absolute-projects-india-limited-addendum-to-drhp"], "addendum")
    eq(kinds["eco-fuel-systems-india-limited-rhp"], "rhp",
       "SEBI files some RHPs under drafts")
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        calls = []

        def draft():
            calls.append(1)
            return {"rows": drafts}
        rhp = {"rows": d.parse_listing(_sebi_fixture("listing_rhp.html"), 11)}
        web = _site("")
        st = d.fetch_issue({"name": "Sagar Defence Engineering Ltd",
                            "known": True}, rhp, None, web, draft=draft)
        eq((st["doc_type"], len(calls)), ("RHP", 0), "an RHP is preferred")
        st = d.fetch_issue({"name": "Chandan Steel Ltd", "known": True},
                           rhp, None, web, draft=draft)
        eq((st["status"], st["doc_type"]), ("ok", "DRHP"), st)


@test
def listing_title_text_is_parsed_and_matched():
    d = load("ipo_doc")
    rows = d.parse_listing(_sebi_row(
        "abc-9_1.html", "Zeta Polymers Limited - RHP"), 11)
    eq(rows[0]["company"], "Zeta Polymers Limited")
    eq(d.match_filings("Zeta Polymers Ltd", rows, _dec())["rhp"], rows[0],
       "the title matches even when the slug does not")


@test
def same_company_table():
    d = load("ipo_doc")
    for a, b, kind in (
            ("KSH International Ltd", "ksh-international-limited_98375.html",
             "exact"),
            ("K.P.R. Mill", "kpr-mill-limited", "exact"),
            ("M.K. Sons", "m-k-sons-limited", "exact"),
            ("M & B Engineering",
             "m-and-b-engineering-limited-rhp_1.html", "exact"),
            ("Wakefit IPO", "wakefit-innovations-limited-rhp_98126.html",
             "prefix"),
            ("Shree Ram Twistex", "shree-ram-finance-limited", None),
            ("Om Freight", "om-metallogic-limited", None),
            ("Ace", "acevector-limited", None),
            ("Limited", "Private Ltd", None)):
        eq(d.match_type(a, b), kind, f"{a} / {b}")
        eq(d.match_type(b, a), kind, f"{b} / {a}")
        eq(d.same_company(a, b), kind is not None)


@test
def ambiguous_match_fetches_nothing():
    import tempfile
    one = _sebi_row("tata-capital-limited-rhp_1.html", "Tata Capital Limited - RHP")
    two = _sebi_row("tata-capital-housing-finance-limited-rhp_2.html",
                    "Tata Capital Housing Finance Limited - RHP")
    three = _sebi_row("tata-capital-markets-limited-rhp_3.html",
                      "Tata Capital Markets Limited - RHP")
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        rows = {"rows": d.parse_listing(two + three, 11)}
        web = _site("")
        st = d.fetch_issue({"name": "Tata Capital"}, rows, None, web)
        eq(st["status"], "ambiguous_match")
        eq(len(st["candidates"]), 2)
        eq(web.seen, [], "nothing is fetched on a guess")
        m = d.match_filings("Tata Capital", d.parse_listing(one + two, 11),
                            _dec())
        eq(m["rhp"]["company"], "Tata Capital Limited", "exact wins")
        m = d.match_filings("Tata Capital", d.parse_listing(two, 11), _dec())
        eq((m["exact"], m["rhp"]["company"]),
           (False, "Tata Capital Housing Finance Limited"))


@test
def find_slug_and_match_filings_use_the_same_rule():
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        folder = os.path.join(d.DOCS_DIR, "wakefit-innovations-limited")
        os.makedirs(folder)
        json.dump({"name": "Wakefit Innovations Limited", "status": "ok"},
                  open(os.path.join(folder, "status.json"), "w"))
        rows = d.parse_listing(_sebi_row(
            "wakefit-innovations-limited-rhp_98126.html",
            "Wakefit Innovations Limited - RHP"), 11)
        eq(d.find_slug("Wakefit IPO"), "wakefit-innovations-limited")
        true(d.match_filings("Wakefit IPO", rows, _dec())["rhp"])


@test
def missing_folder_is_not_looked_up_not_not_found():
    import tempfile
    d = load("ipo_doc")
    with tempfile.TemporaryDirectory() as tmp:
        eq(d.load_status("nobody", tmp)["status"], "not_looked_up")
    t = load("send_telegram")
    ipo = _fx()
    ipo["doc_check"] = d.check_ipo(ipo, {"status": "not_looked_up"}, {})
    card = t.fmt_ipo_card1(ipo)
    true("was not looked up" in card and "could be found" not in card, card)


@test
def old_not_found_log_rows_still_render():
    t = load("send_telegram")
    card = t.fmt_ipo_card1({"name": "Old Co", "verdict": "NEUTRAL",
                            "doc_check": {"doc_status": "not_found"}})
    true("no RHP or DRHP could be found" in card, card)


@test
def discovery_works_with_nse_unreachable():
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        web = _site(_sebi_fixture("listing_rhp.html"),
                    **{"nseindia": (403, "", {})})
        d.run_docs(session=web, today=_dec())
        index = {i["name"]: i["status"] for i in json.load(
            open(os.path.join(d.DOCS_DIR, "index.json")))["issues"]}
        eq(index["Supreet Chemicals Limited"], "ok", index)


@test
def no_request_to_nseindia_com_or_bse_api():
    import contextlib
    import io
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        web = _site(_sebi_fixture("listing_rhp.html"))
        d.run_docs(session=web, today=_dec())
        eq({d.urlsplit(u).hostname for u in web.seen}, {"www.sebi.gov.in"})
        web = _site("")
        for url in ("https://www.nseindia.com/api/x",
                    "https://api.bseindia.com/x"):
            try:
                d._get(url, web)
                true(False, f"{url} was not refused")
            except RuntimeError:
                pass
        eq(web.seen, [])
        d.set_override("Bad Co", "https://api.bseindia.com/a.pdf")
        d.fetch_issue({"name": "Bad Co"}, {"rows": []}, None, web)
        eq(web.seen, [], "an owner link cannot reach a refused host either")
    ipo = load("ipo")
    with tempfile.TemporaryDirectory() as tmp:
        ipo.OUT = tmp
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ipo.calendar()
        true("not requested" in out.getvalue())
        true(not hasattr(ipo, "requests"), "ipo.py makes no request itself")


_HINT = ("https://www.sebi.gov.in/filings/public-issues/dec-2026/"
         "zeta-polymers-limited-rhp_1.html")


@test
def doc_url_hint_must_be_a_sebi_filing_page():
    import tempfile
    tmp = tempfile.mkdtemp()
    d = _sandbox(tmp)
    true(d.valid_hint(_HINT))
    for bad in ("javascript:alert(1)", _HINT.replace("www.sebi.gov.in", "evil.in"),
                _HINT.replace("https", "http"), _HINT + "?x=1", _HINT + "\n",
                _HINT.replace("sebi.gov.in", "sebi.gov.in.evil.com"),
                "https://www.sebi.gov.in/sebi_data/attachdocs/a.pdf",
                "https://www.sebi.gov.in/filings/public-issues/../x_1.html",
                None, 5):
        eq(d.valid_hint(bad), False, repr(bad))
    web = _Web({"/filings/": (302, "", {"Location": "https://evil.in/x.html"})})
    try:
        d._get(_HINT, web, sebi_only=True)
        true(False, "a redirect off SEBI must be refused")
    except RuntimeError:
        pass
    true(not any("evil.in" in u for u in web.seen))


@test
def late_stage_fetches_hint_and_card_says_found_after_analysis():
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        json.dump({"ipos": [
            {"name": "Zeta Polymers Ltd", "doc_url_hint": _HINT},
            {"name": "Eta Ltd", "doc_url_hint": "https://evil.in/a_1.html"},
        ]}, open(os.path.join(tmp, "ipo_analysis.json"), "w"))
        web = _site(_sebi_fixture("listing_rhp.html"))
        d.run_late(session=web)
        true(not any("evil.in" in u for u in web.seen))
        stored = json.load(open(d.URLS_PATH))
        eq(stored["zeta-polymers-ltd"]["source"], "analyst search")
        slug = d.find_slug("Zeta Polymers Ltd")
        status = d.load_status(slug)
        eq(status["status"], "ok", status)
        ipo = dict(_fx(), name="Zeta Polymers Ltd")
        ipo.pop("doc")
        ipo["doc_check"] = d.check_ipo(ipo, status, d.load_pages(slug))
        eq(ipo["doc_check"]["doc_status"], "found_late")
        eq(ipo["verdict"], "NEUTRAL")
        card = load("send_telegram").fmt_ipo_card1(ipo)
        true("RHP found after analysis" in card and _HINT in card
             and "tomorrow" in card, card)


@test
def owner_override_beats_analyst_hint():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        d.set_override("Zeta Polymers Limited", "https://owner.test/z.pdf")
        eq(d.set_analyst_hint("Zeta Polymers Ltd", _HINT, None), False)
        eq(d._override_for("Zeta Polymers Ltd"), "https://owner.test/z.pdf")
        web = _site("")
        d.fetch_issue({"name": "Zeta Polymers Ltd", "hint": _HINT},
                      {"rows": []}, None, web)
        eq(web.seen, ["https://owner.test/z.pdf"])


@test
def ok_override_is_not_redownloaded():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        page = ("https://www.sebi.gov.in/filings/public-issues/dec-2025/"
                "ksh-international-limited_98375.html")
        d.set_override("KSH International", page)
        web = _site("")
        eq(d.fetch_issue({"name": "KSH International"}, None, None,
                         web)["status"], "ok")
        n = len(web.seen)
        eq(d.fetch_issue({"name": "KSH International"}, None, None,
                         web)["status"], "ok")
        eq(len(web.seen), n, "same link, already read: no request at all")


@test
def download_resumes_with_range_and_rejects_truncated():
    import tempfile
    body = b"%PDF-1.7 " + b"x" * 100
    asked = []

    def dropping(headers):
        asked.append(headers.get("Range"))
        start = int(headers["Range"][6:-1]) if "Range" in headers else 0
        if start:
            return 206, body[start:], {
                "Content-Range": f"bytes {start}-{len(body)-1}/{len(body)}"}
        return 200, body[:40], {"Content-Length": str(len(body)),
                                "Accept-Ranges": "bytes"}
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        dest, info = os.path.join(tmp, "a", "rhp.pdf"), {}
        eq(d.download_pdf("https://x.test/a.pdf", dest, _Web(
            {".pdf": dropping}), pause=0, info=info), "ok")
        eq(asked, [None, "bytes=40-"])
        eq(open(dest, "rb").read(), body)
        eq((info["attempts"], info["bytes"]), (2, len(body)))
        short = _Web({".pdf": (200, body[:40],
                               {"Content-Length": str(len(body))})})
        eq(d.download_pdf("https://x.test/a.pdf", dest + "2", short, pause=0),
           "download_failed")
        true(not os.path.exists(dest + "2")
             and not os.path.exists(dest + "2.part"))


@test
def pdf_magic_within_first_kb_is_accepted():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        for pad, want in ((500, "ok"), (2000, "not_a_pdf")):
            web = _Web({".pdf": (200, b"\n" * pad + b"%PDF-1.7", {})})
            eq(d.download_pdf("https://x.test/a.pdf",
                              os.path.join(tmp, f"{pad}.pdf"), web), want)


@test
def pdf_link_with_uppercase_PDF_is_found():
    d = load("ipo_doc")
    eq(d.pdf_url_from_page(_sebi_fixture("filing_ksh.html"), _HINT),
       "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2025/"
       "1765787613227.PDF")


@test
def lookback_and_max_docs_cap_respected_with_priority():
    import json
    import tempfile
    rows = "".join(_sebi_row(f"{w}-works-limited-rhp_{n}.html",
                             f"{w.title()} Works Limited - RHP", f"Dec {n}, 2026")
                   for n, w in enumerate(("alpha", "bravo", "charlie", "delta",
                                          "echo", "foxtrot", "golf", "hotel"),
                                         start=10))
    rows += _sebi_row("old-works-limited-rhp_1.html", "Old Works Limited - RHP",
                      "Nov 1, 2026")
    rows += _sebi_row("zed-reit-limited-rhp_2.html", "Zed REIT - RHP")
    with tempfile.TemporaryDirectory() as tmp:
        d = _sandbox(tmp)
        json.dump({"ipos": [{"name": "Alpha Works Ltd",
                             "close_date": "2026-12-30"}]},
                  open(os.path.join(tmp, "ipo_analysis_prev.json"), "w"))
        d.run_docs(session=_site(rows), today=_dec())
        issues = json.load(open(os.path.join(d.DOCS_DIR, "index.json")))["issues"]
        got = [i["name"].split()[0] for i in issues if i["status"] == "ok"]
        eq(got, ["Alpha", "Hotel", "Golf", "Foxtrot", "Echo", "Delta"],
           "the known name first, then the newest, six in all")
        true(not any(i["name"].startswith(("Old", "Zed")) for i in issues))


@test
def every_non_ok_status_still_caps_apply():
    d = load("ipo_doc")
    t = load("send_telegram")
    for reason in d.FAIL_REASONS + ("check_failed", "found_late"):
        ipo = _fx()
        ipo["doc_check"] = d.check_ipo(ipo, {"status": reason}, {})
        eq(ipo["verdict"], "NEUTRAL", reason)
        card = t.fmt_ipo_card1(ipo)
        true("capped at NEUTRAL" in card, card)
        t.fmt_ipo_card2(ipo)
    import tempfile
    ipo = load("ipo")
    box = _sandbox(tempfile.mkdtemp())
    ipo._load_script = lambda _n: box
    sme = dict(_fx(), name="Nobody Sme Co", exchange="NSE SME")
    ipo._doc_check(sme)
    eq((sme["doc_check"]["doc_status"], sme["verdict"]),
       ("sme_issue", "NEUTRAL"))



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



# =====================================================================
#  Task 08 - real capital, "you decide" mode, loss diagnosis
# =====================================================================
_CAP_CFG = {"min_ticket_inr": 3000, "max_alloc_pct_per_trade": 10,
            "max_alloc_pct_per_invest": 15, "costs": {"assumed_ticket_inr": 3000}}


@test
def capital_uses_config_when_set():
    p = load("plan")
    c = p.compute_capital({"investable_inr": 150000, "source": "auto"},
                          23969, 40000)
    eq(c["capital_inr"], 150000)
    eq(c["source"], "config")
    eq(c["invested_inr"], 23969)
    eq(c["cash_inr"], 40000)
    eq(c["unallocated_inr"], 86031, "capital - invested - cash")


@test
def capital_falls_back_to_wallet_plus_portfolio_then_portfolio():
    p = load("plan")
    w = p.compute_capital({"investable_inr": 0, "source": "auto"}, 24000, 11000)
    eq((w["capital_inr"], w["source"]), (35000, "wallet"))
    o = p.compute_capital({"investable_inr": 0, "source": "auto"}, 24000, None)
    eq((o["capital_inr"], o["source"]), (24000, "portfolio"))
    n = p.compute_capital({"investable_inr": 0, "source": "auto"}, None, None,
                          fallback=25000)
    eq((n["capital_inr"], n["source"]), (25000, "fallback"))
    # a forced source with no data falls through instead of returning zero
    f = p.compute_capital({"investable_inr": 0, "source": "config"}, 24000,
                          None)
    eq(f["source"], "portfolio")
    pf = p.compute_capital({"investable_inr": 150000, "source": "portfolio"},
                           24000, 5000)
    eq((pf["capital_inr"], pf["source"]), (24000, "portfolio"),
       "portfolio forced means the old behaviour")


@test
def capital_reserve_pct_is_excluded():
    p = load("plan")
    c = p.compute_capital({"investable_inr": 100000, "reserve_pct": 10},
                          20000, None)
    eq(c["capital_inr"], 90000)
    eq(c["unallocated_inr"], 70000)


@test
def every_capital_consumer_uses_effective_capital():
    """Grep-style: the old portfolio-value-as-capital expressions are gone,
    so two parts of one report cannot disagree about the owner's money."""
    def src(name):
        return open(os.path.join(SCRIPTS, name)).read()
    ipo, intl, costs, plan_, risk, tg = (src(n) for n in (
        "ipo.py", "intl.py", "costs.py", "plan.py", "risk.py",
        "send_telegram.py"))
    for name, text in (("ipo.py", ipo), ("intl.py", intl)):
        true("effective_capital" in text, f"{name} must call it")
        true("market_value_total" not in text,
             f"{name} still reads portfolio value as capital")
        true("portfolio_value()" not in text, f"{name}: old helper still used")
    true("effective_capital" in costs and "effective_capital" in risk
         and "effective_capital" in plan_, "costs/risk/plan must use it")
    true('C["assumed_ticket_inr"]' not in costs,
         "costs.py must size tickets from capital, not the fixed figure")
    true('C.get("assumed_ticket_inr", 3000)' not in plan_,
         "plan.py deployment must use the sized ticket")
    true("fmt_capital_line" in tg, "reports must print the capital header")
    for name in ("analyst_prompt_daily.md", "analyst_prompt_us.md"):
        true("out/capital.json" in src(name), f"{name} must name the source")


@test
def ticket_size_follows_capital_and_alloc():
    p = load("plan")
    eq(p.ticket_for(150000, 10, "trade", _CAP_CFG)["ticket_inr"], 15000)
    eq(p.ticket_for(24000, 10, "trade", _CAP_CFG)["ticket_inr"], 3000,
       "small capital: the floor wins over the 10% cap")
    eq(p.ticket_for(150000, 5, "trade", _CAP_CFG)["ticket_inr"], 7500)
    t = p.ticket_for(150000, 20, "trade", _CAP_CFG)
    eq(t["ticket_inr"], 15000, "capped at max_alloc_pct_per_trade")
    eq(t["full_inr"], 30000)
    true(t["capped"], "the cap must be reported, not silent")
    inv = p.ticket_for(150000, 15, "invest", _CAP_CFG)
    eq(inv["ticket_inr"], 22500, "invest uses the invest cap")


@test
def bigger_ticket_lowers_cost_pct():
    c = load("costs")
    small = c.net_numbers("trade", "INR", 101.0, 108.0, 96.0, 3000, False,
                          "X.NS", 21)
    big = c.net_numbers("trade", "INR", 101.0, 108.0, 96.0, 15000, False,
                        "X.NS", 21)
    true(big["roundtrip_cost_pct"] < small["roundtrip_cost_pct"],
         "cost % must fall with ticket size")
    true(big["net_target_pct"] > small["net_target_pct"],
         "the same idea nets more at the bigger ticket")


class _EarnStub:
    DEFAULTS = {}

    @staticmethod
    def load():
        return {}


def _run_enrich(tmp, ideas, capital_cfg=None, mode="advise", open_n=0,
                max_near=3, regime=None, dossiers=None):
    """costs.enrich on a throwaway report: module paths and config are
    pointed at a temp dir, so no real data file is read or written."""
    import json as _j
    c = load("costs")
    p = load("plan")
    p.OUT = tmp
    p.PDB = os.path.join(tmp, "none.db")
    p.CFG["capital"] = capital_cfg or {"investable_inr": 150000,
                                       "source": "auto", "reserve_pct": 0}
    c._PLAN = p
    c.OUT = tmp
    c._earnings_mod = lambda: _EarnStub
    c._value_dossiers = lambda: (dossiers or {})
    c._open_value_inr = lambda: 0.0
    mc = os.path.join(tmp, "market_context.json")
    if regime:
        import json as _j2
        _j2.dump({"regimes": {"india": {"state": regime},
                              "us": {"state": regime}}}, open(mc, "w"))
    elif os.path.exists(mc):
        os.remove(mc)
    c.DECISION_MODE, c.MAX_NEAR_MISSES = mode, max_near
    c.GOV_MODE = "advise"
    c.MAX_OPEN = 10
    if open_n:
        _j.dump([{"ticker": f"O{k}"} for k in range(open_n)],
                open(os.path.join(tmp, "open_calls.json"), "w"))
    elif os.path.exists(os.path.join(tmp, "open_calls.json")):
        os.remove(os.path.join(tmp, "open_calls.json"))
    _j.dump({"date": "2026-11-26", "ideas": ideas},
            open(os.path.join(tmp, "report.json"), "w"))
    saved = list(sys.argv)
    sys.argv = ["costs", "enrich"]
    try:
        c.save_funnel = lambda f: None
        c.enrich()
    finally:
        sys.argv = saved
    return _j.load(open(os.path.join(tmp, "report.json")))


def _good(**kw):
    base = dict(current_price=103.0, entry_zone=[100.0, 101.0],
                stop_loss=95.0, target_1=112.0, min_amount_inr=0,
                alloc_pct=8, horizon="3 weeks", atr_pct=3.0)
    base.update(kw)
    return _idea(**base)


@test
def owner_choice_limits_flag_not_drop():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_good(ticker="A.NS", alloc_pct=20),
                                _good(ticker="B.NS", alloc_pct=5)],
                          open_n=10)
        names = [i["ticker"] for i in rep["ideas"]]
        eq(sorted(names), ["A.NS", "B.NS"],
           f"limits must flag, never hide: {rep.get('cost_filtered_out')}")
        a = next(i for i in rep["ideas"] if i["ticker"] == "A.NS")
        true("alloc_flag" in a and "30,000" in a["alloc_flag"]
             and "15,000" in a["alloc_flag"],
             "show the full-size and the capped figure")
        true(all(i.get("governor_flag") for i in rep["ideas"]),
             "a full book flags every idea, it does not drop any")


@test
def quality_failure_goes_to_your_call_section():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        wide = _good(ticker="W.NS", stop_loss=92.0, target_1=114.0,
                     current_price=104.0, atr_pct=4.0)  # 8.9% stop > 8% cap
        rep = _run_enrich(tmp, [wide])
        eq(rep["ideas"], [], "a quality failure is never endorsed")
        nms = rep["near_misses"]
        eq(len(nms), 1)
        eq(nms[0]["failed_gate"], "stop_cap")
        rule = nms[0]["failed_rule"]
        true("%" in rule and "> cap 8%" in rule, rule)
        true(nms[0].get("idea", {}).get("ticker") == "W.NS",
             "the full idea rides along for /card")


@test
def published_ideas_never_include_forbidden_instruments():
    """The invariant check ran on near-misses only, so a Rs 30 stock or a 3x
    ETF that cleared every quality gate was published."""
    import tempfile
    c = load("costs")

    def clean(**kw):   # levels that clear every quality gate
        base = dict(entry_zone=[99.0, 100.0], stop_loss=94.5,
                    target_1=111.0, current_price=104.0, atr_pct=3.0)
        base.update(kw)
        return _good(**base)

    penny = clean(ticker="PENNY.NS", entry_zone=[29.0, 30.0],
                  stop_loss=28.35, target_1=33.4, current_price=31.0)
    etf = clean(ticker="TQQQ", currency="USD", section="invest",
                horizon="6-12 months", validity_days=15,
                entry_zone=[78.0, 79.0], stop_loss=74.2, target_1=95.0,
                current_price=81.0)
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [clean(ticker="OK.NS"), penny, etf])
        eq([i["ticker"] for i in rep["ideas"]], ["OK.NS"],
           str(rep.get("cost_filtered_out")))
        eq(rep["near_misses"], [], "never offered as your call either")
        dropped = rep["cost_filtered_out"]
        eq(len(dropped), 2, str(dropped))
        true(all(c.gate_of(d) == "invariant" for d in dropped), str(dropped))
    true("invariant" in c.GATE_LABELS)


@test
def near_miss_never_includes_hard_invariant_breaks():
    import tempfile
    c = load("costs")
    eq(c.hard_invariant_break({"ticker": "TQQQ", "currency": "USD"}, 50.0),
       "leveraged or inverse product")
    true(c.hard_invariant_break({"ticker": "X.NS", "name": "Nifty 3x Bull"},
                                400.0))
    true(c.hard_invariant_break({"ticker": "PENNY.NS", "currency": "INR"},
                                30.0).startswith("penny"))
    true(c.hard_invariant_break({"ticker": "CHEAP", "currency": "USD"},
                                3.0).startswith("penny"))
    true(c.hard_invariant_break({"ticker": "NIFTY26NOVFUT"}, 500.0))
    true(c.hard_invariant_break(
        {"ticker": "Z.NS", "risks": "SEBI order against the promoter"},
        300.0, flag_text=""))
    eq(c.hard_invariant_break({"ticker": "OK.NS", "currency": "INR"}, 300.0,
                              flag_text=""), "")
    with tempfile.TemporaryDirectory() as tmp:
        bad = [_good(ticker="PENNY.NS", entry_zone=[29.0, 30.0],
                     stop_loss=26.0, target_1=36.0, current_price=33.0,
                     atr_pct=6.0),
               _good(ticker="TQQQ", currency="USD", entry_zone=[49.0, 50.0],
                     stop_loss=43.0, target_1=60.0, current_price=53.0,
                     atr_pct=6.0)]
        rep = _run_enrich(tmp, bad)
        eq(rep["near_misses"], [], "forbidden instruments are not 'your call'")


@test
def near_misses_are_tracked_with_tier():
    import sqlite3
    import tempfile
    t = load("tracker")
    with tempfile.TemporaryDirectory() as tmp:
        # an old database: no tier column, one published row
        old = os.path.join(tmp, "old.db")
        conn = sqlite3.connect(old)
        conn.executescript("""CREATE TABLE calls (id INTEGER PRIMARY KEY
          AUTOINCREMENT, pub_date TEXT, section TEXT, ticker TEXT, name TEXT,
          action TEXT, currency TEXT, entry_lo REAL, entry_hi REAL,
          stop_loss REAL, target_1 REAL, target_2 REAL, validity_days INTEGER,
          alloc_pct REAL, risk_tier TEXT, conviction TEXT,
          status TEXT DEFAULT 'PENDING', trigger_date TEXT, entry_fill REAL,
          close_date TEXT, close_price REAL, pct_return REAL, r_multiple REAL,
          last_price REAL, updated TEXT);
          INSERT INTO calls (pub_date, section, ticker, status)
          VALUES ('2026-07-06','trade','OLD.NS','WON');""")
        conn.commit()
        conn.close()
        t.DB = old
        c2 = t.db()
        eq(c2.execute("SELECT tier FROM calls").fetchone()[0], "published",
           "the migration leaves old rows published")
        # log a report with one near-miss
        nm = {"ticker": "NM.NS", "failed_gate": "net_rr",
              "failed_rule": "net R:R 1.05 < 1.2",
              "idea": _good(ticker="NM.NS", name="NM", section="trade")}
        import json as _j
        t.OUT = tmp
        _j.dump({"date": "2026-11-26", "ideas": [], "near_misses": [nm]},
                open(os.path.join(tmp, "report.json"), "w"))
        saved = list(sys.argv)
        sys.argv = ["tracker", "log"]
        try:
            t.log_report()
        finally:
            sys.argv = saved
        row = t.db().execute(
            "SELECT tier, tracked FROM calls WHERE ticker='NM.NS'").fetchone()
        eq((row[0], row[1]), ("near_miss", 0),
           "paper call: own tier, never in the model book")
        sc = load("scorecard")
        pub = [{"status": "WON", "close_date": "d", "r_multiple": 1.0}] * 3
        nmr = [{"status": "WON", "close_date": "d", "r_multiple": 2.0}] * 5
        v = sc.compare_near_misses(pub, nmr)
        true("too small" in v["verdict"] and not v["gate_may_be_too_strict"],
             "5 near-misses cannot condemn a gate")
        v = sc.compare_near_misses(pub, nmr * 5)
        true(v["gate_may_be_too_strict"], "25 closed near-misses that beat "
             "published ideas must be called out")


@test
def strict_mode_hides_near_misses():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        wide = _good(ticker="W.NS", stop_loss=92.0, target_1=114.0,
                     current_price=104.0, atr_pct=4.0)
        rep = _run_enrich(tmp, [wide], mode="strict")
        eq(rep["near_misses"], [])
        eq(rep["ideas"], [])
        rep = _run_enrich(tmp, [wide, dict(wide, ticker="V.NS"),
                                dict(wide, ticker="U.NS")], mode="advise",
                          max_near=2)
        eq(len(rep["near_misses"]), 2, "capped at max_near_misses")


@test
def keep_it_baseline_is_computed_and_taxed():
    p = load("plan")
    k = p.keep_it_baseline(15000, 21, 6.5, 31.2)
    close(k["gross_inr"], 15000 * 0.065 * 21 / 365, 0.01)
    close(k["after_tax_inr"], k["gross_inr"] * (1 - 0.312), 0.01)
    true(k["after_tax_inr"] < k["gross_inr"], "interest is taxed at the slab")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_good(ticker="A.NS")])
        ki = rep["ideas"][0]["keep_it"]
        eq(ki["amount_inr"], rep["ideas"][0]["ticket_inr"])
        true(ki["after_tax_inr"] > 0)


_FAKE_POS = [
    {"ticker": "AAA.NS", "invested": 10000.0, "market_value": 8800.0,
     "currency": "INR", "first_buy": "2026-01-12", "purpose": "invest"},
    {"ticker": "BBB.NS", "invested": 5000.0, "market_value": 5200.0,
     "currency": "INR", "first_buy": "2026-11-01", "purpose": "trade"},
    {"ticker": "CCC", "invested": 100.0, "market_value": 90.0,
     "currency": "USD", "first_buy": "2026-09-01", "purpose": "invest"},
]


@test
def diagnose_splits_add_up_to_total_pnl():
    a = load("attribution")
    rets = {"2026-01-12": -9.7, "2026-11-01": 2.3, "2026-09-01": 4.1}
    calls = [{"ticker": "BBB.NS", "pub_date": "2026-07-06"}]
    d = a.diagnose_core(_FAKE_POS, {}, calls, "2026-07-06",
                        lambda sym, start: rets[start], fx={"USD": 89.0})
    close(d["total_pnl_inr"], -1200 + 200 + (-10 * 89), 0.01)
    close(d["market_part_inr"] + d["picks_part_inr"], d["total_pnl_inr"],
          0.005, "market + picks must equal the total")
    close(sum(r["pnl_inr"] for r in d["rows"]), d["total_pnl_inr"], 0.005)
    for r in d["rows"]:
        close(r["market_part_inr"] + r["stock_part_inr"], r["pnl_inr"], 0.005)
    by = {r["ticker"]: r for r in d["rows"]}
    eq(by["AAA.NS"]["before_system"], True)
    eq(by["BBB.NS"]["before_system"], False)
    eq(by["BBB.NS"]["source"], "system call")
    eq(by["AAA.NS"]["source"], "own pick")
    eq(d["biggest_drag"]["ticker"], "AAA.NS")
    # a missing benchmark leaves the split exact (market part counts as 0)
    d2 = a.diagnose_core(_FAKE_POS, {}, calls, "2026-07-06",
                         lambda sym, start: None, fx={"USD": 89.0})
    close(d2["market_part_inr"] + d2["picks_part_inr"], d2["total_pnl_inr"],
          0.005)
    true(d2["any_benchmark_missing"])
    lines = a.diagnose_summary(d)
    eq(len(lines), 3)
    true(lines[0].startswith("Of your"), lines[0])


@test
def diagnose_uses_same_window_benchmark():
    import datetime as _d
    a = load("attribution")
    bought = (_d.date.today() - _d.timedelta(days=30)).isoformat()
    pos = [{"ticker": "NEW.NS", "invested": 1000.0, "market_value": 1000.0,
            "currency": "INR", "first_buy": bought, "purpose": "trade"}]
    seen = []

    def bench(sym, start):
        seen.append((sym, start))
        return 1.0
    a.diagnose_core(pos, {}, [], "2026-07-06", bench)
    true(seen and all(s == ("^NSEI", bought) for s in seen),
         f"the window must start at the buy date, got {seen}")
    # and the window maths: a series that fell early and flat since
    series = [("2026-07-06", 100.0), ("2026-09-01", 80.0),
              ("2026-10-27", 80.0), ("2026-11-26", 84.0)]
    close(a.window_return(series, "2026-07-06"), -16.0, 0.01)
    close(a.window_return(series, "2026-10-27"), 5.0, 0.01,
          "30 days ago -> now, not since July")
    eq(a.window_return(series, "2026-11-26"), None)
    # per-lot windows: two lots, two start dates
    seen.clear()
    pos2 = [dict(pos[0], first_buy="2026-01-01")]
    lots = {"NEW.NS": [{"date": "2026-01-01", "qty": 5, "price": 100.0},
                       {"date": bought, "qty": 5, "price": 100.0}]}
    a.diagnose_core(pos2, lots, [], "2026-07-06", bench)
    true(("^NSEI", bought) in seen and ("^NSEI", "2026-01-01") in seen)


@test
def config_capital_keys_are_sane():
    import yaml
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
    cap = cfg["capital"]
    true(isinstance(cap["investable_inr"], (int, float))
         and cap["investable_inr"] >= 0, "investable_inr must be >= 0")
    true(cap["source"] in ("auto", "config", "wallet", "portfolio"),
         "capital.source must be auto|config|wallet|portfolio")
    true(0 <= cap["reserve_pct"] < 50, "reserve_pct outside [0, 50)")
    true(cfg["decision_mode"] in ("advise", "strict"))
    true(isinstance(cfg["max_near_misses"], int)
         and 0 <= cfg["max_near_misses"] <= 10)
    true(0 < cfg["costs"]["liquid_fund_rate_pct"] < 15,
         "liquid_fund_rate_pct outside (0, 15)")
    # at least v2.7 (ticket sizing changed selection); later bumps are fine
    true(tuple(int(x) for x in cfg["ruleset_version"].lstrip("v").split("."))
         >= (2, 7), "ticket sizing changed selection: ruleset must be >= v2.7")
    eq(cap["investable_inr"], 0,
       "the owner sets investable_inr; the repo ships it unset")


@test
def indian_rupee_grouping_and_capital_header():
    t = load("send_telegram")
    eq(t.inr(150000), "\u20b91,50,000")
    eq(t.inr(23969), "\u20b923,969")
    eq(t.inr(12345678), "\u20b91,23,45,678")
    eq(t.inr(-1950), "-\u20b91,950")
    cfgd = {"capital": {"capital_inr": 150000, "source": "config",
                        "invested_inr": 23969, "cash_inr": 40000,
                        "unallocated_inr": 86031}}
    line = t.fmt_capital_line(cfgd)
    eq(len(line), 1, "a configured capital needs no warning")
    true("Planning capital \u20b91,50,000 (from config)" in line[0], line[0])
    true("unallocated \u20b986,031" in line[0], line[0])
    nag = t.fmt_capital_line({"capital": {"capital_inr": 23969,
                                          "source": "portfolio",
                                          "invested_inr": 23969,
                                          "cash_inr": None,
                                          "unallocated_inr": 0}})
    true(len(nag) == 2 and "capital.investable_inr" in nag[1], str(nag))


@test
def card_command_marks_near_misses_not_endorsed():
    p = load("portfolio")
    nm = {"ticker": "NM.NS", "failed_rule": "net R:R 1.05 < 1.2",
          "idea": _good(ticker="NM.NS")}
    rep = {"ideas": [_good(ticker="PUB.NS")], "near_misses": [nm]}
    idea, got = p.card_for("pub", [rep])
    eq(idea["ticker"], "PUB.NS")
    eq(got, None)
    idea, got = p.card_for("NM.NS", [rep])
    eq(got["failed_rule"], "net R:R 1.05 < 1.2")
    eq(p.card_for("ZZZ", [rep]), (None, None))
    names = p.command_names()
    true("card" in names and "diagnose" in names, "register both commands")



# =====================================================================
#  Task 09 - recoveries, scoped lessons, value investing
# =====================================================================
def _screener():
    return load("screener")


def _px(values):
    import pandas as pd
    return pd.Series(values, index=pd.date_range("2026-01-01",
                                                 periods=len(values),
                                                 freq="B"))


@test
def regime_recovery_fires_on_breadth_cross():
    import numpy as np
    import pandas as pd
    sc = _screener()
    idx = _px(list(np.linspace(150, 100, 110)) + [100] * 10)   # below falling 50DMA
    flat = pd.Series([20.0] * 40)
    eq(sc.classify_regime(idx, "NIFTY", flat, {})["state"], "BEARISH")
    crossed = pd.Series([30.0] * 30 + [40, 45, 48, 52, 55, 58, 60, 60, 60, 60])
    r = sc.classify_regime(idx, "NIFTY", crossed, {})
    eq(r["state"], "RECOVERY")
    true(any("breadth crossed above 50%" in t for t in r["recovery_triggers"]),
         str(r["recovery_triggers"]))
    eq(r["breadth_pct"], 60.0, "the breadth figure is recorded")
    # above 50% for a long time is NOT a fresh cross
    stale = pd.Series([60.0] * 40)
    eq(sc.classify_regime(idx, "NIFTY", stale, {})["state"], "BEARISH")
    # the 10-session return trigger
    jump = _px(list(np.linspace(150, 100, 110)) + [100, 100, 100, 100, 100,
                                                    100, 100, 100, 100, 108])
    r = sc.classify_regime(jump, "NIFTY", flat, {})
    eq(r["state"], "RECOVERY")
    true(any("10-session return" in t for t in r["recovery_triggers"]),
         str(r["recovery_triggers"]))


@test
def regime_recovery_fires_above_falling_50dma():
    import numpy as np
    import pandas as pd
    sc = _screener()
    c = _px(list(np.linspace(220, 100, 110)) + list(np.linspace(100, 120, 10)))
    r = sc.classify_regime(c, "NIFTY", pd.Series([20.0] * 40),
                           {"recovery_10d_return_pct": 99})
    eq(r["state"], "RECOVERY", "above the 20DMA and 50DMA, 50DMA still falling")
    true("50DMA still falls" in r["recovery_triggers"][0])
    # a market above a RISING 50DMA stays BULLISH, not RECOVERY
    up = _px(list(np.linspace(100, 150, 120)))
    eq(sc.classify_regime(up, "NIFTY", None, {})["state"], "BULLISH")


@test
def regime_bearish_stays_bearish_without_any_trigger():
    import numpy as np
    import pandas as pd
    sc = _screener()
    c = _px(list(np.linspace(150, 100, 120)))
    r = sc.classify_regime(c, "NIFTY", pd.Series([20.0] * 40), {})
    eq(r["state"], "BEARISH")
    eq(r["recovery_triggers"], [])
    # missing breadth never invents a recovery
    eq(sc.classify_regime(c, "NIFTY", None, {})["state"], "BEARISH")


@test
def breadth_is_share_of_universe_above_its_own_50dma():
    import numpy as np
    sc = _screener()
    n = 120
    up = _px(list(np.linspace(100, 160, n)))
    down = _px(list(np.linspace(160, 100, n)))
    flags = {"A": sc.above50_flags(up), "B": sc.above50_flags(up),
             "C": sc.above50_flags(down), "D": sc.above50_flags(down)}
    b = sc.breadth_series(flags, min_names=1)
    close(float(b.iloc[-1]), 50.0, 0.01, "2 of 4 names above their own 50DMA")
    flags["E"] = sc.above50_flags(up)
    flags["F"] = sc.above50_flags(up)
    b = sc.breadth_series(flags, min_names=1)
    close(float(b.iloc[-1]), 4 / 6 * 100, 0.01)
    only = sc.breadth_series({"A": flags["A"]}, min_names=5)
    eq(len(only), 0, "too few names to publish a breadth figure")


@test
def patient_entry_threshold_follows_regime_state():
    c = load("costs")
    eq(c.patient_entry_x("RECOVERY"), 0.25)
    eq(c.patient_entry_x("BULLISH"), 0.25)
    eq(c.patient_entry_x("BEARISH"), 0.5)
    eq(c.patient_entry_x("NEUTRAL"), 0.5)
    eq(c.patient_entry_x("MADE_UP"), c.GEO.get("patient_entry_x_atr", 0.5),
       "an unknown state falls back to geometry.patient_entry_x_atr")
    eq(c.patient_entry_x(None), c.GEO.get("patient_entry_x_atr", 0.5))
    # zone top 0.3 ATR below price: fine when rising, rejected when falling
    idea = _idea(current_price=100.0)
    entry = 100.0 * (1 - 0.3 * 2.0 / 100)
    eq(c.patient_entry_verdict(idea, entry, 2.0, "RECOVERY"), "")
    true(c.patient_entry_verdict(idea, entry, 2.0, "BEARISH"))
    # the message states the figure actually applied
    true("0.5x ATR" in c.patient_entry_verdict(idea, entry, 2.0, "BEARISH"))


@test
def calls_record_regime_state():
    import json as _j
    import sqlite3
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_good(ticker="A.NS", alloc_pct=10)],
                          regime="RECOVERY")
        i = rep["ideas"][0]
        eq(i["regime_state"], "RECOVERY")
        close(i["alloc_pct"], 7.5, 0.01, "RECOVERY swing long is x0.75 size")
        true("RECOVERY" in i.get("alloc_note", ""))
        t = load("tracker")
        t.DB = os.path.join(tmp, "calls.db")
        t.OUT = tmp
        saved = list(sys.argv)
        sys.argv = ["tracker", "log"]
        try:
            t.log_report()
        finally:
            sys.argv = saved
        row = t.db().execute("SELECT regime_state FROM calls "
                             "WHERE ticker='A.NS'").fetchone()
        eq(row[0], "RECOVERY", "the call row carries the state it was "
           "published into")
        # an old database gains the column and keeps its rows
        old = os.path.join(tmp, "old.db")
        conn = sqlite3.connect(old)
        conn.executescript("CREATE TABLE calls (id INTEGER PRIMARY KEY "
                           "AUTOINCREMENT, pub_date TEXT, ticker TEXT);"
                           "INSERT INTO calls (pub_date, ticker) "
                           "VALUES ('2026-07-06','OLD.NS');")
        conn.commit()
        conn.close()
        t.DB = old
        cols = [r[1] for r in t.db().execute("PRAGMA table_info(calls)")]
        true("regime_state" in cols and "tier" in cols)
    a = load("attribution")
    true("by_regime_state" in open(os.path.join(SCRIPTS, "attribution.py"))
         .read(), "day-one red must be reported by regime state")


_LESSONS = """# Market Sentinel lessons
L10 [2026-09-12, 4 cases, BEARISH]: momentum chases failed.
L7 [2026-11-13, 25 cases, BEARISH/NEUTRAL]: exit at T1.
L1 [2026-11-13, 35 cases]: need a named catalyst.
C2 [2026-10-11, candidate, 1 case, RECOVERY]: a candidate.
not a lesson line
"""


@test
def lesson_scope_parser_reads_states_and_dates():
    import datetime as _d
    L = load("lessons")
    ls = {l["id"]: l for l in L.parse_lessons(_LESSONS)}
    eq(sorted(ls), ["C2", "L1", "L10", "L7"])
    eq(ls["L10"]["states"], ["BEARISH"])
    eq(ls["L10"]["date"], "2026-09-12")
    eq(ls["L10"]["cases"], 4)
    eq(ls["L7"]["states"], ["BEARISH", "NEUTRAL"])
    eq(ls["L1"]["states"], [])
    eq(ls["L1"]["scoped"], False)
    eq(ls["C2"]["candidate"], True)
    eq(ls["C2"]["cases"], 1)
    true(L.applies_in(ls["L10"], "BEARISH"))
    true(not L.applies_in(ls["L10"], "RECOVERY"), "scoped to BEARISH only")
    true(L.applies_in(ls["L1"], "BULLISH"), "unscoped applies everywhere")
    res = L.check(list(ls.values()), today=_d.date(2026, 11, 26))
    eq(res["stale"], ["L10"], "75 days old with no re-confirmation")
    eq(sorted(res["unscoped"]), ["L1"])
    eq(res["ok"], False)


@advisory
def lessons_are_dated_scoped_and_fresh():
    L = load("lessons")
    if not os.path.exists(L.PATH):
        return
    res = L.check(L.parse_lessons(open(L.PATH).read()))
    probs = []
    if res["stale"]:
        probs.append(f"stale (>8 weeks, not re-confirmed): "
                     f"{', '.join(res['stale'])}")
    if res["unscoped"]:
        probs.append(f"no regime state (applies everywhere): "
                     f"{', '.join(res['unscoped'])}")
    if res["undated"]:
        probs.append(f"undated: {', '.join(res['undated'])}")
    true(not probs, "data/lessons.md: " + "; ".join(probs)
         + " (the Sunday analyst owns this file)")


def _vdoss(**kw):
    d = {"ticker": "VAL.NS", "name": "Val Ltd", "sector": "Industrials",
         "industry": "Specialty Industrial Machinery", "price": 150.0,
         "durability": {"score": 78},
         "past": {"net_income": [1e9, 2e9, 3e9], "loss_years": 0,
                  "op_cash_flow": [1e9, 1.5e9, 2e9],
                  "profit_jump_warning": False},
         "present": {"roe_pct": 18.0, "debt_to_equity": 0.3, "pe": 15.0,
                     "eps_ttm": 10.0, "pe_own_median_5y": 20.0,
                     "pe_method": "clean-v1", "eps_normalised": 8.0,
                     "vs_own_history": "cheap vs own history",
                     "pct_from_52w_high": -20.0, "peg": 1.0,
                     "sector_pe_median": 25.0}}
    for k, v in kw.items():
        sect, key = k.split("__", 1) if "__" in k else (None, k)
        if sect:
            d[sect][key] = v
        else:
            d[key] = v
    return d


@test
def value_screen_applies_every_threshold():
    V = load("value")
    ok = V.screen_one(_vdoss(), 25.0)
    eq(ok["failed"], [], f"the fixture must pass: {ok['failed']}")
    eq(ok["passed"], True)
    cases = {
        "durability": _vdoss(durability={"score": 64}),
        "roe": _vdoss(present__roe_pct=14.9),
        "debt_equity": _vdoss(present__debt_to_equity=0.71),
        "cash_flow": _vdoss(past__op_cash_flow=[1e9, -1e8, 2e9]),
        "loss_making": _vdoss(past__net_income=[1e9, 2e9, -3e9]),
        "profit_jump": _vdoss(past__profit_jump_warning=True),
        "valuation_history": _vdoss(present__vs_own_history=
                                    "expensive vs own history"),
        "discount": _vdoss(present__pct_from_52w_high=-10.0,
                           present__peg=1.5),
        "no_eps": _vdoss(present__eps_ttm=None),
        "upside": _vdoss(present__pe_own_median_5y=10.0),
        "own_pe_implausible": _vdoss(present__pe_own_median_5y=250.0),
        "pe_history_stale": _vdoss(present__pe_method=None),
    }
    for rule, d in cases.items():
        r = V.screen_one(d, 25.0 if rule != "upside" else 10.0)
        true(rule in r["failed"], f"{rule} not flagged: {r['failed']}")
        eq(r["passed"], False)
    true("no_dossier" in V.screen_one(None)["failed"])
    # either discount route is enough
    true("discount" not in V.screen_one(_vdoss(present__pct_from_52w_high=-5.0,
                                               present__peg=0.9), 25.0)["failed"])
    true("discount" not in V.screen_one(_vdoss(present__pct_from_52w_high=-16.0,
                                               present__peg=None), 25.0)["failed"])
    # every rule id is named for the report
    for rule in V.RULES:
        true(rule in V.RULE_LABELS, f"{rule} has no label")


@test
def value_screen_skips_de_for_banks():
    V = load("value")
    bank = _vdoss(industry="Banks - Regional", sector="Financial Services",
                  present__debt_to_equity=9.0)
    true("debt_equity" not in V.screen_one(bank, 25.0)["failed"],
         "leverage is a bank's business")
    nbfc = _vdoss(industry="Credit Services", sector="Financial Services",
                  present__debt_to_equity=4.0)
    true("debt_equity" not in V.screen_one(nbfc, 25.0)["failed"])
    industrial = _vdoss(present__debt_to_equity=9.0)
    true("debt_equity" in V.screen_one(industrial, 25.0)["failed"],
         "the D/E test still applies to everyone else")
    eq(V.is_lender(bank), True)
    eq(V.is_lender(industrial), False)


@test
def value_fair_value_range_and_after_tax_upside():
    V = load("value")
    fv = V.fair_value(_vdoss(), 25.0, 150.0, 13.0)
    eq((fv["low"], fv["high"], fv["mid"]), (200.0, 250.0, 225.0))
    close(fv["upside_pct"], 50.0, 0.05)
    close(fv["after_tax_upside_pct"], 43.5, 0.05, "50% x (1 - 13% LTCG)")
    # sector median missing: the range collapses to the own-history figure
    fv2 = V.fair_value(_vdoss(), None, 150.0, 13.0)
    eq((fv2["low"], fv2["high"]), (200.0, 200.0))
    eq(fv2["sector_missing"], True)
    # a sector P/E below the own median swaps the ends, never inverts them
    fv3 = V.fair_value(_vdoss(), 15.0, 150.0, 13.0)
    eq((fv3["low"], fv3["high"]), (150.0, 200.0))
    # no gain, no tax: a loss is not "after-tax" improved
    fv4 = V.fair_value(_vdoss(), 25.0, 300.0, 13.0)
    true(fv4["after_tax_upside_pct"] == fv4["upside_pct"] < 0)
    eq(V.fair_value(_vdoss(present__eps_ttm=-1.0), 25.0, 150.0, 13.0), None)


@test
def value_tranches_sum_to_planned_amount():
    V = load("value")
    cfg = {"tranches": [0.4, 0.3, 0.3], "tranche_drops_pct": [0, 5, 10],
           "tranche_days": 30}
    p = V.build_plan(1640.0, 15000, cfg, 0)
    eq([t["amount_inr"] for t in p["tranches"]], [6000, 4500, 4500])
    eq([t["level"] for t in p["tranches"]], [1640.0, 1558.0, 1476.0])
    eq([t["drop_pct"] for t in p["tranches"]], [0, 5, 10])
    eq(p["tranche_days"], 30)
    for planned in (10001, 7777, 3, 123457):
        q = V.build_plan(100.0, planned, cfg, 0)
        eq(sum(t["amount_inr"] for t in q["tranches"]), planned,
           f"parts must add to exactly {planned}")
    small = V.build_plan(100.0, 5000, cfg, 3000)
    eq(sum(t["amount_inr"] for t in small["tranches"]), 5000)
    true(all(t["amount_inr"] >= 3000 for t in small["tranches"])
         or len(small["tranches"]) == 1,
         "a tranche under the ticket floor is merged, not published")
    eq([t["n"] for t in small["tranches"]],
       list(range(1, len(small["tranches"]) + 1)))


def _videa(**kw):
    base = {"section": "value", "ticker": "VAL.NS", "name": "Val Ltd",
            "thesis": "cheap", "why_cheap": "cyclical trough",
            "trap_risk": "low", "trap_reason": "demand is temporary",
            "moat": "scale", "management": "clean",
            "thesis_break": "Exit if two consecutive quarters show "
                            "revenue decline.", "alloc_pct": 10}
    base.update(kw)
    return base


@test
def value_gate_replaces_geometry_for_value_section():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_videa()], dossiers={"VAL.NS": _vdoss()})
        eq([i["ticker"] for i in rep["ideas"]], ["VAL.NS"],
           f"a 1-3 year value idea must not be dropped by geometry: "
           f"{rep.get('cost_filtered_out')}")
        i = rep["ideas"][0]
        eq(i["stop_loss"], None, "no swing stop on a value idea")
        eq(i["horizon"], "1-3 years")
        close(i["value"]["fair_mid"], 225.0, 0.01)
        eq(sum(t["amount_inr"] for t in i["value"]["tranches"]),
           i["value"]["planned_inr"])
        eq(i["value"]["planned_inr"], 15000, "10% of Rs 1.5 lakh")
        eq(i["tax_rate_applied_pct"], 13.0, "long-term equity tax")
        # no thesis-break condition: dropped, and said so
        rep = _run_enrich(tmp, [_videa(thesis_break="")],
                          dossiers={"VAL.NS": _vdoss()})
        eq(rep["ideas"], [])
        true(any("thesis-break" in d for d in rep["cost_filtered_out"]),
             str(rep["cost_filtered_out"]))
        # low durability, expensive, thin upside, no dossier: all dropped
        for bad in (_vdoss(durability={"score": 50}),
                    _vdoss(present__vs_own_history="expensive vs own history"),
                    _vdoss(present__pe_own_median_5y=11.0)):
            rep = _run_enrich(tmp, [_videa()], dossiers={"VAL.NS": bad})
            eq(rep["ideas"], [], "a value rule must drop it")
        rep = _run_enrich(tmp, [_videa()], dossiers={})
        eq(rep["ideas"], [])
        # the analyst may adjust the range, but Python keeps the original
        rep = _run_enrich(tmp, [_videa(fair_value_adjusted={
            "low": 180, "high": 240, "reason": "FY27 guidance cut"})],
            dossiers={"VAL.NS": _vdoss()})
        v = rep["ideas"][0]["value"]
        eq((v["fair_low"], v["fair_high"]), (180.0, 240.0))
        eq((v["original_fair"]["low"], v["original_fair"]["high"]),
           (200.0, 250.0))
        eq(v["adjusted"], True)
        # without a reason the adjustment is ignored
        rep = _run_enrich(tmp, [_videa(fair_value_adjusted={
            "low": 300, "high": 400, "reason": ""})],
            dossiers={"VAL.NS": _vdoss()})
        eq(rep["ideas"][0]["value"]["fair_low"], 200.0)
        # at most max_value_ideas per run
        ds = {f"V{n}.NS": _vdoss(ticker=f"V{n}.NS") for n in range(3)}
        rep = _run_enrich(tmp, [_videa(ticker=f"V{n}.NS") for n in range(3)],
                          dossiers=ds)
        eq(len([i for i in rep["ideas"] if i["section"] == "value"]), 2)


@test
def value_gate_appears_in_the_funnel():
    import tempfile
    c = load("costs")
    true("value" in c.GATE_LABELS, "GATE_LABELS needs the key")
    eq(c.gate_of("X.NS (value: durability 50 < 65)"), "value")
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_videa(thesis_break="")],
                          dossiers={"VAL.NS": _vdoss()})
        eq(rep["funnel"]["dropped_by_gate"].get("value"), 1)
        eq(len(rep["near_misses"]), 1, "a failed value idea is a near-miss")
        eq(rep["near_misses"][0]["failed_gate"], "value")


@test
def value_ideas_not_blocked_by_bearish_regime():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = _run_enrich(tmp, [_videa()], dossiers={"VAL.NS": _vdoss()},
                          regime="BEARISH")
        eq([i["ticker"] for i in rep["ideas"]], ["VAL.NS"],
           "buying when others are fearful is the point")
        eq(rep["ideas"][0]["regime_state"], "BEARISH")
    c = load("costs")
    eq(c.value_verdict(_videa(), _vdoss(),
                       load("value").fair_value(_vdoss(), 25.0, 150.0, 13.0)),
       "")


@test
def commodity_rebalance_line_only_outside_band():
    V = load("value")
    pos = [{"ticker": "GOLDBEES.NS", "market_value": 10000},
           {"ticker": "TATSILV.NS", "market_value": 15000},
           {"ticker": "HDFCBANK.NS", "market_value": 50000}]
    tgt = {"gold": 10, "silver": 0}
    # capital 100000: gold 10% (on target), silver 15% vs 0 -> reduce 15000
    out = V.rebalance_lines(pos, 100000, tgt, 5)
    eq([r["metal"] for r in out], ["silver"], "gold is inside the band")
    eq(out[0]["action"], "reduce")
    eq(out[0]["amount_inr"], 15000)
    true("\u20b915,000" in out[0]["line"], out[0]["line"])
    # exactly at the band edge: no line
    edge = V.rebalance_lines([{"ticker": "TATSILV.NS", "market_value": 5000}],
                             100000, {"silver": 0}, 5)
    eq(edge, [])
    # under target past the band: add
    low = V.rebalance_lines([], 100000, {"gold": 10}, 5)
    eq((low[0]["action"], low[0]["amount_inr"]), ("add", 10000))
    eq(V.rebalance_lines(pos, 0, tgt, 5), [], "no capital, no advice")


@test
def value_tranches_tracked_separately():
    import json as _j
    import tempfile
    t = load("tracker")
    with tempfile.TemporaryDirectory() as tmp:
        t.DB = os.path.join(tmp, "calls.db")
        conn = t.db()
        plan = [{"n": 1, "amount_inr": 6000, "level": 100.0, "drop_pct": 0},
                {"n": 2, "amount_inr": 4500, "level": 95.0, "drop_pct": 5},
                {"n": 3, "amount_inr": 4500, "level": 90.0, "drop_pct": 10}]
        rep = {"date": "2026-11-26", "ideas": [{
            "section": "value", "ticker": "VAL.NS", "name": "Val",
            "value": {"tranches": plan, "price": 100.0, "fair_mid": 130.0,
                      "tranche_days": 30}}]}
        eq(t.log_value(conn, rep), 3)
        conn.commit()
        rows = conn.execute("SELECT tranche_no, status, setup, fill_price "
                            "FROM value_tranches ORDER BY tranche_no"
                            ).fetchall()
        eq([(r[0], r[1]) for r in rows],
           [(1, "FILLED"), (2, "PENDING"), (3, "PENDING")],
           "the 'now' part is filled at publication, the others wait")
        eq({r[2] for r in rows}, {"value"})
        eq(rows[0][3], 100.0)
        eq(conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 0,
           "a value idea is not a swing call (it has no stop)")
        eq(t.log_value(conn, rep), 0, "one live staged buy per name")
        # fill rules, each tranche on its own
        tr2 = {"pub_date": "2026-11-26", "level_price": 95.0,
               "deadline": "2026-12-26"}
        bars = [("2026-11-26", 100, 99, 100), ("2026-11-27", 99, 96, 97),
                ("2026-11-28", 97, 94.5, 96)]
        eq(t.fill_decision(tr2, bars, "2026-11-28"),
           ("2026-11-28", 95.0, "price reached its level"))
        gap = [("2026-11-27", 92, 91, 93)]
        eq(t.fill_decision(tr2, gap, "2026-11-27")[1], 92,
           "a gap below the level fills at the open")
        slow = [("2026-12-26", 99, 98, 99)]
        eq(t.fill_decision(tr2, slow, "2026-12-26"),
           ("2026-12-26", 99, "time limit reached"))
        eq(t.fill_decision(tr2, [("2026-11-27", 99, 98, 99)], "2026-11-27"),
           None)
        # NIFTY comparison only once the 3-month date has arrived
        series = [("2026-11-26", 100.0), ("2027-01-15", 105.0)]
        eq(t.bench_return(series, "2026-11-26", 3), None)
        series.append(("2027-02-26", 110.0))
        close(t.bench_return(series, "2026-11-26", 3), 10.0, 0.01)


@test
def prompts_require_lesson_scope_and_value_trap_check():
    def read(n):
        return " ".join(open(os.path.join(SCRIPTS, n)).read().split())
    wk, dy, us = (read(f"analyst_prompt_{n}.md")
                  for n in ("weekly", "daily", "us"))
    true("regime state" in wk and "BEARISH, NEUTRAL, RECOVERY, BULLISH" in wk,
         "the weekly prompt must require a state on every lesson")
    true("applying everywhere" in wk and "lessons.py check" in wk)
    for name, text in (("daily", dy), ("us", us)):
        true("LESSON SCOPE" in text, f"{name} must scope lesson citations")
        true("cannot be your reason" in text,
             f"{name}: out-of-state lessons may not be a rejection reason")
        true("RECOVERY" in text, f"{name} must define RECOVERY")
        true("0.25 x atr_pct" in text, f"{name} must state the 0.25 entry gap")
    for token in ("TASK VALUE", "why_cheap", "trap_risk", "thesis_break",
                  "TEMPORARY or PERMANENT", "moat", "management",
                  "fair_value_adjusted", "Python keeps the original",
                  "NO swing stop", "out/value.json"):
        true(token in dy, f"daily prompt lacks: {token}")
    true("thesis_break" in us and "out/value.json" in us)
    true("Never emit entry zones" in us and "Do NOT emit entry zones" in dy)
    true("fair value for gold, silver" in dy,
         "the analyst must not invent a fair value for a metal")


# =====================================================================
#  Task 10 - Sentinel Terminal
# =====================================================================
def _term_dossier(ticker, name, industry, pe, roe=18.0, score=80, yld=1.5,
                  inr=True):
    return {
        "ticker": ticker, "name": name, "sector": "Financial Services",
        "industry": industry, "market_cap": 5e11 if inr else 5e10,
        "price": 100.0,
        "past": {"years": ["2023-03-31", "2024-03-31", "2025-03-31"],
                 "revenue": [1e10, 1.2e10, 1.4e10],
                 "net_income": [2e9, 2.4e9, 2.8e9],
                 "op_margin_pct": [20.0, 21.0, 22.0],
                 "net_margin_pct": [15.0, 16.0, 17.0],
                 "op_cash_flow": [1e9, 1.5e9, 2e9],
                 "revenue_cagr_pct": 18.0, "profit_cagr_pct": 18.0},
        "present": {"pe": pe, "pb": 2.0, "roe_pct": roe,
                    "dividend_yield_pct": yld, "debt_to_equity": 0.3,
                    "pct_from_52w_high": -10.0},
        "future_inputs": {"next_earnings_date": "2027-01-20"},
        "durability": {"score": score, "grade": "durable",
                       "components": {"revenue_growth": 2, "margin_trend": 1}},
        "flags": ["fixture flag"],
    }


def _term_env(tmp):
    """terminal.py wired to a throwaway tree of fixture caches. Every
    network entry point raises, so a command that needs the network fails
    loudly instead of quietly succeeding on the owner's connection."""
    import datetime as _d
    import json as _j
    sys.modules.pop("pricecache", None)    # a private copy: tests patch it
    t = load("terminal")
    out, dat = os.path.join(tmp, "out"), os.path.join(tmp, "data")
    os.makedirs(out), os.makedirs(dat)
    t.ROOT, t.OUT = tmp, out
    pc = t.pricecache
    pc.PATH = os.path.join(out, "price_cache.json")

    def put(name, obj):
        with open(os.path.join(out, name), "w") as f:
            _j.dump(obj, f)
    with open(os.path.join(dat, "universe_india.csv"), "w") as f:
        f.write("ticker,name\nACME.NS,Acme Bank Ltd.\nBETA.NS,Beta Bank Ltd.\n"
                "GAMMA.NS,Gamma Steel Ltd.\nACMEX.NS,Acmex Foods Ltd.\n")
    with open(os.path.join(dat, "universe_us.csv"), "w") as f:
        f.write("ticker,name\nUSCO,US Company Inc.\n")
    docs = {"ACME.NS": _term_dossier("ACME.NS", "Acme Bank Ltd.", "Banks", 14.0),
            "BETA.NS": _term_dossier("BETA.NS", "Beta Bank Ltd.", "Banks", 20.0),
            "GAMMA.NS": _term_dossier("GAMMA.NS", "Gamma Steel Ltd.", "Steel",
                                      9.0, yld=3.0),
            "USCO": _term_dossier("USCO", "US Company Inc.", "Banks", 11.0,
                                  inr=False)}
    put("lifecycle.json", {"as_of": "2026-11-25T10:59:56", "assets": docs})
    put("lifecycle_universe.json", {})
    today = _d.date.today()
    days = []
    d = today
    while len(days) < 260:
        if d.weekday() < 5:
            days.append(d)
        d -= _d.timedelta(days=1)
    days.reverse()

    def series(start, step):
        return [round(start + step * i, 2) for i in range(260)]
    ent = lambda c: {"d": [x.toordinal() for x in days], "c": c,
                     "v": [1000] * 259 + [3000]}
    pc.save({"ACME.NS": ent(series(100, 0.2)), "BETA.NS": ent(series(100, -0.1)),
             "GAMMA.NS": ent(series(50, 0.05)), "USCO": ent(series(80, 0.1))},
            pc.PATH, as_of="2026-11-26T07:20")
    put("market_context.json", {
        "date": "2026-11-26",
        "regimes": {"india": {"state": "BULLISH", "detail": "NIFTY up",
                              "breadth_pct": 60.6},
                    "us": {"state": "RECOVERY", "detail": "S&P up",
                           "breadth_pct": 58.4}},
        "indices": [{"index": "NIFTY 50", "last": 25938.8, "chg_1d_pct": 0.46,
                     "chg_1w_pct": 2.8}],
        "commodities": [{"commodity": "Gold", "last_usd": 3594.1,
                         "chg_1d_pct": 1.6, "chg_1m_pct": -11.0}],
        "crypto": [{"coin": "BTC", "price_usd": 60540, "chg_24h_pct": 2.7,
                    "chg_30d_pct": -23.7}],
        "headlines": [{"source": "Wire", "title": "Acme Bank posts quarterly update"},
                      {"source": "Wire", "title": "Oil prices drift lower"}]})
    put("fx_rate.json", {"usd_inr": 92.5, "as_of": "2026-11-26T11:43:59"})
    soon = (today + _d.timedelta(days=3)).isoformat()
    far = (today + _d.timedelta(days=40)).isoformat()
    put("earnings.json", {
        "as_of": "2026-11-26",
        "reporters": [{"ticker": "ACME.NS", "name": "Acme", "reacted": True,
                       "announced": "2026-11-24T18:00", "timing": "after_close",
                       "ret_pct": 1.5, "rel_ret_pct": 0.5, "volume_x": 2.0},
                      {"ticker": "BETA.NS", "reacted": False}],
        "upcoming": [{"ticker": "GAMMA.NS", "date": soon, "timing": "before_open"},
                     {"ticker": "USCO", "date": far, "timing": "after_close"}]})
    put("value.json", {"as_of": "2026-11-26", "candidates": [
        {"ticker": "ACME.NS", "durability": 80,
         "fair_value": {"after_tax_upside_pct": 25.0},
         "metrics": {"pe": 14.0}}]})
    put("shortlist.json", {"date": "2026-11-26", "india": [
        {"ticker": "GAMMA.NS", "trade_score": 55.0, "ret_1m_pct": 5.0,
         "ret_3m_pct": 9.0, "rsi14": 60}], "us": []})
    put("risk.json", {"as_of": "2026-11-25", "portfolio_value": 20000,
                      "position_count": 1, "annualised_vol_pct": 20.0,
                      "var95_daily_pct": -2.0, "var95_daily_amt": -400,
                      "var99_daily_pct": -3.0, "risk_contribution": [
                          {"ticker": "ACME.NS", "weight_pct": 100.0,
                           "risk_pct": 100.0, "vol_pct": 20.0}],
                      "scenarios": [{"scenario": "Oil shock", "portfolio_pct": -2.0,
                                     "portfolio_amt": -400}]})
    put("week_ahead.json", {"calendar": [
        {"day": "Mon Dec 1", "event": "India GDP release", "holding": False}]})
    put("portfolio.json", {"positions": [
        {"ticker": "ACME.NS", "qty": 5, "avg_cost": 100.0, "unrealized_pct": 4.0,
         "days_held": 30}]})
    put("report.json", {"results_block": [
        {"ticker": "ACME.NS", "quarter": "Q2 FY27", "revenue_growth_pct": 12.0,
         "op_profit_growth_pct": 10.0, "pat_growth_pct": 15.0,
         "stance": "WATCH"}]})
    put("dividends_cache.json", {"ACME.NS": {
        "t": _d.datetime.now().isoformat(timespec="minutes"),
        "rows": [[today.isoformat(), 4.0]]}})
    _no_network(t)
    return t


_NET_CALLS: list = []


def _no_network(t):
    """Make every network path of the terminal raise and record the try."""
    _NET_CALLS.clear()

    def boom(*a, **k):
        _NET_CALLS.append(a)
        raise OSError("network is disabled in this test")
    t.pricecache.fetch = boom
    t._fetch_dividends = boom
    t._run_claude = boom


_TERM_ARGS = ["/des ACME", "/fa ACME", "/rv ACME", "/gp ACME", "/hp ACME",
              "/eqs value", "/eqs quality", "/eqs momentum", "/eqs dividend",
              "/eqs near52wlow", "/eqs results", "/wei", "/most", "/eco",
              "/ern ACME", "/n ACME", "/port", "/dvd ACME"]


@test
def terminal_commands_answer_from_cache_without_network():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        t._matplotlib = lambda: None
        for cmd in _TERM_ARGS:
            r = t.answer(cmd)
            true(r is not None and r.text, f"{cmd}: no reply")
            true("failed" not in r.text.lower().split("<i>")[0],
                 f"{cmd}: {r.text[:120]}")
            true("fetched now" not in r.text, f"{cmd}: used the network")
        eq(_NET_CALLS, [], "a cache-first command tried the network")
        true("ACME.NS" in t.answer("/des acme").text, "bare symbol resolves")
        true("Your holding: 5 @" in t.answer("/des ACME").text)


@test
def terminal_unknown_ticker_suggests_closest():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        r = t.answer("/des ACMEE").text
        true("No symbol" in r and "ACME.NS" in r, r)
        true("ACMEX.NS" in r, "up to three close symbols are offered: " + r)
        for cmd in ("/fa", "/rv", "/hp", "/gp", "/ern", "/n", "/dvd"):
            true("No symbol" in t.answer(f"{cmd} ZZQQ").text, cmd)
        eq(_NET_CALLS, [], "an unknown symbol must not hit the network")


@test
def terminal_reply_fits_one_message_and_has_timestamp():
    import re as _re
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        t._matplotlib = lambda: None
        for cmd in _TERM_ARGS:
            txt = t.answer(cmd).text
            true(len(txt) <= 4000, f"{cmd}: {len(txt)} chars")
            last = txt.strip().splitlines()[-1]
            true(_re.search(r"as of \d{4}-\d{2}-\d{2}", last) and "·" in last,
                 f"{cmd}: last line must carry a timestamp and source: {last}")
            low = _re.sub(r"<[^>]+>", " ", txt).lower()
            for w in t.ADVICE_WORDS:
                true(w not in low, f"{cmd}: advice wording '{w}'")
        body = ["line %d " % i + "x" * 60 for i in range(400)]
        big = t.finish(["<pre>"] + body, "2026-11-26", "fixture")
        true(len(big) <= 4096 and big.count("<pre>") == big.count("</pre>"),
             "an over-long reply is trimmed and its <pre> closed")


@test
def terminal_never_calls_claude_except_ask():
    import inspect
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        t._matplotlib = lambda: None
        for cmd in _TERM_ARGS + ["/ask ACME why"]:
            t.answer(cmd)
        eq(_NET_CALLS, [], "no terminal command may reach Claude or the net")
        for name, fn in t.COMMANDS.items():
            src = inspect.getsource(fn)
            if name == "ask":
                true("_run_claude" in src)
            else:
                true("_run_claude" not in src and "claude" not in src.lower(),
                     f"/{name} must not reference Claude")


def _fake_claude(t):
    calls = []

    def run(cmd, env):
        calls.append((cmd, env))
        return "ACME had a fixture answer. Source: example."
    t._run_claude = run
    return calls


@test
def terminal_ask_respects_flag_and_daily_limit():
    import tempfile
    cfg_real = load("terminal").cfg()
    eq(cfg_real["ask_enabled"], False, "/ask must ship off")
    eq(cfg_real["ask_daily_limit"], 5)
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        calls = _fake_claude(t)
        t.cfg = lambda: {"ask_enabled": False, "ask_model": "haiku",
                         "ask_daily_limit": 2}
        true("is off" in t.answer("/ask ACME why").text)
        eq(calls, [], "disabled means no call")
        t.cfg = lambda: {"ask_enabled": True, "ask_model": "haiku",
                         "ask_daily_limit": 2}
        os.environ["ANTHROPIC_API_KEY"] = "must-not-leak"
        try:
            first = t.answer("/ask ACME why").text
            t.answer("/ask ACME again")
            third = t.answer("/ask ACME once more").text
        finally:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        eq(len(calls), 2, "the third call is over the daily limit")
        true("limit reached" in third, third)
        true("Pro usage" in first and "1/2" in first, first)
        cmd, env = calls[0]
        true("--max-turns" in cmd and cmd[cmd.index("--max-turns") + 1] == "6")
        eq(cmd[cmd.index("--allowedTools") + 1], "WebSearch,Read")
        eq(env.get("MS_HEADLESS"), "1", "CLAUDE.md Part A must apply")
        true("ANTHROPIC_API_KEY" not in env, "never pass an API key")


@test
def rv_peers_are_same_industry():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        docs, _ = t.dossiers()
        peers = {d["ticker"] for d in t.peers_of("ACME.NS", docs)}
        eq(peers, {"BETA.NS"}, "same industry and same currency only")
        txt = t.answer("/rv ACME").text
        true("BETA" in txt and "GAMMA" not in txt and "USCO" not in txt, txt)
        true("rank: 1 of 2" in txt, txt)
        true("no other same-industry" in t.answer("/rv GAMMA").text)


@test
def eqs_presets_match_value_and_results_modules():
    import datetime as _d
    import json as _j
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        val = _j.load(open(os.path.join(t.OUT, "value.json")))
        eq(t.eqs_tickers("value"), [c["ticker"] for c in val["candidates"]],
           "the value preset is value.json, not a second screen")
        e = _j.load(open(os.path.join(t.OUT, "earnings.json")))
        horizon = (_d.date.today() + _d.timedelta(days=7)).isoformat()
        want = [r["ticker"] for r in e["reporters"] if r.get("reacted")] + [
            u["ticker"] for u in e["upcoming"] if u["date"] <= horizon]
        eq(t.eqs_tickers("results"), want, "results preset follows earnings.json")
        eq(t.eqs_tickers("momentum"), ["GAMMA.NS"])
        true("Screens:" in t.answer("/eqs").text)


@test
def gp_falls_back_to_text_without_matplotlib():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        t._matplotlib = lambda: None
        r = t.answer("/gp ACME 3m")
        eq(r.photo, None)
        for token in ("20DMA", "50DMA", "200DMA", "support", "chart unavailable"):
            true(token in r.text, f"{token}: {r.text}")
        true(t.answer("/gp ACME 9z").text.startswith("Period must be"))


@advisory
def gp_chart_renders_when_matplotlib_present():
    """/gp sends an image only when matplotlib imports. On the phone it is
    `apt install python3-matplotlib`; without it /gp still answers in text."""
    import tempfile
    t = load("terminal")
    if t._matplotlib() is None:
        raise AssertionError("matplotlib is not installed: /gp replies with "
                             "text levels instead of a chart")
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        r = t.answer("/gp ACME 6m")
        true(r.photo and os.path.getsize(r.photo) <= t.PHOTO_MAX_BYTES,
             "chart missing or over 200 KB")


@test
def terminal_cache_miss_fetches_once_and_says_so():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = _term_env(tmp)
        src = t.pricecache.load(t.pricecache.PATH)["tickers"]["ACME.NS"]
        got = []

        def fetch(ticker, timeout=10):
            got.append((ticker, timeout))
            return dict(src, t="2026-11-26T12:00")
        t.pricecache.fetch = fetch
        with open(os.path.join(t.ROOT, "data", "universe_us.csv"), "a") as f:
            f.write("NEWCO,New Co Inc.\n")
        r = t.answer("/hp NEWCO").text
        true("fetched now" in r, r)
        eq(got, [("NEWCO", t.NET_TIMEOUT)], "one short fetch")
        t.answer("/hp NEWCO")
        eq(len(got), 1, "the second ask is served from the merged cache")
        _no_network(t)
        t.pricecache.save({}, t.pricecache.PATH)
        true("fetch failed" in t.answer("/hp ACME").text,
             "a failed fetch says so instead of raising")


@test
def price_cache_round_trip_and_screener_fills_it():
    import pandas as pd
    import tempfile
    pc = load("pricecache")
    idx = pd.date_range("2026-01-01", periods=300, freq="B")
    df = pd.DataFrame({"Close": [10 + i * 0.1 for i in range(300)],
                       "Volume": [500] * 300}, index=idx)
    p = pc.pack(df)
    eq(len(p["c"]), pc.KEEP, "only the last year is kept")
    eq(pc.pack(pd.DataFrame({"Close": [], "Volume": []})), None)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "pc.json")
        pc.save({"X.NS": p}, path, as_of="2026-11-26T07:20")
        back = pc.load(path)
        eq(back["as_of"], "2026-11-26T07:20")
        b = pc.bars(back["tickers"]["X.NS"])
        eq(b[-1][0], idx[-1].date())
        close(b[-1][1], round(10 + 299 * 0.1, 2), 0.001)
        pc.merge_one("Y", p, path)
        eq(sorted(pc.load(path)["tickers"]), ["X.NS", "Y"])
        eq(pc.load(os.path.join(tmp, "missing.json")), {})
    sc = load("screener")
    bars = {}
    sc._keep_bars(bars, "X.NS", df)
    sc._keep_bars(None, "X.NS", df)            # no sink: must not raise
    eq(list(bars), ["X.NS"])


@test
def listen_and_poll_never_run_together():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.LOCK_FILE = os.path.join(tmp, "consumer.lock")
        net = _fail_http(pf)
        held = pf.acquire_consumer_lock("listen")
        true(held is not None, "the first consumer gets the lock")
        eq(pf.acquire_consumer_lock("poll"), None,
           "a second consumer must be refused while listen holds it")
        pf.poll()
        eq(net, [], "poll must not call getUpdates while listen holds the lock")
        eq(pf.listen(now_fn=_noon, lock_wait=0.0), "locked",
           "a second listener exits instead of stealing updates")
        pf.release_consumer_lock(held)
        again = pf.acquire_consumer_lock("poll")
        true(again is not None, "the lock is free once the holder lets go")
        pf.release_consumer_lock(again)


def _noon():
    import datetime as _d
    return _d.datetime(2026, 11, 26, 12, 0)


def _fail_http(pf):
    """Replace pf's HTTP client (this loaded copy only) with one that records
    the call and fails; returns the record."""
    import types
    calls = []

    def get(*a, **k):
        calls.append((a, k))
        raise OSError("no network in tests")
    pf.requests = types.SimpleNamespace(get=get, post=get)
    return calls


@test
def listen_exits_outside_listen_hours():
    import datetime as _d
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.LOCK_FILE = os.path.join(tmp, "consumer.lock")
        net = _fail_http(pf)
        night = lambda: _d.datetime(2026, 11, 26, 3, 0)
        eq(pf.listen(now_fn=night), "outside_hours")
        eq(net, [], "no getUpdates outside the window")
        true(not os.path.exists(pf.LOCK_FILE), "no lock taken either")
        W = "07:00-23:30"
        T = lambda h, m: pf.in_listen_hours(_d.datetime(2026, 1, 1, h, m), W)
        eq([T(6, 59), T(7, 0), T(23, 29), T(23, 30)], [False, True, True, False])
        wrap = lambda h: pf.in_listen_hours(_d.datetime(2026, 1, 1, h, 0),
                                            "22:00-02:00")
        eq([wrap(21), wrap(23), wrap(1), wrap(3)], [False, True, True, False])
        eq(load("terminal").cfg()["listen_hours"], "07:00-23:30")
        # a loop that survives network errors and leaves when the window shuts
        ticks = iter([_noon(), _noon(), night()])
        import time as _t
        real = _t.sleep
        _t.sleep = lambda s: None
        try:
            eq(pf.listen(max_loops=5, now_fn=lambda: next(ticks)), "outside_hours")
        finally:
            _t.sleep = real
        eq(len(net), 1, "one failed request, then it noticed the window closed")


@test
def listen_reader_device_never_writes_the_ledger():
    import json as _j
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.LOCK_FILE = os.path.join(tmp, "consumer.lock")
        pf.READER_OFFSET = os.path.join(tmp, "listen_offset.json")
        pf.CHAT = "1"
        open(pf.ROLE_FILE, "w").write("reader\n")
        sent = []
        pf.send = lambda text: sent.append(text)

        def no_db():
            raise AssertionError("a reader must never open the ledger")
        pf.db = no_db
        _stub_updates(pf, [{"update_id": 7, "message": {
            "chat": {"id": 1}, "text": "/buy TCS 1 100"}}, {
            "update_id": 8, "message": {"chat": {"id": 1}, "text": "/wei"}}])
        eq(pf.listen(max_loops=1, now_fn=_noon), "done")
        eq(sent[0], pf.READER_MSG, "a ledger command is refused on a reader")
        true("World" in sent[1], "read-only terminal commands still answer")
        eq(_j.load(open(pf.READER_OFFSET))["offset"], 8,
           "the offset lives in a file, not in the ledger database")


def _stub_updates(pf, updates):
    import types

    class R:
        def json(self):
            return {"result": updates}
    pf.requests = types.SimpleNamespace(get=lambda *a, **k: R(),
                                        post=lambda *a, **k: R())


@test
def terminal_commands_are_in_the_help_registry():
    pf = load("portfolio")
    t = pf._terminal()
    reg = {c["command"]: c for c in pf.COMMANDS}
    for name in t.COMMANDS:
        true(name in reg, f"/{name} is missing from the help registry")
        eq(reg[name]["group"], "Terminal", f"/{name} group")
        true(reg[name]["example"].startswith("/" + name))
    true("Terminal" in pf.GROUPS)
    menu = {m["command"] for m in pf.menu_payload()["commands"]}
    true(set(t.COMMANDS) <= menu, "set-menu must carry every terminal command")
    true("Terminal" in pf.render_help())
    eq(pf.handle("/rv").startswith("Usage"), True)



# =====================================================================
#  Task 11 — fewer resources, same output
# =====================================================================
def _px_frame(first: str, days: int, base: float = 100.0, drift: float = 0.1,
              scale: float = 1.0):
    """A business-day OHLCV frame with a deterministic wobble."""
    import pandas as pd
    idx = pd.bdate_range(first, periods=days)
    rows = []
    for i in range(days):
        c = (base + drift * i + ((i * 7) % 5 - 2) * 0.4) * scale
        rows.append([c - 0.2, c + 1.0, c - 1.0, c, 1_000_000 + i * 1000])
    return pd.DataFrame(rows, index=idx,
                        columns=["Open", "High", "Low", "Close", "Volume"])


def _px_downloader(frames: dict, calls: list):
    """Fixture downloader: slices fixture frames by start= / period= and
    records every call. Never touches the network."""
    import pandas as pd

    def dl(tickers, start=None, period=None):
        calls.append({"tickers": list(tickers), "start": start,
                      "period": period})
        out = {}
        for t in tickers:
            f = frames.get(t)
            if f is None:
                continue
            out[t] = f[f.index >= pd.Timestamp(start)] if start else f
        return out
    return dl


def _px_db(tag: str) -> str:
    import tempfile
    d = tempfile.mkdtemp(prefix=f"px_{tag}_")
    return os.path.join(d, "prices.db")


@test
def price_cache_fetches_only_missing_days():
    pr = load("prices")
    full = _px_frame("2026-01-01", 120)
    cut = full.iloc[:-4]                       # the cache is 4 sessions behind
    db, calls = _px_db("miss"), []
    first = pr.history(["ACME.NS"], downloader=_px_downloader(
        {"ACME.NS": cut}, calls), path=db, today="2026-07-01")
    eq(calls[0]["period"], "1y", "an empty cache backfills a year")
    eq(len(first["ACME.NS"]), len(cut), "backfill stored every row")

    calls.clear()
    pr.reset_stats()
    second = pr.history(["ACME.NS"], downloader=_px_downloader(
        {"ACME.NS": full}, calls), path=db, today="2026-07-01")
    eq(len(calls), 1, "one incremental request")
    true(calls[0]["period"] is None and calls[0]["start"],
         "later runs fetch from a start date, never the whole year again")
    eq(str(calls[0]["start"]), str(cut.index[-1].date()),
       "the fetch starts at the last cached session (the overlap check)")
    eq(len(second["ACME.NS"]), len(full), "cache now holds every session")
    eq(pr.STATS["incremental"], 1)
    eq(pr.STATS["full"], 0, "no full refetch when nothing was adjusted")

    calls.clear()
    pr.history(["ACME.NS"], downloader=_px_downloader({"ACME.NS": full},
                                                      calls),
               path=db, today="2026-07-01")
    eq(str(calls[0]["start"]), str(full.index[-1].date()),
       "an up-to-date cache asks only for the newest session")
    true(calls[0]["period"] is None, "still no full-year request")


@test
def price_cache_refetches_on_adjustment_mismatch():
    pr = load("prices")
    old = _px_frame("2026-01-01", 120)
    db, calls = _px_db("adj"), []
    pr.history(["SPLIT.NS"], downloader=_px_downloader({"SPLIT.NS": old},
                                                       calls),
               path=db, today="2026-07-01")
    # a 2:1 split: every past close is now half, and two new sessions exist
    new = _px_frame("2026-01-01", 122, scale=0.5)
    calls.clear()
    pr.reset_stats()
    got = pr.history(["SPLIT.NS"], downloader=_px_downloader(
        {"SPLIT.NS": new}, calls), path=db, today="2026-07-03")
    periods = [c["period"] for c in calls]
    true("1y" in periods, "overlap close moved by 50%: the year is refetched")
    eq(pr.STATS["refetched_adjusted"], 1)
    close(float(got["SPLIT.NS"]["Close"].iloc[0]),
          float(new["Close"].iloc[0]), 0.01,
          "old rows were replaced by the new adjusted scale")
    # a rounding-sized difference must NOT trigger a refetch
    calls.clear()
    pr.reset_stats()
    wobble = new.copy()
    wobble["Close"] = wobble["Close"] * 1.00001
    pr.history(["SPLIT.NS"], downloader=_px_downloader(
        {"SPLIT.NS": wobble}, calls), path=db, today="2026-07-03")
    eq(pr.STATS["refetched_adjusted"], 0, "noise is not an adjustment")
    # a cache older than max_age_days is rebuilt in full
    calls.clear()
    pr.history(["SPLIT.NS"], downloader=_px_downloader({"SPLIT.NS": new},
                                                       calls),
               path=db, today="2026-09-30")
    true(any(c["period"] == "1y" for c in calls),
         "cache older than max_age_days refetches in full")


@test
def price_cache_indicators_match_full_download():
    pr, sc = load("prices"), load("screener")
    full = _px_frame("2025-06-02", 280, drift=0.15)
    cut = full.iloc[:-6]
    db = _px_db("ind")
    calls = []
    pr.history(["ACME.NS"], downloader=_px_downloader({"ACME.NS": cut}, calls),
               path=db, today="2026-06-20")
    cached = pr.history(["ACME.NS"], downloader=_px_downloader(
        {"ACME.NS": full}, calls), path=db, today="2026-06-20")["ACME.NS"]
    fresh = full.tail(len(cached))
    diff = ((cached["Close"] - fresh["Close"]).abs() / fresh["Close"]).max()
    true(diff < 0.001, f"closes differ by {diff:.5%} (must be < 0.1%)")
    a, b = sc.analyze_one(cached), sc.analyze_one(fresh)
    true(a is not None and b is not None, "enough history to score")
    for k in b:
        close(a[k], b[k], max(abs(b[k]) * 0.001, 0.051),
              f"indicator {k} differs between cache and full download")
    eq(a["trade_score"] > 0, b["trade_score"] > 0)


@test
def screener_markets_flag_limits_download():
    sc = load("screener")
    cfg = {"screener": {"markets": ["india", "us"]}}
    eq(sc.selected_markets(["--markets", "india"], cfg), ["india"])
    eq(sc.selected_markets(["--markets", "us"], cfg), ["us"])
    eq(sc.selected_markets(["--markets", "us,india"], cfg), ["india", "us"])
    eq(sc.selected_markets([], cfg), ["india", "us"], "config default")
    eq(sc.selected_markets([], {"screener": {"markets": ["india"]}}),
       ["india"], "config can narrow it")
    eq(sc.selected_markets(["--markets", "mars"], cfg), ["india", "us"],
       "garbage falls back to both, never to nothing")
    import tempfile
    d = tempfile.mkdtemp(prefix="uni_")
    for name, tks in (("in.csv", ["A.NS", "B.NS"]), ("us.csv", ["MSFT"])):
        with open(os.path.join(d, name), "w") as f:
            f.write("ticker,name\n" + "".join(f"{t},{t}\n" for t in tks))
    seen = []

    def frames(ts):
        seen.extend(ts)
        return {}
    c2 = {"universe_india": os.path.join(d, "in.csv"),
          "universe_us": os.path.join(d, "us.csv"),
          "shortlist_india": 5, "shortlist_us": 5}
    sc.time.sleep = lambda *_: None
    prev = {"date": "2026-11-25", "india": [], "us": [{"ticker": "OLD"}]}
    sl = sc.screen_markets(["india"], prev, "2026-11-26", c2,
                           {"india": {}, "us": {}}, {}, frames)
    true("MSFT" not in seen, "the US universe is not downloaded")
    true("A.NS" in seen, "the India universe is")
    eq(sl["us"], [{"ticker": "OLD"}], "the other market keeps its last list")
    eq(sl["carried_from"], {"us": "2026-11-25"}, "and says how old it is")
    eq(sl["markets"], ["india"])
    seen.clear()
    sc.screen_markets(["us"], prev, "2026-11-26", c2,
                      {"india": {}, "us": {}}, {}, frames)
    true("A.NS" not in seen and "MSFT" in seen, "evening screens US only")
    # a regime for the unscreened market is carried, not recomputed blind
    import json as _j
    p = os.path.join(d, "ctx.json")
    with open(p, "w") as f:
        _j.dump({"date": "2026-11-26", "regimes": {
            "us": {"state": "BULLISH", "breadth_pct": 60}}}, f)
    regs = {"india": {"state": "NEUTRAL"}, "us": {"state": "NEUTRAL"}}
    sc.carry_regimes(regs, {}, ["india"], "2026-11-27", prev_path=p)
    eq(regs["us"]["state"], "BULLISH")
    eq(regs["us"]["carried_from"], "2026-11-26")
    eq(regs["india"]["state"], "NEUTRAL", "the screened market is untouched")


def _gate_costs():
    return load("costs")


@test
def pre_gate_drops_only_impossible_candidates():
    pg, cs = load("pregate"), _gate_costs()
    cfg = {"min_ticket_inr": 3000, "max_alloc_pct_per_trade": 10,
           "max_alloc_pct_per_invest": 15}
    dull = {"ticker": "DULL.NS", "atr_pct": 0.2}
    wild = {"ticker": "WILD.NS", "atr_pct": 9.0}
    fine = {"ticker": "FINE.NS", "atr_pct": 3.0}
    blank = {"ticker": "BLANK.NS"}
    ok, why = pg.could_pass(dull, "INR", cs, 35000, cfg)
    true(not ok and "net" in why, f"too quiet to net anything: {why}")
    ok, why = pg.could_pass(wild, "INR", cs, 35000, cfg)
    true(not ok and "stop" in why, f"stop cannot fit the cap: {why}")
    eq(pg.could_pass(fine, "INR", cs, 35000, cfg)[0], True)
    eq(pg.could_pass(blank, "INR", cs, 35000, cfg)[0], True,
       "unknown volatility is kept: the pre-gate never guesses")

    # SOUNDNESS: a kept candidate really can pass the real gates, and a
    # dropped one fails them at every level tried.
    def passes(atr, tgt_pct, stop_pct, days_label, section="trade"):
        e = 100.0
        idea = {"section": section, "target_1": e * (1 + tgt_pct / 100),
                "stop_loss": e * (1 - stop_pct / 100),
                "horizon": days_label, "action": "BUY"}
        if cs.geometry_verdict(idea, e, atr):
            return False
        nn = cs.net_numbers(section, "INR", e, idea["target_1"],
                            idea["stop_loss"], 3500.0, False, "X.NS",
                            hold_days=cs.horizon_days(days_label))
        if nn["net_target_pct"] < cs.C["min_net_target_pct"]:
            return False
        if nn["net_target_pct"] / stop_pct < cs.GEO.get("min_net_rr", 1.2):
            return False
        return stop_pct <= cs.STOP_CAPS.get(section, 10.0)
    atr = 3.0
    days = 21
    best_t = atr * days ** 0.5 * 0.85
    true(passes(atr, best_t, atr * 1.8, "3 weeks"),
         "the kept candidate has a setup that passes every real gate")
    for atr in (0.2, 9.0):
        for tm in (0.2, 0.5, 0.8, 0.85):
            for sm in (1.8, 2.2, 3.0):
                for hz, sec in (("3 weeks", "trade"), ("6 months", "invest"),
                                ("12 months", "invest")):
                    d = {"trade": 21, "invest": 90}[sec]
                    tgt = atr * d ** 0.5 * tm
                    true(not passes(atr, tgt, atr * sm, hz, sec),
                         f"dropped ATR {atr} still passed at tgt {tgt:.1f}% "
                         f"stop x{sm} ({hz})")


@test
def pre_gate_never_touches_holdings_value_or_results_names():
    pg, cs = load("pregate"), _gate_costs()
    import json as _j
    import tempfile
    d = tempfile.mkdtemp(prefix="pg_")
    for name, doc in (
            ("portfolio.json", {"positions": [{"ticker": "HOLD.NS"}]}),
            ("open_calls.json", [{"ticker": "CALL.NS"}]),
            ("value.json", {"candidates": [{"ticker": "VAL.NS"}]}),
            ("earnings.json", {"reporters": [{"ticker": "RES.NS"}]})):
        with open(os.path.join(d, name), "w") as f:
            _j.dump(doc, f)
    ex = pg.exempt_tickers(d)
    eq(ex, {"HOLD.NS", "CALL.NS", "VAL.NS", "RES.NS"})
    cfg = {"min_ticket_inr": 3000, "max_alloc_pct_per_trade": 10,
           "max_alloc_pct_per_invest": 15}
    sl = {"india": [{"ticker": t, "atr_pct": 0.2} for t in
                    ("HOLD.NS", "CALL.NS", "VAL.NS", "RES.NS", "PLAIN.NS")]}
    res = pg.evaluate(sl, ["india"], ex, cs, 35000, cfg)["india"]
    eq([x["ticker"] for x in res["dropped"]], ["PLAIN.NS"],
       "only the non-exempt impossible name is dropped")
    eq(sorted(res["kept"]), ["CALL.NS", "HOLD.NS", "RES.NS", "VAL.NS"])


@test
def pre_gate_appears_in_the_funnel():
    import json as _j
    import tempfile
    import datetime as _d
    cs = _gate_costs()
    true("pre_gate" in cs.GATE_LABELS, "GATE_LABELS needs the key")
    eq(cs.gate_of("X.NS (pre-gate: nothing can pass)"), "pre_gate")
    d = tempfile.mkdtemp(prefix="fn_")
    today = _d.date.today().isoformat()
    with open(os.path.join(d, "pre_gate.json"), "w") as f:
        _j.dump({"date": today, "markets": {"india": {
            "date": today, "dropped": [{"ticker": "A", "why": "x"},
                                       {"ticker": "B", "why": "y"}]}}}, f)
    with open(os.path.join(d, "shortlist.json"), "w") as f:
        _j.dump({"date": today, "markets": ["india"],
                 "india": [{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}],
                 "us": [{"ticker": "STALE"}]}, f)
    old = cs.OUT
    cs.OUT = d
    try:
        fn = cs.build_funnel({"date": today}, 0, [], 0)
        eq(fn["dropped_by_gate"].get("pre_gate"), 2)
        eq(fn["screened"], 3, "a carried-over market is not counted as screened")
        fu = cs.build_funnel({"date": today, "us_regime": "x"}, 0, [], 0)
        eq(fu["dropped_by_gate"].get("pre_gate"), None,
           "the India drops are not charged to the US funnel")
    finally:
        cs.OUT = old
    src = open(os.path.join(SCRIPTS, "send_telegram.py"),
               encoding="utf-8").read()
    eq(src.count('"pre_gate":'), 2, "both funnel renderers label the gate")


def _brief_fixture(tmp: str) -> str:
    import json as _j
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    with open(os.path.join(tmp, "data", "lessons.md"), "w") as f:
        f.write("L1 [2026-11-13, 3 cases]: demo lesson.\n")
    docs = {
        "shortlist.json": {"date": "2026-11-26", "markets": ["india", "us"],
                           "india": [{"ticker": "A.NS", "name": "Alpha",
                                      "price": 100, "atr_pct": 3.0}],
                           "us": [{"ticker": "MSFT", "name": "Microsoft",
                                   "price": 400, "atr_pct": 1.5}]},
        "market_context.json": {"regimes": {"india": {"state": "BULLISH"},
                                            "us": {"state": "BULLISH"}},
                                "indices": [], "headlines": [],
                                "data_quality": {"news_blind": False}},
        "portfolio.json": {"positions": [{"ticker": "H.NS", "qty": 1,
                                          "avg_cost": 10, "last_price": 11}]},
        "open_calls.json": [], "earnings.json": {"reporters": [],
                                                 "upcoming": []},
        "value.json": {"candidates": []}, "ipo.json": {"ipos": []},
        "capital.json": {"capital_inr": 1000},
        "lifecycle.json": {"assets": {}}}
    for n, doc in docs.items():
        with open(os.path.join(tmp, n), "w") as f:
            _j.dump(doc, f)
    return tmp


@test
def analyst_brief_contains_every_field_the_prompts_name():
    import re
    import tempfile
    br = load("brief")
    tmp = _brief_fixture(tempfile.mkdtemp(prefix="brief_"))
    named = set()
    for name in ("analyst_prompt_daily.md", "analyst_prompt_us.md"):
        text = open(os.path.join(SCRIPTS, name), encoding="utf-8").read()
        got = set(re.findall(r"`brief\.([a-z_]+)`", text))
        true(got, f"{name} must name the brief fields it uses")
        named |= got
    for kind in ("india", "us"):
        b = br.build(kind, out=tmp, root=tmp, cfg={}, today="2026-11-26",
                     pre_gate_dropped=[])
        for field in sorted(named):
            true(field in b, f"prompt names brief.{field} but the "
                 f"{kind} brief has no such field")
    b = br.build("india", out=tmp, root=tmp, cfg={}, today="2026-11-26",
                 pre_gate_dropped=[{"ticker": "A.NS", "why": "x"}])
    eq(b["candidates"], [], "pre-gated names are not in the brief")
    eq(b["pre_gate"][0]["ticker"], "A.NS", "but the brief says what was cut")
    eq(b["lessons"][0][:2], "L1", "lessons travel verbatim")
    eq(br.build("us", out=tmp, root=tmp, cfg={}, today="2026-11-26",
                pre_gate_dropped=[])["candidates"][0]["ticker"], "MSFT",
       "the US brief carries the US list")


@test
def research_cache_expires_and_is_pruned():
    import datetime as _d
    import json as _j
    import tempfile
    rs = load("research")
    d = tempfile.mkdtemp(prefix="rc_")
    cdir = os.path.join(d, "research_cache")
    os.makedirs(cdir)
    now = _d.datetime(2026, 11, 26, 12, 0)

    def put(name, as_of, **over):
        note = {"as_of": as_of, "summary": "s", "key_facts": ["f"],
                "sources": ["u"], **over}
        with open(os.path.join(cdir, name), "w") as f:
            _j.dump(note, f)
    put("FRESH.NS.json", (now - _d.timedelta(hours=5)).isoformat())
    put("AGED.NS.json", (now - _d.timedelta(hours=30)).isoformat())
    put("OLD.NS.json", (now - _d.timedelta(days=4)).isoformat())
    put("FUTURE.NS.json", (now + _d.timedelta(hours=9)).isoformat())
    put("EMPTY.NS.json", now.isoformat(), summary="  ")
    with open(os.path.join(cdir, "BAD.NS.json"), "w") as f:
        f.write("{not json")
    n = rs.load("FRESH.NS", d)
    true(rs.is_fresh(n, 18, now), "5h old is fresh at 18h")
    true(not rs.is_fresh(rs.load("AGED.NS", d), 18, now),
         "30h old is aged: search again, but the note still exists")
    true(not rs.is_fresh(rs.load("FUTURE.NS", d), 18, now),
         "a note from the future (clock error) is never fresh")
    eq(rs.load("EMPTY.NS", d), None, "a note with no summary is invalid")
    idx = rs.index(d, 18, now)
    eq(idx["FRESH.NS"]["fresh"], True)
    eq(idx["AGED.NS"]["fresh"], False)
    r = rs.prune(d, 3, now)
    eq(r["kept"], 2, "fresh and aged-but-under-3-days survive")
    eq(r["expired"], 2, "older than 3 days, and the future-dated one, go")
    eq(r["malformed"], 2, "unparseable and empty notes are deleted")
    eq(sorted(os.listdir(cdir)), ["AGED.NS.json", "FRESH.NS.json"])
    eq(rs.filename("^NSEI"), "_NSEI.json", "tickers become safe file names")
    eq(rs.filename("../x"), ".._x.json", "no path escapes the cache folder")


@test
def lite_mode_still_sends_a_report_and_says_so():
    import datetime as _d
    import json as _j
    import tempfile
    br, st = load("brief"), load("send_telegram")
    cfg = {"lite_mode": True, "lite_alert_proximity_pct": 3}
    quiet = {"date": "2026-11-26", "market": "india",
             "regimes": {"india": {"state": "BULLISH"}},
             "screen": {"date": "2026-11-26", "markets": ["india"]},
             "candidates": [], "value_candidates": [], "ipo": {},
             "results": {"reporters": [], "upcoming": []},
             "holdings": [{"ticker": "H.NS", "name": "Hardwell Limited"}],
             "open_calls": [{"ticker": "C.NS", "last_price": 100,
                             "stop_loss": 80, "target_1": 130}]}
    is_lite, why = br.lite_decision(quiet, [{"title": "Oil prices drift"}], cfg)
    eq(is_lite, True, why)

    def full(**over):
        b = {**quiet, **over}
        return br.lite_decision(b, [{"title": "x"}], cfg)
    eq(full(candidates=[{"ticker": "Z"}])[0], False, "a candidate")
    eq(full(value_candidates=[{"ticker": "Z"}])[0], False, "a value name")
    eq(full(ipo={"any_actionable": True})[0], False, "a live IPO")
    eq(full(results={"reporters": [{"ticker": "H.NS"}],
                     "upcoming": []})[0], False, "a holding with results")
    eq(full(screen={"date": "2026-11-25", "markets": ["india"]})[0], False,
       "a stale screen is never a quiet day")
    eq(full(screen={"date": "2026-11-26", "markets": ["us"]})[0], False,
       "a screen that skipped this market is not a quiet day")
    eq(full(open_calls=[{"ticker": "C.NS", "last_price": 100,
                         "stop_loss": 99, "target_1": 130}])[0], False,
       "an open call near its stop is an alert")
    eq(br.lite_decision(quiet, [{"title": "Hardwell bags big order"}],
                        cfg)[0], False, "a holding in the news")
    eq(br.lite_decision(quiet, [], {"lite_mode": False})[0], False,
       "lite_mode off")
    # the report is ALWAYS sent and says it is a lite one
    d = tempfile.mkdtemp(prefix="lite_")
    old = st.OUT
    st.OUT = d
    try:
        today = _d.date.today().isoformat()
        with open(os.path.join(d, "lite_run.json"), "w") as f:
            _j.dump({"kind": "india", "date": today,
                     "reasons": ["quiet"]}, f)
        text = " ".join(st.lite_lines("india"))
        true("lite run" in text and "nothing needed full research today"
             in text, "the message must say it is a lite run")
        eq(st.lite_lines("us"), [], "a US report is not labelled by the "
           "India run")
        with open(os.path.join(d, "lite_run.json"), "w") as f:
            _j.dump({"kind": "india", "date": "2020-01-01"}, f)
        eq(st.lite_lines("india"), [], "yesterday's lite flag is ignored")
    finally:
        st.OUT = old
    for script in ("run_daily.sh", "run_us.sh"):
        src = open(os.path.join(SCRIPTS, script), encoding="utf-8").read()
        i = src.index("brief.py lite")
        branch = src[i:src.index("\nfi\n", i)]
        true("exit" not in branch, f"{script}: the lite branch must not "
             f"exit before the report is built and sent")
        true("send_telegram.py" in src[i:], f"{script}: lite still sends")
    true("lite_lines(" in open(os.path.join(SCRIPTS, "send_telegram.py"),
                               encoding="utf-8").read().split(
        "def daily()")[1], "daily() must render the lite line")


_CLI_JSON = (
    '{"duration_api_ms":1271,"stop_reason":"end_turn","session_id":"s",'
    '"total_cost_usd":0.00496804,"usage":{"input_tokens":2,'
    '"cache_creation_input_tokens":24357,"cache_read_input_tokens":9444,'
    '"output_tokens":4,"server_tool_use":{"web_search_requests":3,'
    '"web_fetch_requests":0},"service_tier":"standard"},"is_error":false,'
    '"num_turns":31,"subtype":"success","result":"OK","type":"result",'
    '"duration_ms":463000}')


@test
def usage_logger_parses_cli_json():
    import json as _j
    import tempfile
    us = load("usage")
    r = us.parse_cli_json(_CLI_JSON)
    eq(r["ok"], True)
    eq(r["turns"], 31)
    eq((r["input_tokens"], r["output_tokens"]), (2, 4))
    eq((r["cache_read"], r["cache_write"]), (9444, 24357))
    close(r["cost_usd"], 0.005, 0.0001)
    eq(r["web_searches"], 3)
    capped = _j.loads(_CLI_JSON)
    capped["subtype"] = "error_max_turns"
    capped["is_error"] = True
    r2 = us.parse_cli_json(_j.dumps(capped))
    eq(r2["ok"], False, "a run cut off by --max-turns is not a success")
    eq(r2["subtype"], "error_max_turns")
    eq(us.parse_cli_json("Error: not logged in")["ok"], False)
    eq(us.parse_cli_json("")["ok"], False, "empty output never raises")
    eq(us.parse_cli_json("log line\n" + _CLI_JSON)["turns"], 31,
       "a log line before the JSON still parses")
    eq(us.parse_cli_json(_j.dumps([{"type": "system"}, _j.loads(
        _CLI_JSON)]))["turns"], 31, "event-list output parses too")
    # a full record: begin -> stage -> claude -> end -> line
    d = tempfile.mkdtemp(prefix="usage_")
    jp = os.path.join(d, "c.json")
    with open(jp, "w") as f:
        f.write(_CLI_JSON)
    with open(os.path.join(d, "report.json"), "w") as f:
        _j.dump({"ideas": [{"t": 1}], "holdings_review": [1, 2, 3],
                 "funnel": {"considered": 5,
                            "dropped_by_gate": {"pre_gate": 2}}}, f)
    us.begin("india", d)
    us.stage("screener", 0, 291.4, 4_100_000, d)
    us.claude("opus", jp, 40, d)
    rec = us.end("india", True, d)
    eq(rec["claude"]["turns"], 31)
    eq(rec["output"], {"candidates": 5, "published": 1, "holdings": 3,
                       "pre_gate": 2})
    eq(rec["stages"][0]["net_bytes"], 4_100_000)
    eq(len(us.runs(d)), 1)
    true("Last 1 runs" in us.line(5, d) and "31 Claude turns" in us.line(5, d),
         us.line(5, d))
    true(not os.path.exists(os.path.join(d, "usage_run.json")),
         "the in-progress record is removed")
    # --max-turns right-sizing: p90 x 1.25, never above the ceiling, never
    # tightened while any run hit the cap, never with too few runs
    for n in (20, 22, 24, 26, 28, 30, 32, 34, 36, 38):
        us.begin("us", d)
        us.claude("opus", jp, 35, d)
        run = us._read(os.path.join(d, "usage_run.json"), {})
        run["claude"][0]["turns"] = n
        us._write(os.path.join(d, "usage_run.json"), run)
        us.end("us", True, d)
    eq(us.turns_for("us", 35, 5, d), 35, "p90 38 x 1.25 exceeds the ceiling: "
       "the ceiling stays")
    eq(us.turns_for("india", 40, 5, d), 40, "one run is too few to tighten")
    d2 = tempfile.mkdtemp(prefix="usage2_")
    for n in (10, 11, 12, 12, 13, 14):
        us.begin("india", d2)
        us.claude("opus", jp, 40, d2)
        run = us._read(os.path.join(d2, "usage_run.json"), {})
        run["claude"][0]["turns"] = n
        run["claude"][0]["hit_turn_cap"] = False
        us._write(os.path.join(d2, "usage_run.json"), run)
        us.end("india", True, d2)
    got = us.turns_for("india", 40, 5, d2)
    true(14 <= got <= 20, f"p90 14 x 1.25 = about 18, got {got}")
    us.begin("india", d2)
    us.claude("opus", jp, 14, d2)
    run = us._read(os.path.join(d2, "usage_run.json"), {})
    run["claude"][0]["turns"] = 14
    run["claude"][0]["hit_turn_cap"] = True
    us._write(os.path.join(d2, "usage_run.json"), run)
    us.end("india", True, d2)
    eq(us.turns_for("india", 40, 5, d2), 40,
       "a run that hit the cap says nothing about how many turns it needs")


def _claude_loop_run(script: str, write_report: bool, tmp: str) -> tuple:
    """Run the REAL claude loop from a run script against a fake `claude`
    that prints CLI-style JSON on stdout and (optionally) writes the report
    file, exactly as the real CLI does. Returns (ANALYSIS_OK, json_text)."""
    import subprocess
    src = open(os.path.join(SCRIPTS, script), encoding="utf-8").read()
    a = src.index("ANALYSIS_OK=0")
    b = src.index('[ "$ANALYSIS_OK" -eq 1 ]')
    report = "report_us.json" if "us" in script else "report.json"
    os.makedirs(os.path.join(tmp, "out"), exist_ok=True)
    fake = os.path.join(tmp, "bin")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "claude"), "w") as f:
        f.write("#!/usr/bin/env bash\n"
                + (f"echo '{{\"x\":1}}' > out/{report}\n"
                   if write_report else "")
                + f"echo '{_CLI_JSON}'\n")
    os.chmod(os.path.join(fake, "claude"), 0o755)
    harness = (
        'set -u\nMODEL=m\nFALLBACKS=""\nLOG=/dev/null\nMAXT=40\n'
        'PROMPT=p\nusage_claude() { :; }\n' + src[a:b]
        + '\necho "OK=$ANALYSIS_OK"\n')
    res = subprocess.run(["bash", "-c", harness], cwd=tmp, capture_output=True,
                         text=True,
                         env={**os.environ, "PATH": fake + os.pathsep
                              + os.environ["PATH"]})
    ok = [ln for ln in res.stdout.splitlines() if ln.startswith("OK=")][-1]
    try:
        js = open(os.path.join(tmp, "out", "claude_last.json")).read()
    except OSError:
        js = ""
    return ok, js


@test
def run_scripts_still_detect_report_success_with_json_output():
    import tempfile
    for script in ("run_daily.sh", "run_us.sh"):
        src = open(os.path.join(SCRIPTS, script), encoding="utf-8").read()
        true("--output-format json" in src, f"{script} logs usage as JSON")
        true('>"$CJSON"' in src and "-s out/report" in src,
             f"{script}: JSON goes to its own file, success is the report file")
        ok, js = _claude_loop_run(script, True, tempfile.mkdtemp(prefix="cl_"))
        eq(ok, "OK=1", f"{script}: report written -> success")
        true('"num_turns":31' in js, "the JSON landed in out/claude_last.json")
        ok, _ = _claude_loop_run(script, False, tempfile.mkdtemp(prefix="cl_"))
        eq(ok, "OK=0", f"{script}: JSON on stdout alone must NOT count as "
           "success; only the report file does")
    w = open(os.path.join(SCRIPTS, "run_weekly.sh"), encoding="utf-8").read()
    true("--output-format json" in w and "-s out/week_ahead.json" in w)


@test
def price_store_is_never_synced_or_committed():
    """data/prices.db is a regenerable cache: state.py must not dump it,
    sync.sh must not push it, and the whole data/ folder stays gitignored."""
    state = open(os.path.join(SCRIPTS, "state.py"), encoding="utf-8").read()
    true("prices" not in state, "state.py must not back the price store up")
    sync = open(os.path.join(SCRIPTS, "sync.sh"), encoding="utf-8").read()
    true("prices" not in sync, "sync.sh must not push the price store")


@test
def lifecycle_cache_ttl_follows_the_kind_of_name():
    lc = load("lifecycle")
    musts = {"HOLD.NS"}
    eq(lc.cache_ttl_hours("HOLD.NS", musts, 7), 20, "holdings: 20h")
    eq(lc.cache_ttl_hours("CAND.NS", musts, 7), 168, "candidates: 7 days")
    eq(lc.cache_ttl_hours("CAND.NS", musts, 3), 72, "configurable")



# =====================================================================
#  Task 12 — self-update, run lock, local config
#  The git tests build a bare "origin", a "mac" clone and a "phone" clone in
#  a temp folder. They never touch this repo, its remote or the network.
# =====================================================================
def _su_git(cwd: str, *args) -> str:
    import subprocess
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                       text=True, env={**os.environ, "LC_ALL": "C",
                                       "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise AssertionError(f"fixture git {args}: {r.stderr.strip()}")
    return r.stdout.strip()


def _su_write(root: str, rel: str, text: str) -> None:
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


def _su_read(root: str, rel: str) -> str:
    with open(os.path.join(root, rel)) as f:
        return f.read()


def _su_identity(repo: str) -> None:
    for k, v in (("user.name", "fixture"), ("user.email", "fixture@example.invalid"),
                 ("commit.gpgsign", "false"), ("core.hooksPath", "/dev/null")):
        _su_git(repo, "config", k, v)


_SU_TEMPLATE: list = []


def _su_fixture(role: str = "writer") -> tuple:
    """(origin, mac, phone): one good commit pushed, phone cloned from it.

    Built once per suite run and then COPIED per test, with the remote
    paths rewritten in each .git/config: every git process costs time on the
    phone, and this suite runs at the start of every run."""
    import shutil
    import tempfile
    if not _SU_TEMPLATE:
        _SU_TEMPLATE.append(_su_build_template())
    tpl = _SU_TEMPLATE[0]
    base = tempfile.mkdtemp(prefix="selfupdate_")
    for n in ("mac", "phone"):
        shutil.copytree(os.path.join(tpl, n), os.path.join(base, n),
                        symlinks=True)
    for n in ("phone",):
        cfg = os.path.join(base, n, ".git", "config")
        with open(cfg) as f:
            txt = f.read()
        with open(cfg, "w") as f:
            f.write(txt.replace(tpl, base))
    mac, phone = (os.path.join(base, n) for n in ("mac", "phone"))
    if role:
        _su_write(phone, "data/device_role", role + "\n")
    return mac, mac, phone


def _su_build_template() -> str:
    """The phone's origin IS the mac repo: a fetch from a plain repository
    is real git, and it saves a push (several processes) per commit."""
    import tempfile
    base = tempfile.mkdtemp(prefix="selfupdate_tpl_")
    mac, phone = (os.path.join(base, n) for n in ("mac", "phone"))
    _su_git(base, "init", "-q", mac)
    _su_git(mac, "checkout", "-q", "-b", "main")
    _su_identity(mac)
    _su_write(mac, "code.py", "v1\n")
    _su_write(mac, "VERDICT", "good\n")
    _su_write(mac, "requirements.txt", "pyyaml\n")
    _su_write(mac, "state/calls.sql", "row1\n")
    _su_write(mac, ".gitignore", "/data\n/out\n")
    _su_git(mac, "add", "-A")
    _su_git(mac, "commit", "-q", "-m", "first")
    _su_git(base, "clone", "-q", mac, phone)
    _su_identity(phone)
    return base


def _su_push(mac: str, rel: str, text: str, msg: str) -> str:
    """A commit on the mac = a push: the phone fetches from it directly.
    Only files the template tracks are changed, so `commit -a` is enough."""
    _su_write(mac, rel, text)
    _su_git(mac, "commit", "-qam", msg)
    return _su_git(mac, "rev-parse", "HEAD")


class _SuTests:
    """Fake critical self-test: passes while VERDICT says good."""
    def __init__(self):
        self.calls = 0

    def __call__(self, root):
        self.calls += 1
        good = _su_read(root, "VERDICT").strip() == "good"
        return good, "" if good else "  FAIL fake_money_test\n"


def _su_run(phone: str, tests=None, pid=None, **cfg) -> tuple:
    su = load("self_update")
    alerts = []
    tests = tests or _SuTests()
    c = {"enabled": True, "branch": "main", "fetch_timeout_s": 30,
         "lock_wait_s": 0}
    c.update(cfg)
    r = su.run(root=phone, pid=pid or os.getpid(), cfg=c, test_runner=tests,
               pip_runner=lambda root: (True, ""), notify=alerts.append,
               lock_poll_s=0.01)
    return r, alerts, tests


@test
def self_update_fast_forwards_clean_tree():
    _, mac, phone = _su_fixture()
    new = _su_push(mac, "code.py", "v2\n", "better code")
    r, alerts, tests = _su_run(phone)
    eq(r["action"], "updated", r["line"])
    eq(_su_git(phone, "rev-parse", "HEAD"), new, "fast-forwarded to origin")
    eq(_su_read(phone, "data/.last_good_commit").strip(), new,
       "verified code is recorded as last good")
    true(r["line"].startswith("\U0001F504 Updated to " + new[:7]), r["line"])
    true('"better code"' in r["line"], "the report line names the commit")
    true(r["code_changed"], "the run script must restart on new code")
    eq(tests.calls, 1, "critical tests ran once on the new code")
    eq(alerts, [], "a good update sends no alert")
    r2, _, t2 = _su_run(phone)
    eq(r2["action"], "up_to_date")
    eq(t2.calls, 0, "nothing pulled, nothing to test")


@test
def self_update_rebases_state_only_local_commits():
    _, mac, phone = _su_fixture()
    _su_write(phone, "state/calls.sql", "row1\nrow2-from-phone\n")
    _su_git(phone, "add", "-A")
    _su_git(phone, "commit", "-q", "-m", "state: phone")
    mac_new = _su_push(mac, "code.py", "v2\n", "code from mac")
    r, _, _ = _su_run(phone)
    eq(r["action"], "updated", r["line"])
    head = _su_git(phone, "rev-parse", "HEAD")
    eq(_su_git(phone, "merge-base", "--is-ancestor", mac_new, head), "",
       "mac commit is under the phone's HEAD")
    eq(_su_read(phone, "code.py"), "v2\n", "new code is live")
    eq(_su_read(phone, "state/calls.sql"), "row1\nrow2-from-phone\n",
       "the phone's state commit survived the rebase")
    eq(_su_git(phone, "log", "-1", "--format=%s"), "state: phone",
       "the state commit sits on top, ready for sync.sh to push")
    true(r["line"].endswith(f'{mac_new[:7]} "code from mac"'),
         f"the report names the PULLED code, not the state commit: {r['line']}")
    eq(_su_read(phone, "data/.last_good_commit").strip(), head,
       "last good is the commit actually checked out")


@test
def self_update_refuses_when_local_commits_touch_code():
    _, mac, phone = _su_fixture()
    _su_write(phone, "code.py", "hotfix typed on the phone\n")
    _su_git(phone, "add", "-A")
    _su_git(phone, "commit", "-q", "-m", "phone hotfix")
    local = _su_git(phone, "rev-parse", "HEAD")
    _su_push(mac, "code.py", "v2\n", "code from mac")
    r, _, tests = _su_run(phone)
    eq(r["action"], "diverged_code", r["line"])
    eq(_su_git(phone, "rev-parse", "HEAD"), local, "current code kept")
    true(any(local[:7] in h and "phone hotfix" in h for h in r["health"]),
         f"the health line must name the commit: {r['health']}")
    eq(tests.calls, 0)
    gd = os.path.join(phone, ".git")
    true(not os.path.exists(os.path.join(gd, "rebase-merge")),
         "never left mid-rebase")


@test
def self_update_skips_on_dirty_code_files_and_never_stashes():
    _, mac, phone = _su_fixture()
    _su_write(phone, "code.py", "edited on the phone, not committed\n")
    before = _su_git(phone, "rev-parse", "HEAD")
    _su_push(mac, "code.py", "v2\n", "code from mac")
    r, _, _ = _su_run(phone)
    eq(r["action"], "dirty", r["line"])
    true("code.py" in r["line"] and any("code.py" in h for h in r["health"]),
         "the dirty file is named")
    eq(_su_read(phone, "code.py"), "edited on the phone, not committed\n",
       "the edit is untouched")
    eq(_su_git(phone, "stash", "list"), "", "nothing was stashed")
    eq(_su_git(phone, "rev-parse", "HEAD"), before)
    # a dirty state/ dump is runtime, not code: it must not block the update
    _su_git(phone, "checkout", "--", "code.py")
    _su_write(phone, "state/calls.sql", "row1\nuncommitted dump\n")
    r2, _, _ = _su_run(phone)
    eq(r2["action"], "updated", r2["line"])
    eq(_su_read(phone, "state/calls.sql"), "row1\nuncommitted dump\n",
       "the uncommitted state dump is carried across the update")
    eq(_su_git(phone, "stash", "list"), "", "autostash leaves no stash")


@test
def self_update_rolls_back_when_new_code_fails_tests():
    _, mac, phone = _su_fixture()
    # no last-good record yet: the pre-update HEAD is the fallback
    first = _su_git(phone, "rev-parse", "HEAD")
    bad = _su_push(mac, "VERDICT", "bad\n", "broken push")
    r, alerts, tests = _su_run(phone)
    eq(r["action"], "rolled_back", r["line"])
    eq(_su_git(phone, "rev-parse", "HEAD"), first, "back on the old code")
    eq(_su_read(phone, "VERDICT").strip(), "good")
    eq(_su_read(phone, "data/.bad_commit").strip(), bad)
    true(not os.path.exists(os.path.join(phone, "data/.last_good_commit")),
         "last-good is only ever written after tests PASS")
    eq(len(alerts), 1, "one Telegram alert")
    true(alerts[0].startswith("⚠️ New code failed its self-tests — running "
                              "the previous version " + first[:7]), alerts[0])
    true("fake_money_test" in alerts[0], "the failing test is named")
    eq(tests.calls, 2, "new code tested, then the old code re-tested")
    true(not r["code_changed"], "back on the code the run started with")
    # with a recorded last-good commit, that is the target
    good = _su_push(mac, "VERDICT", "good\n", "fixed")
    r, _, _ = _su_run(phone)
    eq(r["action"], "updated")
    eq(_su_read(phone, "data/.last_good_commit").strip(), good)
    true(not os.path.exists(os.path.join(phone, "data/.bad_commit")),
         "a passing update clears the bad marker")
    _su_push(mac, "VERDICT", "bad\n", "broken again")
    r, alerts, _ = _su_run(phone)
    eq(r["action"], "rolled_back")
    eq(_su_git(phone, "rev-parse", "HEAD"), good, "reset to last good")


@test
def self_update_does_not_retry_a_known_bad_head():
    _, mac, phone = _su_fixture()
    first = _su_git(phone, "rev-parse", "HEAD")
    _su_push(mac, "VERDICT", "bad\n", "broken push")
    _su_run(phone)
    r, alerts, tests = _su_run(phone)
    eq(r["action"], "known_bad", r["line"])
    eq(tests.calls, 0, "the known-bad head is not re-tested every run")
    eq(alerts, [], "and not re-alerted")
    eq(_su_git(phone, "rev-parse", "HEAD"), first)
    true(r["health"], "the report still says the phone runs old code")
    fix = _su_push(mac, "VERDICT", "good\n", "the fix")
    r, _, _ = _su_run(phone)
    eq(r["action"], "updated", "a NEW remote head is tried")
    eq(_su_git(phone, "rev-parse", "HEAD"), fix)


@test
def self_update_skips_on_reader_device_and_when_offline():
    _, mac, phone = _su_fixture(role="reader")
    before = _su_git(phone, "rev-parse", "HEAD")
    _su_push(mac, "code.py", "v2\n", "code from mac")
    r, _, _ = _su_run(phone)
    eq(r["action"], "reader")
    eq(_su_git(phone, "rev-parse", "HEAD"), before, "a reader never pulls")
    eq(r["health"], [], "a reader is not a problem")
    os.remove(os.path.join(phone, "data", "device_role"))
    r, _, _ = _su_run(phone)
    eq(r["action"], "no_role")
    true(any("echo writer > data/device_role" in h for h in r["health"]),
         "a missing role asks the owner to set it")
    _su_write(phone, "data/device_role", "writer\n")
    _su_git(phone, "remote", "set-url", "origin",
            os.path.join(phone, "no-such-remote.git"))
    r, _, tests = _su_run(phone)
    eq(r["action"], "offline", r["line"])
    eq(_su_git(phone, "rev-parse", "HEAD"), before, "offline runs current code")
    eq(r["health"], [], "offline is not an error")
    eq(tests.calls, 0)
    # on another branch: never switched, never pulled
    _su_git(phone, "checkout", "-q", "-b", "experiment")
    r, _, _ = _su_run(phone)
    eq(r["action"], "wrong_branch")
    eq(_su_git(phone, "rev-parse", "--abbrev-ref", "HEAD"), "experiment")


@test
def run_lock_blocks_concurrent_update_and_clears_stale_locks():
    import subprocess
    su = load("self_update")
    _, mac, phone = _su_fixture()
    lock = os.path.join(phone, "data", ".run.lock")
    other = os.getppid()                   # a live process that is not us
    _su_write(phone, "data/.run.lock", f"{other}\n")
    ok, msg = su.acquire_lock(lock, os.getpid(), 0, poll_s=0.01)
    true(not ok and str(other) in msg, msg)
    before = _su_git(phone, "rev-parse", "HEAD")
    _su_push(mac, "code.py", "v2\n", "code from mac")
    r, _, _ = _su_run(phone)
    eq(r["action"], "lock_busy", r["line"])
    eq(_su_git(phone, "rev-parse", "HEAD"), before, "no pull under a live lock")
    eq(su.lock_holder(lock), other, "the other run's lock is left alone")
    true(not su.release_lock(lock, os.getpid()), "only the holder releases")
    p = subprocess.Popen(["true"])         # a PID that has certainly exited
    p.wait()
    _su_write(phone, "data/.run.lock", f"{p.pid}\n")
    ok, msg = su.acquire_lock(lock, os.getpid(), 0, poll_s=0.01)
    true(ok and "stale" in msg, msg)
    eq(su.lock_holder(lock), os.getpid())
    true(su.acquire_lock(lock, os.getpid(), 0)[0], "re-entrant for its owner")
    true(su.release_lock(lock, os.getpid()))
    true(not os.path.exists(lock))


@test
def run_scripts_self_update_before_selftest_and_gate():
    for script in ("run_daily.sh", "run_us.sh", "run_weekly.sh"):
        src = open(os.path.join(SCRIPTS, script), encoding="utf-8").read()
        true("self_update_first" in src, f"{script} must self-update")
        i = src.index("self_update_first")
        for later in ("tests/run_tests.py", "market_calendar.py"):
            if later in src:
                true(i < src.index(later),
                     f"{script}: self-update must come before {later}")
    lib = open(os.path.join(SCRIPTS, "lib_update.sh"), encoding="utf-8").read()
    true("MS_SELF_UPDATED" in lib and "exec bash" in lib,
         "restart on new code, guarded against a loop")
    true("data/.run.lock" in lib and "trap" in lib, "lock released on exit")
    sync = open(os.path.join(SCRIPTS, "sync.sh"), encoding="utf-8").read()
    true(sync.index(".bad_commit") < sync.index('git rebase "origin/'),
         "sync.sh must not rebase onto a head that failed its self-tests")


@test
def config_local_overrides_merge_over_tracked_config():
    import tempfile
    cl = load("config_loader")
    d = tempfile.mkdtemp(prefix="cfg_")
    _su_write(d, "config.yaml",
              "capital: {investable_inr: 0, reserve_pct: 0, source: auto}\n"
              "costs: {tax: {intraday_slab_pct: 31.2, crypto_pct: 31.2}}\n"
              "benchmarks: [a, b]\nmodel: m\n")
    base = cl.load(d, local=True)
    eq(base["capital"]["investable_inr"], 0, "no local file: tracked values")
    _su_write(d, "config.local.yaml",
              "capital: {investable_inr: 250000}\n"
              "costs: {tax: {intraday_slab_pct: 20.8}}\n"
              "benchmarks: [c]\n")
    eq(cl.load(d)["capital"]["investable_inr"], 0,
       "inside the suite the local file is ignored by default")
    c = cl.load(d, local=True)
    eq(c["capital"]["investable_inr"], 250000, "local value wins")
    eq(c["capital"]["source"], "auto", "sibling keys survive the merge")
    eq(c["costs"]["tax"]["intraday_slab_pct"], 20.8, "deep merge")
    eq(c["costs"]["tax"]["crypto_pct"], 31.2)
    eq(c["benchmarks"], ["c"], "a list is replaced, not appended")
    eq(c["model"], "m")
    eq(cl.load(d, local=False)["capital"]["investable_inr"], 0,
       "the suite can ask for tracked values only")
    eq(sorted(cl.dotted_keys(cl.local_overrides(d))),
       ["benchmarks", "capital.investable_inr", "costs.tax.intraday_slab_pct"],
       "doctor lists keys, never values")
    _su_write(d, "config.local.yaml", "capital: [unclosed\n")
    raises(lambda: cl.load(d, local=True), "a broken local file must be loud, not "
           "silently ignored")
    eq(os.environ.get("MS_IGNORE_LOCAL_CONFIG"), "1",
       "the suite must never see a device's local values")


@test
def every_config_reader_uses_the_shared_loader():
    import glob
    import re
    allowed = {"config_loader.py",   # the loader itself
               "docs_check.py",      # docs coverage of TRACKED keys only
               "ab_check.sh"}        # copies the file, does not read it
    bad = []
    files = (glob.glob(os.path.join(SCRIPTS, "*.py"))
             + glob.glob(os.path.join(SCRIPTS, "*.sh"))
             + glob.glob(os.path.join(ROOT, "cron", "*.sh")))
    py_pat = re.compile(r"""["']config\.yaml["']|safe_load\(""")
    sh_pat = re.compile(r"(grep|awk|sed|cut|safe_load|open\().*config\.yaml"
                        r"|config\.yaml.*\|")
    for f in files:
        if os.path.basename(f) in allowed:
            continue
        for no, ln in enumerate(open(f, encoding="utf-8"), 1):
            code = ln.split("#", 1)[0] if f.endswith(".sh") else ln
            pat = sh_pat if f.endswith(".sh") else py_pat
            if pat.search(code):
                bad.append(f"{os.path.basename(f)}:{no}: {ln.strip()[:70]}")
    eq(bad, [], "read config through scripts/config_loader.py so "
       "config.local.yaml applies everywhere")
    for s in ("run_daily.sh", "run_us.sh", "run_weekly.sh"):
        src = open(os.path.join(SCRIPTS, s), encoding="utf-8").read()
        true("config_loader.py get model" in src, f"{s}: model via loader")


@test
def backup_health_line_while_role_or_passphrase_missing():
    import tempfile
    t = load("send_telegram")
    d = tempfile.mkdtemp(prefix="bk_")
    got = t.backup_health_lines(d, env={})
    eq(len(got), 1, "no role, no passphrase: say so")
    true("STATE_PASSPHRASE" in got[0] and "echo writer" in got[0], got[0])
    _su_write(d, "data/device_role", "writer\n")
    eq(len(t.backup_health_lines(d, env={})), 1, "writer without passphrase")
    eq(t.backup_health_lines(d, env={"STATE_PASSPHRASE": "x"}), [],
       "both set: silent")
    _su_write(d, "data/device_role", "reader\n")
    eq(t.backup_health_lines(d, env={}), [], "a reader backs nothing up")




# =====================================================================
#  Task 12 — speed: one price entry point, closed-call timing stored once,
#  lifecycle dossiers in parallel
# =====================================================================
@test
def no_direct_daily_price_downloads_outside_the_cache():
    """Every daily price read goes through scripts/prices.py. Before this,
    19 call sites downloaded from Yahoo directly, several once per ticker
    inside a loop, re-fetching what the screener had stored minutes before."""
    import glob
    import re
    pat = re.compile(r"yf\.download\(|yf\.Ticker\(|\.history\(\s*period"
                     r"|import yfinance")
    # (file, exact source fragment) that may stay: NOT daily price reads
    allow = {
        ("lifecycle.py", "import yfinance as yf"),          # dossier fetch:
        ("lifecycle.py", "tk = yf.Ticker(ticker)"),         # fundamentals and
        ("lifecycle.py", 'hist = tk.history(period="10y"'), # 10y history,
                                                            # own 20h/7d cache
        ("terminal.py", "import yfinance as yf"),           # /dvd dividends
        ("terminal.py", "s = yf.Ticker(ticker).dividends"),
    }
    bad = []
    for f in sorted(glob.glob(os.path.join(SCRIPTS, "*.py"))):
        name = os.path.basename(f)
        if name == "prices.py":                             # the store itself
            continue
        for no, ln in enumerate(open(f, encoding="utf-8"), 1):
            code = ln.strip()
            if code.startswith("#") or not pat.search(code):
                continue
            if any(name == a and code.startswith(b) for a, b in allow):
                continue
            bad.append(f"{name}:{no}: {code[:70]}")
    eq(bad, [], "read prices through prices.frames() / prices.last_close()")


@test
def price_frames_serve_fresh_names_without_a_request():
    pr = load("prices")
    full = _px_frame("2026-01-01", 120)
    db, calls = _px_db("fresh"), []
    dl = _px_downloader({"ACME.NS": full, "BETA.NS": full}, calls)
    pr.frames(["ACME.NS"], downloader=dl, path=db, today="2026-07-01",
              fresh_s=600, now=1000.0)
    eq(len(calls), 1, "first read fetches")
    calls.clear()
    got = pr.frames(["ACME.NS", "BETA.NS"], downloader=dl, path=db,
                    today="2026-07-01", fresh_s=600, now=1300.0)
    eq([c["tickers"] for c in calls], [["BETA.NS"]],
       "the fresh name is served from the store; only the new one is fetched")
    eq(sorted(got), ["ACME.NS", "BETA.NS"])
    calls.clear()
    pr.frames(["ACME.NS"], downloader=dl, path=db, today="2026-07-01",
              fresh_s=600, now=1000.0 + 601)
    eq(len(calls), 1, "past the window it asks again")
    # a start older than the store reaches: fetched from start, not cut short
    calls.clear()
    old = pr.frames(["ACME.NS"], start="2025-12-01", downloader=dl, path=db,
                    today="2026-07-01", fresh_s=600, now=2000.0)
    true(any(c["start"] == "2025-12-01" for c in calls),
         "a window the store cannot cover is fetched from its start")
    eq(str(old["ACME.NS"].index[0].date()), "2026-01-01")
    lc = pr.last_close(["ACME.NS"], downloader=dl, path=db,
                       today="2026-07-01", fresh_s=600, now=2000.0)
    eq(lc, {}, "a close older than max_age_days is no price (was '5d')")
    lc = pr.last_close(["ACME.NS"], downloader=dl, path=db,
                       today=str(full.index[-1].date()), fresh_s=600,
                       now=2000.0)
    close(lc["ACME.NS"], float(full["Close"].iloc[-1]), 0.001)


def _timing_bars(days: int = 10):
    import pandas as pd
    idx = pd.bdate_range("2026-03-02", periods=days)
    close_ = [100.0 + i for i in range(days)]
    return pd.DataFrame({"Open": close_, "High": [c + 2 for c in close_],
                         "Low": [c - 3 for c in close_], "Close": close_,
                         "Volume": [1000] * days}, index=idx)


@test
def closed_call_timing_is_computed_once_and_stored():
    import sqlite3
    import tempfile
    tr = load("tracker")
    at = load("attribution")
    tr.DB = os.path.join(tempfile.mkdtemp(prefix="timing_"), "calls.db")
    conn = tr.db()
    cols = [c[1] for c in conn.execute("PRAGMA table_info(calls)")]
    for c in ("day1_pct", "mae_pct", "mfe_pct", "timing_days"):
        true(c in cols, f"migration adds {c}")
    conn.execute("INSERT INTO calls (id, ticker, section, action, entry_fill,"
                 " trigger_date, close_date, stop_loss, status) VALUES "
                 "(1,'ACME.NS','trade','BUY',101,'2026-03-02','2026-03-04',95,"
                 "'WON'), (2,'OPEN.NS','trade','BUY',101,'2026-03-02',NULL,95,"
                 "'TRIGGERED')")
    conn.commit()
    bars = _timing_bars()
    fetched = []

    def frames_fn(syms, start=None):
        fetched.append(list(syms))
        return {s: bars for s in syms}

    def store(cid, fig):
        c2 = tr.db()
        tr.store_timing(c2, cid, fig)
        c2.commit()
        c2.close()

    def calls():
        c = sqlite3.connect(tr.DB)
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM calls ORDER BY id")]

    out = at.entry_timing(calls(), frames_fn=frames_fn, store=store,
                          timing_fn=tr.timing_of)
    eq(fetched, [["ACME.NS", "OPEN.NS"]], "first run: one batched read")
    row = calls()[0]
    # window 2026-03-02..03-04: lows 97,98,99 -> MAE vs 101 = -3.96%
    close(row["mae_pct"], -3.96, 0.01, "closed call's MAE stored")
    close(row["day1_pct"], -0.99, 0.01)
    eq(row["timing_days"], 3, "window ends at the close, not today")
    eq(calls()[1]["mae_pct"], None, "an open call is never stored")
    eq(out["calls_measured"], 2)
    fetched.clear()
    out2 = at.entry_timing(calls(), frames_fn=frames_fn, store=store,
                           timing_fn=tr.timing_of)
    eq(fetched, [["OPEN.NS"]], "second run fetches only the OPEN call")
    eq(out2["avg_mae_pct"], out["avg_mae_pct"], "same answer from storage")
    # the tracker computes it at the moment it closes a call
    t = tr.timing_of(bars, "2026-03-02", 101.0, False, "2026-03-04")
    eq(t, {"mae_pct": -3.96, "mfe_pct": 2.97, "day1_pct": -0.99,
           "days_tracked": 3})
    eq(tr.timing_of(bars.iloc[:1], "2026-03-02", 101.0, False, None), None,
       "an open call needs two bars")
    true(tr.timing_of(bars.iloc[:1], "2026-03-02", 101.0, False,
                      "2026-03-02") is not None,
         "a call that closed on its trigger day is still measurable")


@test
def lifecycle_parallel_build_matches_sequential():
    lc = load("lifecycle")
    names = [f"T{i}.NS" for i in range(13)]

    def fetcher(tk):
        if tk == "T5.NS":
            raise ValueError("no data")
        return {"ticker": tk, "score": len(tk)}
    seq = lc.fetch_dossiers(names, fetcher=fetcher, workers=1, pause=0,
                            sleep=lambda s: None)
    par = lc.fetch_dossiers(names, fetcher=fetcher, workers=4, pause=0,
                            sleep=lambda s: None)
    eq(par, seq, "same dossiers, same order, same failures")
    eq(list(par[0]), [n for n in names if n != "T5.NS"], "input order kept")
    eq(par[1], ["T5.NS: ValueError"])
    # a 429 drops to one worker after a pause and still gets every name
    import threading
    lock, state, slept = threading.Lock(), {"n": 0}, []

    def limited(tk):
        with lock:
            state["n"] += 1
            first = state["n"] == 3
        if first:
            raise RuntimeError("429 Client Error: Too Many Requests")
        return fetcher(tk)
    got, bad = lc.fetch_dossiers(names, fetcher=limited, workers=4, pause=0,
                                 backoff_s=7, sleep=slept.append)
    eq(sorted(got), sorted(seq[0]), "every name still built")
    eq(bad, ["T5.NS: ValueError"], "rate limiting is not a failure")
    true(7 in slept, "backed off before going sequential")


@test
def poll_does_not_long_poll_telegram():
    """The run-time poll waited 10 s on every run with no new messages
    (getUpdates long-poll): ~11 s of every morning run. It must ask for what
    is queued and return at once; live replies are the listener's job."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pf, p, conn, _ = _pf_env(tmp)
        pf.LOCK_FILE = os.path.join(tmp, "consumer.lock")
        net = _fail_http(pf)
        pf.poll()
        eq(len(net), 1, "one getUpdates call")
        eq(net[0][1]["params"]["timeout"], 0, "a short poll, not a long one")


# ---------------------------------------------------------------- runner
# =====================================================================
#  Task 13 — world news (news.py), the fetch policy (fetch.py), official
#  exchange data (official.py) and the WORLD step. Fixtures only.
# =====================================================================
def _news_cfg():
    return {
        "news": {"cluster_similarity": 0.5, "half_life_hours": 12,
                 "channel_weight": 0.5, "holding_weight": 1.5,
                 "candidate_weight": 0.75},
        "news_max_clusters": 25,
        "news_channels": {
            "oil": {"keywords": ["oil", "crude", "Brent", "OPEC"],
                    "india_sectors": ["oil marketing", "paints"],
                    "us_sectors": ["energy"]},
            "fed_rates": {"keywords": ["Fed", "Federal Reserve", "rate cut"],
                          "india_sectors": ["banks"],
                          "us_sectors": ["financials"]},
            "ai_tech": {"keywords": ["AI"], "india_sectors": ["IT services"],
                        "us_sectors": ["technology"]},
        },
    }


def _entry(title, source, ts, link="https://x/1"):
    return {"title": title, "source": source, "ts": ts, "link": link,
            "feed": "world"}


@test
def news_dedup_clusters_same_story_across_feeds():
    n = load("news")
    now = 1_800_000_000
    entries = [
        _entry("Fed holds rates steady, signals two cuts in 2027", "Reuters", now - 3600),
        _entry("Federal Reserve holds rates steady and signals two cuts in 2027", "CNBC", now - 7200),
        _entry("Fed holds rates steady, signals two cuts in 2027", "Mint", now - 5000),
        _entry("Fed holds rates steady, signals two cuts in 2027", "Reuters", now - 4000),
        _entry("Asian Paints shares slide after weak quarter", "ET", now - 3600),
    ]
    cl = n.cluster(entries, 0.5)
    eq(len(cl), 2, "the three Fed headlines are one story")
    fed = [c for c in cl if "Fed" in c["headline"]][0]
    eq(sorted(fed["sources"]), ["CNBC", "Mint", "Reuters"],
       "distinct outlets, a repeat from the same outlet counts once")
    true(len(fed["links"]) <= 3, "at most 3 links per story")
    eq(fed["newest_ts"], now - 3600, "the newest time is kept")
    # a Google News title carries its publisher after ' - '
    eq(n.split_publisher("Oil jumps 3% on Hormuz threat - Reuters"),
       ("Oil jumps 3% on Hormuz threat", "Reuters"))


@test
def news_channel_tagging_maps_keywords_to_sectors():
    n = load("news")
    comp = n.compile_channels(_news_cfg()["news_channels"])
    ch, ind, us = n.tag_channels("Brent crude jumps as OPEC cuts output",
                                 comp)
    eq(ch, ["oil"])
    eq(ind, ["oil marketing", "paints"])
    eq(us, ["energy"])
    # capitalised keywords match that case only, whole words only
    eq(n.tag_channels("Fans are fed up with the boil-in-bag trend", comp)[0],
       [], "'fed up' is not the Fed; 'boil' is not oil")
    eq(n.tag_channels("Said the chairman, without naming AI", comp)[0],
       ["ai_tech"])
    eq(n.tag_channels("The rain fell", comp)[0], [], "'ai' inside a word")
    ch, ind, _ = n.tag_channels("Fed rate cut lifts oil", comp)
    eq(sorted(ch), ["fed_rates", "oil"], "a story can touch two channels")
    eq(len(ind), len(set(ind)), "sectors are not repeated")


@test
def news_tags_holdings_and_candidates():
    n = load("news")
    now = 1_800_000_000
    watch = {"ASIANPAINT.NS": {"name": "Asian Paints Ltd",
                               "roles": ["holding"]},
             "INFY.NS": {"name": "Infosys Limited", "roles": ["shortlist"]},
             "ON": {"name": "ON Semiconductor", "roles": ["value"]},
             "IOC.NS": {"name": "Indian Oil Corporation",
                        "roles": ["open_call"]}}
    entries = [
        _entry("Asian Paints cuts prices as crude falls", "ET", now - 600),
        _entry("Infosys wins $1bn AI deal", "Mint", now - 600),
        _entry("Markets turn ON the charm in a rally", "CNBC", now - 600),
        _entry("Indian Oil raises refining margin guidance", "BS", now - 600),
    ]
    top, _ = n.build_clusters(entries, _news_cfg(), watch, now)
    by = {c["headline"][:6]: c for c in top}
    eq(by["Asian "]["holdings"], ["ASIANPAINT.NS"], "name match, holding")
    eq(by["Infosy"]["candidates"], ["INFY.NS"], "shortlist is a candidate")
    eq(by["Indian"]["holdings"], ["IOC.NS"],
       "generic first word: 'Indian Oil' is the key, an open call counts "
       "as held")
    eq(by["Market"]["holdings"] + by["Market"]["candidates"], [],
       "a 2-letter ticker never matches an English word")
    eq(n.name_key("Indian Oil Corporation Ltd"), "Indian Oil")
    eq(n.name_key("Infosys Limited"), "Infosys")
    # live-run false positives: "Bank of" matched every Bank of Japan story,
    # "Shipping" in any case matched a Greek shipping firm
    eq(n.name_key("Bank of Maharashtra"), "Bank of Maharashtra")
    eq(n.name_key("Shipping Corporation of India Ltd"), None,
       "generic first word and nothing usable after it: ticker only")
    eq(n.name_key("The Ramco Cements Limited"), "Ramco")
    eq(n.name_key("Tata Gold Exchange Traded Fund"), "Tata Gold",
       "'Tata Sons' news is not about the Tata Gold ETF")
    w2 = {"MAHABANK.NS": {"name": "Bank of Maharashtra", "roles": ["value"]},
          "SCI.NS": {"name": "Shipping Corporation of India Ltd",
                     "roles": ["shortlist"]}}
    top, _ = n.build_clusters(
        [_entry("Bank of Japan rate rise could lift the yen", "R", now),
         _entry("US sanctions Greek shipping firm over Iran oil", "B", now)],
        _news_cfg(), w2, now)
    eq([c["candidates"] for c in top], [[], []],
       "no company tagged on a common word")


@test
def news_top_clusters_are_capped_and_scored():
    n = load("news")
    now = 1_800_000_000
    cfg = _news_cfg()
    cfg["news_max_clusters"] = 5
    entries = []
    for i in range(12):
        entries.append(_entry(f"Story number {i} about widgets zebra{i} "
                              f"quantum{i} falcon{i}", "S", now - 3600))
    for src in ("A", "B", "C", "D"):
        entries.append(_entry("OPEC agrees deep crude output cut for 2027",
                              src, now - 3600))
    top, heads = n.build_clusters(entries, cfg, {}, now)
    eq(len(top), 5, "capped at news_max_clusters")
    eq(len(heads), 13, "every story still goes to the headline list")
    eq(top[0]["headline"], "OPEC agrees deep crude output cut for 2027",
       "four outlets on a mapped channel outranks one-outlet stories")
    true(all(top[i]["score"] >= top[i + 1]["score"]
             for i in range(len(top) - 1)), "sorted by score")
    s = cfg["news"]
    fresh = n.score_cluster(1, 0, False, False, False, s)
    old = n.score_cluster(1, 12, False, False, False, s)
    close(old, fresh / 2, 0.001, "half-life: 12 hours halves the score")
    true(n.score_cluster(1, 0, False, True, False, s)
         > n.score_cluster(1, 0, True, False, False, s),
         "a story about a holding outranks a mere channel story")
    true(n.score_cluster(3, 0, False, False, False, s) > fresh,
         "more sources, bigger story")


@test
def market_context_has_world_levels_and_20d_flows():
    import json as _j
    import tempfile
    import pandas as pd
    sc = load("screener")
    idx = pd.date_range("2026-11-02", periods=8, freq="B")
    data = {"^TNX": pd.DataFrame({"Close": [4.0, 4.0, 4.0, 4.1, 4.1, 4.2,
                                            4.2, 4.3]}, index=idx),
            "BZ=F": pd.DataFrame({"Close": [70, 70, 71, 72, 70, 70, 70, 77]},
                                 index=idx)}
    spec = [{"symbol": "^TNX", "name": "US 10Y yield", "kind": "yield"},
            {"symbol": "BZ=F", "name": "Brent crude"},
            {"symbol": "DX-Y.NYB", "name": "Dollar index"}]
    rows = {r["name"]: r for r in sc.world_levels_from(data, spec)}
    eq(sorted(rows), ["Brent crude", "US 10Y yield"],
       "a symbol with no data is left out, not invented")
    b = rows["Brent crude"]
    eq((b["level"], b["chg_1d_pct"], b["chg_5d_pct"]), (77.0, 10.0, 8.45))
    y = rows["US 10Y yield"]
    eq((y["chg_1d_bp"], y["chg_5d_bp"]), (10.0, 30.0),
       "a yield also moves in basis points")

    o = load("official")

    class FakeFetch:
        def __init__(self, day):
            self.day = day

        def get(self, url):
            return _j.dumps([
                {"category": "FII/FPI", "date": self.day,
                 "buyValue": "12,000.5", "sellValue": "10,000.5",
                 "netValue": "2,000.00"},
                {"category": "DII", "date": self.day, "buyValue": "9000",
                 "sellValue": "9500", "netValue": "(500.00)"}]).encode()
    d = tempfile.mkdtemp(prefix="flows_")
    hist = os.path.join(d, "flows.json")
    cfg = {"official": {"flows_history_days": 20,
                        "sources": {"fii_dii": "https://x/fiidii"}}}
    import datetime as _dt
    start = _dt.date(2026, 10, 1)
    for i in range(25):
        day = (start + _dt.timedelta(days=i)).strftime("%d-%b-%Y")
        fl = o.flows_block(cfg, FakeFetch(day), hist)
    eq(fl["days"], 20, "a rolling 20-day history")
    eq(len(fl["history"]), 20)
    eq(fl["history"][-1]["date"], "2026-10-25")
    eq((fl["fii_net_latest"], fl["dii_net_latest"]), (2000.0, -500.0),
       "'(500.00)' is a net SALE")
    eq((fl["fii_net_5d"], fl["fii_net_total"]), (10000.0, 40000.0))
    eq((fl["fii_streak_days"], fl["dii_streak_days"]), (20, -20))
    fl2 = o.flows_block(cfg, FakeFetch("25-Oct-2026"), hist)
    eq(fl2["days"], 20, "the same day again replaces, never duplicates")

    class Refuse:
        def get(self, url):
            import fetch
            raise fetch.Refused("www.nseindia.com: not allowed")
    load("fetch")
    empty = o.flows_block(cfg, Refuse(), os.path.join(d, "none.json"))
    eq(empty["available"], False)
    true("not allowed" in empty.get("note", ""),
         "no flows says WHY, never a silent blank")


class _FakeSession:
    """Answers by URL: {url: (status, body, headers)}; records calls."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, timeout=None, allow_redirects=True):
        self.calls.append(url)
        fetch = sys.modules["fetch"]
        st, body, hd = self.routes.get(url, (404, b"", {}))
        return fetch._Resp(st, body, hd)


def _fetcher(routes, allowed=("data.example.org",), gap=0):
    import tempfile
    f = load("fetch")
    cfg = {"scrape": {"user_agent": "MarketSentinel-test", "min_gap_s": gap,
                      "allowed_domains": [{"domain": d, "why": "fixture"}
                                          for d in allowed],
                      "not_allowed": [{"domain": "www.nseindia.com",
                                       "why": "terms forbid scraping"}]}}
    sess = _FakeSession(routes)
    t = [1000.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t[0] += s
    fx = f.Fetcher(cfg, cache_root=tempfile.mkdtemp(prefix="fc_"),
                   session=sess, clock=lambda: t[0], sleep=sleep,
                   today="2026-12-10", log=lambda *a: None)
    return f, fx, sess, slept


@test
def fetch_wrapper_refuses_domains_not_on_allowlist():
    f, fx, sess, _ = _fetcher({})
    for url in ("https://www.nseindia.com/api/fiidiiTradeReact",
                "https://evil.example.com/x", "ftp://data.example.org/x",
                "https://data.example.org.evil.com/x"):
        try:
            fx.get(url)
            raise AssertionError(f"fetched {url}")
        except f.Refused as e:
            if "nseindia" in url:
                true("terms forbid" in str(e), "the configured reason")
    eq(sess.calls, [], "a refused URL makes no request at all, robots "
       "included")
    # an allowed URL that redirects off the allowlist is refused there
    f, fx, sess, _ = _fetcher({
        "https://data.example.org/robots.txt": (404, b"", {}),
        "https://data.example.org/a": (302, b"",
                                       {"Location": "https://other.com/b"})})
    raises(lambda: fx.get("https://data.example.org/a"),
           "redirect onto a domain that is not allowed")
    true("https://other.com/b" not in sess.calls)
    ok, _ = f.policy("https://data.example.org/x", fx.cfg)
    true(ok)


@test
def fetch_wrapper_obeys_robots_and_stops_on_403_429():
    robots = b"User-agent: *\nDisallow: /private/\n"
    f, fx, sess, slept = _fetcher({
        "https://data.example.org/robots.txt": (200, robots, {}),
        "https://data.example.org/ok.csv": (200, b"a,b\n1,2\n", {}),
        "https://data.example.org/ok2.csv": (200, b"x", {}),
        "https://data.example.org/limit": (429, b"", {}),
        "https://data.example.org/after": (200, b"x", {}),
    }, gap=2)
    raises(lambda: fx.get("https://data.example.org/private/x"),
           "robots.txt disallows /private/")
    true("https://data.example.org/private/x" not in sess.calls)
    eq(fx.get("https://data.example.org/ok.csv"), b"a,b\n1,2\n")
    n = len(sess.calls)
    eq(fx.get("https://data.example.org/ok.csv"), b"a,b\n1,2\n")
    eq(len(sess.calls), n, "cached for the day: no second request")
    fx.get("https://data.example.org/ok2.csv")
    true(slept and all(s <= 2.0 for s in slept) and sum(slept) > 0,
         "polite: waits out the gap between requests to one host")
    try:
        fx.get("https://data.example.org/limit")
        raise AssertionError("429 not raised")
    except f.Stopped:
        pass
    n = len(sess.calls)
    raises(lambda: fx.get("https://data.example.org/after"),
           "after a 429 the host is left alone for the day")
    eq(len(sess.calls), n, "no retry, no further request to that host")
    # 403 on robots.txt itself stops the host too
    f, fx, sess, _ = _fetcher({
        "https://data.example.org/robots.txt": (403, b"", {})})
    raises(lambda: fx.get("https://data.example.org/x"))
    true(fx.is_stopped("data.example.org"))
    # unreadable robots (5xx) fails closed
    f, fx, sess, _ = _fetcher({
        "https://data.example.org/robots.txt": (503, b"", {}),
        "https://data.example.org/x": (200, b"x", {})})
    raises(lambda: fx.get("https://data.example.org/x"),
           "robots.txt that cannot be read means refuse")


@test
def fetch_wrapper_never_uses_browser_or_stealth_modes():
    """Source check. The project uses a plain HTTP client only: no headless
    browser, no stealth/anti-bot bypass, no challenge solving, no proxies.
    A site that walls off scripts has said no (docs/how-it-works.md)."""
    import glob
    import re
    banned = re.compile(
        r"playwright|patchright|selenium|camoufox|undetected|StealthyFetcher"
        r"|DynamicFetcher|PlayWrightFetcher|StealthySession|solve_cloudflare"
        r"|cloudscraper|curl_cffi|impersonate=|2captcha|anticaptcha"
        r"|capsolver|proxies\s*=", re.I)
    bad = []
    for p in glob.glob(os.path.join(SCRIPTS, "*.py")):
        for no, ln in enumerate(open(p, encoding="utf-8"), 1):
            code = ln.split("#", 1)[0]
            if banned.search(code):
                bad.append(f"{os.path.basename(p)}:{no}: {ln.strip()[:60]}")
    eq(bad, [], "browser, stealth or block-dodging code in scripts/")
    req = open(os.path.join(ROOT, "requirements.txt")).read().lower()
    for pkg in ("playwright", "patchright", "selenium", "scrapling[",
                "cloudscraper", "curl_cffi"):
        true(pkg not in req, f"requirements.txt pulls in {pkg}")
    src = open(os.path.join(SCRIPTS, "fetch.py"), encoding="utf-8").read()
    true("allow_redirects=False" in src,
         "redirects are followed by hand so each hop is policy-checked")


@test
def exchange_results_vs_yahoo_difference_is_flagged():
    o = load("official")
    xbrl = b"""<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
            xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin">
 <xbrli:context id="OneD"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity>
  <xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="SixD"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity>
  <xbrli:period><xbrli:startDate>2026-04-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="Seg"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier><xbrli:segment>s</xbrli:segment></xbrli:entity>
  <xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <in-bse-fin:RevenueFromOperations contextRef="OneD">10000000000</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:RevenueFromOperations contextRef="SixD">19000000000</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:RevenueFromOperations contextRef="Seg">1</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:ProfitBeforeTax contextRef="OneD">2000000000</in-bse-fin:ProfitBeforeTax>
 <in-bse-fin:FinanceCosts contextRef="OneD">100000000</in-bse-fin:FinanceCosts>
 <in-bse-fin:OtherIncome contextRef="OneD">300000000</in-bse-fin:OtherIncome>
 <in-bse-fin:ProfitLossForPeriod contextRef="OneD">1500000000</in-bse-fin:ProfitLossForPeriod>
</xbrli:xbrl>"""
    q = o.parse_results_xbrl(xbrl)
    eq((q["period_end"], q["revenue"], q["pat"]),
       ("2026-09-30", 1e10, 1.5e9), "the 3-month, unsegmented context")
    eq(q["op_profit"], 1.8e9, "PBT + finance costs - other income")
    same = {"revenue": 1.01e10, "op_profit": 1.8e9, "pat": 1.5e9}
    eq(o.compare_results(q, same, 2.0), [], "1% apart is within tolerance")
    off = {"revenue": 1.05e10, "op_profit": 1.8e9, "pat": 1.2e9}
    fl = o.compare_results(q, off, 2.0)
    eq(len(fl), 2, "revenue +5% and PAT -20% are both flagged")
    true("+5.0%" in fl[0] and "filed" in fl[0], fl[0])
    # attached to a COPY of the dossier, only when the quarters match
    lc = load("lifecycle")
    assets = {"ABC.NS": {"name": "ABC", "flags": ["existing"]}}
    doc = {"results": {"ABC.NS": q}}
    out = lc.with_official(assets, doc, {"official": {"results_diff_pct": 2}},
                           lambda tk: {**off, "period_end": "2026-09-30"})
    eq(len(out["ABC.NS"]["flags"]), 3)
    eq(assets["ABC.NS"]["flags"], ["existing"],
       "the cached dossier is not mutated (no flag pile-up)")
    out = lc.with_official(assets, doc, {},
                           lambda tk: {**off, "period_end": "2026-06-30"})
    eq(out["ABC.NS"]["flags"], ["existing"], "different quarters: no flag")
    # earnings: the analyst's reported figures vs the filing
    e = load("earnings")
    entry = {"unit": "INR crore", "current": {"revenue": 1100, "pat": 150}}
    fl = e.filed_flags(entry, q, 2.0)
    eq(len(fl), 1, "reported revenue 1,100 Cr vs filed 1,000 Cr")
    true(fl[0].startswith("Reported revenue"), fl[0])
    eq(e.filed_flags(entry, None), [])
    # the exchange's close vs Yahoo's
    mm = o.close_mismatches({"ABC": 100.0, "XYZ": 50.0},
                            {"ABC.NS": 100.4, "XYZ.NS": 50.5, "Q.NS": 9.0})
    eq([m["ticker"] for m in mm], ["XYZ.NS"], "0.4% passes, 1% is flagged")


@test
def shareholding_pledge_rise_becomes_a_flag():
    o = load("official")
    cfg = {"official": {"pledge_rise_pp": 1.0, "promoter_fall_pp": 1.0}}
    qs = [{"quarter": "2026-09-30", "promoter_pct": 52.0,
           "pledged_pct": 8.5, "fii_pct": 20.0, "mf_pct": 9.0},
          {"quarter": "2026-06-30", "promoter_pct": 54.5,
           "pledged_pct": 6.0, "fii_pct": 19.0, "mf_pct": 9.5}]
    r = o.shareholding_flags(qs, cfg)
    eq((r["pledged_qoq_pp"], r["promoter_qoq_pp"],
        r["fii_qoq_pp"], r["mf_qoq_pp"]), (2.5, -2.5, 1.0, -0.5),
       "bug: flags read pledged_pct_qoq_pp, a key never written (KeyError)")
    eq(len(r["flags"]), 2, "rising pledge AND falling promoter holding")
    true("pledge rose 2.50" in r["flags"][0], r["flags"][0])
    calm = [{"quarter": "b", "promoter_pct": 54.0, "pledged_pct": 6.5},
            {"quarter": "a", "promoter_pct": 54.5, "pledged_pct": 6.0}]
    eq(o.shareholding_flags(calm, cfg)["flags"], [], "0.5 points is noise")
    eq(o.shareholding_flags([qs[0]], cfg)["flags"], [],
       "one quarter alone: no change, no flag")
    lc = load("lifecycle")
    out = lc.with_official({"ABC.NS": {}},
                           {"shareholding": {"ABC.NS": r}}, cfg)
    eq(len(out["ABC.NS"]["flags"]), 2, "the flags reach the dossier")
    eq(out["ABC.NS"]["shareholding"]["promoter_pct"], 52.0)
    # bulk/block deals in a watched name are tagged
    csv_txt = ("Date,Symbol,Security Name,Client Name,Buy/Sell,"
               "Quantity Traded,Trade Price / Wght. Avg. Price,Remarks\n"
               "09-Dec-2026,ABC,ABC Ltd,BIG FUND,BUY,1000000,250.00,-\n"
               "09-Dec-2026,ZZZ,ZZZ Ltd,X,SELL,10,1.00,-\n")
    rows = o.parse_deals_csv(csv_txt, "bulk")
    tagged = o.tag_deals(rows, {"ABC.NS": {"roles": ["holding"]}})
    eq([(t["ticker"], t["value_cr"], t["roles"]) for t in tagged],
       [("ABC.NS", 25.0, ["holding"])])


@test
def global_events_calendar_parses_and_feeds_week_ahead():
    import datetime as _dt
    import json as _j
    import tempfile
    n = load("news")
    d = tempfile.mkdtemp(prefix="ev_")
    p = os.path.join(d, "ev.yaml")
    with open(p, "w") as f:
        f.write("covers_through: 2026-12-31\nevents:\n"
                "  - {date: 2026-12-16, event: FOMC rate decision, "
                "region: US, channel: fed_rates}\n"
                "  - {date: 2026-12-11, event: ECB rate decision, "
                "region: EU, channel: global_central_banks}\n"
                "  - {date: 2027-02-05, event: RBI MPC, region: IN}\n"
                "  - {date: not-a-date, event: broken}\n")
    cal = n.load_events(p)
    eq([e["date"] for e in cal["events"]],
       ["2026-12-11", "2026-12-16", "2027-02-05"],
       "sorted, a bad date is skipped not fatal")
    ea = n.events_ahead(cal, _dt.date(2026, 12, 10), 10)
    eq([e["event"] for e in ea["events"]],
       ["ECB rate decision", "FOMC rate decision"])
    eq(ea["stale"], False)
    true(n.events_ahead(cal, _dt.date(2026, 12, 28), 10)["stale"],
         "past covers_through: the file needs its yearly update")
    eq(n.load_events(os.path.join(d, "missing.yaml"))["events"], [])
    # the weekly message shows those dates itself
    t = load("send_telegram")
    lines = t.fmt_events_ahead({"events_ahead": ea})
    true(any("FOMC rate decision" in ln and "Wed Dec 16" in ln
             for ln in lines), lines)
    stale = t.fmt_events_ahead({"events_ahead": {"events": [],
                                                 "stale": True}})
    true(any("yearly update" in ln for ln in stale), stale)
    # and the brief carries them to the analyst
    b = load("brief")
    w = b.world_block({"world": [{"name": "Brent crude"}],
                       "flows": {"available": True, "history": [1, 2]}},
                      {"date": "2026-12-10", "events_ahead": ea,
                       "clusters": [{"headline": "h", "sources": 3,
                                     "india_sectors": ["banks"],
                                     "us_sectors": ["financials"],
                                     "links": [{"url": "u1"}, {"url": "u2"}]}]},
                      "us")
    eq(w["events_ahead"], ea)
    eq(w["news"], [{"headline": "h", "sources": 3,
                    "sectors": ["financials"], "link": "u1"}],
       "the US run sees US sectors and one link")
    eq(w["flows_history"], [1, 2])
    true("history" not in w["flows"])
    _j.dumps(w)


@test
def prompts_require_world_step_and_no_unsourced_numbers():
    import json as _j
    for name in ("analyst_prompt_daily.md", "analyst_prompt_us.md",
                 "analyst_prompt_weekly.md"):
        src = open(os.path.join(SCRIPTS, name), encoding="utf-8").read()
        true("WORLD" in src, f"{name}: no WORLD step")
        true("out/news.json" in src, f"{name}: does not read news.json")
        true('"world": [' in src, f"{name}: no world block in the output")
        true('"world_factor"' in src, f"{name}: no world_factor")
        true("never state a level, change" in src and
             "market_context.json" in src,
             f"{name}: missing the no-unsourced-numbers rule")
        true("1-3 world developments" in src, name)
    for name in ("analyst_prompt_daily.md", "analyst_prompt_us.md"):
        src = open(os.path.join(SCRIPTS, name), encoding="utf-8").read()
        i, j = src.index("# WORLD STEP"), src.index("# YOUR PROCESS")
        true(i < j, f"{name}: the WORLD step must come before ideas")
        true("brief.world" in src, name)
    # the 🌍 WORLD block renders at most 3 lines, under the regime line
    t = load("send_telegram")
    rep = {"world": [{"event": f"e{i}", "channel": "oil",
                      "effect": "hurts paints"} for i in range(5)]}
    lines = t.fmt_world_block(rep)
    eq(len(lines), 4, "a header and at most 3 lines")
    true("\U0001F30D" in lines[0] and "WORLD" in lines[0])
    eq(lines[1], " • e0 → oil → hurts paints")
    eq(t.fmt_world_block({}), [], "no world key: no block, no crash")
    eq(t.fmt_world_block({"world": "garbage"}), [])
    _j.dumps(lines)


@advisory
def global_events_calendar_covers_the_next_month():
    """The tracked calendar needs updating every January; say so before
    the analyst is left without central-bank dates."""
    import datetime as _dt
    n = load("news")
    cal = n.load_events()
    true(cal["events"], "calendar/global_events.yaml has no events")
    ea = n.events_ahead(cal, _dt.date.today(), 30)
    true(not ea["stale"], "calendar/global_events.yaml covers only through "
         f"{cal['covers_through']}: add the next months' FOMC, ECB, BoJ, RBI "
         "and US data dates")



@test
def tatsilv_ltcg_countdown_uses_730_days_for_non_equity_etfs():
    """Bug: portfolio.positions hard-coded 365 days for every lot, and
    TATSILV.NS was missing from non_equity_etfs, so a silver ETF bought 332
    days ago showed '33d to long-term' (and was taxed as equity)."""
    import datetime as _dt
    pf = load("portfolio")
    pl = pf._plan()
    today = _dt.date(2026, 12, 10)
    lots = [{"date": (today - _dt.timedelta(days=332)).isoformat()}]
    eq(pl.asset_class("TATSILV.NS", "INR"), "nonequity_etf",
       "TATSILV.NS must be in costs.non_equity_etfs")
    eq(pf.days_to_long_term(lots, "TATSILV.NS", "INR", today), 730 - 332)
    eq(pf.days_to_long_term(lots, "TATAGOLD.NS", "INR", today), 730 - 332)
    eq(pf.days_to_long_term(lots, "HDFCBANK.NS", "INR", today), 365 - 332,
       "Indian listed equity stays 365")
    eq(pf.days_to_long_term(lots, "AAPL", "USD", today), 730 - 332,
       "foreign shares: 730")
    eq(pf.days_to_long_term(lots, "BTC-USD", "USD", today), None,
       "crypto has no long-term rate (Sec 115BBH): no countdown")
    old = [{"date": (today - _dt.timedelta(days=800)).isoformat()}]
    eq(pf.days_to_long_term(old + lots, "TATSILV.NS", "INR", today), 730 - 332,
       "a lot already long-term is skipped; the nearest short-term one counts")
    eq(pf.days_to_long_term(old, "TATSILV.NS", "INR", today), None)
    # the tax side agrees: costs.py classifies it the same way
    c = load("costs")
    true("TATSILV.NS" in c.NON_EQUITY_ETFS)


@test
def infy_own_pe_converts_usd_statements_to_inr_price():
    """Bug: Yahoo files INFY.NS statements in USD while the price is INR.
    Historic EPS = USD net income / shares, divided into an INR price, gave
    an own 5-year median P/E of 1714.5 (real: ~20), so INFY read as 'cheap
    vs own history' and the value screen published a 5,292% upside."""
    import pandas as pd
    lc = load("lifecycle")
    years = ["2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31"]
    idx = pd.to_datetime(years)
    close = pd.Series([1800.0, 1400.0, 1500.0, 1600.0], index=idx)
    fx = pd.Series([75.0, 82.0, 83.0, 85.0], index=idx)
    shares = 4e9
    # USD net income such that the true INR EPS is 60 every year
    ni = [60 * shares / r for r in fx]
    past = {"years": years, "net_income": ni}
    info = {"currency": "INR", "financialCurrency": "USD",
            "sharesOutstanding": shares, "trailingPE": 25.0,
            "trailingEps": 64.0}
    v = lc.valuation_present(None, info, past, close, fx)
    eq(v["pe_own_median_5y"], 25.8, "INR price / (USD EPS x year-end rate)")
    eq(v["vs_own_history"], "in line with own history")
    true("converted" in v["pe_history_note"], v["pe_history_note"])
    # mismatch and no exchange-rate history: unknown, never guessed
    v = lc.valuation_present(None, info, past, close, None)
    eq((v["pe_own_median_5y"], v["vs_own_history"]), (None, "unknown"))
    true("USD" in v["pe_history_note"], v["pe_history_note"])
    eq(v["pe"], 25.0, "the trailing P/E (same currency) is still reported")
    # the same currency on both sides is untouched
    same = dict(info, financialCurrency="INR")
    v = lc.valuation_present(None, same, {"years": years,
                                          "net_income": [60 * shares] * 4},
                             close, None)
    eq(v["pe_own_median_5y"], 25.8)
    eq(lc.statement_fx(same), (None, None))
    eq(lc.statement_fx(info), ("USD", "INR"))
    # a stale dossier that still carries the bad figure is refused
    V = load("value")
    r = V.screen_one(_vdoss(present__pe_own_median_5y=1714.5), 25.0)
    true("own_pe_implausible" in r["failed"], r["failed"])
    true("valuation_history" in r["failed"],
         "a corrupt median cannot make a stock 'cheap vs own history'")
    eq(r["fair_value"], None, "no 5,292% upside from bad data")
    true("no_eps" not in r["failed"], "named for what it is")


# ------------------------------------------------- task 14: prediction quality
@test
def pe_history_excludes_depressed_eps_years():
    """Bug: LUPIN.NS FY23 EPS 9.4 (P/E 67) and FY24 41.9 (P/E 38) against
    FY26 116.6 pulled the own 5-year median P/E to 32.9, and the value
    screen published +125% upside. Years below 0.6x the latest full-year
    EPS are left out; fewer than 3 left means no median, no fair value."""
    lc = load("lifecycle")
    lupin = [{"year": "2023-03-31", "eps": 9.40, "price": 634.2},
             {"year": "2024-03-31", "eps": 41.86, "price": 1588.3},
             {"year": "2025-03-31", "eps": 71.75, "price": 2000.9},
             {"year": "2026-03-31", "eps": 116.60, "price": 2297.2}]
    med, hist = lc.clean_pe_history(lupin, 0.6, 3)
    eq(med, None, "only FY25 and FY26 are normal years: too few")
    eq([h["used"] for h in hist], [False, False, True, True])
    true("depressed" in hist[0]["why"], hist[0]["why"])
    close(hist[0]["pe"], 67.47, 0.05, "the excluded year is still shown")
    # the old method's answer, for the record
    import statistics
    close(statistics.median([h["pe"] for h in hist]), 32.9, 0.05)
    # five years, three normal: the median is theirs alone
    rows = [{"year": "y1", "eps": 2.0, "price": 200.0},    # P/E 100, dropped
            {"year": "y2", "eps": 8.0, "price": 160.0},    # 20
            {"year": "y3", "eps": -1.0, "price": 150.0},   # loss year
            {"year": "y4", "eps": 9.0, "price": 162.0},    # 18
            {"year": "y5", "eps": 10.0, "price": 220.0}]   # 22
    med, hist = lc.clean_pe_history(rows, 0.6, 3)
    close(med, 20.0, 0.01)
    eq(hist[2]["why"], "loss year")
    # a loss in the latest year: no own-history P/E at all
    med, _ = lc.clean_pe_history(rows[:4], 0.6, 3)
    eq(med, None)
    # through valuation_present: the dossier carries the method marker and
    # the history, and a ratio from config
    import pandas as pd
    years = [r["year"] for r in lupin]
    px = pd.Series([r["price"] for r in lupin], index=pd.to_datetime(years))
    shares = 1e8
    v = lc.valuation_present(None, {"sharesOutstanding": shares,
                                    "trailingPE": 18.4, "trailingEps": 113.5},
                             {"years": years,
                              "net_income": [r["eps"] * shares
                                             for r in lupin]}, px)
    eq(v["pe_own_median_5y"], None)
    eq(v["vs_own_history"], "unknown", "never 'cheap' on a broken median")
    eq(v["pe_method"], lc.PE_METHOD)
    eq(len(v["pe_history"]), 4)
    # a dossier cached under the old method gets no fair value and a named
    # rule, and the cache treats it as expired
    V = load("value")
    eq(V.PE_METHOD, lc.PE_METHOD, "value.py and lifecycle.py must agree")
    old = _vdoss(present__pe_method=None)
    eq(V.fair_value(old, 25.0, 150.0, 13.0), None)
    true("pe_history_stale" in V.screen_one(old, 25.0)["failed"])
    eq(lc.current_method(old), False)
    eq(lc.current_method(_vdoss()), True)


@test
def cyclical_sectors_use_normalised_eps():
    """NALCO's earnings follow aluminium: trailing EPS near a peak times a
    multiple overstates value. Cyclicals use the average EPS on file."""
    V = load("value")
    vc = {"cyclical_sectors": ["Basic Materials", "Energy"],
          "cyclical_industry_words": ["metal", "mining", "aluminum"]}
    steel = _vdoss(sector="Basic Materials", industry="Steel")
    fv = V.fair_value(steel, 25.0, 150.0, 13.0, vc)
    eq((fv["cyclical"], fv["eps_basis"], fv["eps_used"]),
       (True, "normalised", 8.0))
    eq((fv["low"], fv["high"]), (160.0, 200.0), "8 x 20 and 8 x 25")
    eq(fv["eps_ttm"], 10.0, "the trailing figure is kept for the record")
    alu = _vdoss(sector="Industrials", industry="Aluminum")
    eq(V.is_cyclical(alu, vc), True, "matched on the industry too")
    plain = V.fair_value(_vdoss(), 25.0, 150.0, 13.0, vc)
    eq((plain["cyclical"], plain["eps_used"]), (False, 10.0))
    eq(V.fair_value(_vdoss(sector="Energy", present__eps_normalised=None),
                    25.0, 150.0, 13.0, vc), None,
       "a cyclical with no average EPS gets no fair value")
    # the default config marks Basic Materials cyclical
    eq(V.is_cyclical(_vdoss(sector="Basic Materials")), True)
    # the card says so
    tg = load("send_telegram")
    card = tg.fmt_value_card({"ticker": "NATIONALUM.NS", "value": {
        "price": 300.0, "fair_low": 280.0, "fair_high": 320.0,
        "own_median_pe": 10.3, "sector_pe": 12.0, "cyclical": True,
        "eps_used": 19.7, "upside_pct": 0.0, "after_tax_upside_pct": 0.0}})
    true("cyclical — normalised EPS" in card, card)


@test
def implausible_value_upside_goes_to_your_call():
    """LUPIN +125% and NALCO +144% were published as value ideas. Above
    value.max_plausible_upside_pct the idea goes to YOUR CALL with the
    reason, not into the value book."""
    cs = load("costs")
    vc = {"min_durability": 65, "min_upside_pct": 20,
          "max_plausible_upside_pct": 60}
    d = _vdoss()
    idea = {"ticker": "LUPIN.NS", "section": "value", "current_price": 2016.0,
            "thesis_break": "two quarters of falling US generics revenue"}
    why = cs.value_verdict(idea, d, {"after_tax_upside_pct": 125.4}, vc)
    eq(why, "fair value likely distorted (+125.4%)")
    eq(cs.gate_of(f"LUPIN.NS (value: {why})"), "value", "a named gate")
    eq(cs.value_verdict(idea, d, {"after_tax_upside_pct": 59.0}, vc), "")
    eq(cs.value_verdict(idea, d, {"after_tax_upside_pct": 60.0}, vc), "",
       "the cap itself is allowed")
    true(cs.value_verdict(idea, d, {"after_tax_upside_pct": 19.0}, vc)
         .startswith("after-tax upside"), "the minimum still applies first")
    old = cs._lifecycle_flag_text
    cs._lifecycle_flag_text = lambda t: ""
    try:
        nm = cs._near_miss(idea, "value", why, 2016.0)
    finally:
        cs._lifecycle_flag_text = old
    true(nm is not None, "a distorted fair value is the owner's call")
    eq((nm["failed_gate"], nm["failed_rule"]), ("value", why))
    import yaml
    with open(os.path.join(ROOT, "config.yaml")) as f:
        raw = f.read()
    true("max_plausible_upside_pct: 60" in raw, "default 60 in config")


@test
def value_book_counts_in_scorecard_and_funnel():
    """The weekly health line said "0 calls, too early to judge" while five
    value names were bought. The value book is its own scorecard line and
    is counted, labelled, in the funnel."""
    import tempfile
    import datetime as _d
    sc = load("scorecard")
    book = [{"ticker": "A.NS", "tranche": 1, "return_pct": 10.0,
             "nifty_pct": 2.0, "vs_nifty_pts": 8.0},
            {"ticker": "A.NS", "tranche": 2, "return_pct": 4.0,
             "nifty_pct": 1.0, "vs_nifty_pts": 3.0},
            {"ticker": "B.NS", "tranche": 1, "return_pct": None,
             "nifty_pct": None, "vs_nifty_pts": None}]
    s = sc.value_summary(book, pending=2)
    eq((s["names"], s["tranches_filled"], s["tranches_pending"]), (2, 3, 2))
    eq((s["avg_return_pct"], s["avg_nifty_pct"], s["avg_vs_nifty_pts"]),
       (7.0, 1.5, 5.5), "unknown returns are left out, not zeroed")
    eq(sc.value_summary([])["names"], 0)
    cs = load("costs")
    d = tempfile.mkdtemp(prefix="fn14_")
    old = cs.OUT
    cs.OUT = d
    try:
        fn = cs.build_funnel({"date": _d.date.today().isoformat()}, 2, [], 2,
                             published_value=1)
    finally:
        cs.OUT = old
    eq((fn["published"], fn["published_value"], fn["published_calls"]),
       (2, 1, 1))
    src = open(os.path.join(SCRIPTS, "send_telegram.py"),
               encoding="utf-8").read()
    true("of them value ideas" in src and "Value book:" in src,
         "the weekly shows both")


@test
def nifty_at_fill_is_recorded_at_fill_time():
    """nifty_at_fill was left empty at publication and looked up later, so
    the benchmark a tranche is judged against could drift."""
    import json as _j
    import tempfile
    t = load("tracker")
    with tempfile.TemporaryDirectory() as tmp:
        t.DB = os.path.join(tmp, "calls.db")
        t.OUT = tmp
        plan = [{"n": 1, "amount_inr": 6000, "level": 100.0, "drop_pct": 0},
                {"n": 2, "amount_inr": 4500, "level": 95.0, "drop_pct": 5}]
        rep = {"date": "2026-12-11", "ideas": [{
            "section": "value", "ticker": "VAL.NS", "name": "Val",
            "value": {"tranches": plan, "price": 100.0, "fair_mid": 130.0,
                      "tranche_days": 30}}]}
        with open(os.path.join(tmp, "report.json"), "w") as f:
            _j.dump(rep, f)
        t.nifty_now = lambda: 25772.4
        old_argv = sys.argv
        sys.argv = ["tracker.py", "log"]
        try:
            t.log_report()
        finally:
            sys.argv = old_argv
        conn = t.db()
        rows = conn.execute("SELECT tranche_no, status, nifty_at_fill FROM "
                            "value_tranches ORDER BY tranche_no").fetchall()
        eq([tuple(r) for r in rows],
           [(1, "FILLED", 25772.4), (2, "PENDING", None)],
           "filled now: NIFTY now; pending: set when it fills")
    src = open(os.path.join(SCRIPTS, "tracker.py"), encoding="utf-8").read()
    true("nifty_at_fill=? WHERE id=?" in src,
         "a later fill still stores NIFTY on its fill day")


def _realised(**kw):
    b = {"indian_equity_st": 0.0, "indian_equity_lt": 0.0,
         "foreign_equity_st": 0.0, "foreign_equity_lt": 0.0,
         "nonequity_etf_st": 0.0, "nonequity_etf_lt": 0.0, "crypto": 0.0}
    b.update(kw)
    return b


@test
def loss_tax_credit_only_up_to_absorbable_gains():
    """A loss at the stop is reduced by the tax it would actually save:
    short-term loss against short-term gains first, then long-term, and the
    Sec 112A allowance already applied. Never more than the gains absorb."""
    cs = load("costs")
    st = cs.C["tax"]["stcg_equity_pct"]
    lt = cs.C["tax"]["ltcg_equity_pct"]
    f = cs.loss_tax_credit_pct
    # Rs 5,000 loss on a Rs 1 lakh ticket, Rs 10,000 short-term gains
    close(f("trade", "X.NS", "INR", 21, 5.0, 100000,
            _realised(indian_equity_st=10000)), 5.0 * st / 100, 0.001)
    # only Rs 2,000 of gains: credit for Rs 2,000, not Rs 5,000
    close(f("trade", "X.NS", "INR", 21, 5.0, 100000,
            _realised(indian_equity_st=2000)), 2000 * st / 100 / 1000, 0.001)
    # long-term gains above the allowance absorb it at the LT rate
    close(f("trade", "X.NS", "INR", 21, 5.0, 100000,
            _realised(indian_equity_lt=200000)), 5.0 * lt / 100, 0.001)
    # long-term gains inside the Rs 1.25 lakh allowance: no tax to save
    eq(f("trade", "X.NS", "INR", 21, 5.0, 100000,
         _realised(indian_equity_lt=100000)), 0.0)
    # through net_numbers: the loss shrinks and so does the risk in R:R
    base = cs.net_numbers("trade", "INR", 100.0, 110.0, 95.0, 100000, False,
                          "X.NS", hold_days=21)
    cr = cs.net_numbers("trade", "INR", 100.0, 110.0, 95.0, 100000, False,
                        "X.NS", hold_days=21,
                        realised=_realised(indian_equity_st=50000))
    true(cr["loss_tax_credit_pct"] > 0)
    close(cr["net_loss_at_stop_pct"],
          base["net_loss_at_stop_pct"] + cr["loss_tax_credit_pct"], 0.02)
    eq(cr["net_target_pct"], base["net_target_pct"], "wins are unchanged")
    true(cs.net_rr(cr, 5.0) > cs.net_rr(base, 5.0))


@test
def loss_tax_credit_zero_when_no_gains_and_for_crypto():
    cs = load("costs")
    f = cs.loss_tax_credit_pct
    eq(f("trade", "X.NS", "INR", 21, 5.0, 100000, None), 0.0,
       "book unreadable: no credit (fail closed)")
    eq(f("trade", "X.NS", "INR", 21, 5.0, 100000, _realised()), 0.0,
       "no gains this year: nothing to save (the owner's case today)")
    eq(f("crypto", "BTC", "INR", 30, 5.0, 100000,
         _realised(crypto=50000, indian_equity_st=50000)), 0.0,
       "Sec 115BBH: a crypto loss saves nothing")
    eq(f("trade", "X.NS", "INR", 21, 5.0, 100000, _realised(crypto=50000)),
       0.0, "crypto gains absorb no other loss")
    eq(f("short", "X.NS", "INR", 1, 2.0, 100000,
         _realised(indian_equity_st=50000)), 0.0,
       "an intraday loss is speculative: it offsets no capital gain")
    base = cs.net_numbers("trade", "INR", 100.0, 110.0, 95.0, 50000, False,
                          "X.NS", hold_days=21)
    eq(base["loss_tax_credit_pct"], 0.0)
    eq(cs.net_rr(base, 5.0), round(base["net_target_pct"] / 5.0, 2),
       "with no credit, R:R is exactly what it was")


@test
def shadow_trade_long_window_never_changes_live_selection():
    """SHADOW: max_hold_days.trade_long is reported, never applied."""
    import json as _j
    import tempfile
    import datetime as _d
    pg, cs = load("pregate"), _gate_costs()
    cfg = {"min_ticket_inr": 3000, "max_alloc_pct_per_trade": 10,
           "max_alloc_pct_per_invest": 15, "pre_gate": {"enabled": True},
           "max_hold_days": {"trade": 21, "trade_long": 40}}
    grid = [{"ticker": f"T{k}.NS", "atr_pct": round(0.2 + k * 0.1, 2)}
            for k in range(40)]
    live = [pg.trade_feasible(c, "INR", cs, 35000, cfg, 21) for c in grid]
    long_ = [pg.trade_feasible(c, "INR", cs, 35000, cfg, 40) for c in grid]
    true(all(b or not a for a, b in zip(live, long_)),
         "anything feasible at 21 days is feasible at 40")
    true(any(b and not a for a, b in zip(live, long_)),
         "some calm names only work over the longer window")
    eq(pg.trade_feasible({"ticker": "X"}, "INR", cs, 35000, cfg, 21), None)
    d = tempfile.mkdtemp(prefix="sh_")
    with open(os.path.join(d, "shortlist.json"), "w") as f:
        _j.dump({"date": _d.date.today().isoformat(), "india": grid}, f)
    a = pg.run(["india"], out=d, costs=cs, capital_inr=35000, cfg=cfg,
               write=False)
    cfg2 = dict(cfg, max_hold_days={"trade": 21, "trade_long": 400})
    b = pg.run(["india"], out=d, costs=cs, capital_inr=35000, cfg=cfg2,
               write=False)
    for k in ("kept", "dropped", "checked"):
        eq(a["markets"]["india"][k], b["markets"]["india"][k],
           f"trade_long changed the live {k}")
    sh = a["markets"]["india"]["shadow_trade_long"]
    eq((sh["window_live"], sh["window_long"], sh["checked"]), (21, 40, 40))
    true(sh["feasible_long"] > sh["feasible_live"])
    # the live trade window is still 21 days everywhere costs.py looks
    eq(cs.effective_hold_days({"section": "trade", "horizon": ""}),
       cs.HOLD.get("trade", 21))
    eq(cs.HOLD.get("trade"), 21)
    true("trade_long" not in cs.STOP_CAPS, "not a section")


@test
def us_section_breakdown_in_weekly():
    """US calls: 12 closed, 33% won, -4.5% per call against ~2% FX. The
    weekly shows US closed calls by section, and after 20 closed US trade
    calls with a negative average it recommends invest and value only."""
    sc = load("scorecard")

    def call(sec, ret, cur="USD", tier="published"):
        return {"section": sec, "currency": cur, "tier": tier,
                "close_date": "2026-12-01", "pct_return": ret,
                "status": "WON" if ret > 0 else "LOST"}
    calls = ([call("trade", 3.0)] * 6 + [call("trade", -4.0)] * 13
             + [call("invest", 5.0)] * 2 + [call("trade", 9.0, "INR")] * 30
             + [call("trade", 50.0, tier="near_miss")] * 5
             + [call("crypto", -9.0)] * 3)
    u = sc.us_by_section(calls, 20)
    eq(u["sections"]["trade"]["closed"], 19, "India and paper calls left out")
    true("crypto" not in u["sections"], "BTC is priced in USD, not a US call")
    close(u["sections"]["trade"]["avg_return_pct"], -1.79, 0.01)
    eq(u["sections"]["invest"]["hit_rate_pct"], 100.0)
    eq(u["recommendation"], None, "19 closed: too early to recommend")
    u = sc.us_by_section(calls + [call("trade", -4.0)], 20)
    true("invest and value" in u["recommendation"]
         and "20 closed US trade" in u["recommendation"]
         and "-1.90%" in u["recommendation"], u["recommendation"])
    pos = [call("trade", 2.0)] * 25
    eq(sc.us_by_section(pos, 20)["recommendation"], None)
    tg = load("send_telegram")
    lines = tg.fmt_us_sections({"us_by_section": u})
    true(any("trade: 20 closed" in x for x in lines), lines)
    true(any("invest and value" in x for x in lines))
    cs = _gate_costs()
    eq(cs.US_SECTIONS, {"trade", "invest", "value", "short"},
       "the default leaves every US section on")
    eq(cs.gate_of("MU (us section: trade is not in us.sections_allowed)"),
       "us_section")
    true("us_section" in cs.GATE_LABELS)


@test
def near_misses_are_logged_with_tier():
    """Finding (task 14): the ledger had zero near_miss rows because no run
    since the field was added produced one (code gates dropped nothing;
    the analyst's own rejections are not near-misses). Logging works for
    swing near-misses; value near-misses (no stop) were silently skipped
    and are now paper rows in value_tranches."""
    import tempfile
    t = load("tracker")
    with tempfile.TemporaryDirectory() as tmp:
        t.DB = os.path.join(tmp, "calls.db")
        conn = t.db()
        swing = {"ticker": "SW.NS", "failed_gate": "net_rr",
                 "failed_rule": "net R:R 1.1 < 1.2",
                 "idea": {"section": "trade", "ticker": "SW.NS",
                          "entry_zone": [100.0, 101.0], "stop_loss": 95.0,
                          "target_1": 110.0, "validity_days": 5}}
        val = {"ticker": "LUPIN.NS", "section": "value",
               "failed_gate": "value",
               "failed_rule": "fair value likely distorted (+125%)",
               "idea": {"section": "value", "ticker": "LUPIN.NS",
                        "stop_loss": None,
                        "value": {"price": 2016.0, "fair_mid": 4535.0}}}
        rep = {"date": "2026-12-11", "near_misses": [swing, val]}
        eq(t.log_near_misses(conn, rep, 25772.4), 2)
        r = conn.execute("SELECT tier, tracked FROM calls WHERE ticker="
                         "'SW.NS'").fetchone()
        eq(tuple(r), ("near_miss", 0), "a paper call, never in the book")
        v = conn.execute("SELECT setup, status, fill_price, planned_inr, "
                         "nifty_at_fill FROM value_tranches").fetchone()
        eq(tuple(v), ("near_miss", "FILLED", 2016.0, 0, 25772.4))
        eq(t.log_near_misses(conn, rep, None), 0, "never stacked")
        # a real value idea for the same name is still logged
        plan = [{"n": 1, "amount_inr": 5000, "level": 2016.0, "drop_pct": 0}]
        eq(t.log_value(conn, {"date": "2026-12-12", "ideas": [{
            "section": "value", "ticker": "LUPIN.NS",
            "value": {"tranches": plan, "price": 2016.0}}]}), 1)
    src = open(os.path.join(SCRIPTS, "tracker.py"), encoding="utf-8").read()
    true(src.count("COALESCE(setup,'value')='value'") >= 2,
         "paper rows stay out of the value book and the dedupe")



# =====================================================================
# Task 15: NSE MCP client, NSE context, corporate actions, chart analysis
# =====================================================================
FIX = os.path.join(ROOT, "tests", "fixtures", "nse_mcp")


def _nfx(name):
    import json
    with open(os.path.join(FIX, name + ".json")) as f:
        return json.load(f)


class _McpSession:
    """Fake MCP server: records every POST; replies per JSON-RPC method."""

    def __init__(self, tool_reply=None, status=200, sse=False, init_status=200):
        self.posts, self.tool_reply = [], tool_reply
        self.status, self.sse, self.init_status = status, sse, init_status

    def post(self, url, data=None, headers=None, timeout=None,
             allow_redirects=False):
        import json
        fetch = sys.modules["fetch"]
        m = json.loads(data)
        self.posts.append((m, dict(headers or {})))
        meth = m.get("method")
        if meth == "initialize":
            body = {"jsonrpc": "2.0", "id": m["id"], "result": {
                "protocolVersion": "2025-06-18", "capabilities": {}}}
            return fetch._Resp(self.init_status, json.dumps(body).encode(),
                               {"Content-Type": "application/json",
                                "Mcp-Session-Id": "sess-1"})
        if meth == "notifications/initialized":
            return fetch._Resp(202, b"", {})
        if self.status != 200:
            return fetch._Resp(self.status, b"", {})
        body = {"jsonrpc": "2.0", "id": m["id"], "result": self.tool_reply}
        if self.sse:
            sse = (b'event: message\ndata: {"jsonrpc":"2.0","method":'
                   b'"notifications/progress","params":{}}\n\n'
                   b"event: message\ndata: " + json.dumps(body).encode()
                   + b"\n\n")
            return fetch._Resp(200, sse, {"Content-Type": "text/event-stream"})
        return fetch._Resp(200, json.dumps(body).encode(),
                           {"Content-Type": "application/json"})


def _mcp(sess, max_calls=25, tools=None):
    import tempfile
    load("fetch")
    m = load("nse_mcp")
    cfg = {"scrape": {"user_agent": "MarketSentinel-test", "min_gap_s": 0,
                      "allowed_domains": [{"domain": "mcp.nseindia.in",
                                           "gap_s": 1, "why": "fixture"}]},
           "nse_mcp": {"enabled": True, "max_calls_per_run": max_calls,
                       "servers": {"bhavcopy":
                                   "https://mcp.nseindia.in/bhavcopy/cm/mcp"},
                       "tools": tools or {}}}
    t = [1000.0]
    return m, m.Client(cfg, session=sess, cache_root=tempfile.mkdtemp(
        prefix="mcp_"), today="2026-12-21", clock=lambda: t[0],
        sleep=lambda s: t.__setitem__(0, t[0] + s), log=lambda *a: None), cfg


@test
def mcp_initialize_keeps_session_id_and_sends_initialized():
    sess = _McpSession(tool_reply={"structuredContent": {"ok": 1}})
    m, c, _ = _mcp(sess)
    eq(c.call("bhavcopy", "get_market_breadth", {"date": "today"}), {"ok": 1})
    meths = [p[0].get("method") for p in sess.posts]
    eq(meths, ["initialize", "notifications/initialized", "tools/call"])
    init = sess.posts[0][0]
    eq(init["params"]["clientInfo"]["name"], "MarketSentinel")
    eq(init["params"]["protocolVersion"], "2025-06-18")
    true("id" not in sess.posts[1][0], "a notification has no id")
    for _, h in sess.posts[1:]:
        eq(h.get("Mcp-Session-Id"), "sess-1", "session id on every later call")
    true("text/event-stream" in sess.posts[0][1]["Accept"])


@test
def mcp_parses_json_and_sse_responses():
    m = load("nse_mcp")
    j = b'{"jsonrpc":"2.0","id":7,"result":{"a":1}}'
    eq(m.parse_body("application/json", j, 7)["result"], {"a": 1})
    eq(m.parse_body("application/json", j, 8), None, "other id ignored")
    sse = (b'data: {"jsonrpc":"2.0","method":"notifications/x"}\n\n'
           b'data: {"jsonrpc":"2.0","id":3,"result":{"b":2}}\n\n')
    eq(m.parse_body("text/event-stream", sse, 3)["result"], {"b": 2})
    # text content that is JSON is decoded; structuredContent wins
    eq(m.tool_result({"content": [{"type": "text", "text": '{"x": 5}'}]}),
       {"x": 5})
    eq(m.tool_result({"structuredContent": {"y": 1},
                      "content": [{"type": "text", "text": "{}"}]}), {"y": 1})
    sess = _McpSession(tool_reply={"content": [
        {"type": "text", "text": '{"z": 9}'}]}, sse=True)
    _, c, _ = _mcp(sess)
    eq(c.call("bhavcopy", "t", {}), {"z": 9})


@test
def mcp_tool_error_raises_and_403_stops_all_calls():
    sess = _McpSession(tool_reply={"isError": True, "content": [
        {"type": "text", "text": "bad symbol"}]})
    m, c, _ = _mcp(sess)
    try:
        c.call("bhavcopy", "t", {"a": 1})
        raise AssertionError("an isError result must raise")
    except m.McpError as e:
        true("bad symbol" in str(e))
    sess = _McpSession(status=403)
    m, c, _ = _mcp(sess)
    for args in ({"a": 1}, {"a": 2}):
        try:
            c.call("bhavcopy", "t", args)
            raise AssertionError("403 must stop")
        except m.McpStopped:
            pass
    n_tools = [p for p in sess.posts if p[0].get("method") == "tools/call"]
    eq(len(n_tools), 1, "after a 403 no further tools/call is made")


@test
def mcp_daily_cache_reused_and_call_cap_enforced():
    sess = _McpSession(tool_reply={"structuredContent": {"v": 1}})
    m, c, _ = _mcp(sess, max_calls=2)
    c.call("bhavcopy", "t", {"a": 1})
    c.call("bhavcopy", "t", {"a": 1})
    eq(c.calls, 1, "same args the same day: served from the cache")
    eq(c.cache_hits, 1)
    c.call("bhavcopy", "t", {"a": 2})
    try:
        c.call("bhavcopy", "t", {"a": 3})
        raise AssertionError("the cap must stop a third network call")
    except m.McpStopped:
        pass
    c.fresh = True
    try:
        c.call("bhavcopy", "t", {"a": 1})
        raise AssertionError("--fresh skips the cache but not the cap")
    except m.McpStopped:
        pass


@test
def nse_mcp_host_allowed_and_nseindia_website_still_blocked():
    f = load("fetch")
    from config_loader import load as lc
    cfg = lc()
    ok, _ = f.policy("https://mcp.nseindia.in/bhavcopy/cm/mcp", cfg)
    true(ok, "the MCP host is on the allowlist")
    for u in ("https://www.nseindia.com/api/fiidiiTradeReact",
              "https://nsearchives.nseindia.com/content/equities/bulk.csv",
              "https://www.nseindia.in/anything"):
        ok, _ = f.policy(u, cfg)
        true(not ok, f"{u} must stay blocked")


@test
def missing_tool_mapping_disables_feature_with_brief_note():
    sess = _McpSession(tool_reply={"structuredContent": {}})
    m, c, cfg = _mcp(sess, tools={})
    res, note = m.need(c, cfg, "breadth", {"date": "today"})
    eq(res, None)
    true("no tool mapped" in note and "breadth" in note, note)
    eq(sess.posts, [], "no mapping means no request at all")
    nc = load("nse_context")
    doc = {"sources": {}}
    out = nc.run(cfg, doc, {"TCS.NS": {"roles": ["holding"]}},
                 dt_date("2026-12-21"), lambda t: {}, client=c,
                 history_path=os.path.join(__import__("tempfile").mkdtemp(),
                                           "h.jsonl"))
    true(any("breadth" in n for n in out["notes"]), out["notes"])
    true("NSE: unavailable" in nc.brief_line(None, out["notes"][:1]))


@test
def bulk_quote_feeds_close_mismatches():
    nc, off = load("nse_context"), load("official")
    ex = nc.parse_quotes(_nfx("get_bulk_quote"))
    eq(ex["TCS"], 2513.7)
    out = off.close_mismatches(ex, {"TCS.NS": 2540.0, "INFY.NS": 1115.2},
                               0.5)
    eq([m["ticker"] for m in out], ["TCS.NS"], "only the >0.5% gap")
    eq(out[0]["exchange_close"], 2513.7)


def _call_db(tmp, pub="2025-08-01", status="TRIGGERED"):
    t = load("tracker")
    t.DB = os.path.join(tmp, "calls.db")
    conn = t.db()
    conn.execute(
        "INSERT INTO calls (pub_date, section, ticker, name, action, "
        "currency, entry_lo, entry_hi, stop_loss, target_1, target_2, "
        "status, entry_fill) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pub, "invest", "HDFCBANK.NS", "HDFC", "BUY", "INR", 1900.0, 1920.0,
         1800.0, 2100.0, 2200.0, status, 1910.0))
    conn.commit()
    return t, conn


@test
def split_ex_date_scales_open_call_once():
    import tempfile
    nc = load("nse_context")
    acts = {"HDFCBANK.NS": nc.parse_actions(_nfx("get_corporate_actions_split"))}
    with tempfile.TemporaryDirectory() as tmp:
        t, conn = _call_db(tmp)
        eq(t.apply_corporate_actions(conn, acts, "2025-08-25"), [],
           "before the ex-date nothing moves")
        log = t.apply_corporate_actions(conn, acts, "2025-08-27")
        eq(len(log), 1)
        r = conn.execute("SELECT entry_lo, entry_hi, stop_loss, target_1, "
                         "target_2, entry_fill FROM calls").fetchone()
        eq(tuple(r), (950.0, 960.0, 900.0, 1050.0, 1100.0, 955.0))
        eq(t.apply_corporate_actions(conn, acts, "2025-08-28"), [],
           "never scaled twice")
        eq(conn.execute("SELECT stop_loss FROM calls").fetchone()[0], 900.0)
        a = conn.execute("SELECT old_stop, factor FROM call_adjustments"
                         ).fetchone()
        eq(tuple(a), (1800.0, 0.5), "the original levels are kept")
    with tempfile.TemporaryDirectory() as tmp:     # published after the ex-date
        t, conn = _call_db(tmp, pub="2025-09-01")
        eq(t.apply_corporate_actions(conn, acts, "2025-09-02"), [])
        eq(conn.execute("SELECT stop_loss FROM calls").fetchone()[0], 1800.0)


@test
def dividend_not_scaled_but_flagged():
    import tempfile
    nc = load("nse_context")
    acts = nc.parse_actions(_nfx("get_corporate_actions"))
    divs = [a for a in acts if a["type"] == "DIVIDEND"]
    eq(divs[-1]["amount"], 26.0)
    div_only = [{**divs[-1], "ex_date": "2026-12-30"}]
    fl = nc.action_flags(div_only, 1115.0, "2026-12-21")
    true(len(fl) == 1 and "dividend" in fl[0], fl)
    eq(nc.action_flags(div_only, 5000.0, "2026-12-21"), [],
       "0.5% of price is below the 1% line")
    with tempfile.TemporaryDirectory() as tmp:
        t, conn = _call_db(tmp, pub="2026-12-01")
        t.apply_corporate_actions(conn, {"HDFCBANK.NS": div_only},
                                  "2026-12-31")
        eq(conn.execute("SELECT stop_loss FROM calls").fetchone()[0], 1800.0,
           "a dividend never rescales a call")


@test
def history_check_ignores_old_dividend_adjusted_days():
    """Found on the first live run: bars three months back differ from
    NSE's raw close by the dividends Yahoo adjusts for. Only the newest
    sessions are compared."""
    nc = load("nse_context")
    rows = [{"date": f"2026-12-{d:02d}", "close": 100.0} for d in range(1, 11)]
    ours = {r["date"]: 99.2 for r in rows}          # 0.8% adjusted gap
    bad = nc.history_check(rows, ours, 0.5)
    eq(len(bad), 5, "only the newest five sessions are checked")
    eq(nc.history_check(rows, {r["date"]: 100.1 for r in rows}, 0.5), [])
    eq(nc.history_check(rows[:5], {"2026-12-01": 100.0}, 0.5), [])


@test
def breadth_percentile_waits_for_60_days():
    nc = load("nse_context")
    br = {"date": "2026-12-21", "advances": 1100, "declines": 2500,
          "ad_ratio": 0.44}
    va = {"pe": {"current": 20.8}, "pb": {"current": 3.1}}

    def hist(n):
        return [{"date": f"d{i:03d}", "advances": 1000 + i, "declines": 1500,
                 "ad_ratio": 0.5 + i / 1000, "pe": 20 + i / 100}
                for i in range(n)]
    b59 = nc.nse_block(br, None, va, hist(59))
    eq((b59["pe_percentile"], b59["ad_percentile"]), (None, None))
    true("pct n/a, 59/60 d" in nc.brief_line(b59), nc.brief_line(b59))
    b60 = nc.nse_block(br, None, va, hist(60))
    true(b60["pe_percentile"] is not None, "60 days is enough")
    import tempfile
    p = os.path.join(tempfile.mkdtemp(), "h.jsonl")
    nc.append_history(p, {"date": "2026-12-21", "ad_ratio": 1})
    rows = nc.append_history(p, {"date": "2026-12-21", "ad_ratio": 2})
    eq(len(rows), 1, "a re-run replaces the day, never invents history")


@test
def breadth_shadow_never_changes_live_regime():
    import json, tempfile
    nc = load("nse_context")
    rows = lambda shares: [{"advances": int(s * 1000),  # noqa: E731
                            "declines": int((1 - s) * 1000)} for s in shares]
    eq(nc.breadth_regime(rows([0.3] * 10 + [0.7] * 10)), "thrust")
    eq(nc.breadth_regime(rows([0.6] * 12)), "firm")
    eq(nc.breadth_regime(rows([0.4] * 12)), "weak")
    eq(nc.breadth_regime(rows([0.5] * 12)), "neutral")
    eq(nc.breadth_regime(rows([0.5] * 5)), "n/a")
    with tempfile.TemporaryDirectory() as d:
        ctx = {"regimes": {"india": {"state": "BEARISH"}},
               "regime_mechanical": {"india": "BEARISH"}}
        with open(os.path.join(d, "market_context.json"), "w") as f:
            json.dump(ctx, f)
        nc.merge_into_context({"breadth_regime_shadow": "thrust"}, [], d)
        got = json.load(open(os.path.join(d, "market_context.json")))
        eq(got["regimes"], ctx["regimes"])
        eq(got["regime_mechanical"], ctx["regime_mechanical"])
        eq(got["nse"]["breadth_regime_shadow"], "thrust")
    for fn in ("costs.py", "plan.py", "pregate.py", "screener.py"):
        src = open(os.path.join(SCRIPTS, fn), encoding="utf-8").read()
        true("breadth_regime_shadow" not in src.replace(
            '"breadth_regime_shadow": _breadth_shadow(mkt)', "").replace(
            '(json.load(f).get("nse") or {}).get(\n                "breadth_regime_shadow")', ""),
            f"{fn} must not read the shadow regime")


def _series(n, fn):
    c = [fn(i) for i in range(n)]
    return {"close": c, "high": [x + 1 for x in c], "low": [x - 1 for x in c],
            "volume": [1000.0] * n}


@test
def chart_atr_trend_levels_from_fixture():
    ch = load("chart")
    flat = _series(30, lambda i: 100.0)
    close(ch.atr14(flat["high"], flat["low"], flat["close"]), 2.0, 1e-9)
    up = _series(260, lambda i: 100 + i * 0.5)
    eq(ch.trend(up["close"]), "up")
    eq(ch.trend(up["close"][::-1]), "down")
    eq(ch.trend([100.0] * 260), "sideways")
    # two swing highs at 110 (3 touches with a third at 110.2) and one at 120
    c = [100.0] * 60
    for i, v in ((10, 110), (30, 110.2), (50, 110.1)):
        c[i] = v
    hi = list(c)
    lo = [x - 1 for x in c]
    hs, _ = ch.swing_pivots(hi, lo, 5)
    eq([i for i, _ in hs], [10, 30, 50])
    lv = ch.cluster_levels([p for _, p in hs], 1.0, 0.5)
    eq([l["touches"] for l in lv], [3])
    close(lv[0]["price"], 110.1, 0.01)
    eq(ch.cluster_levels([100, 120], 1.0, 0.5)[1]["touches"], 1)
    sup, res = ch.levels_around(105.0, [dict(l) for l in lv] + [
        {"price": 100.0, "touches": 2}], 1.0)
    eq(sup[0]["price"], 100.0)
    eq(res[0]["touches"], 3)
    close(ch.room_to_resistance(105.0, res, 1.0), 5.1, 0.01)


@test
def chart_breakout_squeeze_divergence_from_fixture():
    ch = load("chart")
    close_ = [100.0] * 60 + [105.0]
    vol = [1000.0] * 60
    true(ch.breakout(close_, vol + [3000.0]), "new high on 3x volume")
    true(not ch.breakout(close_, vol + [1000.0]), "no volume, no breakout")
    true(not ch.breakout([100.0] * 60 + [99.0], vol + [3000.0]))
    import math
    wide = [100 + 10 * math.sin(i / 3) for i in range(220)]
    true(ch.squeeze(wide + [100.0] * 40), "quiet after a loud year")
    true(not ch.squeeze(wide), "not squeezed while still loud")
    # higher price high on a weaker RSI: sharp first rally, slow second
    c = [100.0] * 15
    c += [100 + 4 * k for k in range(1, 7)]          # sharp to 124
    c += [124 - 3 * k for k in range(1, 6)]          # pullback to 109
    c += [109 + 1.6 * k for k in range(1, 11)]       # slow to 125
    c += [125 - 2 * k for k in range(1, 8)]
    hi, lo = list(c), list(c)
    eq(ch.divergence(hi, lo, c, 3), "bearish")
    eq(ch.divergence(hi, lo, [x * -1 + 300 for x in c], 3) in
       ("bullish", None), True)
    r = ch.rsi14([100 + i for i in range(40)])
    true(r[-1] == 100.0, "only gains means RSI 100")
    eq(ch.volume_balance([1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2,
                          1, 2, 1, 2, 1], [10] * 21), 1.0)


@test
def chart_setup_label_order():
    ch = load("chart")
    sup = [{"price": 100.0, "touches": 3}]
    f = ch.setup_label
    eq(f("down", 3.0, True, 100.5, sup, 1.0), "downtrend")
    eq(f("up", 3.0, True, 100.5, sup, 1.0), "extended")
    eq(f("up", 1.0, True, 100.5, sup, 1.0), "breakout")
    eq(f("up", 1.0, False, 100.5, sup, 1.0), "pullback")
    eq(f("up", 1.0, False, 105.0, sup, 1.0), "none", "too far above support")
    eq(f("sideways", 0.0, False, 105.0, sup, 1.0), "range")
    eq(f("up", 1.0, False, 100.5, [{"price": 100.0, "touches": 1}], 1.0),
       "none", "one touch is not support")


@test
def target_beyond_3_touch_level_is_blocked_in_shadow_only():
    import tempfile
    ch = load("chart")
    lv = [{"price": 110.0, "touches": 3}, {"price": 104.0, "touches": 2}]
    eq(ch.target_vs_resistance(100, 115, lv), "blocked")
    eq(ch.target_vs_resistance(100, 108, lv), "clear")
    eq(ch.target_vs_resistance(100, 105, [lv[1]]), "clear", "2 touches only")
    eq(ch.target_vs_resistance(None, 115, lv), None, "no plan, no verdict")
    doc = {"setup": "pullback", "trend": "down", "extension_atr": 3.0,
           "all_levels": lv}
    sh = ch.shadow_checks(doc, 99, 101, 115)
    eq(sh["checks"], {"target_blocked": True, "extended_entry": True,
                      "against_trend": True})
    eq(sh["would_block"], 1)
    with tempfile.TemporaryDirectory() as tmp:
        t, conn = _call_db(tmp, pub="2026-12-21", status="PENDING")
        conn.execute("UPDATE calls SET ticker='AAA.NS', entry_lo=99, "
                     "entry_hi=101, target_1=115, stop_loss=95")
        conn.commit()
        n = t.log_chart_shadow(conn, "2026-12-21",
                               {"charts": {"AAA.NS": doc}})
        eq(n, 1)
        r = conn.execute("SELECT status, stop_loss, target_1, chart_setup "
                         "FROM calls").fetchone()
        eq(tuple(r), ("PENDING", 95.0, 115.0, "pullback"),
           "the call itself is untouched")
        eq(conn.execute("SELECT would_block FROM chart_shadow").fetchone()[0], 1)
        eq(t.log_chart_shadow(conn, "2026-12-21", {"charts": {"AAA.NS": doc}}),
           0, "recorded once")
    for fn in ("costs.py", "plan.py", "pregate.py", "screener.py", "risk.py"):
        src = open(os.path.join(SCRIPTS, fn), encoding="utf-8").read()
        true("import chart" not in src and "would_block" not in src,
             f"{fn}: no gate may read a chart shadow check")


@test
def chart_short_history_is_insufficient_not_guessed():
    ch = load("chart")
    out = ch.analyse(_series(150, lambda i: 100 + i), None)
    eq(out["setup"], "insufficient history")
    true("trend" not in out and "support" not in out, "nothing is guessed")
    eq(ch.line("X", out), "CHART X: insufficient history")
    eq(ch.shadow_checks(out, 1, 2, 3), {})
    full = ch.analyse(_series(260, lambda i: 100 + i * 0.5 + (i % 7)), None)
    true(full["setup"] != "insufficient history")
    true(ch.line("X.NS", full).startswith("CHART X.NS: up"), ch.line("X.NS", full))


@test
def chart_image_skipped_without_matplotlib():
    ch, term = load("chart"), load("terminal")
    orig = term._matplotlib
    term._matplotlib = lambda: None
    try:
        eq(ch.render_plan_chart("TCS.NS", None, 1, 2, 0.5, 3), None)
    finally:
        term._matplotlib = orig
    eq(ch.send_images("/nonexistent/report.json"), 0,
       "a missing report never raises")


@test
def scmp_not_added_because_terms_forbid_automated_access():
    """Task 15 Part C was stopped at Step 0: SCMP's terms (3.2.1) prohibit
    any automated system accessing its content for any purpose, and RAG/AI
    use. No SCMP feed may sit in the world-news list until that changes."""
    from config_loader import load as lc
    import json
    cfg = lc()
    txt = json.dumps(cfg.get("news_feeds_world") or {}).lower()
    true("scmp.com" not in txt, "no SCMP feed in news_feeds_world")
    ok, _ = load("fetch").policy("https://www.scmp.com/rss/5/feed", cfg)
    true(not ok, "scmp.com is not on scrape.allowed_domains")


@test
def fii_dii_stays_unavailable_because_nse_mcp_has_no_such_tool():
    """Checked Dec 2026: neither NSE MCP server lists a FII/DII tool, so
    there is no mapping and flows stay unavailable with their reason."""
    from config_loader import load as lc
    tools = (lc().get("nse_mcp") or {}).get("tools") or {}
    true("fii_dii" not in tools, "do not map a tool that does not exist")
    for need in ("breadth", "bulk_quote", "corporate_actions",
                 "index_valuation", "stock_history"):
        true(need in tools, f"{need} is mapped")


@advisory
def nse_mcp_live_tools_list():
    if os.environ.get("MS_LIVE") != "1":
        return
    m = load("nse_mcp")
    c = m.Client()
    names = {t["name"] for s in c.servers for t in c.list_tools(s)}
    from config_loader import load as lc
    for need, spec in ((lc().get("nse_mcp") or {}).get("tools") or {}).items():
        true(spec["tool"] in names, f"{need}: {spec['tool']} missing at NSE")



# =====================================================================
#  Sentinel Desk (task 17): the local GUI API. Every test works on a
#  throwaway root and blocks the price source and sockets.
# =====================================================================
import contextlib as _ctx


@_ctx.contextmanager
def _offline():
    """Any attempt to reach a price source or a socket fails the test."""
    import socket
    import prices
    saved = (prices.yf_downloader, socket.socket.connect)
    tried = []

    def no(*a, **k):
        tried.append(a)
        raise OSError("network attempted in an offline test")
    prices.yf_downloader, socket.socket.connect = no, no
    try:
        yield tried
    finally:
        prices.yf_downloader, socket.socket.connect = saved


def _gui_root(role: str = "writer", ledger: bool = True) -> tuple:
    """(gui_api, root): a fixture project folder with a small ledger."""
    import json as _j
    import shutil
    import tempfile
    a = load("gui_api")
    root = tempfile.mkdtemp(dir=_TMP)
    for f in ("config.yaml", "config.local.example.yaml"):
        shutil.copy(os.path.join(ROOT, f), os.path.join(root, f))
    for d in ("out", "data", "gui"):
        os.makedirs(os.path.join(root, d))
    open(os.path.join(root, "data", "device_role"), "w").write(role + "\n")
    open(os.path.join(root, "gui", "index.html"), "w").write(
        "<!DOCTYPE html><html><head></head><body>x</body></html>")

    def put(rel, doc):
        with open(os.path.join(root, rel), "w") as f:
            _j.dump(doc, f)
    put("out/report.json", {"date": "2026-12-24", "ideas": [
        {"ticker": "AAA.NS", "setup": "value"}], "near_misses": []})
    put("out/report_us.json", {"date": "2026-12-24", "ideas": []})
    if ledger:
        pf = a.module(root, "portfolio", "rw")
        with _offline():
            pf.handle("/deposit 50000")
            pf.handle("/buy RELIANCE 10 1400 invest 2026-01-05")
            pf.handle("/buy TCS 2 3000 2026-02-05")
    return a, root


def _rows(root: str, table: str) -> list:
    import sqlite3
    c = sqlite3.connect(os.path.join(root, "data", "portfolio.db"))
    try:
        return c.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
    finally:
        c.close()


def _api_error(fn) -> object:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        true(hasattr(e, "status"), f"expected an ApiError, got {e!r}")
        return e
    raise AssertionError("expected an ApiError, none raised")


def _http(root: str, method: str, path: str, headers: dict | None = None,
          body: bytes = b"", token: str = "tkn", drop: tuple = ()) -> tuple:
    """Drive gui_server's handler through a fake socket: no port, no thread.
    Returns (status, headers, body)."""
    import io
    import types
    g = load("gui_server")
    h = {"Host": "127.0.0.1:8765", "X-Sentinel-Token": "tkn"}
    if body:
        h["Content-Length"] = str(len(body))
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    for k in drop:
        h.pop(k, None)
    raw = (f"{method} {path} HTTP/1.1\r\n"
           + "".join(f"{k}: {v}\r\n" for k, v in h.items())
           + "Connection: close\r\n\r\n").encode() + body
    sent = bytearray()

    class Sock:
        def makefile(self, *a, **k):
            return io.BytesIO(raw)

        def sendall(self, b):
            sent.extend(b)

        def settimeout(self, t):
            pass
    server = types.SimpleNamespace(
        root=root, token=token, allowed_hosts=lambda: {
            "127.0.0.1:8765", "localhost:8765", "[::1]:8765"})
    with _ctx.redirect_stderr(io.StringIO()):
        g.Handler(Sock(), ("127.0.0.1", 0), server)
    head, _, out = bytes(sent).partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    return (int(lines[0].split()[1]),
            dict(ln.split(": ", 1) for ln in lines[1:]), out)


@test
def gui_refuses_non_loopback_host():
    g = load("gui_server")
    _a, root = _gui_root(ledger=False)
    for host in ("0.0.0.0", "192.168.1.5", "::", ""):
        raises(lambda h=host: g.Server(h, 0, root, "t"),
               f"must refuse to bind {host!r}")
    with open(os.path.join(root, "config.yaml")) as f:
        text = f.read()
    with open(os.path.join(root, "config.yaml"), "w") as f:
        f.write(text.replace('host: "127.0.0.1"', 'host: "0.0.0.0"'))
    import io
    with _ctx.redirect_stderr(io.StringIO()):
        eq(g.serve(root), 2, "serve exits with an error")
    true(not os.path.exists(os.path.join(root, "out", "gui_token")),
         "a refused start writes no token")


@test
def gui_rejects_foreign_host_header():
    _a, root = _gui_root(ledger=False)
    for host in ("evil.example", "127.0.0.1", "127.0.0.1:9999", ""):
        for path in ("/", "/api/status"):
            eq(_http(root, "GET", path, {"Host": host})[0], 421,
               f"{host!r} {path}")
    for host in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
        eq(_http(root, "GET", "/", {"Host": host})[0], 200, host)


@test
def gui_requires_token_and_denies_preflight():
    _a, root = _gui_root(ledger=False)
    eq(_http(root, "GET", "/api/status", drop=("X-Sentinel-Token",))[0], 401)
    eq(_http(root, "GET", "/api/status", {"X-Sentinel-Token": "no"})[0], 401)
    eq(_http(root, "GET", "/api/nothing", drop=("X-Sentinel-Token",))[0], 401,
       "an unknown route tells a stranger nothing")
    st, head, body = _http(root, "GET", "/api/status")
    eq(st, 200)
    eq(head.get("Cache-Control"), "no-store")
    eq(head.get("X-Content-Type-Options"), "nosniff")
    true(b"tkn" not in body, "the token is never returned by the API")
    for path in ("/api/status", "/api/command", "/"):
        st, head, _ = _http(root, "OPTIONS", path, {
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "POST"})
        eq(st, 403, path)
        true(not any(k.lower().startswith("access-control") for k in head),
             "no CORS headers, ever")
    st, head, body = _http(root, "GET", "/portfolio")     # SPA fallback
    eq(st, 200)
    true(b'name="sentinel-token" content="tkn"' in body)
    true("frame-ancestors 'none'" in head.get("Content-Security-Policy", ""))
    for bad in ("/..%2fconfig.yaml", "/../config.yaml", "/x.js"):
        eq(_http(root, "GET", bad)[0], 404, bad)


@test
def gui_write_needs_json_post():
    _a, root = _gui_root()
    before = _rows(root, "txns")
    cmd = b'{"text": "/buy RELIANCE 1 1400"}'
    eq(_http(root, "GET", "/api/command")[0], 405)
    eq(_http(root, "PUT", "/api/command", body=cmd)[0], 405)
    for ctype in ("text/plain", "application/x-www-form-urlencoded"):
        eq(_http(root, "POST", "/api/command", {"Content-Type": ctype},
                 cmd)[0], 415, ctype)
    eq(_http(root, "POST", "/api/command",
             {"Content-Length": str(64 * 1024 + 1)}, b"{}")[0], 413)
    eq(_http(root, "POST", "/api/command", body=b"[1]")[0], 400)
    eq(_rows(root, "txns"), before, "none of those wrote anything")
    with _offline():
        st, _h, out = _http(root, "POST", "/api/command", body=cmd)
    eq(st, 200, out)
    eq(len(_rows(root, "txns")), len(before) + 1)


@test
def gui_log_name_traversal_is_404():
    a, root = _gui_root(ledger=False)
    out = os.path.join(root, "out")
    secret = os.path.join(root, "secret.log")
    open(secret, "w").write("TOP SECRET\n")
    open(os.path.join(out, "run_2026-12-24.log"), "w").write("a\nb\nc\n")
    os.symlink(secret, os.path.join(out, "run_evil.log"))
    os.symlink(secret, os.path.join(out, "chart_evil.png"))
    for name in ("..", "../secret.log", secret, "run_../../secret.log",
                 "run_evil.log", "gui_token", "report.json"):
        eq(_api_error(lambda n=name: a.log(root, n)).status, 404, name)
    for name in ("chart_evil.png", "../data/portfolio.db", "report.json"):
        eq(_api_error(lambda n=name: a.image_path(root, n)).status, 404, name)
    true("run_evil.log" not in [r["name"] for r in a.logs(root)["data"]["logs"]])
    eq(a.log(root, "run_2026-12-24.log", 2)["data"]["lines"], ["b", "c"])
    st, _h, body = _http(root, "GET", "/api/logs/..%2Fsecret.log")
    eq(st, 404)
    true(b"SECRET" not in body)
    eq(_api_error(lambda: a.report(root, "india", "../..")).status, 400)


@test
def gui_command_whitelist_rejects_unknown():
    a, root = _gui_root()
    before = _rows(root, "txns")
    for text in ("/shutdown", "/bash -c ls", "buy RELIANCE 1 1400", "", "/",
                 "/holdings\n/undo", "/buy " + "A" * 500, None, 7):
        a._HITS.clear()
        eq(_api_error(lambda t=text: a.command(root, t)).status, 400,
           repr(text))
    eq(_rows(root, "txns"), before)
    a._HITS.clear()
    with _offline():
        true("Commands" in a.command(root, "/help")["html"])
        true("IPO" in a.command(root, "/ipo")["html"])
        for _ in range(8):
            a.command(root, "/help")
        eq(_api_error(lambda: a.command(root, "/help")).status, 429,
           "ten commands a minute")


@test
def gui_reader_device_refuses_every_write_and_writer_jobs():
    a, root = _gui_root()
    open(os.path.join(root, "data", "device_role"), "w").write("reader\n")
    before = (_rows(root, "txns"), _rows(root, "cash_txns"))
    msg = a.reader_message(root)
    writes = [lambda: a.command(root, "/buy RELIANCE 1 1400"),
              lambda: a.command(root, "/undo"),
              lambda: a.command(root, "/ipo applied X 100"),
              lambda: a.command(root, "/delete T1 confirm"),
              lambda: a.ledger_void(root, "T1", True),
              lambda: a.ledger_void(root, "T1", False),
              lambda: a.ledger_restore(root, "T1"),
              lambda: a.ledger_undo(root)]
    writes += [lambda j=j: a.start_job(root, j, "spend-pro-usage", "X",
                                       popen=_no_popen)
               for j, spec in a.JOBS.items() if not spec.get("reader")]
    for fn in writes:
        a._HITS.clear()
        e = _api_error(fn)
        eq((e.status, e.message, e.extra.get("role")), (403, msg, "reader"))
    eq((_rows(root, "txns"), _rows(root, "cash_txns")), before)
    with _offline():
        true("Commands" in a.command(root, "/help")["html"])
    allowed = {k for k, v in a.JOBS.items() if v.get("reader")}
    true({"tests", "doctor", "docs_check", "state_status"} <= allowed)
    true(not allowed & {"run_india", "run_us", "run_weekly", "resend",
                        "ipo_docs", "ipo_why_fetch", "self_update_dry"})
    for j in allowed:
        true(a.JOBS[j].get("confirm") is None, j)


def _no_popen(*_a, **_k):
    raise AssertionError("a refused job must never start a process")


class _FakeProc:
    def __init__(self, argv, **kw):
        self.argv, self.kw, self.pid = argv, kw, os.getpid()

    def wait(self, timeout=None):
        return 0


@test
def gui_config_edit_only_example_keys_and_type_checked():
    a, root = _gui_root(ledger=False)
    local = os.path.join(root, "config.local.yaml")
    for key, value in (("model", "x"), ("gui.host", "0.0.0.0"),
                       ("costs.tax.crypto_pct", 1), ("costs", {}),
                       ("nope", 1), (None, 1)):
        eq(_api_error(lambda k=key, v=value: a.config_set(root, k, v)).status,
           400, f"{key} is not editable")
    for value in ("abc", "", "nan", "inf", True, None, [1]):
        eq(_api_error(lambda v=value: a.config_set(
            root, "capital.reserve_pct", v)).status, 400, repr(value))
    eq(_api_error(lambda: a.config_set(
        root, "intl.broker.fractional_shares", "yes")).status, 400)
    true(not os.path.exists(local), "a refused edit writes nothing")
    open(local, "w").write("# mine\ncapital:\n  investable_inr: 5\n")
    r = a.config_set(root, "capital.reserve_pct", "10")
    true("+  reserve_pct: 10" in r["diff"], r["diff"])
    true("comments" in r["note"])
    true("# mine" in open(local + ".bak").read(), "the old file is kept")
    from config_loader import load as lc
    got = lc(root, local=True)["capital"]
    eq((got["investable_inr"], got["reserve_pct"]), (5, 10))
    keys = {k["key"]: k for k in a.config(root)["data"]["keys"]}
    eq((keys["capital.reserve_pct"]["source"],
        keys["capital.reserve_pct"]["editable"]), ("local", True))
    eq((keys["model"]["source"], keys["model"]["editable"]),
       ("default", False))


@test
def gui_config_redacts_secrets():
    a, root = _gui_root(ledger=False)
    open(os.path.join(root, "config.local.yaml"), "w").write(
        "telegram:\n  bot_token: SEKRET1\n  chat_id: SEKRET2\n"
        "x_passphrase: SEKRET3\nfeeds:\n  - name: a\n    api_key: SEKRET4\n"
        "nested:\n  client_secret:\n    value: SEKRET5\n")
    import json as _j
    text = _j.dumps(a.config(root))
    true("SEKRET" not in text, "a secret-looking key leaked")
    true("[redacted]" in text)


@test
def gui_missing_file_is_null_with_fix_command():
    a, root = _gui_root(ledger=False)
    for fn, needle in ((a.risk, "scripts/risk.py analyse"),
                       (a.scorecard, "run_weekly.sh"),
                       (a.charts, "scripts/chart.py run"),
                       (a.calls, "run_daily.sh"),
                       (a.portfolio, "/buy"),
                       (a.tax, "/buy"),
                       (a.intl, "scripts/intl.py analyse")):
        with _offline():
            d = fn(root)
        eq((d["ok"], d["data"]), (True, None), needle)
        true("not written yet" in d["reason"] and needle in d["reason"],
             d["reason"])
    true(not os.path.exists(os.path.join(root, "data", "portfolio.db")),
         "a read must not create a ledger")


@test
def gui_ledger_rows_match_list_ids():
    import re as _re
    a, root = _gui_root()
    a.module(root, "ipo", "rw").record_application("TESTCO", 14000)
    with _offline():
        a.ledger_void(root, "T2", True)
    pf = a.module(root, "portfolio", "rw")
    for kind, arg, voided in (("all", "50", False), ("trades", "trades", False),
                              ("cash", "cash", False), ("ipo", "ipo", False),
                              ("all", "voided", True)):
        want = _re.findall(r"<code>([TCI]\d+)</code>", pf.list_entries(arg))
        n = 50 if arg in ("50",) else 10
        got = [r["id"] for r in a.ledger(root, kind, voided, n)[
            "data"]["entries"]]
        eq(got, want, arg)
        true(got, f"{arg}: the fixture must have rows")
    rows = {r["id"]: r for r in a.ledger(root)["data"]["entries"]}
    eq((rows["T1"]["ticker"], rows["T1"]["value"], rows["T1"]["linked_id"]),
       ("RELIANCE.NS", 14000.0, "C2"))
    eq(rows["C2"]["linked_id"], "T1")
    eq(rows["I1"]["name"], "TESTCO")
    true("T2" not in rows)


_TAXBOOK_GOLDEN = """\
================================================================
TAX BOOK \u2014 FY 2026-27   (2 sale(s) recorded)
================================================================
  indian equity st         Rs    -1,000.00
  indian equity lt         Rs   190,000.00
----------------------------------------------------------------
Estimated tax              Rs     8,320.00
  indian equity lt         Rs    64,000.00 @ 13.0% = Rs 8,320.00
Sec 112A allowance used    Rs   125,000.00 of Rs 125,000
Allowance still available  Rs         0.00
----------------------------------------------------------------
Wallet: INR 5,000.00
================================================================
"""


@test
def gui_taxbook_cli_output_unchanged_after_refactor():
    """The golden text is what plan.py printed BEFORE taxbook_data existed."""
    import io
    p, conn = _temp_db(_TMP)
    conn.execute("ALTER TABLE txns ADD COLUMN voided_at TEXT")
    for date, ticker, qty, price in (("2024-01-10", "AAA.NS", 100, 100.0),
                                     ("2026-04-10", "BBB.NS", 50, 200.0)):
        _buy(conn, date, ticker, qty, price)
    for date, ticker, qty, price in (("2026-06-01", "AAA.NS", 100, 2000.0),
                                     ("2026-07-01", "BBB.NS", 20, 150.0)):
        conn.execute(
            "INSERT INTO txns (txn_date,ticker,side,qty,price,purpose,"
            "currency,note,created) VALUES (?,?,'SELL',?,?,'invest','INR',"
            "'',?)", (date, ticker, qty, price, date))
    conn.commit()
    p.record_cash(5000, "INR", "DEPOSIT", date="2026-04-01")
    out = io.StringIO()
    with _ctx.redirect_stdout(out):
        p.show_taxbook("2026-27")
    eq(out.getvalue(), _TAXBOOK_GOLDEN)
    d = p.taxbook_data("2026-27")
    eq((d["sales"], d["tax"]["total_tax"], d["tax"]["allowance_left"]),
       (2, 8320.0, 0.0))


@test
def gui_plan_buy_matches_cli_numbers():
    a, root = _gui_root()
    with _offline():
        got = a.plan(root, "buy", {"ticker": "RELIANCE", "amount": 14000,
                                   "price": 1400})["plan"]
        by_qty = a.plan(root, "buy", {"ticker": "RELIANCE", "qty": "10",
                                      "price": "1400"})["plan"]
        sell = a.plan(root, "sell", {"ticker": "RELIANCE", "qty": 4,
                                     "price": 1500})["plan"]
        cli = a.module(root, "plan", "rw")
        eq(got, cli.plan_buy("RELIANCE.NS", 14000.0, 1400.0, "INR"))
        eq(sell, cli.plan_sell("RELIANCE.NS", 4.0, 1500.0, "INR"))
    close(by_qty["quantity"], 10, 0.01, "quantity asked for is planned")
    close(by_qty["actually_invested_inr"], 14000, 1.0)
    for body in ({"ticker": "RELIANCE"}, {"ticker": "a;rm", "qty": 1},
                 {"ticker": "RELIANCE", "qty": -1, "price": 1},
                 {"ticker": "RELIANCE", "qty": 1, "price": "nan"}):
        eq(_api_error(lambda b=body: a.plan(root, "buy", b)).status, 400, body)


@test
def gui_void_preview_then_confirm():
    a, root = _gui_root()
    before = (_rows(root, "txns"), _rows(root, "cash_txns"))
    r = a.ledger_void(root, "T2", False)
    true("Delete T2?" in r["html"] and r["confirmed"] is False, r["html"])
    eq((_rows(root, "txns"), _rows(root, "cash_txns")), before,
       "a preview changes nothing")
    with _offline():
        true("Voided" in a.ledger_void(root, "T2", True)["html"])
        eq([x["id"] for x in a.ledger(root, "trades", True)[
            "data"]["entries"]], ["T2"])
        true("Restored" in a.ledger_restore(root, "T2")["html"])
        true("Undid" in a.ledger_undo(root)["html"])
    eq(_api_error(lambda: a.ledger_void(root, "T1; drop", True)).status, 400)
    eq(_api_error(lambda: a.ledger_void(root, "T1", "false")).status, 400,
       "the string 'false' must not confirm a delete")


@test
def gui_job_argv_is_fixed_and_name_validated():
    a, root = _gui_root(ledger=False)
    for spec in a.JOBS.values():
        true(spec["argv"][0] in ("python3", "bash"))
    for job_name in (None, "rm", "tests; ls", ["tests"]):
        eq(_api_error(lambda j=job_name: a.start_job(
            root, j, popen=_no_popen)).status, 400)
    for bad in (None, "", "-rf", "--fetch", "a;b", "$(id)", "../x", "a|b",
                "x" * 41):
        eq(_api_error(lambda b=bad: a.start_job(
            root, "ipo_why_fetch", arg=b, popen=_no_popen)).status, 400,
           repr(bad))
    started = []

    def popen(argv, **kw):
        started.append((argv, kw))
        return _FakeProc(argv, **kw)
    a.start_job(root, "ipo_why_fetch", arg="Acme & Sons Ltd.", popen=popen)
    a.start_job(root, "tests", arg="--evil", popen=popen)
    eq(started[0][0], ["python3", "scripts/ipo_doc.py", "diagnose",
                       "Acme & Sons Ltd.", "--fetch"])
    eq(started[1][0], ["python3", "tests/run_tests.py"],
       "extra input never reaches a fixed argv")
    for _argv, kw in started:
        true(not kw.get("shell"), "no shell")
        eq(kw["cwd"], root)


@test
def gui_run_job_refused_while_run_lock_alive():
    a, root = _gui_root(ledger=False)
    lock = os.path.join(root, "data", ".run.lock")
    open(lock, "w").write(f"{os.getpid()}\n")
    for j in ("run_india", "run_us", "run_weekly"):
        eq(_api_error(lambda n=j: a.start_job(
            root, n, "spend-pro-usage", popen=_no_popen)).status, 409, j)
    open(lock, "w").write("999999999\n")            # stale lock
    eq(a.start_job(root, "run_india", "spend-pro-usage",
                   popen=_FakeProc)["job"]["job"], "run_india")


@test
def gui_jobs_need_confirm_phrase():
    a, root = _gui_root(ledger=False)
    for j, phrase in (("run_india", "spend-pro-usage"),
                      ("run_us", "spend-pro-usage"),
                      ("run_weekly", "spend-pro-usage"),
                      ("resend", "send-telegram")):
        eq(a.JOBS[j]["confirm"], phrase)
        for given in (None, "", "yes", phrase.upper()):
            eq(_api_error(lambda n=j, g=given: a.start_job(
                root, n, g, popen=_no_popen)).status, 400, f"{j} {given!r}")


@test
def archive_keeps_n_days_and_never_fails_run():
    import datetime as _d
    import io
    m = load("archive_reports")
    _a, root = _gui_root(ledger=False)
    today = _d.date.today()
    base = os.path.join(root, "out", "archive")
    for back in (1, 4, 5, 9):
        os.makedirs(os.path.join(base, (today - _d.timedelta(back)).isoformat()))
    stale = os.path.join(root, "out", "week_ahead.json")
    open(stale, "w").write("{}")
    os.utime(stale, (0, 0))
    r = m.archive(root, today, days=5)
    eq(sorted(r["copied"]), ["report.json", "report_us.json"],
       "only today's files are filed under today")
    eq(sorted(os.listdir(base)), sorted(
        (today - _d.timedelta(b)).isoformat() for b in (0, 1, 4)))
    saved = m.archive
    m.archive = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
    try:
        with _ctx.redirect_stdout(io.StringIO()):
            eq(m.main(), 0, "a failed snapshot never fails a run")
    finally:
        m.archive = saved
    for script in ("run_daily.sh", "run_us.sh", "run_weekly.sh"):
        with open(os.path.join(SCRIPTS, script)) as f:
            true("stage archive_reports python3 scripts/archive_reports.py "
                 '>>"$LOG" 2>&1 || true' in f.read(), script)


@test
def gui_audit_log_written_and_trimmed():
    import json as _j
    a, root = _gui_root()
    path = os.path.join(root, "data", "gui_audit.jsonl")
    with _offline():
        _http(root, "POST", "/api/command", body=b'{"text": "/help"}')
    _http(root, "POST", "/api/command", body=b'{"text": "/nope"}')
    _http(root, "POST", "/api/plan/buy",
          body=b'{"ticker": "TCS", "qty": 1, "price": 10}')
    rows = [_j.loads(x) for x in open(path)]
    eq([(r["endpoint"], r["detail"], r["result"]) for r in rows],
       [("/api/command", "/help", "ok"), ("/api/command", "/nope", "400")],
       "writes are logged, read-only previews are not")
    true("tkn" not in open(path).read(), "no headers, no token")
    keep, a.AUDIT_KEEP = a.AUDIT_KEEP, 5
    try:
        for i in range(9):
            a.audit(root, "/x", str(i), "ok")
        eq([_j.loads(x)["detail"] for x in open(path)],
           ["4", "5", "6", "7", "8"])
    finally:
        a.AUDIT_KEEP = keep


@test
def gui_endpoint_shapes():
    """Every GET in section B answers with the envelope on a fixture root."""
    import json as _j
    a, root = _gui_root()

    def put(rel, text):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        open(os.path.join(root, rel), "w").write(text)
    for name in ("week_ahead", "scorecard", "charts", "lifecycle", "news",
                 "pre_gate", "shortlist", "analyst_brief", "market_status",
                 "market_context", "risk", "intl", "ipo", "ipo_analysis",
                 "value", "earnings", "official", "attribution", "capital"):
        put(f"out/{name}.json", "{}")
    put("out/portfolio.json", '{"positions": []}')
    put("out/usage.jsonl", '{"date": "2026-12-24", "ok": true}\nbroken\n')
    put("data/lessons.md", "L1 [2026-12-01, 3 cases, BULLISH]: x\n")
    put("data/funnel.jsonl", '{"date": "2026-12-24"}\n')
    t = a.module(root, "tracker", "rw")
    conn = t.db()
    conn.execute("INSERT INTO calls (pub_date, section, ticker, currency, "
                 "status) VALUES ('2026-12-01','trade','AAA.NS','INR',"
                 "'PENDING')")
    conn.commit()
    conn.close()
    paths = ["status", "today", "report/india", "report/us", "report/weekly",
             "idea/AAA", "prices/AAA", "charts", "calls",
             "calls?market=india&status=pending&epoch=pre-epoch&limit=5",
             "calls/1", "scorecard", "attribution", "shadow",
             "portfolio", "ledger", "tax", "tax?fy=2025-26", "risk", "intl",
             "compliance", "ipo", "value", "markets", "pipeline", "usage",
             "logs", "config", "help", "jobs"]
    ro = a.module(root, "portfolio")
    before = (_rows(root, "txns"), _rows(root, "cash_txns"))
    with _offline() as tried:
        for p in paths:
            st, _h, body = _http(root, "GET", "/api/" + p)
            eq(st, 200, f"{p}: {body[:300]}")
            d = _j.loads(body)
            true(d["ok"] is True and "data" in d and "as_of" in d
                 and isinstance(d["sources"], list), p)
            for s in d["sources"]:
                eq(sorted(s), ["age_h", "mtime", "path", "stale"], p)
    eq(tried, [], "no GET may reach the network without being asked")
    eq((_rows(root, "txns"), _rows(root, "cash_txns")), before)
    eq(len(_j.loads(_http(root, "GET", "/api/calls?market=us")[2])[
        "data"]["calls"]), 0)
    true(ro is not None)
    got = {r[1] for r in load("gui_server").ROUTES if r[0] == "GET"}
    for need in ("status", "today", "idea", "prices", "calls", "ledger",
                 "tax", "ipo/why", "pipeline", "logs", "config", "help",
                 "file"):
        true(any(need in g for g in got), f"route missing: {need}")
    for bad, want in (("calls/99", 404), ("report/nope", 404),
                      ("ledger?kind=x", 400), ("tax?fy=2026", 400),
                      ("idea/..%2F..", 400), ("prices/AAA?range=9y", 400)):
        eq(_http(root, "GET", "/api/" + bad)[0], want, bad)


@test
def gui_day_change_never_mixes_currencies():
    p = load("portfolio")
    pos = [{"ticker": "A", "currency": "INR", "invested": 100.0,
            "market_value": 120.0},
           {"ticker": "B", "currency": "USD", "invested": 10.0},
           {"ticker": "C", "currency": "INR", "invested": 5.0}]
    series = {"A": [("2026-12-22", 10.0), ("2026-12-23", 12.0)],
              "B": [("2026-12-22", 5.0), ("2026-12-23", 4.0)]}
    lots = {"A": [{"date": "2026-01-01", "qty": 5, "price": 1.0},
                  {"date": "2026-12-23", "qty": 5, "price": 11.0}],
            "B": [{"date": "2026-01-01", "qty": 2, "price": 5.0}]}
    d = p.day_change(pos, series, lots_fn=lots.__getitem__)
    eq(d["by_currency"]["INR"]["change"], 15.0,
       "old lot from the previous close, today's lot from its own price")
    eq(d["by_currency"]["USD"]["change"], -2.0)
    eq(d["missing"], ["C"])
    t = p.totals_by_currency(pos)
    eq((t["INR"]["invested"], t["INR"]["value"], t["USD"]["value"]),
       (105.0, 125.0, 10.0))


def _printed(fn) -> str:
    import io
    buf = io.StringIO()
    with _ctx.redirect_stdout(buf):
        fn()
    return buf.getvalue()


def _value_fixture(root: str) -> None:
    import json as _j
    import sqlite3
    cand = {"ticker": "AAA.NS", "name": "Aaa", "price": 100.0,
            "fair_value": {"low": 200.0, "high": 320.0, "mid": 260.0,
                           "eps_basis": "trailing",
                           "after_tax_upside_pct": 140.0},
            "flags": [], "plan": {"tranches": [
                {"n": 1, "amount_inr": 900, "level": 100.0}]}}
    with open(os.path.join(root, "out", "value.json"), "w") as f:
        _j.dump({"as_of": "2026-12-24", "candidates": [
            {**cand, "durability": 80}], "coverage": {
            "passed": 1, "dossiers_screened": 1, "failed_by_rule": {}},
            "rebalance": [
            {"metal": "silver", "line": "Reduce silver."}]}, f)
    c = sqlite3.connect(os.path.join(root, "data", "calls.db"))
    c.execute("CREATE TABLE value_tranches (id INTEGER PRIMARY KEY, "
              "pub_date TEXT, ticker TEXT, name TEXT, setup TEXT, "
              "tranche_no INTEGER, planned_inr REAL, level_price REAL, "
              "drop_pct REAL, deadline TEXT, ref_price REAL, fair_mid REAL, "
              "status TEXT, fill_date TEXT, fill_price REAL, "
              "fill_reason TEXT, nifty_at_fill REAL, last_price REAL, "
              "updated TEXT)")
    for n, status, level in ((1, "FILLED", 100.0), (2, "PENDING", 95.0),
                             (3, "PENDING", 90.0)):
        c.execute("INSERT INTO value_tranches (pub_date,ticker,name,setup,"
                  "tranche_no,planned_inr,level_price,status,fair_mid,"
                  "ref_price) VALUES ('2026-12-20','AAA.NS','Aaa','value',"
                  "?,900,?,?,260,100)", (n, level, status))
    c.commit()
    c.close()


@test
def gui_value_rows_match_the_value_screen():
    a, root = _gui_root(ledger=False)
    _value_fixture(root)
    data = a.value(root)["data"]
    row = data["rows"][0]
    eq((row["ticker"], row["price"], row["fair_low"], row["fair_high"]),
       ("AAA.NS", 100.0, 200.0, 320.0))
    eq(row["margin_of_safety_pct"], 61.5, "(1 - 100/260)")
    eq(row["tranches"], {"bought": 1, "planned": 3, "next": {
        "level": 95.0, "deadline": None, "amount_inr": 900.0}})
    true(any("distorted" in f for f in row["flags"]),
         "140% upside is over the plausible cap and must be flagged")
    v = a.module(root, "value")
    cli = _printed(v.show)
    true("AAA.NS" in cli and "200" in cli and "320" in cli, cli[:400])
    st = a.module(root, "send_telegram")
    for line in data["rebalance"]:
        true(any(line["line"] in x for x in st.fmt_rebalance_lines()))


@test
def gui_intl_routes_match_the_cli():
    a, root = _gui_root(ledger=False)
    data = a.intl_routes(root, "100000")["data"]
    cli = _printed(lambda: a.module(root, "intl").print_routes(100000.0))
    places = [cli.index(r["route"]) for r in data["routes"]]
    eq(places, sorted(places), "same order as intl.py routes")
    for r in data["routes"]:
        true(f"{r['total_first_year_inr']:,.0f}" in cli, r["route"])
    for bad in ("0", "-5", "abc", "1e12", None):
        eq(_api_error(lambda b=bad: a.intl_routes(root, b)).status, 400)


@test
def gui_funnel_view_matches_the_telegram_funnel():
    import json as _j
    a, root = _gui_root(ledger=False)
    row = {"date": "2026-12-24", "regime": "BULLISH", "cause": "judgment",
           "screened": 29, "considered": 5, "proposed": 1, "published": 0,
           "dropped_by_gate": {"pre_gate": 2}, "near_misses": 0}
    with open(os.path.join(root, "data", "funnel.jsonl"), "w") as f:
        f.write(_j.dumps(row) + "\n")
    with open(os.path.join(root, "out", "pre_gate.json"), "w") as f:
        _j.dump({"markets": {"india": {"date": "2026-12-24", "dropped": [
            {"ticker": "X.NS", "why": "stop 12.4% beyond cap"},
            {"ticker": "Y.NS", "why": "stop 13.1% beyond cap"}]}}}, f)
    data = a.pipeline(root)["data"]
    view = data["funnel_view"]
    counts = {s["key"]: s["count"] for s in view["stages"]}
    eq(len(view["pre_gate_groups"]), 1, "one reason, two names")
    eq(len(view["pre_gate_groups"][0]["tickers"]), 2)
    eq(counts["pre_gate"], 2)
    with open(os.path.join(root, "out", "report.json"), "w") as f:
        _j.dump({"date": "2026-12-24", "ideas": [], "funnel": row}, f)
    st = a.module(root, "send_telegram")
    sent: list = []
    real = st.send
    st.send = lambda t: sent.append(t) or True
    try:
        with _offline(), _ctx.redirect_stdout(__import__("io").StringIO()):
            st.daily()
    finally:
        st.send = real
    text = "\n".join(sent)
    true(f"{counts['screened']} screened" in text
         and f"{counts['considered']} considered" in text
         and f"{counts['proposed']} proposed" in text
         and f"{counts['published']} published" in text, text[:600])
    eq([h["latest"] for h in data["history"] if h["key"] == "screened"], [29])


@test
def gui_shadow_hides_rates_under_twenty_and_matches_the_review():
    sr = load("shadow_review")
    rows = ([{"pct_return": 2.0, "would_block": 1,
              "checks_json": '{"against_trend": true}'}] * 19
            + [{"pct_return": -1.0, "would_block": 0,
                "checks_json": '{"against_trend": false}'}] * 25)
    check = sr.per_check_summary(rows)[0]
    eq(check["would_block"]["hit_rate_pct"], None)
    eq(check["would_block"]["note"], "not enough data: 19 of 20 closed calls")
    eq(check["would_pass"]["hit_rate_pct"], 0.0)
    eq(check["would_pass"]["note"], None)
    both = sr.chart_shadow_summary(rows)
    eq(sr.gated(both["would_pass"])["avg_return_pct"],
       both["would_pass"]["avg_return_pct"])


@test
def gui_health_matches_the_status_commands_and_hides_the_passphrase():
    import json as _j
    a, root = _gui_root(ledger=False, role="reader")
    data = a.health(root)["data"]
    items = {i["key"]: i for i in data["items"]}
    st = a.module(root, "state")
    cli = _printed(st.status)
    true(f"Device role: {items['role']['value'].upper()}" in cli
         or items["role"]["value"] == "reader")
    true(items["passphrase"]["value"] in ("yes", "no"))
    true(f"Passphrase set: {items['passphrase']['value']}".lower()
         in cli.lower())
    secret = st.PASSPHRASE
    true(not secret or secret not in _j.dumps(data))
    report = [f for f in data["files"] if f["path"] == "out/report.json"][0]
    missing = [f for f in data["files"] if f["path"] == "out/news.json"][0]
    eq((report["status"], missing["status"]), ("ok", "missing"))
    true(missing["fix"].startswith("bash "))


@test
def gui_realised_sales_add_up_to_the_tax_book():
    a, root = _gui_root()
    pf = a.module(root, "portfolio", "rw")
    with _offline():
        pf.handle("/sell RELIANCE 4 1600 2026-06-01")
        pf.handle("/sell TCS 1 2500 2026-07-01")
    plan = a.module(root, "plan")
    book = plan.taxbook_data("2026-27")
    rows = plan.realised_sales("2026-27")
    eq([r["ticker"].split(".")[0] for r in rows], ["RELIANCE", "TCS"])
    eq(round(sum(r["gain_inr"] for r in rows), 2),
       round(sum(book["buckets"].values()), 2))
    eq(round(sum(r["tax_added_inr"] for r in rows), 2),
       book["tax"]["total_tax"])
    data = a.tax(root, "2026-27")["data"]
    eq(data["stcg_inr"], book["stcg_inr"])
    eq(data["sales_rows"], rows)


@test
def gui_scorecard_never_pools_epochs_or_markets():
    a, root = _gui_root(ledger=False)
    base = {"close_date": "2026-12-01", "status": "WON", "pct_return": 5.0,
            "r_multiple": 1.0, "section": "trade", "currency": "INR",
            "ruleset_version": "v1"}
    groups = a.scorecard_groups(root, [
        base, {**base, "currency": "USD"}, {**base, "ruleset_version": "v2"}])
    eq([(g["epoch"], g["market"], g["closed"]) for g in groups],
       [("v1", "india", 1), ("v1", "us", 1), ("v2", "india", 1)])
    eq([b["count"] for b in groups[0]["r_distribution"]], [0, 0, 0, 1, 0],
       "1R sits in 1R to 2R: lower bound included")


@test
def gui_ipo_view_carries_the_facts_the_card_prints():
    a, root = _gui_root(ledger=False)
    fact = {"value": 105, "page": 3, "quote": "lot of 105",
            "status": "verified"}
    ipo = {"name": "Acme Ltd", "verdict": "NEUTRAL", "doc_check": {
        "doc_status": "ok", "doc_type": "RHP", "verdict_original": "APPLY",
        "facts": {"lot_size": fact, "eps_basic": {
            **fact, "value": 9.1, "status": "unverified", "reason": "no"}}}}
    view = a.ipo_view(root, ipo)
    eq(view["analyst_verdict"], "APPLY")
    card = a.module(root, "send_telegram").fmt_ipo_card2(ipo)
    facts = [f for g in view["fact_groups"] for f in g["facts"]]
    eq([f["label"] for f in facts], ["Lot size", "EPS (basic, latest FY)"])
    for f in facts:
        true(f"{f['label']}: {f['value']}" in card, card)
    eq([f["verified"] for f in facts], [True, False])


@test
def gui_config_preview_writes_nothing():
    a, root = _gui_root(ledger=False)
    path = os.path.join(root, "config.local.yaml")
    out = a.config_set(root, "capital.investable_inr", "5000", preview=True)
    true("+  investable_inr: 5000" in out["diff"] and not out["saved"])
    true(not os.path.exists(path), "a preview must not create the file")
    eq(_api_error(lambda: a.config_set(
        root, "capital.investable_inr", "1", preview="yes")).status, 400)


@test
def gui_job_output_is_unbuffered():
    a, root = _gui_root(ledger=False)
    seen: dict = {}

    def fake(argv, **kw):
        seen.update(kw)
        raise OSError("not started in a test")

    try:
        a.start_job(root, "tests", popen=fake)
    except Exception:
        pass
    eq(seen.get("env", {}).get("PYTHONUNBUFFERED"), "1")


@test
def gui_gp_reply_names_the_ticker_its_chart_shows():
    a, root = _gui_root()
    pf = a.module(root, "portfolio", "rw")
    terminal = a.module(root, "terminal")
    png = os.path.join(root, "out", "terminal_gp_M_M_NS.png")
    with open(png, "wb") as f:
        f.write(b"\x89PNG")
    saved = (pf.handle_rich, terminal.resolve)
    pf.handle_rich = lambda text, writer: ("chart", png)
    terminal.resolve = lambda s: ("M&M.NS", [])
    try:
        out = a.command(root, "/gp M&M")
    finally:
        pf.handle_rich, terminal.resolve = saved
    eq((out["photo"], out["ticker"]), ("terminal_gp_M_M_NS.png", "M&M.NS"))


@test
def gui_run_estimate_uses_recent_good_runs():
    a, _root = _gui_root(ledger=False)
    old = [{"kind": "india", "wall_s": 240, "ok": True}] * 20
    new = [{"kind": "india", "wall_s": 780, "ok": True}] * 10
    bad = [{"kind": "india", "wall_s": 20, "ok": False}] * 10
    eq(a.run_estimate(old + new + bad, "run_india"), 13)
    eq(a.run_estimate(new, "run_us"), None)


@test
def gui_routes_complete():
    import re
    with open(os.path.join(ROOT, "gui", "src", "shell", "nav.ts")) as f:
        screens = re.findall(r'path: "([^"]+)"', f.read())
    with open(os.path.join(ROOT, "gui", "src", "routes.tsx")) as f:
        routes_src = f.read()
    block = routes_src.split("export const ENDPOINTS")[1].split("};")[0]
    declared = {k: re.findall(r'"([^"]+)"', v)
                for k, v in re.findall(r'"(/[^"]*)": \[([^\]]*)\]', block)}
    patterns = [r[1] for r in load("gui_server").ROUTES if r[0] == "GET"]
    eq(sorted(screens), sorted(declared), "one entry per sidebar screen")
    for screen, endpoints in declared.items():
        true(endpoints, f"{screen} calls nothing")
        true(f'path="{screen}' in routes_src, f"no <Route> for {screen}")
        for e in endpoints:
            true(any(re.fullmatch(p, e) for p in patterns),
                 f"{screen}: the server has no route for {e}")


@test
def gui_no_hex_outside_tokens():
    import glob
    import re
    bad = []
    for path in glob.glob(os.path.join(ROOT, "gui", "src", "**", "*.*"),
                          recursive=True):
        rel = os.path.relpath(path, os.path.join(ROOT, "gui", "src"))
        if rel == os.path.join("styles", "tokens.css") or \
                rel.startswith("test" + os.sep):
            continue
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if re.search(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4}|"
                             r"[0-9a-fA-F]{8})(?![0-9a-zA-Z_-])", line):
                    bad.append(f"{rel}:{n}")
    eq(bad, [], "use a token from styles/tokens.css")


@advisory
def gui_server_starts_and_serves_index():
    import threading
    import urllib.request
    import io
    g = load("gui_server")
    _a, root = _gui_root(ledger=False)
    srv = g.Server("127.0.0.1", 0, root, "abc")
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    with _ctx.redirect_stderr(io.StringIO()):
        th.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}))
            true(b"sentinel-token" in opener.open(base + "/", timeout=10).read())
            req = urllib.request.Request(
                base + "/api/status", headers={"X-Sentinel-Token": "abc"})
            true(b'"ok": true' in opener.open(req, timeout=10).read())
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(5)


# ------------------------------------------------------- GUI frontend (v3.26)
def _gui_build_hash(gui: str) -> str:
    """The same walk and digest as scripts/gui_build_hash.mjs."""
    import hashlib
    files = ["index.html", "package-lock.json", "vite.config.ts"]
    for base, dirs, names in os.walk(os.path.join(gui, "src")):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        files += [os.path.relpath(os.path.join(base, n), gui).replace(os.sep, "/")
                  for n in names if not n.startswith(".")]
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode() + b"\0")
        with open(os.path.join(gui, rel), "rb") as f:
            h.update(f.read())
        h.update(b"\0")
    return h.hexdigest()


@test
def gui_dist_matches_source():
    gui = os.path.join(ROOT, "gui")
    path = os.path.join(gui, "dist", "BUILD_HASH")
    fix = ("frontend source changed: run `cd gui && npm run check` and commit "
           "`gui/dist`")
    true(os.path.exists(path), fix)
    with open(path) as f:
        eq(f.read().strip(), _gui_build_hash(gui), fix)


@test
def gui_dist_index_gets_the_token():
    _a, root = _gui_root(ledger=False)
    os.makedirs(os.path.join(root, "gui", "dist"))
    with open(os.path.join(ROOT, "gui", "index.html"), "rb") as f:
        page = f.read()
    with open(os.path.join(root, "gui", "dist", "index.html"), "wb") as f:
        f.write(page)
    body = _http(root, "GET", "/ledger")[2]
    eq(body.count(b'name="sentinel-token"'), 1, "exactly one token tag")
    true(b'content="tkn"' in body and b"__SENTINEL_TOKEN__" not in body)


@test
def gui_emoji_map_covers_scripts():
    import glob
    import re
    pat = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF"
                     "\u2139\u231A\u231B\u23E9-\u23FA]")
    esc = re.compile(r"\\U([0-9A-Fa-f]{8})|\\u([0-9A-Fa-f]{4})")

    def literal(m):
        n = int(m[1] or m[2], 16)
        return "" if 0xD800 <= n <= 0xDFFF or n > 0x10FFFF else chr(n)

    with open(os.path.join(ROOT, "gui", "src", "lib", "telegram.ts")) as f:
        mapped = set(re.findall(r'"([0-9A-F]{4,5})":', f.read()))
    missing = {}
    for path in (glob.glob(os.path.join(ROOT, "scripts", "*.py"))
                 + glob.glob(os.path.join(ROOT, "scripts", "*.md"))):
        with open(path, encoding="utf-8") as f:
            text = esc.sub(literal, f.read())
        for ch in pat.findall(text):
            if f"{ord(ch):X}" not in mapped:
                missing[f"U+{ord(ch):X}"] = os.path.basename(path)
    eq(missing, {}, "add these to EMOJI in gui/src/lib/telegram.ts")


@test
def gui_call_summary_counts_closed_calls_only():
    sc = load("scorecard")
    rows = [
        {"close_date": "2026-12-01", "status": "WON", "pct_return": 10.0, "r_multiple": 2.0},
        {"close_date": "2026-12-02", "status": "LOST", "pct_return": -4.0, "r_multiple": -1.0},
        {"close_date": None, "status": "TRIGGERED", "pct_return": None, "r_multiple": None},
        {"close_date": None, "status": "EXPIRED", "pct_return": None, "r_multiple": None},
    ]
    eq(sc.closed_summary(rows),
       {"calls": 4, "closed": 2, "wins": 1, "losses": 1, "hit_rate_pct": 50.0,
        "avg_return_pct": 3.0, "expectancy_r": 0.5})
    eq(sc.closed_summary([])["hit_rate_pct"], None, "no calls is not 0%")


@test
def gui_nearest_calls_and_allocation_are_computed_in_python():
    a = load("gui_api")
    calls = [
        {"id": 1, "ticker": "AAA.NS", "status": "TRIGGERED", "last_price": 100.0,
         "stop_loss": 95.0, "target_1": 130.0},
        {"id": 2, "ticker": "BBB", "currency": "USD", "status": "PENDING",
         "last_price": 100.0, "stop_loss": 80.0, "target_1": 101.0},
        {"id": 3, "ticker": "CCC.NS", "status": "PENDING", "last_price": None,
         "stop_loss": 1.0, "target_1": 2.0},
    ]
    near = a.nearest_calls(calls, {"charts": {"AAA.NS": {"atr": 2.5}}})
    eq([(n["id"], n["nearest"], n["distance_pct"]) for n in near],
       [(2, "target", 1.0), (1, "stop", 5.0)])
    eq(near[1]["distance_atr"], 2.0)
    got = a.allocation(
        [{"ticker": "AAA.NS", "currency": "INR", "invested": 900.0,
          "market_value": 900.0},
         {"ticker": "BBB", "currency": "USD", "invested": 1.0,
          "market_value": 10.0}], 90.0)
    eq(got["by_market"], [{"label": "India", "weight_pct": 50.0},
                          {"label": "US", "weight_pct": 50.0}],
       "dollars are converted before they are compared with rupees")


@test
def gui_telegram_shared_verdicts():
    tg = load("send_telegram")
    quiet = {"published": 0, "day_causes": {"filter": 3, "judgment": 1}}
    true(tg.funnel_verdict(quiet).startswith("mostly SYSTEM-driven"))
    eq(tg.funnel_verdict({"published": 2}), "2 idea(s) cleared every check.")
    true(tg.health_verdict({"epoch": "v9"}).startswith("too early to judge"))
    true(tg.health_verdict(
        {"epoch_stats": {"closed": 5, "expectancy_r": 0.4}}).startswith("healthy"))
    true(tg.health_verdict(
        {"epoch_stats": {"closed": 5, "expectancy_r": -0.4}}).startswith("negative"))
    eq([p["ticker"] for p in tg.cheap_etfs({"etf_premiums": [
        {"ticker": "A", "premium_pct": 2.0}, {"ticker": "B", "premium_pct": 9},
        {"ticker": "C", "premium_pct": None}]})], ["A"])


@test
def holding_weights_convert_dollars_to_rupees():
    pf = load("portfolio")
    lots = {"AAA.NS": [{"qty": 1, "price": 900.0, "currency": "INR",
                        "date": "2026-01-05", "purpose": "invest"}],
            "BBB": [{"qty": 1, "price": 10.0, "currency": "USD",
                     "date": "2026-01-05", "purpose": "invest"}]}

    class _DB:
        def execute(self, *_a):
            return [{"ticker": t} for t in lots]

    class _Plan:
        def rate_for(self, currency, stored=None):
            return 90.0 if currency == "USD" else 1.0

    names = ("db", "lots_for", "days_to_long_term", "held_prices",
             "symbol_candidates", "yahoo_sym", "_plan")
    keep = {n: getattr(pf, n) for n in names}
    pf.db = lambda: _DB()
    pf.lots_for = lambda t: lots[t]
    pf.days_to_long_term = lambda *_a: 100
    pf.held_prices = lambda tickers: {"AAA.NS": 900.0, "BBB": 10.0}
    pf.symbol_candidates = lambda t: [t]
    pf.yahoo_sym = lambda t: t
    pf._plan = lambda: _Plan()
    try:
        priced, unpriced = pf.positions(), pf.positions(with_prices=False)
    finally:
        for n, f in keep.items():
            setattr(pf, n, f)
    for got in (priced, unpriced):
        eq({p["ticker"]: p["weight_pct"] for p in got},
           {"AAA.NS": 50.0, "BBB": 50.0}, "$10 at 90 is Rs 900")
    eq([p["market_value"] for p in priced if p["ticker"] == "BBB"], [10.0],
       "the holding's own value stays in dollars")


def _mixed_book():
    """(portfolio, restore): one rupee and one dollar holding, the dollar one
    bought at 80 and worth 90 a dollar now. Nothing touches disk."""
    pf = load("portfolio")
    base = {"purpose": "invest", "date": "2026-01-05", "side": "BUY",
            "txn_date": "2026-01-05"}
    lots = {"AAA.NS": [dict(base, qty=1, price=900.0, currency="INR")],
            "BBB": [dict(base, qty=1, price=10.0, currency="USD",
                         fx_rate=80.0)]}

    class _Rows(list):
        def fetchall(self):
            return self

    class _DB:
        def execute(self, sql, args=()):
            if "DISTINCT" in sql:
                return _Rows({"ticker": t} for t in lots)
            return _Rows(lots[args[0]])

    class _Plan:
        def rate_for(self, currency, stored=None):
            return (stored or 90.0) if currency == "USD" else 1.0

    names = ("db", "lots_for", "days_to_long_term", "held_prices",
             "symbol_candidates", "yahoo_sym", "_plan")
    keep = {n: getattr(pf, n) for n in names}
    pf.db = lambda: _DB()
    pf.lots_for = lambda t: [dict(x) for x in lots[t]]
    pf.days_to_long_term = lambda *_a: 100
    pf.held_prices = lambda tickers: {"AAA.NS": 900.0, "BBB": 10.0}
    pf.symbol_candidates = lambda t: [t]
    pf.yahoo_sym = lambda t: t
    pf._plan = lambda: _Plan()

    def restore():
        for n, f in keep.items():
            setattr(pf, n, f)
    return pf, lots, restore


@test
def holdings_totals_are_in_rupees():
    pf, _lots, restore = _mixed_book()
    try:
        pos = pf.positions()
        msg = pf.holdings_message()
    finally:
        restore()
    got = {p["ticker"]: (p["invested_inr"], p["value_inr"]) for p in pos}
    eq(got, {"AAA.NS": (900.0, 900.0), "BBB": (800.0, 900.0)},
       "cost at the rate paid, value at today's")
    true("Invested 1,700 → Value 1,800" in msg, msg)


@test
def realized_total_converts_each_leg_at_its_own_rate():
    pf, lots, restore = _mixed_book()
    lots["BBB"].append({"side": "SELL", "qty": 1, "price": 12.0,
                        "currency": "USD", "fx_rate": 85.0,
                        "txn_date": "2026-02-05"})
    try:
        got = pf.realized_summary()
    finally:
        restore()
    eq(got["realized_pnl"], 220.0, "$12 at 85 less $10 at 80")


@test
def attribution_and_scorecard_sum_rupees():
    pos = [{"ticker": "AAA.NS", "invested": 900.0, "market_value": 900.0,
            "invested_inr": 900.0, "value_inr": 900.0, "purpose": "invest"},
           {"ticker": "BBB", "invested": 10.0, "market_value": 10.0,
            "invested_inr": 800.0, "value_inr": 900.0, "purpose": "invest"}]
    ft = load("attribution").follow_through(pos, [{"ticker": "BBB"}])
    eq((ft["followed"]["invested_inr"], ft["followed"]["pnl_inr"],
        ft["follow_rate_by_value_pct"]), (800.0, 100.0, 50.0))
    seg = load("scorecard").segment_totals(pos)
    eq((seg["invested"], seg["market_value"], seg["by_purpose"]),
       (1700.0, 1800.0, {"invest": 100.0}))


@test
def rebalance_weighs_a_dollar_metal_in_rupees():
    V = load("value")
    out = V.rebalance_lines(
        [{"ticker": "GOLDX", "market_value": 100.0, "value_inr": 9000.0}],
        100000, {"gold": 20}, 5)
    eq((out[0]["current_pct"], out[0]["amount_inr"]), (9.0, 11000),
       "$100 is Rs 9,000 of the capital, not Rs 100")


@test
def risk_weights_are_in_rupees():
    import contextlib
    import io
    import json
    import tempfile
    import numpy as np
    import pandas as pd
    risk = load("risk")
    d = tempfile.mkdtemp(prefix="risk_")
    with open(os.path.join(d, "portfolio.json"), "w") as f:
        json.dump({"positions": [
            {"ticker": "AAA.NS", "qty": 1, "invested": 900.0,
             "market_value": 900.0, "value_inr": 900.0},
            {"ticker": "BBB", "qty": 1, "invested": 10.0,
             "market_value": 10.0, "value_inr": 900.0}]}, f)

    def fake(syms):
        rng = np.random.default_rng(1)
        return pd.DataFrame(
            {s: 100 * np.cumprod(1 + rng.normal(0, 0.01, 200)) for s in syms},
            index=pd.date_range("2026-01-01", periods=200))

    risk.OUT, risk.fetch = d, fake
    with contextlib.redirect_stdout(io.StringIO()):
        risk.analyse()
    with open(os.path.join(d, "risk.json")) as f:
        got = json.load(f)
    eq({r["ticker"]: r["weight_pct"] for r in got["risk_contribution"]},
       {"AAA.NS": 50.0, "BBB": 50.0})


@test
def gui_today_counts_the_warnings_telegram_shows():
    a, root = _gui_root()
    tg = load("send_telegram")
    keep = tg.self_update_health, tg.backup_health_lines, a.module
    tg.self_update_health = lambda: ["no role"]
    tg.backup_health_lines = lambda r=None, env=None: ["no backup"]
    a.module = lambda r, n, *m: tg if n == "send_telegram" else keep[2](r, n, *m)
    try:
        got = a.today(root)["data"]["health"]["warnings"]
    finally:
        tg.self_update_health, tg.backup_health_lines, a.module = keep
    eq(got, ["no role", "no backup"])


@test
def gui_report_carries_the_blocks_telegram_builds():
    import json
    a, root = _gui_root()
    with open(os.path.join(root, "out", "report.json"), "w") as f:
        json.dump({"date": "2026-12-24", "ideas": []}, f)
    data = a.report(root, "india")["data"]
    for key in ("notices", "stage_labels", "gate_labels", "world_channels",
                "cheap_etfs", "rebalance"):
        true(key in data["blocks"], key)
    eq(data["blocks"]["archived"], False)
    with open(os.path.join(root, "out", "week_ahead.json"), "w") as f:
        json.dump({"week_ending": "2026-12-21"}, f)
    tg = load("send_telegram")
    keep = tg.usage_lines
    tg.usage_lines = lambda: ["usage line"]
    try:
        real = a.module
        a.module = lambda r, n, *m: tg if n == "send_telegram" else real(r, n, *m)
        weekly = a.report(root, "weekly")["data"]["blocks"]["notices"]
    finally:
        tg.usage_lines, a.module = keep, real
    true("usage line" in weekly, "the weekly view keeps Telegram's last line")


def main() -> int:
    global _TMP, _TMP2
    import tempfile
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "-v" in sys.argv

    critical_only = "--critical-only" in sys.argv
    profile = "--profile" in sys.argv
    import time as _time
    timings = []

    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        _TMP, _TMP2 = t1, t2
        selected = [(n, f) for n, f in TESTS
                    if not args or any(a in n for a in args)]
        if critical_only:
            selected = [(n, f) for n, f in selected if n not in ADVISORY]
        crit_failed, adv_failed = [], []
        for name, fn in selected:
            t0 = _time.perf_counter()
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
            timings.append((_time.perf_counter() - t0, name))

        failed = crit_failed + adv_failed
        if profile:
            total = sum(t for t, _ in timings)
            print(f"\nslowest tests (of {total:.1f}s in tests):")
            for t, n in sorted(timings, reverse=True)[:15]:
                print(f"  {t:6.2f}s  {n}")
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
