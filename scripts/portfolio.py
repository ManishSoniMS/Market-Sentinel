#!/usr/bin/env python3
"""
Portfolio ledger — YOUR real holdings, registered over Telegram.

  portfolio.py poll      read new Telegram messages, execute commands, reply
  portfolio.py export    write out/portfolio.json (input for the analyst)
  portfolio.py show      print holdings table to stdout
  portfolio.py listen    long-poll Telegram and answer within seconds

Design notes
------------
* The ledger is a TRANSACTION LOG (txns table). Positions are always derived
  from it with FIFO lots, so history can never drift out of sync.
* FIFO matches Indian equity tax treatment, which lets the system tell you
  how many days remain until a lot turns long-term (LTCG 12.5% vs STCG 20%).
* Only messages from TELEGRAM_CHAT_ID are accepted. Anything else is ignored.

Telegram commands
-----------------
  /buy  TICKER QTY PRICE [trade|invest|crypto|ipo] [YYYY-MM-DD]
  /sell TICKER QTY PRICE [YYYY-MM-DD]
  /holdings                  current positions + P&L
  /list [n]                  recent transactions with IDs
  /delete ID [confirm]       void an entry (soft delete, two steps)
  /undo                      void the most recent trade and its cash row
  /restore ID                un-void; IDs are T12 trade, C5 cash, I3 IPO
  /ipo [applied NAME AMT | released NAME | allotted NAME QTY PRICE]
  /des /fa /rv /gp /hp /eqs /wei /most /eco /ern /n /port /dvd /ask
                             Sentinel Terminal (scripts/terminal.py)
  /help
"""
import datetime as dt
import html
import json
import os
import re
import sqlite3
import sys

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "portfolio.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
load_dotenv(os.path.join(ROOT, ".env"))

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = str(os.environ.get("TELEGRAM_CHAT_ID", ""))
API = f"https://api.telegram.org/bot{TOKEN}"

CFG = load_config()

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


_IPO_MOD = None


