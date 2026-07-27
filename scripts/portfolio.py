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
"""


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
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
    return t + ".NS", "INR"      # default: assume NSE


def yahoo_sym(ticker: str) -> str:
    t = ticker.upper()
    return t + "-USD" if t in CRYPTO else t


# --------------------------------------------------------- command parser
HELP = (
    "<b>Portfolio commands</b>\n"
    "<code>/buy TICKER QTY PRICE [trade|invest|crypto] [YYYY-MM-DD]</code>\n"
    "  e.g. <code>/buy RELIANCE 12 1418 invest</code>\n"
    "<code>/sell TICKER QTY PRICE [YYYY-MM-DD]</code>\n"
    "  e.g. <code>/sell RELIANCE 12 1495</code>\n"
    "<code>/holdings</code> — positions, P&amp;L, tax timing\n"
    "<code>/list [n]</code> — recent transactions with IDs\n"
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

        conn = db()
        conn.execute(
            """INSERT INTO txns (txn_date, ticker, side, qty, price, purpose,
               currency, note, created) VALUES (?,?,?,?,?,?,?,?,?)""",
            (date, ticker, side, qty, price, purpose, currency, "",
             dt.datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        tid = conn.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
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
        else:
            msg += "\nUse /holdings to see the updated portfolio."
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
                try:
                    s = yahoo_sym(p["ticker"])
                    c = (data[s]["Close"] if len(syms) > 1
                         else data["Close"]).dropna()
                    p["last_price"] = round(float(c.iloc[-1]), 4)
                    p["market_value"] = round(p["last_price"] * p["qty"], 2)
                    p["unrealized_pct"] = round(
                        (p["last_price"] / p["avg_cost"] - 1) * 100, 2)
                    p["unrealized_amt"] = round(
                        p["market_value"] - p["invested"], 2)
                except Exception:  # noqa: BLE001
                    p["last_price"] = None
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
               if p.get("last_price") else "price unavailable")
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


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "export"
    if cmd == "poll":
        poll()
    elif cmd == "show":
        print(holdings_message())
    else:
        export()
