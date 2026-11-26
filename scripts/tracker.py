#!/usr/bin/env python3
"""
Signal tracker — the accountability layer.

  tracker.py log        ingest today's report.json into SQLite
  tracker.py evaluate   replay real prices against open calls, update states
  tracker.py export     write out/open_calls.json for the analyst

States: PENDING (entry not touched) -> TRIGGERED -> WON / LOST
        PENDING -> EXPIRED (validity window passed untriggered)

Conventions (deliberately conservative):
- Entry is considered filled at the TOP of the entry zone when the day's low
  touches the zone (you never get credited a better fill than realistic).
- If stop and target are both touched the same day, it counts as a LOSS.
- Crypto tickers map to Yahoo symbols (BTC -> BTC-USD).
"""
import datetime as dt
import json
import os
import sqlite3
import sys
import time

import yaml
import yfinance as yf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.yaml")) as _f:
    _C = yaml.safe_load(_f)
EPOCH = _C.get("ruleset_version", "v1")
MAX_OPEN = _C.get("max_open_positions", 10)
RUNAWAY_PCT = 4.0          # cancel a PENDING call if price runs this far away
MAX_HOLD_DAYS = _C.get(
        "max_hold_days", {"trade": 21, "invest": 365, "short": 1, "crypto": 30})
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "calls.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pub_date TEXT, section TEXT, ticker TEXT, name TEXT, action TEXT,
  currency TEXT, entry_lo REAL, entry_hi REAL, stop_loss REAL,
  target_1 REAL, target_2 REAL, validity_days INTEGER, alloc_pct REAL,
  risk_tier TEXT, conviction TEXT,
  status TEXT DEFAULT 'PENDING',
  trigger_date TEXT, entry_fill REAL,
  close_date TEXT, close_price REAL,
  pct_return REAL, r_multiple REAL,
  last_price REAL, updated TEXT, exit_reason TEXT,
  ruleset_version TEXT, tracked INTEGER DEFAULT 1,
  hold_days INTEGER,
  setup TEXT DEFAULT 'general'
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
    # migrate older databases in place
    cols = [c[1] for c in conn.execute("PRAGMA table_info(calls)")]
    for col, ddl in (("exit_reason", "TEXT"),
                     ("ruleset_version", "TEXT"),
                     ("tracked", "INTEGER DEFAULT 1"),
                     ("hold_days", "INTEGER"),
                     # which setup produced the call; every row that predates
                     # the column is 'general' (post_earnings did not exist)
                     ("setup", "TEXT DEFAULT 'general'")):
        if col not in cols:
            conn.execute(f"ALTER TABLE calls ADD COLUMN {col} {ddl}")
    conn.execute("UPDATE calls SET setup='general' WHERE setup IS NULL")
    conn.commit()
    conn.row_factory = sqlite3.Row
    return conn


def yahoo_symbol(ticker: str, section: str) -> str:
    if section == "crypto" and not ticker.endswith("-USD"):
        return ticker.upper() + "-USD"
    return ticker


# ------------------------------------------------------------------ log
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


