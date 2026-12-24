#!/usr/bin/env python3
"""
Trade planner — exact rupee math for "what actually happens if I do this".

Answers two questions the percentage view never could:

  BUY   You spend X. Fees take A. Y is actually invested at this price.
  SELL  You exit at P. Gross is G, fees take B, tax takes T, N lands back.

Both are computed against YOUR real book: your cash balance, your FIFO tax
lots, and your realised gains so far this financial year.

WHY THE TAX NUMBER CHANGES HERE
  Previous versions applied a flat rate to every gain. That overstates tax
  for a small portfolio, because Section 112A exempts the first Rs 1.25 lakh
  of LONG-TERM gains on Indian listed equity each financial year. This
  module tracks that allowance as it is consumed, applies capital-loss
  set-off rules, and reports the MARGINAL tax a sale would actually add.

  The exemption is narrow and the code treats it that way. It applies to
  Indian listed equity with STT paid. It does NOT apply to foreign shares
  (Section 112, no allowance), to gold or silver ETFs (not equity-oriented),
  or to crypto (flat rate, no set-off at all).

  plan.py buy TICKER AMOUNT_INR [price]
  plan.py sell TICKER QTY [price]
  plan.py taxbook [FY]        realised gains, allowance left, carry-forward
  plan.py enrich              add a deployment block to every idea in the report
  plan.py capital             write out/capital.json (the one planning-capital number)

NOT TAX ADVICE. Rates live in config.yaml and change with each Budget.
"""
import datetime as dt
import json
import os
import sqlite3
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
PDB = os.path.join(ROOT, "data", "portfolio.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

CFG = load_config()
C = CFG["costs"]
TAX = C["tax"]
IND = C["india"]
NON_EQUITY = {t.upper() for t in C.get("non_equity_etfs", [])}
BROKER = CFG.get("intl", {}).get("broker", {})
CRYPTO = {"BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE"}

LTCG_112A_ALLOWANCE = 125000.0      # Rs 1.25 lakh per FY, Indian equity only
EQUITY_LT_DAYS = 365                 # listed Indian equity
OTHER_LT_DAYS = 730                  # foreign shares, non-equity ETFs

FX_FALLBACK = float(C.get("fx", {}).get("usd_inr_fallback", 89.0))
FX_CACHE = os.path.join(OUT, "fx_rate.json")
FX_CACHE_HOURS = 12


# --------------------------------------------------------------------- FX
def fx_rate(force_live: bool = False) -> dict:
    """USD/INR, cached. A US price is a DOLLAR price: every rupee figure
    downstream (cost basis, gain, tax, wallet) is wrong by ~89x without it.

    Indian tax law values a foreign-share transaction at the SBI TTBR of the
    last day of the month preceding the transaction, so the rate stored on
    each transaction is the one used for that leg — not today's rate. The
    market rate here is a close, documented approximation; `source` always
    says which rate was used so the ITR can be reconciled.
    """
    if not force_live and os.path.exists(FX_CACHE):
        try:
            age_h = (dt.datetime.now().timestamp()
                     - os.path.getmtime(FX_CACHE)) / 3600
            if age_h < FX_CACHE_HOURS:
                with open(FX_CACHE) as f:
                    return json.load(f)
        except Exception:
            pass
    rate, source = FX_FALLBACK, "config fallback (no live quote)"
    try:
        import prices                    # the shared price store (task 12)
        px = prices.last_close(["USDINR=X"])
        if "USDINR=X" in px:
            rate = px["USDINR=X"]
            source = "USDINR=X spot"
    except Exception:
        pass
    doc = {"usd_inr": round(rate, 4), "source": source,
           "as_of": dt.datetime.now().isoformat(timespec="seconds")}
    try:
        os.makedirs(OUT, exist_ok=True)
        with open(FX_CACHE, "w") as f:
            json.dump(doc, f)
    except Exception:
        pass
    return doc


def rate_for(currency: str, stored: float | None = None) -> float:
    """Rupees per unit of the quote currency for one transaction leg."""
    if (currency or "INR").upper() != "USD":
        return 1.0
    if stored and stored > 1:
        return float(stored)
    return float(fx_rate()["usd_inr"])


def to_inr(value: float, currency: str, stored: float | None = None) -> float:
    return value * rate_for(currency, stored)


# ------------------------------------------------------------ classification
def asset_class(ticker: str, currency: str = "INR") -> str:
    t = (ticker or "").upper()
    if t in CRYPTO or t.endswith("-USD"):
        return "crypto"
    if t in NON_EQUITY:
        return "nonequity_etf"
    if (currency or "INR").upper() == "USD":
        return "foreign_equity"
    return "indian_equity"


def long_term_days(klass: str) -> int:
    return EQUITY_LT_DAYS if klass == "indian_equity" else OTHER_LT_DAYS


def gets_112a_allowance(klass: str) -> bool:
    """Only Indian listed equity with STT paid qualifies under Sec 112A."""
    return klass == "indian_equity"


def fy_of(date: str) -> str:
    """Indian financial year label for a date: '2026-27'."""
    d = dt.date.fromisoformat(date)
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def fy_bounds(fy: str) -> tuple:
    start_year = int(fy.split("-")[0])
    return (dt.date(start_year, 4, 1).isoformat(),
            dt.date(start_year + 1, 3, 31).isoformat())


# -------------------------------------------------------------------- fees
def india_fees(value: float, side: str, intraday: bool = False,
               non_equity: bool = False) -> dict:
    """Itemised Groww/NSE charges. Every line is a real statutory item."""
    brokerage = max(min(value * IND["brokerage_pct"] / 100,
                        IND["brokerage_cap_inr"]), IND["brokerage_min_inr"])
    if intraday:
        stt = value * IND["stt_intraday_sell_pct"] / 100 if side == "SELL" else 0
        stamp = value * IND["stamp_intraday_buy_pct"] / 100 if side == "BUY" else 0
    elif non_equity:
        # gold/silver ETFs are not equity-oriented: no equity STT
        stt = 0.0
        stamp = value * IND["stamp_buy_pct"] / 100 if side == "BUY" else 0
    else:
        stt = value * IND["stt_delivery_pct"] / 100
        stamp = value * IND["stamp_buy_pct"] / 100 if side == "BUY" else 0
    exch = value * IND["exchange_txn_pct"] / 100
    sebi = value * IND["sebi_ipft_pct"] / 100
    gst = (brokerage + exch + sebi) * IND["gst_pct"] / 100
    dp = (IND["dp_sell_inr"] * (1 + IND["gst_pct"] / 100)
          if side == "SELL" and not intraday else 0)
    items = {
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "stamp_duty": round(stamp, 2),
        "exchange_txn": round(exch, 2),
        "sebi_ipft": round(sebi, 2),
        "gst": round(gst, 2),
        "dp_charge": round(dp, 2),
    }
    items["total"] = round(sum(items.values()), 2)
    return items


def us_fees(value_inr: float, side: str, convert_fx: bool = True) -> dict:
    """INDmoney LRS charges. FX is only paid when currency actually changes:
    selling into your USD wallet to reinvest costs no FX."""
    fx_pct = BROKER.get("fx_markup_pct", 1.0)
    brok_pct = BROKER.get("brokerage_pct", 0.0)
    cap_inr = BROKER.get("brokerage_cap_usd", 35) * 89.0
    brokerage = min(value_inr * brok_pct / 100, cap_inr)
    fx = value_inr * fx_pct / 100 if convert_fx else 0.0
    items = {
        "brokerage": round(brokerage, 2),
        "fx_markup": round(fx, 2),
        "wire_fee": round(BROKER.get("wire_fee_inr", 0), 2),
    }
    items["total"] = round(sum(items.values()), 2)
    return items


def crypto_fees(value_inr: float, side: str) -> dict:
    cc = C.get("crypto", {})
    fee = value_inr * cc.get("exchange_fee_pct", 0.5) / 100
    tds = value_inr * cc.get("tds_sell_pct", 1.0) / 100 if side == "SELL" else 0
    items = {"exchange_fee": round(fee, 2), "tds_194s": round(tds, 2)}
    items["total"] = round(sum(items.values()), 2)
    return items


def fees_for(klass: str, value_inr: float, side: str,
             intraday: bool = False, convert_fx: bool = True) -> dict:
    if klass == "crypto":
        return crypto_fees(value_inr, side)
    if klass == "foreign_equity":
        return us_fees(value_inr, side, convert_fx)
    return india_fees(value_inr, side, intraday,
                      non_equity=(klass == "nonequity_etf"))


# ------------------------------------------------------------------- lots
# Additive columns for soft delete and the trade<->cash link. portfolio.py
# carries the same list in its MIGRATIONS; both guard on the table existing,
# because whichever script opens the database first must not break the other.
SOFT_DELETE_COLUMNS = [
    ("txns", "voided_at", "TEXT"),
    ("cash_txns", "voided_at", "TEXT"),
    ("cash_txns", "txn_id", "INTEGER"),
]


def ensure_columns(conn) -> None:
    for table, col, decl in SOFT_DELETE_COLUMNS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if have and col not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            conn.commit()


def db():
    conn = sqlite3.connect(PDB)
    conn.row_factory = sqlite3.Row
    ensure_columns(conn)
    return conn


def _fx_of(row) -> float | None:
    """Rate stored on a transaction, if the column exists and is populated."""
    try:
        v = row["fx_rate"]
        return float(v) if v else None
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def open_lots(ticker: str) -> list:
    """FIFO lots still held, oldest first."""
    if not os.path.exists(PDB):
        return []
    rows = db().execute(
        "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
        "ORDER BY txn_date, id", (ticker,)).fetchall()
    lots = []
    for r in rows:
        if r["side"] == "BUY":
            lots.append({"date": r["txn_date"], "qty": r["qty"],
                         "price": r["price"], "currency": r["currency"],
                         "fx_rate": _fx_of(r)})
        else:
            rem = r["qty"]
            while rem > 1e-9 and lots:
                take = min(rem, lots[0]["qty"])
                lots[0]["qty"] -= take
                rem -= take
                if lots[0]["qty"] <= 1e-9:
                    lots.pop(0)
    return [l for l in lots if l["qty"] > 1e-9]


def realised_this_fy(fy: str | None = None) -> dict:
    """Realised gains so far, split into the buckets tax treats differently."""
    fy = fy or fy_of(dt.date.today().isoformat())
    lo, hi = fy_bounds(fy)
    buckets = {
        "indian_equity_st": 0.0, "indian_equity_lt": 0.0,
        "foreign_equity_st": 0.0, "foreign_equity_lt": 0.0,
        "nonequity_etf_st": 0.0, "nonequity_etf_lt": 0.0,
        "crypto": 0.0,
    }
    crypto_losses = 0.0          # dead money: Sec 115BBH allows no set-off
    sales = 0
    for sale in _walk_sales():
        if not lo <= sale["date"] <= hi:
            continue
        sales += 1
        for leg in sale["lots"]:
            gain = leg["gain"]
            if sale["klass"] == "crypto":
                # No set-off between VDAs, and none against anything else:
                # only positive gains are taxable, and losses are simply
                # lost. Netting them would understate tax.
                if gain > 0:
                    buckets["crypto"] += gain
                else:
                    crypto_losses += -gain
            else:
                buckets[f"{sale['klass']}_{leg['term']}"] += gain
    return {"fy": fy, "buckets": {k: round(v, 2) for k, v in buckets.items()},
            "crypto_losses_unusable": round(crypto_losses, 2),
            "sales": sales}


def _walk_sales():
    """Every sale with the FIFO lots it consumed, ticker by ticker. The one
    matching walk: the tax totals and the per-sale table both read it, so the
    two cannot disagree."""
    if not os.path.exists(PDB):
        return
    conn = db()
    tickers = [r["ticker"] for r in
               conn.execute("SELECT DISTINCT ticker FROM txns "
                            "WHERE voided_at IS NULL")]
    for t in tickers:
        rows = conn.execute(
            "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
            "ORDER BY txn_date, id", (t,)).fetchall()
        lots = []
        for r in rows:
            if r["side"] == "BUY":
                lots.append({"date": r["txn_date"], "qty": r["qty"],
                             "price": r["price"],
                             "fx": rate_for(r["currency"], _fx_of(r))})
                continue
            klass = asset_class(t, r["currency"])
            lt_days = long_term_days(klass)
            sell_d = dt.date.fromisoformat(r["txn_date"])
            sell_fx = rate_for(r["currency"], _fx_of(r))
            rem = r["qty"]
            legs = []
            while rem > 1e-9 and lots:
                take = min(rem, lots[0]["qty"])
                held = (sell_d - dt.date.fromisoformat(lots[0]["date"])).days
                # Each leg converts at ITS OWN rate: a dollar gain and a
                # rupee gain are different numbers, and the rupee one is
                # what is taxed.
                proceeds = take * r["price"] * sell_fx
                basis = take * lots[0]["price"] * lots[0]["fx"]
                legs.append({"buy_date": lots[0]["date"], "qty": take,
                             "buy_price": lots[0]["price"], "held_days": held,
                             "term": "lt" if held >= lt_days else "st",
                             "gain": proceeds - basis})
                lots[0]["qty"] -= take
                rem -= take
                if lots[0]["qty"] <= 1e-9:
                    lots.pop(0)
            yield {"id": r["id"], "date": r["txn_date"], "ticker": t,
                   "qty": r["qty"], "price": r["price"],
                   "currency": r["currency"], "klass": klass, "lots": legs}


def realised_sales(fy: str | None = None) -> list:
    """One row per sale of the financial year, oldest first, with the tax it
    added. Tax is marginal against the year's book in date order (allowance
    and set-off included), so the rows add up to the year's total; a row can
    be negative when a loss sets off an earlier gain."""
    fy = fy or fy_of(dt.date.today().isoformat())
    lo, hi = fy_bounds(fy)
    book = {k: 0.0 for k in ("indian_equity_st", "indian_equity_lt",
                             "foreign_equity_st", "foreign_equity_lt",
                             "nonequity_etf_st", "nonequity_etf_lt", "crypto")}
    out, paid = [], 0.0
    for sale in sorted((s for s in _walk_sales() if lo <= s["date"] <= hi),
                       key=lambda s: (s["date"], s["id"])):
        gain = st = lt = 0.0
        for leg in sale["lots"]:
            g = leg["gain"]
            gain += g
            if leg["term"] == "lt":
                lt += g
            else:
                st += g
            if sale["klass"] == "crypto":
                book["crypto"] += max(g, 0.0)
            else:
                book[f"{sale['klass']}_{leg['term']}"] += g
        total = tax_on({k: round(v, 2) for k, v in book.items()})["total_tax"]
        terms = {leg["term"] for leg in sale["lots"]}
        out.append({
            "id": f"T{sale['id']}", "date": sale["date"],
            "ticker": sale["ticker"], "qty": sale["qty"],
            "price": sale["price"], "currency": sale["currency"],
            "asset_class": sale["klass"],
            "term": ("mixed" if len(terms) > 1 else
                     "long" if terms == {"lt"} else "short"),
            "gain_inr": round(gain, 2), "short_gain_inr": round(st, 2),
            "long_gain_inr": round(lt, 2),
            "tax_added_inr": round(total - paid, 2),
            "lots": [{"buy_date": l["buy_date"], "qty": round(l["qty"], 6),
                      "buy_price": l["buy_price"],
                      "held_days": l["held_days"],
                      "term": "long" if l["term"] == "lt" else "short",
                      "gain_inr": round(l["gain"], 2)} for l in sale["lots"]]})
        paid = total
    return out


# -------------------------------------------------------------- tax engine
def tax_on(buckets: dict) -> dict:
    """Tax for a full set of FY gains, applying allowance and set-off.

    Order matters and follows the Act: short-term losses offset short-term
    gains first, then long-term; long-term losses offset only long-term.
    The Sec 112A allowance then applies to whatever Indian-equity long-term
    gain survives. Crypto stands apart: no set-off, no allowance.
    """
    b = dict(buckets)
    crypto = b.pop("crypto", 0.0)

    st_keys = [k for k in b if k.endswith("_st")]
    lt_keys = [k for k in b if k.endswith("_lt")]
    st_loss = -sum(min(b[k], 0) for k in st_keys)
    lt_loss = -sum(min(b[k], 0) for k in lt_keys)
    st_gains = {k: max(b[k], 0) for k in st_keys}
    lt_gains = {k: max(b[k], 0) for k in lt_keys}

    def absorb(pool: float, gains: dict) -> float:
        for k in sorted(gains, key=lambda x: -gains[x]):
            if pool <= 0:
                break
            use = min(pool, gains[k])
            gains[k] -= use
            pool -= use
        return pool

    st_loss = absorb(st_loss, st_gains)      # ST loss -> ST gains first
    st_loss = absorb(st_loss, lt_gains)      # then -> LT gains
    lt_loss = absorb(lt_loss, lt_gains)      # LT loss -> LT gains only

    # Sec 112A allowance, Indian listed equity long-term only
    allowance_used = min(lt_gains.get("indian_equity_lt", 0.0),
                         LTCG_112A_ALLOWANCE)
    lt_gains["indian_equity_lt"] = max(
        0.0, lt_gains.get("indian_equity_lt", 0.0) - allowance_used)

    rates = {
        "indian_equity_st": TAX["stcg_equity_pct"],
        "indian_equity_lt": TAX["ltcg_equity_pct"],
        "foreign_equity_st": TAX.get("intraday_slab_pct", 31.2),
        "foreign_equity_lt": TAX.get("nonequity_etf_long_pct", 12.5),
        "nonequity_etf_st": TAX.get("nonequity_etf_short_pct", 31.2),
        "nonequity_etf_lt": TAX.get("nonequity_etf_long_pct", 12.5),
    }
    lines, total = {}, 0.0
    for k, g in {**st_gains, **lt_gains}.items():
        if g > 0:
            t = g * rates[k] / 100
            lines[k] = {"taxable": round(g, 2), "rate_pct": rates[k],
                        "tax": round(t, 2)}
            total += t
    if crypto > 0:
        t = crypto * TAX["crypto_pct"] / 100
        lines["crypto"] = {"taxable": round(crypto, 2),
                           "rate_pct": TAX["crypto_pct"], "tax": round(t, 2)}
        total += t

    return {
        "total_tax": round(total, 2),
        "lines": lines,
        "allowance_used": round(allowance_used, 2),
        "allowance_left": round(LTCG_112A_ALLOWANCE - allowance_used, 2),
        "unused_st_loss_carry": round(st_loss, 2),
        "unused_lt_loss_carry": round(lt_loss, 2),
    }


def marginal_tax(extra: dict, fy: str | None = None) -> dict:
    """Tax this sale ADDS, given what you have already realised this year.

    A flat per-trade rate is wrong whenever an allowance or a carried loss
    is in play, so this computes the whole year with and without the sale.
    """
    base = realised_this_fy(fy)["buckets"]
    after = dict(base)
    for k, v in extra.items():
        after[k] = after.get(k, 0.0) + v
    t0, t1 = tax_on(base), tax_on(after)
    return {
        "tax_before": t0["total_tax"],
        "tax_after": t1["total_tax"],
        "marginal_tax": round(t1["total_tax"] - t0["total_tax"], 2),
        "allowance_left_before": t0["allowance_left"],
        "allowance_left_after": t1["allowance_left"],
        "detail_after": t1["lines"],
    }


# ------------------------------------------------------------------ cash
CASH_SCHEMA = """
CREATE TABLE IF NOT EXISTS cash_txns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  txn_date TEXT, currency TEXT, amount REAL, kind TEXT, note TEXT,
  created TEXT
);
"""


def cash_db():
    os.makedirs(os.path.dirname(PDB), exist_ok=True)
    conn = sqlite3.connect(PDB)
    conn.executescript(CASH_SCHEMA)
    conn.row_factory = sqlite3.Row
    ensure_columns(conn)
    return conn


def cash_balance() -> dict:
    """Balances per currency, derived from the ledger. Never stored."""
    conn = cash_db()
    rows = conn.execute(
        "SELECT currency, ROUND(SUM(amount), 2) bal FROM cash_txns "
        "WHERE voided_at IS NULL GROUP BY currency").fetchall()
    return {r["currency"]: r["bal"] for r in rows if abs(r["bal"] or 0) > 1e-9}


def record_cash(amount: float, currency: str, kind: str, note: str = "",
                date: str | None = None, txn_id: int | None = None) -> int:
    """Append a cash row; txn_id links a trade's mirror to the trade so a
    delete can void both. Returns the new cash id."""
    conn = cash_db()
    cur = conn.execute(
        "INSERT INTO cash_txns (txn_date, currency, amount, kind, note, "
        "created, txn_id) VALUES (?,?,?,?,?,?,?)",
        (date or dt.date.today().isoformat(), currency.upper(), amount, kind,
         note, dt.datetime.now().isoformat(timespec="seconds"), txn_id))
    conn.commit()
    return cur.lastrowid


# ------------------------------------------------------------- plan a buy
def plan_buy(ticker: str, amount_inr: float, price: float | None = None,
             currency: str = "INR", intraday: bool = False) -> dict:
    """You spend X. Fees take A. Y is actually invested."""
    klass = asset_class(ticker, currency)
    # Fees are charged on the traded value, so the deployable amount solves
    # value + fees(value) = amount. One pass is enough at these fee rates;
    # a second tightens it to the rupee.
    value = amount_inr
    for _ in range(3):
        f = fees_for(klass, value, "BUY", intraday)
        value = amount_inr - f["total"]
    fees = fees_for(klass, value, "BUY", intraday)
    deployed = round(amount_inr - fees["total"], 2)
    # A US price is quoted in dollars: convert before dividing, or the
    # quantity comes out ~89x too large.
    fx = rate_for(currency)
    price_inr = (price * fx) if price else None
    qty = round(deployed / price_inr, 6) if price_inr else None

    bal = cash_balance()
    wallet_ccy = "USD" if klass == "foreign_equity" else "INR"
    available = bal.get(wallet_ccy if wallet_ccy == "INR" else "INR", 0.0)

    return {
        "action": "BUY", "ticker": ticker, "asset_class": klass,
        "you_spend_inr": round(amount_inr, 2),
        "fees": fees,
        "fee_pct": round(100 * fees["total"] / amount_inr, 3) if amount_inr else 0,
        "actually_invested_inr": deployed,
        "price": price,
        "currency": (currency or "INR").upper(),
        "fx_rate": round(fx, 4) if fx != 1.0 else None,
        "price_inr": round(price_inr, 2) if price_inr else None,
        "quantity": qty,
        "breakeven_price": round(price * amount_inr / deployed, 4)
        if price and deployed else None,
        "wallet_currency": wallet_ccy,
        "cash_available_inr": round(available, 2),
        "affordable": available >= amount_inr if available else None,
        "shortfall_inr": round(max(0.0, amount_inr - available), 2)
        if available else None,
        "note": ("Tax applies on exit, not on purchase. Your breakeven price "
                 "is above your entry price because fees are sunk on day one."),
    }


def plan_buy_qty(ticker: str, qty: float, price: float,
                 currency: str = "INR") -> dict:
    """plan_buy() for an order stated as quantity and price (the way /buy is
    typed): spend the order value plus its fees, so the plan's quantity is
    the one asked for."""
    value = qty * price * rate_for(currency)
    fees = fees_for(asset_class(ticker, currency), value, "BUY", False)
    return plan_buy(ticker, round(value + fees["total"], 2), price, currency)


# ------------------------------------------------------------ plan a sell
def plan_sell(ticker: str, qty: float, price: float,
              currency: str = "INR", repatriate: bool = True,
              intraday: bool = False) -> dict:
    """You exit at P. Gross G, fees B, tax T, N lands back in your wallet."""
    klass = asset_class(ticker, currency)
    lots = open_lots(ticker)
    held_qty = sum(l["qty"] for l in lots)
    sell_fx = rate_for(currency)
    gross = qty * price * sell_fx              # always rupees from here on
    fees = fees_for(klass, gross, "SELL", intraday,
                    convert_fx=repatriate)

    # Walk the FIFO lots this sale would actually consume
    rem, cost, consumed = qty, 0.0, []
    today = dt.date.today()
    lt_days = long_term_days(klass)
    st_gain = lt_gain = 0.0
    for l in lots:
        if rem <= 1e-9:
            break
        take = min(rem, l["qty"])
        held = (today - dt.date.fromisoformat(l["date"])).days
        buy_fx = rate_for(l.get("currency") or currency, l.get("fx_rate"))
        lot_cost = take * l["price"] * buy_fx
        lot_gain = take * price * sell_fx - lot_cost
        is_lt = held >= lt_days
        if is_lt:
            lt_gain += lot_gain
        else:
            st_gain += lot_gain
        cost += lot_cost
        consumed.append({
            "lot_date": l["date"], "qty": round(take, 6),
            "cost_price": l["price"], "days_held": held,
            "term": "long" if is_lt else "short",
            "gain_inr": round(lot_gain, 2),
            "fx_at_buy": round(buy_fx, 4) if buy_fx != 1.0 else None,
            "days_to_long_term": max(0, lt_days - held) if not is_lt else 0,
        })
        rem -= take

    extra = {}
    crypto_loss_unusable = 0.0
    if klass == "crypto":
        g = st_gain + lt_gain
        if g > 0:
            extra["crypto"] = g
        else:
            # Sec 115BBH: a crypto loss offsets nothing — not other coins,
            # not equity, and it cannot be carried forward. Tax on the rest
            # of the year is unchanged by this sale.
            crypto_loss_unusable = -g
    else:
        if st_gain:
            extra[f"{klass}_st"] = st_gain
        if lt_gain:
            extra[f"{klass}_lt"] = lt_gain
    mt = marginal_tax(extra)
    net = gross - fees["total"] - mt["marginal_tax"]

    # Would waiting for long-term status change the answer?
    waiting = None
    short_lots = [c for c in consumed if c["term"] == "short"]
    if short_lots and klass != "crypto":
        soonest = min(c["days_to_long_term"] for c in short_lots)
        extra_lt = {f"{klass}_lt": st_gain + lt_gain}
        mt_lt = marginal_tax(extra_lt)
        saving = mt["marginal_tax"] - mt_lt["marginal_tax"]
        # Only speak up when the saving is worth the wait. Nagging about Rs 20
        # of tax while a thesis breaks is how tax tails start wagging dogs.
        material = saving >= 200 or (gross and saving / gross >= 0.005)
        if saving > 0 and material:
            waiting = {
                "days_to_wait": soonest,
                "tax_if_sold_now": mt["marginal_tax"],
                "tax_if_long_term": mt_lt["marginal_tax"],
                "saving_inr": round(saving, 2),
                "saving_pct_of_gross": round(100 * saving / gross, 2)
                if gross else 0,
            }

    return {
        "action": "SELL", "ticker": ticker, "asset_class": klass,
        "quantity": qty, "price": price,
        "holding_qty": round(held_qty, 6),
        "enough_held": held_qty + 1e-9 >= qty,
        "gross_proceeds_inr": round(gross, 2),
        "cost_basis_inr": round(cost, 2),
        "gain_inr": round(gross - cost, 2),
        "fees": fees,
        "tax": {
            "marginal_tax_inr": mt["marginal_tax"],
            "short_term_gain_inr": round(st_gain, 2),
            "long_term_gain_inr": round(lt_gain, 2),
            "allowance_left_before_inr": mt["allowance_left_before"],
            "allowance_left_after_inr": mt["allowance_left_after"],
            "crypto_loss_unusable_inr": round(crypto_loss_unusable, 2)
            if crypto_loss_unusable else 0.0,
            "note": ("Marginal: what this sale adds to your FY bill, after "
                     "the Sec 112A allowance and loss set-off."
                     + (" This crypto loss offsets nothing and cannot be "
                        "carried forward (Sec 115BBH)."
                        if crypto_loss_unusable else "")),
        },
        "net_to_wallet_inr": round(net, 2),
        "net_pct_of_gross": round(100 * net / gross, 2) if gross else 0,
        "lots_consumed": consumed,
        "waiting_for_long_term": waiting,
        "currency": (currency or "INR").upper(),
        "fx_rate": round(sell_fx, 4) if sell_fx != 1.0 else None,
        "fx_applied": repatriate and klass == "foreign_equity",
    }


# ----------------------------------------------------------------- output
def _print_buy(p: dict) -> None:
    print("=" * 64)
    print(f"BUY PLAN — {p['ticker']}  ({p['asset_class'].replace('_', ' ')})")
    print("=" * 64)
    print(f"You spend                 Rs {p['you_spend_inr']:>12,.2f}")
    for k, v in p["fees"].items():
        if k != "total" and v:
            print(f"  less {k.replace('_', ' '):<21} Rs {v:>12,.2f}")
    print(f"  TOTAL FEES              Rs {p['fees']['total']:>12,.2f}  "
          f"({p['fee_pct']}%)")
    print("-" * 64)
    print(f"ACTUALLY INVESTED         Rs {p['actually_invested_inr']:>12,.2f}")
    if p["quantity"]:
        print(f"Quantity at Rs {p['price']:,}        {p['quantity']:>12,.4f} units")
        print(f"Your breakeven price      Rs {p['breakeven_price']:>12,.2f} "
              f"(above entry — fees are sunk)")
    if p["cash_available_inr"]:
        tag = "OK" if p["affordable"] else f"SHORT by Rs {p['shortfall_inr']:,.0f}"
        print(f"Wallet ({p['wallet_currency']})              "
              f"Rs {p['cash_available_inr']:>12,.2f}  [{tag}]")
    print("=" * 64)


def _print_sell(p: dict) -> None:
    print("=" * 64)
    print(f"SELL PLAN — {p['ticker']}  ({p['asset_class'].replace('_', ' ')})")
    print("=" * 64)
    if not p["enough_held"]:
        print(f"⚠️  You hold {p['holding_qty']:g}, cannot sell "
              f"{p['quantity']:g}. Figures below assume you could.")
    print(f"Gross proceeds            Rs {p['gross_proceeds_inr']:>12,.2f}")
    print(f"  cost basis (FIFO)       Rs {p['cost_basis_inr']:>12,.2f}")
    print(f"  gain                    Rs {p['gain_inr']:>12,.2f}")
    print("-" * 64)
    for k, v in p["fees"].items():
        if k != "total" and v:
            print(f"  less {k.replace('_', ' '):<21} Rs {v:>12,.2f}")
    print(f"  less TOTAL FEES         Rs {p['fees']['total']:>12,.2f}")
    t = p["tax"]
    print(f"  less TAX (marginal)     Rs {t['marginal_tax_inr']:>12,.2f}")
    if t["short_term_gain_inr"]:
        print(f"      short-term gain     Rs {t['short_term_gain_inr']:>12,.2f}")
    if t["long_term_gain_inr"]:
        print(f"      long-term gain      Rs {t['long_term_gain_inr']:>12,.2f}")
    print(f"      Sec 112A allowance left after: "
          f"Rs {t['allowance_left_after_inr']:,.0f}")
    print("-" * 64)
    print(f"NET INTO YOUR WALLET      Rs {p['net_to_wallet_inr']:>12,.2f}  "
          f"({p['net_pct_of_gross']}% of gross)")
    if p["lots_consumed"]:
        print("\nFIFO lots this sale consumes:")
        for c in p["lots_consumed"]:
            extra = (f", {c['days_to_long_term']}d to long-term"
                     if c["days_to_long_term"] else "")
            print(f"  {c['lot_date']}  {c['qty']:>10,.4f} @ "
                  f"Rs {c['cost_price']:>9,.2f}  {c['term']}-term "
                  f"({c['days_held']}d held{extra})  gain Rs {c['gain_inr']:,.2f}")
    w = p.get("waiting_for_long_term")
    if w:
        print(f"\n⏳ Waiting {w['days_to_wait']} more days makes this "
              f"long-term: tax Rs {w['tax_if_sold_now']:,.0f} -> "
              f"Rs {w['tax_if_long_term']:,.0f}, saving "
              f"Rs {w['saving_inr']:,.0f} ({w['saving_pct_of_gross']}% of gross).")
    print("=" * 64)
    print("Not tax advice. Rates change each Budget; verify with a CA.")


def taxbook_data(fy: str | None = None) -> dict:
    """Everything the tax book shows, as data: the CLI printer below and the
    GUI read the same dict, so the two can never disagree."""
    r = realised_this_fy(fy)
    t = tax_on(r["buckets"])
    return {"fy": r["fy"], "sales": r["sales"], "buckets": r["buckets"],
            "crypto_losses_unusable": r["crypto_losses_unusable"],
            "stcg_inr": round(sum(v for k, v in r["buckets"].items()
                                  if k.endswith("_st")), 2),
            "ltcg_inr": round(sum(v for k, v in r["buckets"].items()
                                  if k.endswith("_lt")), 2),
            "crypto_inr": r["buckets"]["crypto"],
            "tax": t, "allowance_limit": LTCG_112A_ALLOWANCE,
            "wallet": cash_balance()}


def show_taxbook(fy: str | None = None) -> None:
    r = taxbook_data(fy)
    t, bal = r["tax"], r["wallet"]
    print("=" * 64)
    print(f"TAX BOOK — FY {r['fy']}   ({r['sales']} sale(s) recorded)")
    print("=" * 64)
    any_gain = False
    for k, v in r["buckets"].items():
        if abs(v) > 0.01:
            any_gain = True
            print(f"  {k.replace('_', ' '):<24} Rs {v:>12,.2f}")
    if not any_gain:
        print("  No realised gains or losses yet this financial year.")
    print("-" * 64)
    print(f"Estimated tax              Rs {t['total_tax']:>12,.2f}")
    for k, d in t["lines"].items():
        print(f"  {k.replace('_', ' '):<24} Rs {d['taxable']:>12,.2f} "
              f"@ {d['rate_pct']}% = Rs {d['tax']:,.2f}")
    print(f"Sec 112A allowance used    Rs {t['allowance_used']:>12,.2f} "
          f"of Rs {LTCG_112A_ALLOWANCE:,.0f}")
    print(f"Allowance still available  Rs {t['allowance_left']:>12,.2f}")
    if t["unused_st_loss_carry"] or t["unused_lt_loss_carry"]:
        print(f"Losses to carry forward    ST Rs "
              f"{t['unused_st_loss_carry']:,.2f} | LT Rs "
              f"{t['unused_lt_loss_carry']:,.2f}  (8 years)")
    if bal:
        print("-" * 64)
        print("Wallet: " + " | ".join(f"{c} {v:,.2f}" for c, v in bal.items()))
    print("=" * 64)


# ---------------------------------------------------------- real capital
def compute_capital(cap_cfg: dict, invested: float | None,
                    cash: float | None, fallback: float = 25000.0) -> dict:
    """Pure core of effective_capital(): no file, no clock, so it is testable.

    The old system used portfolio VALUE (money already invested) as the
    owner's capital. With ~Rs 24k invested and Rs 1.5 lakh available, a 10%
    slice was Rs 2,400, below the Rs 3,000 ticket floor, and Rs 2-3k orders
    carry ~1.3% round-trip cost, so sound ideas failed the net-profit gate.

    source: auto = investable_inr if set, else wallet + portfolio, else
    portfolio, else the fallback. A forced source that has no data falls
    through the same chain rather than returning zero.
    """
    want = str((cap_cfg or {}).get("source", "auto")).lower()
    inv_cfg = float((cap_cfg or {}).get("investable_inr") or 0)
    reserve = float((cap_cfg or {}).get("reserve_pct") or 0)
    invested = float(invested) if invested else 0.0

    chain = {"auto": ["config", "wallet", "portfolio"],
             "config": ["config", "wallet", "portfolio"],
             "wallet": ["wallet", "portfolio"],
             "portfolio": ["portfolio"]}.get(want, ["config", "wallet",
                                                      "portfolio"])
    capital, source = None, None
    for src in chain:
        if src == "config" and inv_cfg > 0:
            capital, source = inv_cfg, "config"
        elif src == "wallet" and cash is not None:
            capital, source = invested + max(float(cash), 0.0), "wallet"
        elif src == "portfolio" and invested > 0:
            capital, source = invested, "portfolio"
        if capital is not None:
            break
    if capital is None:
        capital, source = float(fallback), "fallback"
    capital *= (1 - max(0.0, min(reserve, 100.0)) / 100)
    return {
        "capital_inr": round(capital),
        "source": source,
        "invested_inr": round(invested),
        "cash_inr": round(cash) if cash is not None else None,
        # money that is neither invested nor sitting in the wallet yet
        "unallocated_inr": round(max(capital - invested
                                     - (cash if cash is not None else 0.0),
                                     0.0)),
        "reserve_pct": reserve,
    }


def effective_capital(fallback: float | None = None) -> dict:
    """THE one capital number. Every consumer calls this; none may read
    portfolio value as capital itself.

    Returns {"capital_inr", "source", "invested_inr", "cash_inr",
    "unallocated_inr", "reserve_pct"}. `fallback` is the module-specific
    assumed_capital_inr, used only when nothing else exists."""
    invested, cash = None, None
    try:
        with open(os.path.join(OUT, "portfolio.json")) as f:
            pj = json.load(f)
        invested = pj.get("market_value_total") or pj.get("invested_total")
        bal = (pj.get("wallet") or {}).get("balances") or {}
        if "INR" in bal:
            cash = float(bal["INR"])
    except Exception:  # noqa: BLE001
        pass
    if cash is None and os.path.exists(PDB):
        try:
            conn = cash_db()
            n = conn.execute("SELECT COUNT(*) FROM cash_txns WHERE "
                             "currency='INR' AND voided_at IS NULL"
                             ).fetchone()[0]
            if n:
                cash = float(cash_balance().get("INR", 0.0))
        except Exception:  # noqa: BLE001
            pass
    if fallback is None:
        fallback = float(CFG.get("ipo", {}).get("assumed_capital_inr", 25000))
    return compute_capital(CFG.get("capital") or {}, invested, cash,
                           fallback)


def ticket_for(capital_inr: float, alloc_pct: float | None,
               section: str = "trade", cfg: dict | None = None) -> dict:
    """Order size for one idea: capital x its own alloc_pct, floored at
    min_ticket_inr, capped at the per-trade allocation limit.

    The cap is the owner's choice, not a quality gate: an idea whose alloc_pct
    exceeds it is still shown, with the full-size and capped figures. When the
    cap sits below the floor (small capital) the floor wins."""
    cfg = CFG if cfg is None else cfg
    floor = float(cfg.get("min_ticket_inr", 3000))
    cap_pct = float(cfg.get("max_alloc_pct_per_invest", 15)
                    if section == "invest"
                    else cfg.get("max_alloc_pct_per_trade", 10))
    if not alloc_pct or alloc_pct <= 0:
        return {"ticket_inr": float(
            cfg.get("costs", {}).get("assumed_ticket_inr", floor)),
            "full_inr": None, "capped": False, "cap_pct": cap_pct}
    full = capital_inr * alloc_pct / 100
    hi = capital_inr * cap_pct / 100
    ticket = max(floor, min(full, hi))
    return {"ticket_inr": round(ticket), "full_inr": round(full),
            "capped": full > hi + 0.5 and alloc_pct > cap_pct,
            "cap_pct": cap_pct}


def keep_it_baseline(ticket_inr: float, hold_days: int,
                     rate_pct: float | None = None,
                     slab_pct: float | None = None) -> dict:
    """What the same money earns in a liquid fund for the same holding
    period, after tax at the owner's slab. Python computes it, never the
    analyst."""
    rate = float(C.get("liquid_fund_rate_pct", 6.5)
                 if rate_pct is None else rate_pct)
    slab = float(TAX.get("intraday_slab_pct", 31.2)
                 if slab_pct is None else slab_pct)
    days = max(int(hold_days or 0), 1)
    gross = ticket_inr * rate / 100 * days / 365
    net = gross * (1 - slab / 100)
    return {"amount_inr": round(ticket_inr), "days": days, "rate_pct": rate,
            "slab_pct": slab, "gross_inr": round(gross, 2),
            "after_tax_inr": round(net, 2)}


def save_capital() -> dict:
    cap = effective_capital()
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "capital.json"), "w") as f:
        json.dump(cap, f, indent=1)
    print(f"[plan] planning capital Rs {cap['capital_inr']:,} "
          f"({cap['source']}) | invested Rs {cap['invested_inr']:,} | "
          f"unallocated Rs {cap['unallocated_inr']:,}")
    return cap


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


