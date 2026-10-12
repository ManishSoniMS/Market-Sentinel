#!/usr/bin/env python3
"""
Portfolio ledger — YOUR real holdings, registered over Telegram.

  portfolio.py poll      read new Telegram messages, execute commands, reply
  portfolio.py export    write out/portfolio.json (input for the analyst)
  portfolio.py show      print holdings table to stdout

Design notes
------------
* The ledger is a TRANSACTION LOG (txns table). Positions are always derived
  from it with FIFO lots, so history can never drift out of sync.
* FIFO matches Indian equity tax treatment, which lets the system tell you
  how many days remain until a lot turns long-term (LTCG 12.5% vs STCG 20%).
* Only messages from TELEGRAM_CHAT_ID are accepted. Anything else is ignored.

Telegram commands
-----------------
  /buy  TICKER QTY PRICE [trade|invest|crypto] [YYYY-MM-DD]
  /sell TICKER QTY PRICE [YYYY-MM-DD]
  /holdings                  current positions + P&L
  /list [n]                  recent transactions with IDs
  /delete ID                 remove a transaction (fix a mistake)
  /undo                      remove the most recent transaction
  /help
"""
import datetime as dt
import json
import os
import re
import sqlite3
import sys

import requests
import yaml
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "portfolio.db")
load_dotenv(os.path.join(ROOT, ".env"))

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = str(os.environ.get("TELEGRAM_CHAT_ID", ""))
API = f"https://api.telegram.org/bot{TOKEN}"

with open(os.path.join(ROOT, "config.yaml")) as f:
    CFG = yaml.safe_load(f)