def _ipo():
    """Load scripts/ipo.py once per process (open-application bookkeeping)."""
    global _IPO_MOD
    if _IPO_MOD is None:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "ipo", os.path.join(ROOT, "scripts", "ipo.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _IPO_MOD = mod
    return _IPO_MOD


MIGRATIONS = [
    # (table, column, definition) — additive only, so an existing database
    # upgrades in place without touching a single stored row.
    ("txns", "fx_rate", "REAL"),
    # Soft delete + trade<->cash link. cash_txns is created by plan.py, so a
    # column is only added once its table exists (plan.ensure_columns covers
    # the other order).
    ("txns", "voided_at", "TEXT"),
    ("cash_txns", "voided_at", "TEXT"),
    ("cash_txns", "txn_id", "INTEGER"),
]


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
    for table, col, decl in MIGRATIONS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if have and col not in have:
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


def held_prices(tickers: list, getter=None) -> dict:
    """{yahoo symbol: last close} for holdings: the primary symbols in one
    batched read, then the alternatives of the ones that did not resolve.
    `getter(symbols) -> {symbol: close}` is injectable for tests."""
    if getter is None:
        import prices

        def getter(syms):
            return prices.last_close(syms)
    last = dict(getter([yahoo_sym(t) for t in tickers]) or {})
    alt = [c for t in tickers if yahoo_sym(t) not in last
           for c in symbol_candidates(t)[1:]]
    if alt:
        last.update(getter(alt) or {})
    return last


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


# ---------------------------------------------------------------- registry
# ONE list drives /help, /help <command>, the Telegram "/" menu and the
# drift test. HELP used to be a hand-written string and had already fallen
# behind the real command set; a command that is not here fails a test.
GROUPS = ["Trades", "Cash & wallet", "IPO", "Analysis", "Terminal", "Prices",
          "Corrections", "Help"]

COMMANDS = [
    dict(command="buy", group="Trades",
         args="TICKER QTY PRICE [trade|invest|crypto|ipo] [YYYY-MM-DD]",
         summary="Register a purchase",
         detail="Books the trade and mirrors the cash (fees included) into "
                "the wallet. Purpose defaults to trade; invest changes the "
                "hold window and tax timing; add a date to back-date.",
         example="/buy RELIANCE 12 1418 invest"),
    dict(command="sell", group="Trades",
         args="TICKER QTY PRICE [YYYY-MM-DD]",
         summary="Register a sale (FIFO matched)",
         detail="Matches the oldest lots first, shows realised P&L and the "
                "short/long-term split, and credits the wallet net of fees.",
         example="/sell RELIANCE 12 1495"),
    dict(command="holdings", aliases=["portfolio"], group="Trades",
         args="", summary="Positions, P&L, tax timing",
         detail="Derived from the ledger with FIFO lots. Voided trades are "
                "excluded.",
         example="/holdings"),
    dict(command="wallet", aliases=["cash"], group="Cash & wallet",
         args="", summary="Cash balance and this FY's tax position",
         detail="Balances per currency plus the estimated tax so far and the "
                "Sec 112A allowance left.",
         example="/wallet"),
    dict(command="deposit", group="Cash & wallet", args="AMOUNT [usd]",
         summary="Add cash to the wallet",
         detail="Sets or tops up the balance the affordability checks use. "
                "A mistaken deposit is fixed with /delete C<id>.",
         example="/deposit 25000"),
    dict(command="withdraw", group="Cash & wallet", args="AMOUNT [usd]",
         summary="Record a withdrawal",
         detail="Reduces the wallet. Reverse a mistake with /delete C<id>.",
         example="/withdraw 5000"),
    dict(command="fx", group="Cash & wallet", args="[RATE|off]",
         summary="USD/INR rate used for US trades",
         detail="Without an argument shows the rate and source. A rate "
                "stamps every US trade you register next (SBI TTBR of the "
                "last day of the preceding month); off returns to live spot.",
         example="/fx 88.50"),
    dict(command="ipo", group="IPO",
         args="[applied NAME AMT | released NAME | allotted NAME QTY PRICE "
              "| doc NAME URL | why NAME]",
         summary="IPO applications and the budget they hold",
         detail="/ipo lists open applications. applied records one and "
                "blocks the budget; released frees it; allotted closes it "
                "and books the shares with purpose ipo. doc NAME URL gives "
                "the next run the offer document (RHP PDF, or the SEBI page "
                "that frames it) when it cannot be found itself. why NAME "
                "shows each step of the document lookup. A mistaken "
                "application is removed with /delete I<id>.",
         example="/ipo allotted TESTCO 55 271"),
    dict(command="diagnose", group="Analysis", args="",
         summary="Why is my portfolio at a loss?",
         detail="Per holding: the market's share of the P&L (beta times the "
                "benchmark over the same holding window) and the pick's "
                "share, then a three-line summary. Rupee parts add up to "
                "the total.",
         example="/diagnose"),
    dict(command="card", group="Analysis", args="TICKER",
         summary="Full idea card from today's report",
         detail="Renders the card for a ticker from today's India or US "
                "report. An idea the system did not endorse (YOUR CALL) is "
                "marked NOT ENDORSED with the rule it failed.",
         example="/card TEJASNET.NS"),
    dict(command="alias", group="Prices", args="TICKER YAHOOSYM",
         summary="Fix a broken price feed",
         detail="Maps your ticker to the symbol Yahoo actually serves.",
         example="/alias TATASIL.NS TATASILV.NS"),
    dict(command="price", group="Prices", args="TICKER VALUE",
         summary="Manual price when no feed exists",
         detail="Used only if every live source fails. Keep it fresh; stale "
                "prices make P&L and risk wrong.",
         example="/price TATASIL.NS 118.40"),
    dict(command="list", group="Corrections",
         args="[N|trades|cash|ipo|voided]",
         summary="Recent entries across all ledgers",
         detail="Newest first, with prefixed IDs: T = trade, C = cash, "
                "I = IPO application. Filters: trades (t), cash (c), "
                "ipo (i), voided (v) to review deletions. Default 10.",
         example="/list cash"),
    dict(command="delete", group="Corrections", args="ID [confirm]",
         summary="Void an entry (two steps, reversible)",
         detail="/delete T12 previews the entry; /delete T12 confirm voids "
                "it, and a trade's linked cash row with it. A bare number "
                "means a trade. Nothing is erased from disk. A BUY with "
                "later sales is refused until those sales are voided.",
         example="/delete T12 confirm"),
    dict(command="restore", group="Corrections", args="ID",
         summary="Un-void an entry",
         detail="Reverses /delete or /undo, including the trade's cash row.",
         example="/restore T12"),
    dict(command="undo", group="Corrections", args="",
         summary="Void the last trade and its cash",
         detail="No confirm step: it shows what it removed and /restore "
                "reverses it. Refused if later sales depend on the trade.",
         example="/undo"),
    dict(command="des", group="Terminal", args="TICKER",
         summary="Description: price, range, P/E, results date, holding",
         detail="Name, sector, market cap, price, 52-week range, P/E, P/B, "
                "dividend yield, next results date and your holding. Cache "
                "first; the reply says how old the data is.",
         example="/des RELIANCE"),
    dict(command="fa", group="Terminal", args="TICKER",
         summary="Financials: 4-5 year table and durability score",
         detail="Revenue, net income, margins and operating cash flow by "
                "year, ROE, debt/equity and the durability components.",
         example="/fa HDFCBANK"),
    dict(command="rv", group="Terminal", args="TICKER",
         summary="Relative value against same-industry names",
         detail="Same-industry names in the universe ranked by P/E with P/B, "
                "ROE and growth; shows where the ticker sits.",
         example="/rv HDFCBANK"),
    dict(command="gp", group="Terminal", args="TICKER [3m|6m|1y]",
         summary="Price chart with 20/50/200-day averages and levels",
         detail="Sends a small chart image. Without matplotlib it replies "
                "with the averages and the nearest support and resistance as "
                "text.",
         example="/gp RELIANCE 3m"),
    dict(command="hp", group="Terminal", args="TICKER",
         summary="Last 10 sessions: close, change, volume vs average",
         detail="Ten sessions of closes with the daily change and volume "
                "against its 20-day average.",
         example="/hp TCS"),
    dict(command="eqs", group="Terminal",
         args="[value|quality|momentum|dividend|near52wlow|results]",
         summary="Screens over the universe",
         detail="value is the value.py screen; quality, dividend and "
                "near52wlow read dossiers and the price cache; momentum is "
                "the shortlist; results is earnings.json. No argument lists "
                "the screens.",
         example="/eqs value"),
    dict(command="wei", group="Terminal", args="",
         summary="World indices, FX, commodities, BTC and regimes",
         detail="Indices, USD/INR, gold, silver, crude, BTC and the regime "
                "state with breadth for India and the US.",
         example="/wei"),
    dict(command="most", group="Terminal", args="",
         summary="Top gainers, losers and volume spikes",
         detail="From the price cache of the last morning scan, per market.",
         example="/most"),
    dict(command="eco", group="Terminal", args="",
         summary="This week's economic and results calendar",
         detail="The Sunday week-ahead calendar plus results due within "
                "seven days; holdings are marked.",
         example="/eco"),
    dict(command="ern", group="Terminal", args="TICKER",
         summary="Last results, price reaction and computed stance",
         detail="Growth figures and stance from the latest report, and the "
                "price reaction from earnings.json.",
         example="/ern KEC"),
    dict(command="n", group="Terminal", args="TICKER",
         summary="Cached headlines that mention the company",
         detail="Searches the headlines the morning run already fetched; no "
                "new request.",
         example="/n HDFCBANK"),
    dict(command="port", group="Terminal", args="",
         summary="Portfolio risk: contribution vs weight, VaR, stress tests",
         detail="From risk.json: volatility, VaR, risk contribution against "
                "weight, factor shares and scenario losses.",
         example="/port"),
    dict(command="dvd", group="Terminal", args="TICKER",
         summary="Dividend history and yield",
         detail="Yield from the dossier, history from yfinance on a cache "
                "miss (cached a week).",
         example="/dvd ITC"),
    dict(command="ask", group="Terminal", args="TICKER question",
         summary="One short Claude answer (off by default, capped daily)",
         detail="The only terminal command that uses Claude and therefore "
                "Pro usage. Off unless terminal.ask_enabled is true; capped "
                "by terminal.ask_daily_limit.",
         example="/ask INFY why did it fall today"),
    dict(command="help", aliases=["start"], group="Help",
         args="[command|cli]", summary="This list, or detail for one command",
         detail="/help lists every command by group; /help delete shows one; "
                "/help cli lists the terminal commands.",
         example="/help delete"),
]

# changes: "" read-only | "data" writes the ledger/out | "sends" messages you
CLI_COMMANDS = [
    dict(cmd="bash scripts/run_daily.sh [--force]", changes="data",
         summary="Full India run (07:15 IST)"),
    dict(cmd="bash scripts/run_us.sh [--force]", changes="data",
         summary="US run, gated by the NYSE clock"),
    dict(cmd="bash scripts/run_weekly.sh", changes="data",
         summary="Sunday review"),
    dict(cmd="python3 tests/run_tests.py [-v] [name]", changes="",
         summary="Self-tests"),
    dict(cmd="bash scripts/doctor.sh", changes="",
         summary="Environment, delivery and self-test"),
    dict(cmd="python3 scripts/market_calendar.py us", changes="",
         summary="Next US sessions in IST"),
    dict(cmd="python3 scripts/plan.py buy TICKER AMOUNT [PRICE usd]",
         changes="", summary="Fee and tax plan for a buy"),
    dict(cmd="python3 scripts/plan.py sell TICKER QTY PRICE", changes="",
         summary="Net proceeds after fees and tax"),
    dict(cmd="python3 scripts/plan.py taxbook [FY]", changes="",
         summary="Realised gains and tax this FY"),
    dict(cmd="python3 scripts/portfolio.py list [n|trades|cash|ipo|voided]",
         changes="", summary="Entries across all ledgers"),
    dict(cmd="python3 scripts/portfolio.py delete ID [--yes]", changes="data",
         summary="Preview, or void with --yes (writer device only)"),
    dict(cmd="python3 scripts/portfolio.py restore ID", changes="data",
         summary="Un-void (writer device only)"),
    dict(cmd="python3 scripts/portfolio.py check", changes="",
         summary="Ledger and price-resolution diagnostic"),
    dict(cmd="python3 scripts/portfolio.py set-menu", changes="sends",
         summary="Push the command menu to Telegram (re-run when commands change)"),
    dict(cmd="python3 scripts/portfolio.py listen", changes="data",
         summary="Answer Telegram commands within seconds (writer device)"),
    dict(cmd="python3 scripts/terminal.py des|fa|rv|gp|hp|eqs|wei|most|eco|ern|n|port|dvd",
         changes="", summary="Terminal commands from a shell"),
    dict(cmd="python3 scripts/attribution.py diagnose", changes="",
         summary="Why the portfolio is at a loss: market vs picks"),
    dict(cmd="python3 scripts/plan.py capital", changes="data",
         summary="Write out/capital.json (the one planning-capital number)"),
    dict(cmd="python3 scripts/lifecycle.py show", changes="",
         summary="Ranked durability table"),
    dict(cmd="bash scripts/gui.sh", changes="data",
         summary="Start the local GUI server (docs/gui.md)"),
    dict(cmd="python3 scripts/gui_server.py serve|token|routes",
         changes="data", summary="GUI server, its token and its API routes"),
    dict(cmd="python3 scripts/archive_reports.py", changes="data",
         summary="Snapshot today's reports for the GUI (run scripts do it)"),
    dict(cmd="python3 scripts/send_telegram.py test|resend", changes="sends",
         summary="Delivery test / re-send the last report"),
]


def command_names() -> set:
    names = set()
    for c in COMMANDS:
        names.add(c["command"])
        names.update(c.get("aliases", []))
    return names


def render_help() -> str:
    out = ["<b>Commands</b> — <code>/help NAME</code> for detail, "
           "<code>/help cli</code> for the terminal"]
    for g in GROUPS:
        rows = [c for c in COMMANDS if c["group"] == g]
        if not rows:
            continue
        out.append(f"\n<b>{g}</b>")
        for c in rows:
            out.append(f"/{c['command']} — {c['summary']}")
    out.append("\nIDs: <code>T</code> trade, <code>C</code> cash, "
               "<code>I</code> IPO application; a bare number is a trade.")
    return "\n".join(out)


def render_help_for(name: str) -> str:
    import difflib
    key = name.strip().lstrip("/").lower()
    if key == "cli":
        return render_cli_help()
    for c in COMMANDS:
        if key == c["command"] or key in c.get("aliases", []):
            return (f"<b>/{c['command']}</b> {html.escape(c['args'])}\n"
                    f"{html.escape(c['detail'])}\n"
                    f"e.g. <code>{html.escape(c['example'])}</code>")
    close = difflib.get_close_matches(key, sorted(command_names()), n=4,
                                      cutoff=0.5)
    return (f"No command named <code>{html.escape(key)}</code>."
            + (" Closest: " + ", ".join(f"/{c}" for c in close) if close
               else " See /help."))


def render_cli_help() -> str:
    out = ["<b>Terminal commands</b> (✏️ changes data, 📤 sends to Telegram)"]
    for c in CLI_COMMANDS:
        mark = {"data": "✏️ ", "sends": "📤 "}.get(c["changes"], "")
        out.append(f"{mark}<code>{html.escape(c['cmd'])}</code>\n"
                   f"   {html.escape(c['summary'])}")
    return "\n".join(out)


def menu_payload() -> dict:
    """Bot API setMyCommands body: one entry per command (not alias)."""
    return {"commands": [
        {"command": c["command"].lower(),
         "description": c["summary"][:256]} for c in COMMANDS]}


def set_menu() -> str:
    payload = menu_payload()
    try:
        r = requests.post(f"{API}/setMyCommands", json=payload, timeout=30)
        return r.text
    except Exception as e:  # noqa: BLE001
        return f"setMyCommands failed: {e}"


NUM = r"([0-9]+(?:\.[0-9]+)?)"
RE_TRADE = re.compile(
    r"^/?(buy|sell)\s+([A-Za-z0-9َ.\-&]+)\s+" + NUM + r"\s*(?:@|at)?\s*" + NUM
    + r"(?:\s+(trade|invest|crypto|ipo))?(?:\s+(\d{4}-\d{2}-\d{2}))?\s*$",
    re.IGNORECASE,
)


def handle(text: str) -> str:
    text = (text or "").strip()
    low = text.lower()

    first = low.split()[0].split("@")[0] if low.split() else ""
    if first == "/help":
        rest = text.split(None, 1)
        return render_help_for(rest[1]) if len(rest) > 1 else render_help()
    if low in ("help", "/start"):
        return render_help()

    tr = _terminal().answer(text)
    if tr is not None:
        return tr.text

    if low.startswith("/holdings") or low.startswith("/portfolio"):
        return holdings_message()

    if first == "/diagnose":
        return diagnose_message()

    if first == "/card":
        parts = text.split()
        if len(parts) < 2:
            return "Usage: <code>/card TICKER</code> (from today's report)"
        return card_message(parts[1])

    if first == "/list":
        rest = text.split(None, 1)
        return list_entries(rest[1].strip() if len(rest) > 1 else "")

    if first == "/delete":
        parts = text.split()
        if len(parts) < 2:
            return "Usage: <code>/delete T12</code> (see /list for IDs)"
        return delete_entry(parts[1],
                            confirm=len(parts) > 2
                            and parts[2].lower() == "confirm")

    if first == "/restore":
        parts = text.split()
        if len(parts) < 2:
            return "Usage: <code>/restore T12</code> (see /list voided)"
        return restore_entry(parts[1])

    if first == "/undo":
        return undo_last()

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

    if low == "/ipo" or low.startswith("/ipo "):
        return handle_ipo(text)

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
                                f"{ticker} x{qty:g}", date, txn_id=tid)
                cash_line = (f"\n👛 Cash out ₹{gross + f['total']:,.2f} "
                             f"(incl. ₹{f['total']:,.2f} fees)")
            else:
                _pl.record_cash(gross - f["total"], "INR", "SELL",
                                f"{ticker} x{qty:g}", date, txn_id=tid)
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
                "Format: <code>/buy TICKER QTY PRICE [trade|invest|crypto|ipo] "
                "[YYYY-MM-DD]</code>\n"
                "Example: <code>/buy TATAMOTORS 15 682.5 trade</code>")
    return ""      # not a portfolio command → stay silent