def enrich_report() -> None:
    """Attach a rupee-exact deployment block to every idea in today's report."""
    path = report_path()
    if not os.path.exists(path):
        print(f"[plan] no {os.path.basename(path)}")
        return
    with open(path) as f:
        rep = json.load(f)
    bal = cash_balance()
    inr = bal.get("INR", 0.0)
    n = 0
    for i in rep.get("ideas", []):
        # costs.py already sized the ticket from real capital; fall back to
        # sizing it here so a report that skipped costs.py still agrees.
        amt = i.get("ticket_inr") or ticket_for(
            effective_capital()["capital_inr"], i.get("alloc_pct"),
            i.get("section", "trade"))["ticket_inr"]
        ccy = i.get("currency", "INR")
        entry = (i.get("entry_zone") or [None, None])[1]
        buy = plan_buy(i["ticker"], amt, entry, ccy,
                       intraday=(i.get("section") == "short"))
        exitp = {}
        if entry and i.get("target_1") and buy.get("quantity"):
            # Project the exit as if the whole position were sold at target
            gross = buy["quantity"] * i["target_1"]
            klass = asset_class(i["ticker"], ccy)
            sf = fees_for(klass, gross, "SELL",
                          intraday=(i.get("section") == "short"))
            gain = gross - buy["actually_invested_inr"]
            horizon_lt = (i.get("section") in ("invest", "value"))
            key = (f"{klass}_lt" if horizon_lt and klass != "crypto"
                   else ("crypto" if klass == "crypto" else f"{klass}_st"))
            mt = marginal_tax({key: max(gain, 0.0)})
            net = gross - sf["total"] - mt["marginal_tax"]
            exitp = {
                "at_target_gross_inr": round(gross, 2),
                "exit_fees_inr": sf["total"],
                "exit_tax_inr": mt["marginal_tax"],
                "net_back_inr": round(net, 2),
                "net_profit_inr": round(net - amt, 2),
                "net_profit_pct": round(100 * (net - amt) / amt, 2) if amt else 0,
            }
        i["deployment"] = {
            "you_spend_inr": buy["you_spend_inr"],
            "entry_fees_inr": buy["fees"]["total"],
            "actually_invested_inr": buy["actually_invested_inr"],
            "quantity": buy["quantity"],
            "breakeven_price": buy["breakeven_price"],
            "affordable": (inr >= amt) if inr else None,
            **exitp,
        }
        n += 1
    rep["wallet"] = {"balances": bal,
                     "inr_available": round(inr, 2)}
    with open(path, "w") as f:
        json.dump(rep, f, indent=1)
    print(f"[plan] deployment math added to {n} idea(s); wallet INR "
          f"{inr:,.2f}")


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else "taxbook"
    if cmd == "buy" and len(a) >= 3:
        _print_buy(plan_buy(a[1].upper(), float(a[2]),
                            float(a[3]) if len(a) > 3 else None,
                            "USD" if (len(a) > 4 and a[4].upper() == "USD")
                            else "INR"))
    elif cmd == "sell" and len(a) >= 4:
        _print_sell(plan_sell(a[1].upper(), float(a[2]), float(a[3]),
                              "USD" if (len(a) > 4 and a[4].upper() == "USD")
                              else "INR"))
    elif cmd == "enrich":
        enrich_report()
    elif cmd == "capital":
        save_capital()
    else:
        show_taxbook(a[1] if len(a) > 1 else None)