CRYPTO = {"BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS txns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  txn_date TEXT, ticker TEXT, side TEXT, qty REAL, price REAL,
  purpose TEXT, currency TEXT, note TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS pmeta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS symbol_map (ticker TEXT PRIMARY KEY, yahoo TEXT);
CREATE TABLE IF NOT EXISTS manual_px (
  ticker TEXT PRIMARY KEY, price REAL, as_of TEXT);
"""


_PLAN_MOD = None


def _plan():
    """Load scripts/plan.py once per process (it is not an installed package)."""
    global _PLAN_MOD
    if _PLAN_MOD is None:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "plan", os.path.join(ROOT, "scripts", "plan.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PLAN_MOD = mod
    return _PLAN_MOD


MIGRATIONS = [
    # (table, column, definition) — additive only, so an existing database
    # upgrades in place without touching a single stored row.
    ("txns", "fx_rate", "REAL"),
]


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
    for table, col, decl in MIGRATIONS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            conn.commit()
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------------------- utilities
def load_universe() -> tuple[set, set]:
    ind, us = set(), set()
    try:
        import csv
        p = os.path.join(ROOT, CFG["universe_india"])
        if os.path.exists(p):
            ind = {r["ticker"].upper() for r in csv.DictReader(open(p))}
        p = os.path.join(ROOT, CFG["universe_us"])
        if os.path.exists(p):
            us = {r["ticker"].upper() for r in csv.DictReader(open(p))}
    except Exception:  # noqa: BLE001
        pass
    return ind, us


IND_UNI, US_UNI = load_universe()


def normalize(ticker: str) -> tuple[str, str]:
    """Return (yahoo_ticker, currency)."""
    t = ticker.strip().upper()
    if t in CRYPTO or t.endswith("-USD"):
        return (t if t.endswith("-USD") else t), "USD"
    if "." in t:
        return t, "INR" if t.endswith((".NS", ".BO")) else "USD"
    if t + ".NS" in IND_UNI:
        return t + ".NS", "INR"
    if t in US_UNI:
        return t, "USD"
    # Unknown symbol. Defaulting to NSE used to look harmless, but guessing
    # the WRONG market silently changes the asset class, the long-term
    # holding period (365 vs 730 days), the tax rate and the FX treatment.
    # An unknown ticker is a question, not an assumption.
    if KNOWN_US_HINTS and t in KNOWN_US_HINTS:
        return t, "USD"
    return t + ".NS", "INR"      # last resort: assume NSE


# Common US symbols so an empty/stale universe cache cannot silently turn a
# US holding into an Indian one. Not a universe — just a guard rail.
KNOWN_US_HINTS = {
    "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "META", "NVDA", "TSLA", "NFLX",
    "AMD", "INTC", "AVGO", "ORCL", "CRM", "ADBE", "COST", "WMT", "JPM", "V",
    "MA", "UNH", "JNJ", "PG", "KO", "PEP", "DIS", "BRK-B", "XOM", "CVX",
    "VOO", "VTI", "SPY", "QQQ", "IVV", "VT", "VXUS", "SCHD", "ARKK", "SMH",
}


def market_is_ambiguous(raw: str) -> bool:
    """True when we had to GUESS the exchange — the caller should say so."""
    t = (raw or "").strip().upper()
    if t in CRYPTO or t.endswith("-USD") or "." in t:
        return False
    return not (t + ".NS" in IND_UNI or t in US_UNI or t in KNOWN_US_HINTS)


def yahoo_sym(ticker: str) -> str:
    t = ticker.upper()
    row = db().execute("SELECT yahoo FROM symbol_map WHERE ticker=?",
                       (t,)).fetchone()
    if row and row["yahoo"]:
        return row["yahoo"]
    return t + "-USD" if t in CRYPTO else t


def symbol_candidates(ticker: str) -> list[str]:
    """Yahoo sometimes serves an NSE name only under .BO, or not at all.
    Try the sensible variants before giving up on a real holding."""
    base = yahoo_sym(ticker)
    out = [base]
    if base.endswith(".NS"):
        out.append(base[:-3] + ".BO")
    elif base.endswith(".BO"):
        out.append(base[:-3] + ".NS")
    return out


def manual_price(ticker: str) -> tuple[float, str] | None:
    r = db().execute("SELECT price, as_of FROM manual_px WHERE ticker=?",
                     (ticker.upper(),)).fetchone()
    return (r["price"], r["as_of"]) if r else None


# --------------------------------------------------------- command parser
def get_meta(key: str, default: str = "") -> str:
    row = db().execute("SELECT v FROM pmeta WHERE k=?", (key,)).fetchone()
    return row["v"] if row and row["v"] else default


def set_meta(key: str, value: str) -> None:
    conn = db()
    conn.execute("INSERT OR REPLACE INTO pmeta VALUES (?,?)", (key, value))
    conn.commit()


HELP = (
    "<b>Portfolio commands</b>\n"
    "<code>/buy TICKER QTY PRICE [trade|invest|crypto] [YYYY-MM-DD]</code>\n"
    "  e.g. <code>/buy RELIANCE 12 1418 invest</code>\n"
    "<code>/sell TICKER QTY PRICE [YYYY-MM-DD]</code>\n"
    "  e.g. <code>/sell RELIANCE 12 1495</code>\n"
    "<code>/holdings</code> — positions, P&amp;L, tax timing\n"
    "<code>/list [n]</code> — recent transactions with IDs\n"
    "<code>/wallet</code> — cash balance + tax position this FY\n"
    "<code>/deposit 25000</code> · <code>/withdraw 5000</code> — set cash\n"
    "<code>/alias TICKER YAHOOSYM</code> — fix a broken price feed\n"
    "<code>/price TICKER VALUE</code> — manual price if no feed exists\n"
    "<code>/fx</code> · <code>/fx 88.50</code> — USD/INR used for US trades\n"
    "<code>/delete ID</code> — remove a transaction\n"
    "<code>/undo</code> — remove the last transaction\n\n"
    "Back-dating works: add the date to register older buys.\n"
    "Purpose defaults to <i>trade</i>; use <i>invest</i> for long-term."
)

NUM = r"([0-9]+(?:\.[0-9]+)?)"
RE_TRADE = re.compile(
    r"^/?(buy|sell)\s+([A-Za-z0-9َ.\-&]+)\s+" + NUM + r"\s*(?:@|at)?\s*" + NUM
    + r"(?:\s+(trade|invest|crypto))?(?:\s+(\d{4}-\d{2}-\d{2}))?\s*$",
    re.IGNORECASE,
)


def handle(text: str) -> str:
    text = (text or "").strip()
    low = text.lower()

    if low.startswith("/help") or low in ("help", "/start"):
        return HELP

    if low.startswith("/holdings") or low.startswith("/portfolio"):
        return holdings_message()

    if low.startswith("/list"):
        n = 10
        m = re.search(r"(\d+)", low)
        if m:
            n = min(int(m.group(1)), 30)
        conn = db()
        rows = conn.execute(
            "SELECT * FROM txns ORDER BY txn_date DESC, id DESC LIMIT ?", (n,)
        ).fetchall()
        if not rows:
            return "No transactions registered yet. Try /help"
        out = ["<b>Recent transactions</b>"]
        for r in rows:
            out.append(
                f"#{r['id']} {r['txn_date']} <b>{r['side']}</b> "
                f"{r['ticker']} {r['qty']:g} @ {r['price']:g} "
                f"[{r['purpose']}]"
            )
        return "\n".join(out)

    if low.startswith("/delete") or low.startswith("/undo"):
        conn = db()
        if low.startswith("/undo"):
            row = conn.execute(
                "SELECT * FROM txns ORDER BY id DESC LIMIT 1").fetchone()
        else:
            m = re.search(r"(\d+)", low)
            if not m:
                return "Usage: /delete ID  (see /list for IDs)"
            row = conn.execute(
                "SELECT * FROM txns WHERE id=?", (int(m.group(1)),)).fetchone()
        if not row:
            return "No matching transaction found."
        conn.execute("DELETE FROM txns WHERE id=?", (row["id"],))
        conn.commit()
        return (f"🗑 Removed #{row['id']}: {row['side']} {row['ticker']} "
                f"{row['qty']:g} @ {row['price']:g}")

    if low.startswith("/alias"):
        parts = text.split()
        if len(parts) != 3:
            return ("Usage: <code>/alias TATASIL.NS TATASILV.NS</code>\n"
                    "Maps your ticker to the symbol Yahoo actually serves.")
        tk, ys = parts[1].upper(), parts[2].upper()
        conn = db()
        conn.execute("INSERT OR REPLACE INTO symbol_map VALUES (?,?)", (tk, ys))
        conn.commit()
        return (f"🔗 {tk} will now price from <b>{ys}</b>.\n"
                f"Run /holdings to confirm it resolves.")

    if low.startswith("/price"):
        parts = text.split()
        if len(parts) != 3:
            return ("Usage: <code>/price TATASIL.NS 118.40</code>\n"
                    "Sets a manual price when no feed exists. Used only if "
                    "every live source fails.")
        tk = parts[1].upper()
        try:
            val = float(parts[2])
        except ValueError:
            return "Price must be a number, e.g. /price TATASIL.NS 118.40"
        conn = db()
        conn.execute("INSERT OR REPLACE INTO manual_px VALUES (?,?,?)",
                     (tk, val, dt.date.today().isoformat()))
        conn.commit()
        return (f"📝 Manual price for {tk}: {val}\n"
                f"<i>Update it periodically — stale manual prices make P&amp;L "
                f"and risk figures wrong.</i>")

    if low.startswith("/fx"):
        _p = _plan()
        parts = text.split()
        if len(parts) == 1:
            r = _p.fx_rate()
            man = get_meta("fx_manual")
            return (f"💱 <b>USD/INR {r['usd_inr']:,.4f}</b>\n"
                    f"Source: {r['source']} ({r['as_of'][:16]})"
                    + (f"\n📌 Manual override active: {man}" if man else "")
                    + "\n\n<i>Indian tax law values a foreign-share trade at "
                      "the SBI TTBR of the last day of the PRECEDING month. "
                      "Set it with <code>/fx 88.50</code> before registering "
                      "a US trade and your ITR figures will reconcile "
                      "exactly.</i>")
        if parts[1].lower() in ("off", "clear", "auto", "0"):
            set_meta("fx_manual", "")
            return "💱 Manual rate cleared — live USD/INR will be used."
        try:
            val = float(parts[1])
        except ValueError:
            return "Usage: <code>/fx 88.50</code>, or <code>/fx off</code>"
        if not 30 < val < 300:
            return (f"⚠️ {val} is not a plausible USD/INR rate. "
                    f"Nothing changed.")
        set_meta("fx_manual", str(val))
        return (f"💱 Manual USD/INR set to <b>{val:,.4f}</b>\n"
                f"It will be stamped on every US trade you register from now "
                f"on. Clear it with <code>/fx off</code>.")

    if low.startswith(("/deposit", "/withdraw", "/wallet", "/cash")):
        _p = _plan()
        if low.startswith(("/wallet", "/cash")):
            bal = _p.cash_balance()
            if not bal:
                return ("👛 Wallet is empty.\n"
                        "Tell it what you have: <code>/deposit 25000</code> "
                        "or <code>/deposit 300 usd</code>")
            lines = ["👛 <b>WALLET</b>"]
            for ccy, v in bal.items():
                sym = "₹" if ccy == "INR" else "$"
                lines.append(f"  {ccy}: {sym}{v:,.2f}")
            tb = _p.realised_this_fy()
            tx = _p.tax_on(tb["buckets"])
            lines.append(f"\n🧾 FY {tb['fy']}: estimated tax so far "
                         f"₹{tx['total_tax']:,.0f}")
            lines.append(f"Sec 112A allowance left: "
                         f"₹{tx['allowance_left']:,.0f} of ₹1,25,000")
            return "\n".join(lines)
        parts = text.split()
        if len(parts) < 2:
            return ("Usage: <code>/deposit 25000</code> (INR) or "
                    "<code>/deposit 300 usd</code>")
        try:
            amt = float(parts[1])
        except ValueError:
            return "Amount must be a number, e.g. /deposit 25000"
        ccy = (parts[2].upper() if len(parts) > 2 else "INR")
        if ccy not in ("INR", "USD"):
            return "Currency must be INR or USD."
        signed = amt if low.startswith("/deposit") else -amt
        _p.record_cash(signed, ccy,
                       "DEPOSIT" if signed > 0 else "WITHDRAW",
                       " ".join(parts[3:]))
        bal = _p.cash_balance()
        sym = "₹" if ccy == "INR" else "$"
        return (f"👛 {'Added' if signed > 0 else 'Removed'} {sym}{amt:,.2f} "
                f"{ccy}\nBalance: "
                + " | ".join(f"{c} {v:,.2f}" for c, v in bal.items()))

    m = RE_TRADE.match(text)
    if m:
        side, raw_tkr, qty, price, purpose, date = m.groups()
        ticker, currency = normalize(raw_tkr)
        qty, price = float(qty), float(price)
        purpose = (purpose or ("crypto" if currency == "USD"
                               and raw_tkr.upper() in CRYPTO else "trade")).lower()
        date = date or dt.date.today().isoformat()
        side = side.upper()

        if side == "SELL":
            _lots = lots_for(ticker)
            if _lots:
                purpose = _lots[0]["purpose"]
            held = position_qty(ticker)
            if qty > held + 1e-9:
                return (f"⚠️ You hold {held:g} of {ticker}, cannot sell "
                        f"{qty:g}. Register the buy first, or use /list.")

        # Stamp the FX rate used, so a dollar cost basis stays reconcilable
        # years later even when the rupee has moved.
        fx_used = None
        try:
            if currency.upper() == "USD":
                manual = get_meta("fx_manual")
                fx_used = (float(manual) if manual
                           else _plan().rate_for(currency))
        except Exception:  # noqa: BLE001
            pass
        conn = db()
        conn.execute(
            """INSERT INTO txns (txn_date, ticker, side, qty, price, purpose,
               currency, note, created, fx_rate)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (date, ticker, side, qty, price, purpose, currency, "",
             dt.datetime.now().isoformat(timespec="seconds"), fx_used),
        )
        conn.commit()
        tid = conn.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
        # Mirror the trade into the cash ledger so the wallet stays true.
        cash_line = ""
        try:
            _pl = _plan()
            # The wallet is kept in rupees, so a dollar trade converts first.
            gross = qty * price * _pl.rate_for(currency, fx_used)
            klass = _pl.asset_class(ticker, currency)
            f = _pl.fees_for(klass, gross, side)
            if side == "BUY":
                _pl.record_cash(-(gross + f["total"]), "INR", "BUY",
                                f"{ticker} x{qty:g}", date)
                cash_line = (f"\n👛 Cash out ₹{gross + f['total']:,.2f} "
                             f"(incl. ₹{f['total']:,.2f} fees)")
            else:
                _pl.record_cash(gross - f["total"], "INR", "SELL",
                                f"{ticker} x{qty:g}", date)
                cash_line = (f"\n👛 Cash in ₹{gross - f['total']:,.2f} "
                             f"(after ₹{f['total']:,.2f} fees)")
            b = _pl.cash_balance().get("INR")
            if b is not None:
                cash_line += f" | wallet ₹{b:,.2f}"
                if b < 0:
                    cash_line += " ⚠️ negative — /deposit to set your balance"
        except Exception:  # noqa: BLE001
            pass
        sym = "₹" if currency == "INR" else "$"
        value = qty * price
        msg = (f"✅ <b>Registered #{tid}</b>\n"
               f"{side} {ticker} — {qty:g} @ {sym}{price:g} "
               f"= {sym}{value:,.2f}\n"
               f"Purpose: {purpose} | Date: {date}")
        if side == "SELL":
            r = realized_for_sale(ticker, qty, price, date)
            if r:
                msg += (f"\n📊 Realized: {sym}{r['pnl']:,.2f} "
                        f"({r['pct']:+.2f}%) | "
                        f"{r['stcg_qty']:g} short-term, "
                        f"{r['ltcg_qty']:g} long-term")
            msg += cash_line
        else:
            msg += cash_line + "\nUse /holdings to see the updated portfolio."
        if market_is_ambiguous(raw_tkr):
            # Say it out loud rather than quietly book a US stock as Indian.
            msg += (f"\n⚠️ <b>Assumed NSE</b> — I could not find "
                    f"<code>{raw_tkr.upper()}</code> in either universe, "
                    f"so it is booked as <code>{ticker}</code> in rupees "
                    f"(365-day long-term). If this is a US holding, "
                    f"<code>/delete {tid}</code> and re-enter the exact "
                    f"symbol — the exchange decides the tax rate and the "
                    f"730-day holding period.")
        return msg

    if low.startswith(("/buy", "/sell", "buy ", "sell ")):
        return ("❌ Could not parse that.\n"
                "Format: <code>/buy TICKER QTY PRICE [trade|invest] "
                "[YYYY-MM-DD]</code>\n"
                "Example: <code>/buy TATAMOTORS 15 682.5 trade</code>")
    return ""      # not a portfolio command → stay silent