# ------------------------------------------- one ID scheme, three ledgers
# T12 trade (txns), C5 cash entry (cash_txns), I3 IPO application (JSON).
# A bare number means a trade, so /delete 12 still does what it always did.
# Deleting is SOFT: voided_at is stamped, nothing leaves the disk, and every
# reader skips voided rows. A deleted trade used to leave its cash mirror
# behind (nothing linked them), so the wallet stayed debited for a purchase
# that no longer existed; cash_txns.txn_id now carries the link.
ID_RE = re.compile(r"^([TCItci])?(\d+)$")
UNLINKED_WARNING = ("Cash entry for this trade was recorded before linking "
                    "existed. Check /list cash and delete it separately if "
                    "needed.")
READER_MSG = ("This device is a reader. The phone is the writer; a change "
              "made here would be overwritten on the next sync.")


def parse_id(tok: str) -> tuple | None:
    m = ID_RE.match((tok or "").strip())
    if not m:
        return None
    return (m.group(1) or "T").upper(), int(m.group(2))


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _ledger():
    """Connection with both ledgers present and fully migrated."""
    conn = db()
    conn.executescript(_plan().CASH_SCHEMA)
    _plan().ensure_columns(conn)
    return conn


def _sym(ccy: str) -> str:
    return "₹" if (ccy or "INR") == "INR" else "$"


def get_entry(conn, kind: str, n: int) -> dict | None:
    if kind == "T":
        r = conn.execute("SELECT * FROM txns WHERE id=?", (n,)).fetchone()
    elif kind == "C":
        r = conn.execute("SELECT * FROM cash_txns WHERE id=?", (n,)).fetchone()
    else:
        r = next((a for a in _ipo()._read_apps() if a.get("id") == n), None)
        return ({"kind": "I", "id": n, "row": r,
                 "voided_at": r.get("voided_at")} if r else None)
    if r is None:
        return None
    row = dict(r)
    return {"kind": kind, "id": n, "row": row, "voided_at": row["voided_at"]}


def _cash_link(conn, trade_id: int) -> int | None:
    r = conn.execute("SELECT id FROM cash_txns WHERE txn_id=? ORDER BY id "
                     "LIMIT 1", (trade_id,)).fetchone()
    return r["id"] if r else None