def log_report() -> None:
    path = report_path()
    if not os.path.exists(path):
        print(f"[tracker] no {os.path.basename(path)}; nothing to log")
        return
    with open(path) as f:
        rep = json.load(f)
    conn = db()
    if not conn.execute("SELECT v FROM meta WHERE k='inception'").fetchone():
        conn.execute(
            "INSERT INTO meta VALUES ('inception', ?)", (rep["date"],)
        )
    # Only as many calls as a real 10-position book can hold get tracked in
    # the model portfolio; the rest are logged as advisory (tracked=0) so
    # performance is never reported on leverage you could not deploy.
    open_tracked = conn.execute(
        "SELECT COUNT(*) c FROM calls WHERE status IN ('PENDING','TRIGGERED')"
        " AND COALESCE(tracked,1)=1").fetchone()["c"]
    slots = max(0, MAX_OPEN - open_tracked)
    ideas = sorted(rep.get("ideas", []),
                   key=lambda x: (x.get("net_risk_reward") or 0), reverse=True)
    n = 0
    for rank, i in enumerate(ideas):
        dup = conn.execute(
            "SELECT 1 FROM calls WHERE ticker=? AND status IN "
            "('PENDING','TRIGGERED')",
            (i["ticker"],),
        ).fetchone()
        if dup:
            continue  # don't stack duplicate live calls on one ticker
        conn.execute(
            """INSERT INTO calls (pub_date, section, ticker, name, action,
               currency, entry_lo, entry_hi, stop_loss, target_1, target_2,
               validity_days, alloc_pct, risk_tier, conviction, updated,
               ruleset_version, tracked, hold_days, setup)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rep["date"], i["section"], i["ticker"], i.get("name", ""),
                i.get("action", "BUY"), i.get("currency", "INR"),
                i["entry_zone"][0], i["entry_zone"][1], i["stop_loss"],
                i["target_1"], i.get("target_2"), i.get("validity_days", 5),
                i.get("alloc_pct", 5), i.get("risk_tier", "MEDIUM"),
                i.get("conviction", "MEDIUM"), rep["date"],
                EPOCH, 1 if rank < slots else 0, i.get("hold_days"),
                "post_earnings" if i.get("setup") == "post_earnings"
                else "general",
            ),
        )
        n += 1
    conn.commit()
    print(f"[tracker] logged {n} new calls")


# -------------------------------------------------------------- evaluate
def evaluate() -> None:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM calls WHERE status IN ('PENDING','TRIGGERED')"
    ).fetchall()
    if not rows:
        print("[tracker] no live calls")
        return
    today = dt.date.today()

    # ---- batch fetch: one download for all symbols, with retries ----
    syms = sorted({yahoo_symbol(r["ticker"], r["section"]) for r in rows})
    earliest = min(r["trigger_date"] or r["pub_date"] for r in rows)
    batch = None
    for attempt in range(3):
        try:
            batch = yf.download(
                syms, start=earliest, interval="1d", group_by="ticker",
                threads=True, progress=False, auto_adjust=True,
            )
            break
        except Exception as e:  # noqa: BLE001
            print(f"[tracker] batch fetch attempt {attempt+1} failed: {e}")
            time.sleep(10)

    def hist_for(sym: str, start: str):
        try:
            df = batch[sym] if len(syms) > 1 else batch
            df = df.dropna(how="all")
            if hasattr(df.columns, "levels"):
                df.columns = df.columns.get_level_values(0)
            df = df[df.index >= start]
            return df if not df.empty else None
        except Exception:  # noqa: BLE001
            return None

    stale = []
    for r in rows:
        sym = yahoo_symbol(r["ticker"], r["section"])
        start = r["trigger_date"] or r["pub_date"]
        hist = hist_for(sym, start) if batch is not None else None
        if hist is None:
            # single-symbol retry before declaring stale
            try:
                hist = yf.download(sym, start=start, interval="1d",
                                   progress=False, auto_adjust=True)
                if hasattr(hist.columns, "levels"):
                    hist.columns = hist.columns.get_level_values(0)
                hist = hist.dropna(how="all")
            except Exception:  # noqa: BLE001
                hist = None
        if hist is None or len(hist) == 0:
            stale.append(sym)
            continue  # keep previous state/last_price; never silently reset

        status, trigger_date, entry_fill = (
            r["status"], r["trigger_date"], r["entry_fill"],
        )
        close_date = close_price = pct = rmult = None
        exit_reason = None
        last = float(hist["Close"].iloc[-1])
        is_short = (r["section"] == "short"
                    or r["action"] in ("SELL", "SHORT"))

        for day, row in hist.iterrows():
            lo, hi = float(row["Low"]), float(row["High"])
            if status == "PENDING":
                if is_short:
                    if hi >= r["entry_lo"]:      # short fills at worse (lower)
                        status = "TRIGGERED"
                        trigger_date = day.date().isoformat()
                        entry_fill = r["entry_lo"]
                elif lo <= r["entry_hi"]:
                    status, trigger_date = "TRIGGERED", day.date().isoformat()
                    entry_fill = r["entry_hi"]
                if status == "PENDING" and (
                    day.date() - dt.date.fromisoformat(r["pub_date"])
                ).days > r["validity_days"]:
                    status = "EXPIRED"
                    break
            if status == "TRIGGERED":
                if is_short:
                    hit_stop = hi >= r["stop_loss"]
                    hit_tgt = lo <= r["target_1"]
                else:
                    hit_stop = lo <= r["stop_loss"]
                    hit_tgt = hi >= r["target_1"]
                if hit_stop:  # conservative: same-day both-hit = loss
                    status, close_price = "LOST", r["stop_loss"]
                    exit_reason = "STOP"
                elif hit_tgt:
                    status, close_price = "WON", r["target_1"]
                    exit_reason = "TARGET"
                # intraday shorts MUST close at day end if neither hit
                if is_short and not close_price \
                        and day.date().isoformat() >= (trigger_date or ""):
                    close_price = float(row["Close"])
                    status = "WON" if close_price < entry_fill else "LOST"
                    exit_reason = "SQUAREOFF"
                # TIME EXIT: a swing trade that overstays its horizon is no
                # longer the idea that was published — close it at market.
                if not close_price and trigger_date:
                    held = (day.date()
                            - dt.date.fromisoformat(trigger_date)).days
                    limit = (r["hold_days"]
                             or MAX_HOLD_DAYS.get(r["section"], 30))
                    if held > limit:
                        close_price = float(row["Close"])
                        won = (close_price < entry_fill if is_short
                               else close_price > entry_fill)
                        status = "WON" if won else "LOST"
                        exit_reason = "TIME"
                if close_price:
                    close_date = day.date().isoformat()
                    break

        if status == "PENDING":
            # price ran away from the entry zone -> the setup no longer exists
            away = ((last - r["entry_hi"]) / r["entry_hi"] * 100 if not is_short
                    else (r["entry_lo"] - last) / r["entry_lo"] * 100)
            if away > RUNAWAY_PCT:
                status, exit_reason = "EXPIRED", "RANAWAY"
            elif (today - dt.date.fromisoformat(r["pub_date"])
                  ).days > r["validity_days"]:
                status = "EXPIRED"

        if close_price and entry_fill:
            if is_short:
                pct = (entry_fill / close_price - 1) * 100
                risk = r["stop_loss"] - entry_fill
                rmult = (entry_fill - close_price) / risk if risk > 0 else None
            else:
                pct = (close_price / entry_fill - 1) * 100
                risk = entry_fill - r["stop_loss"]
                rmult = (close_price - entry_fill) / risk if risk > 0 else None

        conn.execute(
            """UPDATE calls SET status=?, trigger_date=?, entry_fill=?,
               close_date=?, close_price=?, pct_return=?, r_multiple=?,
               last_price=?, updated=?, exit_reason=? WHERE id=?""",
            (
                status, trigger_date, entry_fill, close_date, close_price,
                round(pct, 2) if pct is not None else None,
                round(rmult, 2) if rmult is not None else None,
                round(last, 4), today.isoformat(), exit_reason, r["id"],
            ),
        )
    conn.commit()
    msg = f"[tracker] evaluated {len(rows)} live calls"
    if stale:
        msg += f" | STALE (no price data, stops NOT checked): {', '.join(stale)}"
    print(msg)


def repair() -> None:
    """Backfill hold_days for legacy calls mislabelled as 'invest'.

    Calls published before the classification gate could carry section
    'invest' (365-day hold) while actually being 1-3 week swings with a
    5-7 day entry validity. They can never time-exit, so the book cannot
    drain. Heuristic: an 'invest' call with validity_days < 10 was a swing.
    """
    conn = db()
    rows = conn.execute(
        "SELECT * FROM calls WHERE hold_days IS NULL AND status IN "
        "('PENDING','TRIGGERED')").fetchall()
    fixed = 0
    for r in rows:
        if r["section"] == "invest" and (r["validity_days"] or 15) < 10:
            hd = MAX_HOLD_DAYS.get("trade", 21)
            reason = "swing mislabelled as invest"
        else:
            hd = MAX_HOLD_DAYS.get(r["section"], 30)
            reason = "section default"
        conn.execute("UPDATE calls SET hold_days=? WHERE id=?", (hd, r["id"]))
        if reason.startswith("swing"):
            fixed += 1
            print(f"[repair] {r['ticker']}: invest->{hd}d hold ({reason})")
    conn.commit()
    print(f"[repair] {len(rows)} calls given a hold window, "
          f"{fixed} reclassified. Run 'evaluate' next to close stale ones.")


# ---------------------------------------------------------------- export
def export_open() -> None:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM calls WHERE status IN ('PENDING','TRIGGERED') "
        "ORDER BY pub_date"
    ).fetchall()
    data = [dict(r) for r in rows]
    with open(os.path.join(OUT, "open_calls.json"), "w") as f:
        json.dump(data, f, indent=1)
    print(f"[tracker] exported {len(data)} open calls")


def export_closed() -> None:
    """Calls closed or expired in the last 7 days — post-mortem input."""
    conn = db()
    week_ago = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    rows = conn.execute(
        "SELECT * FROM calls WHERE (close_date >= ? OR "
        "(status='EXPIRED' AND updated >= ?)) ORDER BY close_date",
        (week_ago, week_ago),
    ).fetchall()
    data = [dict(r) for r in rows]
    with open(os.path.join(OUT, "closed_this_week.json"), "w") as f:
        json.dump(data, f, indent=1)
    print(f"[tracker] exported {len(data)} closed/expired calls")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "evaluate"
    {"log": log_report, "evaluate": evaluate, "export": export_open,
     "export_closed": export_closed, "repair": repair}[cmd]()