# ------------------------------------------------------------ FIFO engine
def lots_for(ticker: str) -> list[dict]:
    """Open FIFO lots for one ticker."""
    conn = db()
    rows = conn.execute(
        "SELECT * FROM txns WHERE ticker=? ORDER BY txn_date, id", (ticker,)
    ).fetchall()
    lots: list[dict] = []
    for r in rows:
        if r["side"] == "BUY":
            lots.append({"date": r["txn_date"], "qty": r["qty"],
                         "price": r["price"], "purpose": r["purpose"],
                         "currency": r["currency"]})
        else:
            remaining = r["qty"]
            while remaining > 1e-9 and lots:
                take = min(remaining, lots[0]["qty"])
                lots[0]["qty"] -= take
                remaining -= take
                if lots[0]["qty"] <= 1e-9:
                    lots.pop(0)
    return lots


def position_qty(ticker: str) -> float:
    return sum(l["qty"] for l in lots_for(ticker))


def realized_for_sale(ticker: str, qty: float, price: float,
                      date: str) -> dict | None:
    """P&L of a just-registered sale, using the lots it consumed."""
    conn = db()
    rows = conn.execute(
        "SELECT * FROM txns WHERE ticker=? ORDER BY txn_date, id", (ticker,)
    ).fetchall()
    lots: list[dict] = []
    result = None
    for r in rows:
        if r["side"] == "BUY":
            lots.append({"date": r["txn_date"], "qty": r["qty"],
                         "price": r["price"]})
            continue
        remaining, cost, stcg_q, ltcg_q = r["qty"], 0.0, 0.0, 0.0
        sell_d = dt.date.fromisoformat(r["txn_date"])
        while remaining > 1e-9 and lots:
            take = min(remaining, lots[0]["qty"])
            cost += take * lots[0]["price"]
            held_days = (sell_d - dt.date.fromisoformat(lots[0]["date"])).days
            if held_days >= 365:
                ltcg_q += take
            else:
                stcg_q += take
            lots[0]["qty"] -= take
            remaining -= take
            if lots[0]["qty"] <= 1e-9:
                lots.pop(0)
        proceeds = r["qty"] * r["price"]
        result = {
            "pnl": proceeds - cost,
            "pct": (proceeds / cost - 1) * 100 if cost else 0.0,
            "stcg_qty": stcg_q, "ltcg_qty": ltcg_q,
        }
    return result