def entry_line(conn, e: dict) -> str:
    r, k, tag = e["row"], e["kind"], f"{e['kind']}{e['id']}"
    void = f" 🗑{e['voided_at'][:10]}" if e["voided_at"] else ""
    if k == "T":
        link = _cash_link(conn, e["id"])
        return (f"<code>{tag}</code> {r['txn_date']} {r['side']} "
                f"{html.escape(r['ticker'])} {r['qty']:g}@{r['price']:g} "
                f"[{r['purpose']}] {_sym(r['currency'])}"
                f"{r['qty'] * r['price']:,.0f}"
                + (f" →C{link}" if link else "") + void)
    if k == "C":
        note = f" {html.escape(r['note'])}" if r["note"] else ""
        return (f"<code>{tag}</code> {r['txn_date']} {r['kind']}{note} "
                f"{_sym(r['currency'])}{r['amount']:+,.2f}"
                + (f" ←T{r['txn_id']}" if r["txn_id"] else "") + void)
    return (f"<code>{tag}</code> {r['applied_on']} IPO "
            f"{html.escape(str(r['name']))} ₹{r['amount_blocked']:,.0f} "
            f"until {r['release_by']} [{r.get('status', 'open')}]" + void)


def list_entries(arg: str = "") -> str:
    a = (arg or "").strip().lower()
    n, kinds, only_voided = 10, {"T", "C", "I"}, False
    if a.isdigit():
        n = max(1, min(int(a), 50))
    elif a in ("trades", "trade", "t"):
        kinds = {"T"}
    elif a in ("cash", "c"):
        kinds = {"C"}
    elif a in ("ipo", "i"):
        kinds = {"I"}
    elif a in ("voided", "v"):
        only_voided = True
    elif a:
        return ("Usage: <code>/list [N|trades|cash|ipo|voided]</code>")
    conn = _ledger()
    entries = ledger_entries(conn, kinds, only_voided, n)
    if not entries:
        return ("Nothing voided." if only_voided
                else "No entries yet. Try /help")
    title = "Voided entries" if only_voided else "Recent entries"
    return "\n".join([f"<b>{title}</b>"]
                     + [entry_line(conn, e) for e in entries])


def ledger_entries(conn, kinds: set, only_voided: bool, n: int) -> list:
    """The newest `n` entries across the chosen ledgers, as entry dicts.
    /list and the GUI ledger both read this, so their IDs always match."""
    flt = "IS NOT NULL" if only_voided else "IS NULL"
    items = []
    if "T" in kinds:
        for r in conn.execute(
                f"SELECT * FROM txns WHERE voided_at {flt} "
                "ORDER BY txn_date DESC, id DESC LIMIT ?", (n,)):
            items.append(((r["txn_date"], r["created"] or "", r["id"]),
                          {"kind": "T", "id": r["id"], "row": dict(r),
                           "voided_at": r["voided_at"]}))
    if "C" in kinds:
        for r in conn.execute(
                f"SELECT * FROM cash_txns WHERE voided_at {flt} "
                "ORDER BY txn_date DESC, id DESC LIMIT ?", (n,)):
            items.append(((r["txn_date"], r["created"] or "", r["id"]),
                          {"kind": "C", "id": r["id"], "row": dict(r),
                           "voided_at": r["voided_at"]}))
    if "I" in kinds:
        for r in _ipo()._read_apps():
            if bool(r.get("voided_at")) == only_voided:
                items.append(((r["applied_on"], "", r["id"]),
                              {"kind": "I", "id": r["id"], "row": r,
                               "voided_at": r.get("voided_at")}))
    items.sort(key=lambda x: x[0], reverse=True)
    return [e for _k, e in items[:n]]


def _unmatched(rows: list) -> dict:
    """Replay FIFO over date-ordered rows; {sell_id: qty with no lot}."""
    lots, short = [], {}
    for r in rows:
        if r["side"] == "BUY":
            lots.append(r["qty"])
            continue
        rem = r["qty"]
        while rem > 1e-9 and lots:
            take = min(rem, lots[0])
            lots[0] -= take
            rem -= take
            if lots[0] <= 1e-9:
                lots.pop(0)
        if rem > 1e-9:
            short[r["id"]] = rem
    return short


def _live_rows(conn, ticker: str) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
        "ORDER BY txn_date, id", (ticker,))]


def _fifo_block(conn, row: dict, voiding: bool) -> str | None:
    """Refuse a change that would leave a sale with nothing to match."""
    rows = _live_rows(conn, row["ticker"])
    base = _unmatched(rows)
    if voiding:
        if row["side"] != "BUY":
            return None
        after = _unmatched([r for r in rows if r["id"] != row["id"]])
    else:
        if row["side"] != "SELL":
            return None
        after = _unmatched(sorted(rows + [row],
                                  key=lambda r: (r["txn_date"], r["id"])))
    broke = {i: q for i, q in after.items() if q > base.get(i, 0) + 1e-9}
    if not broke:
        return None
    if voiding:
        sold = {r["id"]: r["qty"] for r in rows}
        deps = ", ".join(f"T{i} sold {sold[i]:g}" for i in sorted(broke))
        return (f"T{row['id']} bought {row['qty']:g} {row['ticker']}; "
                f"{deps} of them. Delete "
                + " and ".join(f"T{i}" for i in sorted(broke)) + " first.")
    return (f"Restoring T{row['id']} would sell more {row['ticker']} than "
            f"you hold. Restore the BUY it relies on first.")


def _void_trade(conn, tid: int) -> list:
    """Void a trade and its linked cash rows in ONE database transaction."""
    ts = _now()
    cash_ids = [r["id"] for r in conn.execute(
        "SELECT id FROM cash_txns WHERE txn_id=? AND voided_at IS NULL",
        (tid,))]
    with conn:
        conn.execute("UPDATE txns SET voided_at=? WHERE id=? AND "
                     "voided_at IS NULL", (ts, tid))
        conn.execute("UPDATE cash_txns SET voided_at=? WHERE txn_id=? AND "
                     "voided_at IS NULL", (ts, tid))
    return cash_ids


def _balance_line() -> str:
    bal = _plan().cash_balance()
    if not bal:
        return "Wallet: empty"
    txt = " | ".join(f"{c} {_sym(c)}{v:,.2f}" for c, v in bal.items())
    neg = any(v < 0 for v in bal.values())
    return f"Wallet: {txt}" + (" ⚠️ negative" if neg else "")


def _trade_void_reply(conn, e: dict, verb: str) -> str:
    r = e["row"]
    cash_ids = _void_trade(conn, e["id"])
    linked = _cash_link(conn, e["id"])
    msg = [f"🗑 {verb} <b>T{e['id']}</b>: {r['side']} {html.escape(r['ticker'])} "
           f"{r['qty']:g} @ {r['price']:g}"]
    if cash_ids:
        msg.append("Cash mirror voided: "
                   + ", ".join(f"C{i}" for i in cash_ids))
    elif not linked:
        msg.append("⚠️ " + UNLINKED_WARNING)
    msg.append(_balance_line())
    msg.append(f"Reverse with <code>/restore T{e['id']}</code>")
    return "\n".join(msg)


def delete_entry(tok: str, confirm: bool = False) -> str:
    pid = parse_id(tok)
    if not pid:
        return ("Usage: <code>/delete T12</code> · IDs start with T, C or I "
                "(see /list)")
    kind, n = pid
    conn = _ledger()
    e = get_entry(conn, kind, n)
    tag = f"{kind}{n}"
    if not e:
        return f"No entry {tag}. See /list."
    if e["voided_at"]:
        return (f"{tag} is already voided ({e['voided_at'][:16]}). "
                f"<code>/restore {tag}</code> brings it back.")
    if kind == "T":
        block = _fifo_block(conn, e["row"], voiding=True)
        if block:
            return "⛔ " + block
    if not confirm:
        lines = [f"<b>Delete {tag}?</b>", entry_line(conn, e)]
        if kind == "T":
            link = _cash_link(conn, n)
            lines.append(f"Its cash row C{link} is voided with it." if link
                         else "⚠️ " + UNLINKED_WARNING)
        elif kind == "C" and e["row"].get("txn_id"):
            lines.append(f"Linked to T{e['row']['txn_id']}; the trade stays.")
        lines.append(f"Confirm: <code>/delete {tag} confirm</code>")
        lines.append("Nothing is erased; /restore undoes it.")
        return "\n".join(lines)
    if kind == "T":
        return _trade_void_reply(conn, e, "Voided")
    if kind == "C":
        with conn:
            conn.execute("UPDATE cash_txns SET voided_at=? WHERE id=?",
                         (_now(), n))
        return (f"🗑 Voided <b>{tag}</b> ({e['row']['kind']} "
                f"{_sym(e['row']['currency'])}{e['row']['amount']:+,.2f})\n"
                f"{_balance_line()}\nReverse with <code>/restore {tag}</code>")
    _ipo().set_application_voided(n, True)
    return (f"🗑 Voided <b>{tag}</b> (IPO {html.escape(str(e['row']['name']))}"
            f"); it no longer holds the IPO budget.\n"
            f"Reverse with <code>/restore {tag}</code>")


def restore_entry(tok: str) -> str:
    pid = parse_id(tok)
    if not pid:
        return "Usage: <code>/restore T12</code> (see /list voided)"
    kind, n = pid
    conn = _ledger()
    e = get_entry(conn, kind, n)
    tag = f"{kind}{n}"
    if not e:
        return f"No entry {tag}. See /list voided."
    if not e["voided_at"]:
        return f"{tag} is not voided."
    if kind == "T":
        block = _fifo_block(conn, e["row"], voiding=False)
        if block:
            return "⛔ " + block
        with conn:
            conn.execute("UPDATE txns SET voided_at=NULL WHERE id=?", (n,))
            # only the cash rows voided WITH the trade, not ones deleted alone
            conn.execute("UPDATE cash_txns SET voided_at=NULL WHERE "
                         "txn_id=? AND voided_at=?", (n, e["voided_at"]))
    elif kind == "C":
        with conn:
            conn.execute("UPDATE cash_txns SET voided_at=NULL WHERE id=?",
                         (n,))
    else:
        _ipo().set_application_voided(n, False)
    return f"♻️ Restored <b>{tag}</b>.\n" + (
        _balance_line() if kind != "I" else "It holds the IPO budget again.")