def realized_summary() -> dict:
    """All-time realized P&L across every ticker."""
    conn = db()
    tickers = [r["ticker"] for r in
               conn.execute("SELECT DISTINCT ticker FROM txns")]
    total, wins, losses = 0.0, 0, 0
    for t in tickers:
        rows = conn.execute(
            "SELECT * FROM txns WHERE ticker=? ORDER BY txn_date, id", (t,)
        ).fetchall()
        lots: list[dict] = []
        for r in rows:
            if r["side"] == "BUY":
                lots.append({"date": r["txn_date"], "qty": r["qty"],
                             "price": r["price"]})
                continue
            remaining, cost = r["qty"], 0.0
            while remaining > 1e-9 and lots:
                take = min(remaining, lots[0]["qty"])
                cost += take * lots[0]["price"]
                lots[0]["qty"] -= take
                remaining -= take
                if lots[0]["qty"] <= 1e-9:
                    lots.pop(0)
            pnl = r["qty"] * r["price"] - cost
            total += pnl
            wins += 1 if pnl > 0 else 0
            losses += 1 if pnl <= 0 else 0
    return {"realized_pnl": round(total, 2), "sales_won": wins,
            "sales_lost": losses}


# ------------------------------------------------------------- positions
def positions(with_prices: bool = True) -> list[dict]:
    conn = db()
    tickers = [r["ticker"] for r in
               conn.execute("SELECT DISTINCT ticker FROM txns")]
    out = []
    for t in tickers:
        lots = lots_for(t)
        if not lots:
            continue
        qty = sum(l["qty"] for l in lots)
        cost = sum(l["qty"] * l["price"] for l in lots)
        avg = cost / qty if qty else 0
        oldest = min(l["date"] for l in lots)
        today = dt.date.today()
        held = (today - dt.date.fromisoformat(oldest)).days
        # nearest lot that will turn long-term
        to_ltcg = None
        for l in sorted(lots, key=lambda x: x["date"]):
            d = 365 - (today - dt.date.fromisoformat(l["date"])).days
            if d > 0:
                to_ltcg = d if to_ltcg is None else min(to_ltcg, d)
        out.append({
            "ticker": t, "qty": round(qty, 6), "avg_cost": round(avg, 4),
            "invested": round(cost, 2), "purpose": lots[-1]["purpose"],
            "currency": lots[0]["currency"], "first_buy": oldest,
            "days_held": held,
            "days_to_ltcg": to_ltcg,
            "lots": len(lots),
        })

    if with_prices and out:
        try:
            import yfinance as yf
            syms = [yahoo_sym(p["ticker"]) for p in out]
            data = yf.download(syms, period="5d", interval="1d",
                               group_by="ticker", progress=False,
                               auto_adjust=True)
            for p in out:
                px, source = None, None
                for cand in symbol_candidates(p["ticker"]):
                    try:
                        if cand in getattr(data, "columns", []) or True:
                            c = (data[cand]["Close"] if len(syms) > 1
                                 else data["Close"]).dropna()
                            if len(c):
                                px = float(c.iloc[-1])
                                source = ("live" if cand == yahoo_sym(p["ticker"])
                                          else f"live:{cand}")
                                break
                    except Exception:  # noqa: BLE001
                        continue
                if px is None:                       # single-symbol retry
                    for cand in symbol_candidates(p["ticker"]):
                        try:
                            h = yf.download(cand, period="5d", interval="1d",
                                            progress=False, auto_adjust=True)
                            if hasattr(h.columns, "levels"):
                                h.columns = h.columns.get_level_values(0)
                            c = h["Close"].dropna()
                            if len(c):
                                px, source = float(c.iloc[-1]), f"live:{cand}"
                                break
                        except Exception:  # noqa: BLE001
                            continue
                if px is None:                       # manual override
                    mp = manual_price(p["ticker"])
                    if mp:
                        px, source = mp[0], f"manual({mp[1]})"
                if px is not None:
                    p["last_price"] = round(px, 4)
                    p["price_source"] = source
                    p["market_value"] = round(px * p["qty"], 2)
                    p["unrealized_pct"] = round(
                        (px / p["avg_cost"] - 1) * 100, 2)
                    p["unrealized_amt"] = round(
                        p["market_value"] - p["invested"], 2)
                else:
                    p["last_price"] = None
                    p["price_source"] = "UNRESOLVED"
                    print(f"[portfolio] ⚠️  no price for {p['ticker']} "
                          f"(tried {symbol_candidates(p['ticker'])}) — "
                          f"use /alias or /price to fix")
        except Exception as e:  # noqa: BLE001
            print(f"[portfolio] price fetch failed: {e}")

    total_mv = sum(p.get("market_value") or p["invested"] for p in out)
    for p in out:
        mv = p.get("market_value") or p["invested"]
        p["weight_pct"] = round(100 * mv / total_mv, 1) if total_mv else 0
    return sorted(out, key=lambda p: p["weight_pct"], reverse=True)