def undo_last() -> str:
    conn = _ledger()
    r = conn.execute("SELECT * FROM txns WHERE voided_at IS NULL "
                     "ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return "Nothing to undo."
    e = {"kind": "T", "id": r["id"], "row": dict(r), "voided_at": None}
    block = _fifo_block(conn, e["row"], voiding=True)
    if block:
        return "⛔ " + block
    return _trade_void_reply(conn, e, "Undid")


# ------------------------------------------------------ terminal wrappers
def device_role() -> str:
    """writer on the phone, reader on a laptop; missing means reader, the
    same safe default state.py uses."""
    if os.path.exists(ROLE_FILE):
        return open(ROLE_FILE).read().strip().lower() or "reader"
    return os.environ.get("DEVICE_ROLE", "reader").lower()


ROLE_FILE = os.path.join(ROOT, "data", "device_role")


def plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def cli_delete(tok: str, yes: bool) -> str:
    if yes and device_role() != "writer":
        return READER_MSG
    return plain(delete_entry(tok, confirm=yes)
                 + ("" if yes else "\n(terminal: re-run with --yes to void)"))


def cli_restore(tok: str) -> str:
    if device_role() != "writer":
        return READER_MSG
    return plain(restore_entry(tok))


def _load_script(name: str):
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_TERMINAL = None


def _terminal():
    """scripts/terminal.py, loaded once. Kept lazy so a broken terminal file
    can never stop /buy and /sell from working."""
    global _TERMINAL
    if _TERMINAL is None:
        _TERMINAL = _load_script("terminal")
    return _TERMINAL


def handle_rich(text: str, writer: bool = True):
    """(reply_text, photo_path_or_None). A terminal command may carry a chart;
    everything else is handle(). A reader device never reaches the ledger
    handlers: only the read-only terminal commands and /help run there."""
    try:
        tr = _terminal().answer(text)
    except Exception as e:  # noqa: BLE001
        return f"Terminal unavailable: {html.escape(str(e)[:160])}", None
    if tr is not None:
        return tr.text, tr.photo
    if not writer:
        first = (text or "").strip().lower().split()[:1]
        if first and first[0].split("@")[0] in ("/help", "/start"):
            return handle(text), None
        return READER_MSG, None
    return handle(text), None


def diagnose_message() -> str:
    """/diagnose: every number comes from attribution.diagnose (Python)."""
    try:
        att = _load_script("attribution")
        d = att.diagnose(print_out=False)
        if not d.get("rows"):
            return "No holdings registered yet, nothing to diagnose."
        return att.diagnose_text(d, html=True)
    except Exception as e:  # noqa: BLE001
        return f"Diagnose failed: {html.escape(str(e)[:200])}"


def card_for(ticker: str, reports: list) -> tuple:
    """(idea, near_miss_or_None) for a ticker across today's reports."""
    key = ticker.strip().upper()

    def hit(t):
        t = (t or "").upper()
        return t == key or t.split(".")[0] == key.split(".")[0]
    for rep in reports:
        for i in rep.get("ideas") or []:
            if hit(i.get("ticker")):
                return i, None
        for nm in rep.get("near_misses") or []:
            if hit(nm.get("ticker")):
                return (nm.get("idea") or nm), nm
    return None, None


def card_message(ticker: str) -> str:
    """/card TICKER: the full idea card from today's report data. A
    near-miss is marked NOT ENDORSED with the rule it failed."""
    reports = []
    for name in ("report.json", "report_us.json"):
        try:
            with open(os.path.join(OUT, name)) as f:
                reports.append(json.load(f))
        except Exception:  # noqa: BLE001
            continue
    if not reports:
        return "No report on disk yet. Run a daily report first."
    idea, nm = card_for(ticker, reports)
    if idea is None:
        return (f"{html.escape(ticker.upper())} is not in today's reports "
                f"(neither endorsed nor in YOUR CALL).")
    st = _load_script("send_telegram")
    card = st.fmt_idea(idea, 1)
    if nm:
        card = (f"\u26d4 <b>NOT ENDORSED</b> \u2014 the system would not take "
                f"this. Failed: {html.escape(str(nm.get('failed_rule', '')))}"
                f"\n{card}")
    return card


def handle_ipo(text: str) -> str:
    """/ipo [applied NAME AMT | released NAME | allotted NAME QTY PRICE]

    Open applications are a budget lock (ASBA holds the cash for days), kept
    in data/ipo_applications.json. Only /ipo allotted touches the ledger, and
    it does so through the ordinary buy path so FIFO lots, fees, tax and the
    wallet cannot drift from a hand-rolled copy."""
    ipo = _ipo()
    parts = text.split()
    sub = parts[1].lower() if len(parts) > 1 else ""
    budget = float(ipo.IPO_CFG.get("max_application_inr", 20000))

    if sub == "":
        apps = ipo.open_applications()
        if not apps:
            return (f"🏛 No open IPO applications. Budget ₹{budget:,.0f} is "
                    f"free.\n<code>/ipo applied NAME AMOUNT</code> to record "
                    f"one.")
        held = sum(a.get("amount_blocked", 0) for a in apps)
        lines = [f"🏛 <b>OPEN IPO APPLICATIONS</b> "
                 f"(₹{held:,.0f} blocked of ₹{budget:,.0f} budget)"]
        for a in apps:
            lines.append(f"  {a['name']}: ₹{a['amount_blocked']:,.0f} "
                         f"applied {a['applied_on']}, released by "
                         f"{a['release_by']}")
        return "\n".join(lines)

    if sub == "applied":
        if len(parts) != 4:
            return "Usage: <code>/ipo applied NAME AMOUNT</code>"
        try:
            amt = float(parts[3])
        except ValueError:
            return "Amount must be a number, e.g. /ipo applied NAME 14905"
        if amt <= 0:
            return "Amount must be above zero."
        e = ipo.record_application(parts[2], amt)
        return (f"🏛 Recorded <b>{e['name']}</b>: ₹{amt:,.0f} blocked until "
                f"{e['release_by']}.\n<code>/ipo released {e['name']}</code> "
                f"when the funds come back.")

    if sub == "released":
        if len(parts) != 3:
            return "Usage: <code>/ipo released NAME</code>"
        e = ipo.close_application(parts[2], "released")
        if not e:
            return f"No open application named {parts[2]}. See /ipo."
        return (f"🏛 {e['name']} released — ₹{e['amount_blocked']:,.0f} of "
                f"IPO budget is free again.")

    if sub == "allotted":
        if len(parts) != 5:
            return "Usage: <code>/ipo allotted NAME QTY PRICE</code>"
        try:
            float(parts[3]), float(parts[4])
        except ValueError:
            return "QTY and PRICE must be numbers."
        reply = handle(f"/buy {parts[2]} {parts[3]} {parts[4]} ipo")
        if not reply.startswith("✅"):
            return reply            # buy failed: leave the application open
        e = ipo.close_application(parts[2], "allotted")
        reply += (f"\n🏛 Application closed — ₹{e['amount_blocked']:,.0f} "
                  f"budget is free again." if e else
                  "\n🏛 No open application of that name was on file.")
        reply += ("\n<i>Listing-day decision applies for the next "
                  f"{ipo.IPO_CFG.get('listing_window_trading_days', 10)} "
                  "trading days. If /holdings shows no price after listing, "
                  "use /alias.</i>")
        return reply

    if sub == "why":
        if len(parts) < 3:
            return "Usage: <code>/ipo why NAME</code>"
        try:
            lines = ipo._load_script("ipo_doc").diagnose(" ".join(parts[2:]))
        except Exception as e:  # noqa: BLE001
            return f"The lookup itself failed: {html.escape(str(e)[:200])}"
        if len(lines) > 26:                 # keep the verdict at the end
            lines = lines[:18] + ["..."] + lines[-7:]
        return ("🔎 <b>OFFER DOCUMENT LOOKUP</b>\n"
                + html.escape("\n".join(x[:110] for x in lines)))

    if sub == "doc":
        if len(parts) < 4 or not parts[-1].lower().startswith(
                ("http://", "https://")):
            return "Usage: <code>/ipo doc NAME URL</code> (URL must be http/https)"
        name = " ".join(parts[2:-1])
        e = ipo._load_script("ipo_doc").set_override(name, parts[-1])
        return (f"📄 Stored the offer-document link for <b>{name}</b>. The "
                f"next daily run downloads it ({e['added']}).")

    return ("Usage: <code>/ipo</code> · <code>/ipo applied NAME AMOUNT</code>"
            " · <code>/ipo released NAME</code> · "
            "<code>/ipo allotted NAME QTY PRICE</code> · "
            "<code>/ipo doc NAME URL</code> · <code>/ipo why NAME</code>")


# ------------------------------------------------------------ FIFO engine
def lots_for(ticker: str) -> list[dict]:
    """Open FIFO lots for one ticker."""
    conn = db()
    rows = conn.execute(
        "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
        "ORDER BY txn_date, id", (ticker,)
    ).fetchall()
    lots: list[dict] = []
    for r in rows:
        if r["side"] == "BUY":
            lots.append({"date": r["txn_date"], "qty": r["qty"],
                         "price": r["price"], "purpose": r["purpose"],
                         "currency": r["currency"],
                         "fx_rate": dict(r).get("fx_rate")})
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
        "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
        "ORDER BY txn_date, id", (ticker,)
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


def inr_rate(currency: str | None, stored: float | None = None) -> float:
    """Rupees per unit: the rate stored on the leg, else today's. A rupee
    leg never loads plan.py or looks up a rate."""
    if (currency or "INR").upper() != "USD":
        return 1.0
    return _plan().rate_for("USD", stored)


def realized_summary() -> dict:
    """All-time realized P&L across every ticker, in rupees."""
    conn = db()
    tickers = [r["ticker"] for r in
               conn.execute("SELECT DISTINCT ticker FROM txns "
                            "WHERE voided_at IS NULL")]
    total, wins, losses = 0.0, 0, 0
    for t in tickers:
        rows = conn.execute(
            "SELECT * FROM txns WHERE ticker=? AND voided_at IS NULL "
            "ORDER BY txn_date, id", (t,)
        ).fetchall()
        lots: list[dict] = []
        for r in rows:
            rate = inr_rate(r["currency"], dict(r).get("fx_rate"))
            if r["side"] == "BUY":
                lots.append({"date": r["txn_date"], "qty": r["qty"],
                             "price": r["price"] * rate})
                continue
            remaining, cost = r["qty"], 0.0
            while remaining > 1e-9 and lots:
                take = min(remaining, lots[0]["qty"])
                cost += take * lots[0]["price"]
                lots[0]["qty"] -= take
                remaining -= take
                if lots[0]["qty"] <= 1e-9:
                    lots.pop(0)
            pnl = r["qty"] * r["price"] * rate - cost
            total += pnl
            wins += 1 if pnl > 0 else 0
            losses += 1 if pnl <= 0 else 0
    return {"realized_pnl": round(total, 2), "sales_won": wins,
            "sales_lost": losses}


# ------------------------------------------------------------- positions
def days_to_long_term(lots: list, ticker: str, currency: str,
                      today: dt.date) -> int | None:
    """Days until the nearest still-short-term lot turns long-term, or None.

    The holding period comes from plan.py (asset_class / long_term_days), the
    same source the tax maths uses: 365 days for Indian listed equity, 730
    for foreign shares and non-equity (gold/silver) ETFs. This used to be a
    hard-coded 365 for everything, so TATSILV showed "33d to long-term" with
    almost 400 days actually left, and the analyst was told waiting would cut
    the tax. Crypto has no long-term rate (Sec 115BBH): no countdown."""
    plan = _plan()
    klass = plan.asset_class(ticker, currency)
    if klass == "crypto":
        return None
    lt = plan.long_term_days(klass)
    to_ltcg = None
    for l in lots:
        d = lt - (today - dt.date.fromisoformat(l["date"])).days
        if d > 0:
            to_ltcg = d if to_ltcg is None else min(to_ltcg, d)
    return to_ltcg


def positions(with_prices: bool = True) -> list[dict]:
    conn = db()
    tickers = [r["ticker"] for r in
               conn.execute("SELECT DISTINCT ticker FROM txns "
                            "WHERE voided_at IS NULL")]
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
        to_ltcg = days_to_long_term(lots, t, lots[0]["currency"], today)
        out.append({
            "ticker": t, "qty": round(qty, 6), "avg_cost": round(avg, 4),
            "invested": round(cost, 2), "purpose": lots[-1]["purpose"],
            "currency": lots[0]["currency"], "first_buy": oldest,
            "days_held": held,
            "days_to_ltcg": to_ltcg,
            "lots": len(lots),
            # cost at the rate each lot was bought at
            "invested_inr": round(sum(
                l["qty"] * l["price"]
                * inr_rate(l["currency"], l.get("fx_rate"))
                for l in lots), 2),
        })

    if with_prices and out:
        try:
            # the shared price store (task 12): one batched read for every
            # holding, then one for the .NS/.BO alternatives of the names
            # that did not resolve. It used to be a download per symbol.
            last = held_prices([p["ticker"] for p in out])
            for p in out:
                px, source = None, None
                base = yahoo_sym(p["ticker"])
                for cand in symbol_candidates(p["ticker"]):
                    if cand in last:
                        px = last[cand]
                        source = "live" if cand == base else f"live:{cand}"
                        break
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

    # every total and weight is summed in rupees: adding a dollar figure to
    # rupee figures shrank a US holding about ninety-fold
    for p in out:
        mv = p.get("market_value")
        p["value_inr"] = (p["invested_inr"] if mv is None else
                          round(mv * inr_rate(p["currency"]), 2))
    total = sum(p["value_inr"] for p in out)
    for p in out:
        p["weight_pct"] = (round(100 * p["value_inr"] / total, 1)
                           if total else 0)
    return sorted(out, key=lambda p: p["weight_pct"], reverse=True)


def day_change(pos: list, series: dict, lots_fn=None) -> dict:
    """Change since the previous session, per currency (never added across
    currencies). `series` is {ticker: [(iso_date, close), ...]} oldest first.
    A lot bought on the latest session is measured from its own price, not
    from a close it never owned."""
    lots_fn = lots_fn or lots_for
    by_ccy, missing, as_of = {}, [], None
    for p in pos:
        s = series.get(p["ticker"]) or []
        if len(s) < 2:
            missing.append(p["ticker"])
            continue
        (_, prev), (last_day, last) = s[-2], s[-1]
        change = base_total = 0.0
        for lot in lots_fn(p["ticker"]):
            base = lot["price"] if lot["date"] >= last_day else prev
            change += (last - base) * lot["qty"]
            base_total += base * lot["qty"]
        b = by_ccy.setdefault(p["currency"], [0.0, 0.0])
        b[0] += change
        b[1] += base_total
        as_of = max(as_of or last_day, last_day)
    return {"as_of": as_of, "missing": missing,
            "by_currency": {
                c: {"change": round(v[0], 2),
                    "change_pct": round(100 * v[0] / v[1], 2) if v[1] else None}
                for c, v in by_ccy.items()}}


def totals_by_currency(pos: list) -> dict:
    """Invested, value and unrealised per currency. A dollar total and a
    rupee total are different numbers and are never added here."""
    out = {}
    for p in pos:
        t = out.setdefault(p["currency"], {"invested": 0.0, "value": 0.0,
                                           "positions": 0, "unpriced": 0})
        t["invested"] += p["invested"]
        t["value"] += p.get("market_value") or p["invested"]
        t["positions"] += 1
        t["unpriced"] += 0 if p.get("market_value") is not None else 1
    for t in out.values():
        gain = t["value"] - t["invested"]
        t.update(invested=round(t["invested"], 2), value=round(t["value"], 2),
                 unrealized=round(gain, 2),
                 unrealized_pct=round(100 * gain / t["invested"], 2)
                 if t["invested"] else None)
    return out


# --------------------------------------------------------------- reports
def holdings_message() -> str:
    pos = positions()
    if not pos:
        return ("📭 No holdings registered yet.\n\n" + render_help())
    inr = [p for p in pos if p["currency"] == "INR"]
    invested = sum(p["invested_inr"] for p in pos)
    mv = sum(p["value_inr"] for p in pos)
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


def annotate_ipo_windows(pos: list, today: dt.date | None = None,
                         holidays: set | None = None) -> None:
    """Flag 'ipo' holdings still inside the listing window and attach the
    net-of-tax figure from plan.py, so the analyst presents a listing-day
    decision instead of a concentration alarm the owner already accepted."""
    cfg = _ipo().IPO_CFG
    window = int(cfg.get("listing_window_trading_days", 10))
    today = today or dt.date.today()
    for p in pos:
        if p.get("purpose") != "ipo":
            continue
        days = _ipo().trading_days_since(p["first_buy"], today, holidays)
        p["ipo_trading_days_held"] = days
        p["ipo_listing_window"] = days <= window
        if not p["ipo_listing_window"] or not p.get("last_price"):
            continue
        try:
            sp = _plan().plan_sell(p["ticker"], p["qty"], p["last_price"],
                                   p["currency"])
            p["ipo_if_sold_now"] = {
                "gross_inr": sp["gross_proceeds_inr"],
                "fees_inr": sp["fees"]["total"],
                "tax_inr": sp["tax"]["marginal_tax_inr"],
                "net_to_wallet_inr": sp["net_to_wallet_inr"],
                "stcg_rate_pct": CFG["costs"]["tax"]["stcg_equity_pct"],
            }
        except Exception as e:  # noqa: BLE001
            print(f"[portfolio] ipo sell plan failed for {p['ticker']}: {e}")


def export() -> None:
    os.makedirs(OUT, exist_ok=True)
    pos = positions()
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "market_calendar",
            os.path.join(ROOT, "scripts", "market_calendar.py"))
        mc = ilu.module_from_spec(spec)
        spec.loader.exec_module(mc)
        hol = mc.load_holidays("nse_holidays.csv")
    except Exception:  # noqa: BLE001
        hol = set()
    annotate_ipo_windows(pos, holidays=hol)
    invested = sum(p["invested_inr"] for p in pos)
    mv = sum(p["value_inr"] for p in pos)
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
    """Reply to Telegram, split on line boundaries by the same chunker the
    reports use, so a long /help or /list never trips the 4096 limit."""
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "send_telegram", os.path.join(ROOT, "scripts", "send_telegram.py"))
        mod = ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        chunks = mod.chunk_message(text)
    except Exception:  # noqa: BLE001
        chunks = [text[:4000]]
    for part in chunks:
        try:
            requests.post(f"{API}/sendMessage",
                          json={"chat_id": CHAT, "text": part,
                                "parse_mode": "HTML",
                                "disable_web_page_preview": True},
                          timeout=30)
        except Exception as e:  # noqa: BLE001
            print(f"[portfolio] reply failed: {e}")