# --------------------------------------------------------------- reports
def holdings_message() -> str:
    pos = positions()
    if not pos:
        return ("📭 No holdings registered yet.\n\n" + HELP)
    inr = [p for p in pos if p["currency"] == "INR"]
    invested = sum(p["invested"] for p in pos)
    mv = sum(p.get("market_value") or p["invested"] for p in pos)
    unreal = mv - invested
    lines = [
        f"💼 <b>YOUR PORTFOLIO</b> ({len(pos)} positions)",
        f"Invested {invested:,.0f} → Value {mv:,.0f} "
        f"(<b>{unreal:+,.0f}</b>, {100*unreal/invested if invested else 0:+.2f}%)",
        "",
    ]
    for p in pos:
        sym = "₹" if p["currency"] == "INR" else "$"
        up = p.get("unrealized_pct")
        arrow = "🟢" if (up or 0) > 0 else ("🔴" if up is not None else "⚪")
        lines.append(
            f"{arrow} <b>{p['ticker']}</b> [{p['purpose']}] {p['weight_pct']}%\n"
            f"   {p['qty']:g} @ {sym}{p['avg_cost']:,.2f} → "
            + (f"{sym}{p['last_price']:,.2f} ({up:+.2f}%, "
               f"{sym}{p['unrealized_amt']:+,.0f})"
               + (f" <i>[{p['price_source']}]</i>"
                  if p.get("price_source", "live") != "live" else "")
               if p.get("last_price")
               else "⚠️ NO PRICE — /alias or /price to fix")
        )
        if p["purpose"] == "invest" and p["days_to_ltcg"]:
            lines.append(
                f"   🧾 {p['days_to_ltcg']}d to long-term "
                f"(tax 20.8% → 13%)")
    r = realized_summary()
    if r["sales_won"] or r["sales_lost"]:
        lines.append(
            f"\n📊 Realized to date: <b>{r['realized_pnl']:+,.0f}</b> "
            f"({r['sales_won']}W/{r['sales_lost']}L sales)")
    return "\n".join(lines)


def _wallet_snapshot() -> dict:
    try:
        _p = _plan()
        tb = _p.realised_this_fy()
        tx = _p.tax_on(tb["buckets"])
        return {"balances": _p.cash_balance(), "fy": tb["fy"],
                "tax_so_far_inr": tx["total_tax"],
                "allowance_left_inr": tx["allowance_left"]}
    except Exception:  # noqa: BLE001
        return {}


def export() -> None:
    os.makedirs(OUT, exist_ok=True)
    pos = positions()
    invested = sum(p["invested"] for p in pos)
    mv = sum(p.get("market_value") or p["invested"] for p in pos)
    data = {
        "as_of": dt.date.today().isoformat(),
        "positions": pos,
        "invested_total": round(invested, 2),
        "market_value_total": round(mv, 2),
        "unrealized_total": round(mv - invested, 2),
        "unrealized_pct": round(100 * (mv - invested) / invested, 2)
        if invested else 0,
        "realized": realized_summary(),
        "concentration_top": pos[0]["weight_pct"] if pos else 0,
        "unresolved_prices": [p["ticker"] for p in pos
                              if p.get("price_source") == "UNRESOLVED"],
        "wallet": _wallet_snapshot(),
    }
    with open(os.path.join(OUT, "portfolio.json"), "w") as f:
        json.dump(data, f, indent=1)
    print(f"[portfolio] exported {len(pos)} positions")