def send_photo(path: str, caption: str = "") -> None:
    try:
        with open(path, "rb") as fh:
            requests.post(f"{API}/sendPhoto",
                          data={"chat_id": CHAT, "caption": caption[:1000],
                                "parse_mode": "HTML"},
                          files={"photo": fh}, timeout=60)
    except Exception as e:  # noqa: BLE001
        print(f"[portfolio] photo failed: {e}")


def deliver(text: str, photo: str | None = None) -> None:
    """Text, or a photo with the text as its caption when it fits (Telegram
    captions stop at 1024 characters; longer text follows as a message)."""
    if photo and os.path.exists(photo):
        if len(text) <= 1000:
            send_photo(photo, text)
            return
        send_photo(photo)
    send(text)


# ------------------------------------------------------------ update lock
# Two consumers of getUpdates lose messages (each one acknowledges what the
# other never saw). One flock-ed file makes `poll` and `listen` exclusive;
# the OS drops the lock when the holder dies, so a crash cannot wedge it.
LOCK_FILE = os.path.join(OUT, "telegram_consumer.lock")


def acquire_consumer_lock(mode: str):
    """An open, locked file object, or None when another consumer holds it."""
    try:
        import fcntl
    except ImportError:               # no flock (Windows): single user anyway
        return open(os.devnull)
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    fh = open(LOCK_FILE, "a+")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    fh.seek(0)
    fh.truncate()
    fh.write(f"{mode} pid={os.getpid()} "
             f"{dt.datetime.now().isoformat(timespec='seconds')}\n")
    fh.flush()
    return fh


def release_consumer_lock(fh) -> None:
    try:
        fh.close()                    # closing drops the flock
    except Exception:  # noqa: BLE001
        pass


def in_listen_hours(now: dt.datetime | None = None, spec: str | None = None
                    ) -> bool:
    """True when `now` (IST wall clock) is inside "HH:MM-HH:MM"."""
    spec = spec or str((CFG.get("terminal") or {}).get(
        "listen_hours", "07:00-23:30"))
    if now is None:
        try:
            from zoneinfo import ZoneInfo
            now = dt.datetime.now(ZoneInfo(CFG.get("timezone", "Asia/Kolkata")))
        except Exception:  # noqa: BLE001
            now = dt.datetime.now()
    try:
        a, b = spec.split("-")
        h1, m1 = (int(x) for x in a.split(":"))
        h2, m2 = (int(x) for x in b.split(":"))
    except Exception:  # noqa: BLE001
        return True                   # unreadable window: do not go deaf
    cur = now.hour * 60 + now.minute
    lo, hi = h1 * 60 + m1, h2 * 60 + m2
    return lo <= cur < hi if lo <= hi else (cur >= lo or cur < hi)


def _handle_updates(updates: list, offset: int, writer: bool) -> tuple:
    """Answer each message from the owner; returns (offset, handled)."""
    handled = 0
    for u in updates:
        offset = max(offset, u["update_id"])
        msg = u.get("message") or u.get("edited_message") or {}
        if str(msg.get("chat", {}).get("id")) != CHAT:
            continue                  # ignore anyone who is not you
        text, photo = handle_rich(msg.get("text", ""), writer)
        if text:
            deliver(text, photo)
            handled += 1
    return offset, handled


def poll() -> None:
    lock = acquire_consumer_lock("poll")
    if lock is None:
        print("[portfolio] listener holds the update lock, poll skipped")
        return
    try:
        conn = db()
        row = conn.execute("SELECT v FROM pmeta WHERE k='offset'").fetchone()
        offset = int(row["v"]) if row else 0
        try:
            # timeout 0 = a short poll: return what is already queued. A
            # long-poll here (it was 10 s) waited the full 10 s on every
            # run with no new messages, about 11 s of every morning run in
            # out/usage.jsonl. Live replies are the listener's job.
            r = requests.get(f"{API}/getUpdates",
                             params={"offset": offset + 1, "timeout": 0},
                             timeout=30)
            updates = r.json().get("result", [])
        except Exception as e:  # noqa: BLE001
            print(f"[portfolio] poll failed: {e}")
            return
        offset, handled = _handle_updates(updates, offset, True)
        conn.execute("INSERT OR REPLACE INTO pmeta VALUES ('offset', ?)",
                     (str(offset),))
        conn.commit()
        print(f"[portfolio] {len(updates)} updates, {handled} commands handled")
    finally:
        release_consumer_lock(lock)


READER_OFFSET = os.path.join(OUT, "listen_offset.json")


def _read_offset(writer: bool) -> int:
    if writer:
        row = db().execute("SELECT v FROM pmeta WHERE k='offset'").fetchone()
        return int(row["v"]) if row else 0
    try:
        return int(json.load(open(READER_OFFSET)).get("offset", 0))
    except Exception:  # noqa: BLE001
        return 0


def _write_offset(writer: bool, offset: int) -> None:
    if writer:
        conn = db()
        conn.execute("INSERT OR REPLACE INTO pmeta VALUES ('offset', ?)",
                     (str(offset),))
        conn.commit()
    else:                              # a reader never touches the ledger db
        with open(READER_OFFSET, "w") as f:
            json.dump({"offset": offset}, f)


def listen(max_loops: int | None = None, now_fn=None, lock_wait: float = 30.0
           ) -> str:
    """Long-poll getUpdates (timeout 50, one idle connection) and answer as
    messages arrive. Returns why it stopped: outside_hours, locked, sigterm
    or done. Runs only inside terminal.listen_hours; reconnects with backoff;
    a reader device answers read-only commands and never writes the ledger."""
    import signal
    import time
    now_fn = now_fn or (lambda: None)
    if not in_listen_hours(now_fn()):
        print("[listen] outside listen_hours, exiting")
        return "outside_hours"
    deadline = time.time() + lock_wait
    lock = acquire_consumer_lock("listen")
    while lock is None and time.time() < deadline:   # a poll may be mid-run
        time.sleep(1)
        lock = acquire_consumer_lock("listen")
    if lock is None:
        print("[listen] another update consumer holds the lock, exiting")
        return "locked"
    stop = {"flag": False}

    def _term(signum, frame):  # noqa: ARG001
        stop["flag"] = True
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _term)
        except ValueError:             # not the main thread (tests)
            pass
    writer = device_role() == "writer"
    reason, backoff, loops = "done", 2.0, 0
    try:
        offset = _read_offset(writer)
        print(f"[listen] up as {'writer' if writer else 'reader'}, offset {offset}")
        while not stop["flag"]:
            if not in_listen_hours(now_fn()):
                reason = "outside_hours"
                break
            if max_loops is not None and loops >= max_loops:
                break
            loops += 1
            try:
                r = requests.get(f"{API}/getUpdates",
                                 params={"offset": offset + 1, "timeout": 50},
                                 timeout=60)
                updates = r.json().get("result", [])
                backoff = 2.0
            except Exception as e:  # noqa: BLE001
                print(f"[listen] network error: {e}; retry in {backoff:.0f}s")
                for _ in range(int(backoff)):
                    if stop["flag"]:
                        break
                    time.sleep(1)
                backoff = min(backoff * 2, 60.0)
                continue
            if updates:
                offset, n = _handle_updates(updates, offset, writer)
                _write_offset(writer, offset)
                print(f"[listen] {len(updates)} updates, {n} answered")
        if stop["flag"]:
            reason = "sigterm"
    finally:
        release_consumer_lock(lock)
    print(f"[listen] stopped: {reason}")
    return reason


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
    n = conn.execute("SELECT COUNT(*) c FROM txns WHERE voided_at IS NULL"
                     ).fetchone()["c"]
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
            "SELECT * FROM txns WHERE voided_at IS NULL "
            "ORDER BY txn_date DESC, id DESC LIMIT 15"):
        print(f"  #{r['id']:<4} {r['txn_date']}  {r['side']:<4} "
              f"{r['ticker']:<16} {r['qty']:>10g} @ {r['price']:>10g}  "
              f"[{r['purpose']}]  registered {r['created'][:16]}")

    print("-" * 58)
    print("DERIVED POSITIONS (FIFO) + PRICE RESOLUTION")
    pos = positions(with_prices=False)
    ok_px, bad_px = [], []
    try:
        import prices                    # one batched read (task 12)
        last = prices.last_close([yahoo_sym(p["ticker"]) for p in pos])
        for p in pos:
            px = last.get(yahoo_sym(p["ticker"]))
            p["_px"] = px
            (ok_px if px is not None else bad_px).append(p["ticker"])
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
    args = sys.argv[2:]
    if cmd == "poll":
        poll()
    elif cmd == "listen":
        listen()
    elif cmd == "show":
        print(holdings_message())
    elif cmd == "check":
        check()
    elif cmd == "list":
        print(plain(list_entries(args[0] if args else "")))
    elif cmd == "delete":
        ids = [a for a in args if not a.startswith("--")]
        if not ids:
            print("Usage: portfolio.py delete T12 [--yes]")
        else:
            print(cli_delete(ids[0], "--yes" in args))
    elif cmd == "restore":
        print(cli_restore(args[0]) if args else
              "Usage: portfolio.py restore T12")
    elif cmd == "help":
        print(plain(render_help()) + "\n\n" + plain(render_cli_help()))
    elif cmd == "set-menu":
        print(set_menu())
    else:
        export()