# --------------------------------------------------------------- polling
def send(text: str) -> None:
    try:
        requests.post(f"{API}/sendMessage",
                      json={"chat_id": CHAT, "text": text,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True},
                      timeout=30)
    except Exception as e:  # noqa: BLE001
        print(f"[portfolio] reply failed: {e}")


def poll() -> None:
    conn = db()
    row = conn.execute("SELECT v FROM pmeta WHERE k='offset'").fetchone()
    offset = int(row["v"]) if row else 0
    try:
        r = requests.get(f"{API}/getUpdates",
                         params={"offset": offset + 1, "timeout": 10},
                         timeout=30)
        updates = r.json().get("result", [])
    except Exception as e:  # noqa: BLE001
        print(f"[portfolio] poll failed: {e}")
        return
    handled = 0
    for u in updates:
        offset = max(offset, u["update_id"])
        msg = u.get("message") or u.get("edited_message") or {}
        if str(msg.get("chat", {}).get("id")) != CHAT:
            continue          # ignore anyone who is not you
        reply = handle(msg.get("text", ""))
        if reply:
            send(reply)
            handled += 1
    conn.execute("INSERT OR REPLACE INTO pmeta VALUES ('offset', ?)",
                 (str(offset),))
    conn.commit()
    print(f"[portfolio] {len(updates)} updates, {handled} commands handled")


def check() -> None:
    """Diagnostic: prove what is registered and whether prices resolve."""
    print("=" * 58)
    print("PORTFOLIO LEDGER CHECK")
    print("=" * 58)
    print(f"Database : {DB}")
    if not os.path.exists(DB):
        print("❌ No ledger file yet — nothing has been registered.")
        print("   Send /buy ... to the bot, then run: portfolio.py poll")
        return
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM txns").fetchone()["c"]
    print(f"Transactions registered: {n}")
    if not n:
        print("❌ Ledger exists but is EMPTY.")
        print("   Likely cause: 'portfolio.py poll' has not run since you")
        print("   sent the message. Run it now: python3 scripts/portfolio.py poll")
        return

    off = conn.execute("SELECT v FROM pmeta WHERE k='offset'").fetchone()
    print(f"Telegram poll offset: {off['v'] if off else 'never polled'}")
    print("-" * 58)
    print("TRANSACTIONS (newest first)")
    for r in conn.execute(
            "SELECT * FROM txns ORDER BY txn_date DESC, id DESC LIMIT 15"):
        print(f"  #{r['id']:<4} {r['txn_date']}  {r['side']:<4} "
              f"{r['ticker']:<16} {r['qty']:>10g} @ {r['price']:>10g}  "
              f"[{r['purpose']}]  registered {r['created'][:16]}")

    print("-" * 58)
    print("DERIVED POSITIONS (FIFO) + PRICE RESOLUTION")
    pos = positions(with_prices=False)
    ok_px, bad_px = [], []
    try:
        import yfinance as yf
        for p in pos:
            sym = yahoo_sym(p["ticker"])
            try:
                h = yf.download(sym, period="5d", interval="1d",
                                progress=False, auto_adjust=True)
                if hasattr(h.columns, "levels"):
                    h.columns = h.columns.get_level_values(0)
                px = float(h["Close"].dropna().iloc[-1])
                p["_px"] = px
                ok_px.append(p["ticker"])
            except Exception:  # noqa: BLE001
                p["_px"] = None
                bad_px.append(p["ticker"])
    except Exception as e:  # noqa: BLE001
        print(f"  (price check skipped: {e})")

    for p in pos:
        px = p.get("_px")
        sym = "₹" if p["currency"] == "INR" else "$"
        line = (f"  {p['ticker']:<16} {p['qty']:>10g} @ {sym}{p['avg_cost']:<10g}"
                f" invested {sym}{p['invested']:<12,.2f} [{p['purpose']}]"
                f" held {p['days_held']}d")
        if p.get("days_to_ltcg"):
            line += f" | {p['days_to_ltcg']}d to long-term"
        print(line)
        if px is not None:
            pnl = (px / p["avg_cost"] - 1) * 100
            print(f"      ✅ price resolves: {sym}{px:,.2f} ({pnl:+.2f}%)")
        elif "_px" in p:
            print(f"      ❌ NO PRICE for {yahoo_sym(p['ticker'])} — P&L and "
                  f"stop tracking will not work for this holding.")
            print(f"         Fix: check the Yahoo symbol, then re-register "
                  f"with the exact ticker (e.g. /delete ID then /buy ...).")

    print("-" * 58)
    exp = os.path.join(OUT, "portfolio.json")
    if os.path.exists(exp):
        age_h = (dt.datetime.now().timestamp()
                 - os.path.getmtime(exp)) / 3600
        print(f"Analyst export: out/portfolio.json ({age_h:.1f}h old)")
    else:
        print("Analyst export: MISSING — run: python3 scripts/portfolio.py export")
    print(f"Summary: {len(pos)} open positions, "
          f"{len(ok_px)} priced OK, {len(bad_px)} unpriced")
    if bad_px:
        print(f"⚠️  Unpriced: {', '.join(bad_px)}")
    print("=" * 58)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "export"
    if cmd == "poll":
        poll()
    elif cmd == "show":
        print(holdings_message())
    elif cmd == "check":
        check()
    else:
        export()
