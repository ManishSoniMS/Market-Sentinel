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
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
_C = load_config()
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
  setup TEXT DEFAULT 'general',
  tier TEXT DEFAULT 'published',
  regime_state TEXT
);
CREATE TABLE IF NOT EXISTS value_tranches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pub_date TEXT, ticker TEXT, name TEXT, setup TEXT DEFAULT 'value',
  tranche_no INTEGER, planned_inr REAL, level_price REAL, drop_pct REAL,
  deadline TEXT, ref_price REAL, fair_mid REAL,
  status TEXT DEFAULT 'PENDING',      -- PENDING | FILLED | CANCELLED
  fill_date TEXT, fill_price REAL, fill_reason TEXT,
  nifty_at_fill REAL, last_price REAL, updated TEXT
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
-- A split or bonus rescales an open call's levels once (task 15). The
-- original levels are kept here; (call_id, ex_date) makes it idempotent.
CREATE TABLE IF NOT EXISTS call_adjustments (
  call_id INTEGER, ex_date TEXT, action_type TEXT, factor REAL,
  old_entry_lo REAL, old_entry_hi REAL, old_stop REAL, old_target_1 REAL,
  old_target_2 REAL, old_entry_fill REAL, applied_on TEXT,
  PRIMARY KEY (call_id, ex_date)
);
-- shadow chart checks per published call / near miss; never a gate (task 15)
CREATE TABLE IF NOT EXISTS chart_shadow (
  call_id INTEGER, pub_date TEXT, ticker TEXT, setup TEXT,
  checks_json TEXT, would_block INTEGER,
  PRIMARY KEY (call_id)
);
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
                     ("setup", "TEXT DEFAULT 'general'"),
                     # 'published' = the system endorsed it; 'near_miss' =
                     # failed a quality gate and was shown as YOUR CALL.
                     # Every earlier row was published.
                     ("tier", "TEXT DEFAULT 'published'"),
                     # the market regime state the call was published into
                     # (BEARISH/NEUTRAL/RECOVERY/BULLISH); older rows are NULL
                     ("regime_state", "TEXT"),
                     # entry timing of a CLOSED call (attribution.py): day-one
                     # move, worst drawdown and best run-up from trigger to
                     # close. They can never change once the call closes, so
                     # they are computed once and stored instead of
                     # re-downloading every call's history every week. NULL
                     # = not computed yet (attribution backfills it).
                     ("day1_pct", "REAL"),
                     ("mae_pct", "REAL"),
                     ("mfe_pct", "REAL"),
                     ("timing_days", "INTEGER"),
                     # chart label at publication (task 15); older rows NULL
                     ("chart_setup", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE calls ADD COLUMN {col} {ddl}")
    conn.execute("UPDATE calls SET setup='general' WHERE setup IS NULL")
    conn.execute("UPDATE calls SET tier='published' WHERE tier IS NULL")
    conn.commit()
    conn.row_factory = sqlite3.Row
    return conn


def timing_of(hist, trigger_date: str, fill: float, is_short: bool,
              close_date: str | None = None) -> dict | None:
    """Entry timing of one triggered call over [trigger_date, close_date]
    (to the newest bar while the call is open). Pure, so it is testable.

    mae_pct: worst move against the position from the fill, always <= 0.
    mfe_pct: best move in its favour. day1_pct: the trigger day's close vs
    the fill. None when the window has no bars, or an OPEN call has fewer
    than two (a closed call may legitimately close on its trigger day)."""
    import pandas as pd
    try:
        h = hist[hist.index >= pd.Timestamp(trigger_date)]
        if close_date:
            h = h[h.index <= pd.Timestamp(close_date)]
        h = h.dropna(subset=["Low", "High", "Close"])
    except Exception:  # noqa: BLE001
        return None
    if len(h) == 0 or (not close_date and len(h) < 2) or not fill:
        return None
    fill = float(fill)
    lows, highs = h["Low"].astype(float), h["High"].astype(float)
    closes = h["Close"].astype(float)
    if is_short:
        mae = float((highs.max() / fill - 1) * 100)
        mfe = float((1 - lows.min() / fill) * 100)
        d1 = float((1 - closes.iloc[0] / fill) * 100)
    else:
        mae = float((1 - lows.min() / fill) * 100)      # worst drawdown
        mfe = float((highs.max() / fill - 1) * 100)     # best run-up
        d1 = float((closes.iloc[0] / fill - 1) * 100)   # day 1 close
    return {"mae_pct": round(-abs(mae), 2), "mfe_pct": round(mfe, 2),
            "day1_pct": round(d1, 2), "days_tracked": len(h)}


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
        " AND COALESCE(tracked,1)=1 AND COALESCE(tier,'published')="
        "'published'").fetchone()["c"]
    slots = max(0, MAX_OPEN - open_tracked)
    ideas = sorted(rep.get("ideas", []),
                   key=lambda x: (x.get("net_risk_reward") or 0), reverse=True)
    n = 0
    has_value = any(i.get("section") == "value" for i in
                    (rep.get("ideas") or []) + [nm.get("idea") or nm for nm in
                                                rep.get("near_misses") or []])
    nifty = nifty_now() if has_value else None
    n_value = log_value(conn, rep, nifty)
    ideas = [i for i in ideas if i.get("section") != "value"]
    for rank, i in enumerate(ideas):
        dup = conn.execute(
            "SELECT 1 FROM calls WHERE ticker=? AND status IN "
            "('PENDING','TRIGGERED') AND COALESCE(tier,'published')="
            "'published'",
            (i["ticker"],),
        ).fetchone()
        if dup:
            continue  # don't stack duplicate live calls on one ticker
        conn.execute(
            """INSERT INTO calls (pub_date, section, ticker, name, action,
               currency, entry_lo, entry_hi, stop_loss, target_1, target_2,
               validity_days, alloc_pct, risk_tier, conviction, updated,
               ruleset_version, tracked, hold_days, setup, tier, regime_state)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'published',?)""",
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
                i.get("regime_state"),
            ),
        )
        n += 1
    n_nm = log_near_misses(conn, rep, nifty)
    conn.commit()
    try:
        n_ch = log_chart_shadow(conn, rep["date"])
        if n_ch:
            print(f"[tracker] chart shadow checks recorded for {n_ch} call(s)")
    except Exception as e:  # noqa: BLE001
        print(f"[tracker] chart shadow logging failed: {e}")
    print(f"[tracker] logged {n} new calls"
          + (f" + {n_nm} near-miss paper call(s)" if n_nm else "")
          + (f" + {n_value} value tranche(s)" if n_value else ""))


def log_chart_shadow(conn, pub_date: str, charts: dict | None = None) -> int:
    """Record the shadow chart checks for calls published today (published
    and near-miss). Pure bookkeeping: nothing reads would_block except the
    weekly review, and no gate does."""
    import chart
    doc = charts if charts is not None else chart.load(OUT)
    n = 0
    for r in conn.execute(
            "SELECT * FROM calls WHERE pub_date=? AND id NOT IN "
            "(SELECT call_id FROM chart_shadow)", (pub_date,)).fetchall():
        ch = (doc.get("charts") or {}).get(r["ticker"])
        sh = chart.shadow_checks(ch, r["entry_lo"], r["entry_hi"],
                                 r["target_1"]) if ch else {}
        if not sh:
            continue
        conn.execute("INSERT OR IGNORE INTO chart_shadow VALUES (?,?,?,?,?,?)",
                     (r["id"], pub_date, r["ticker"], sh["setup"],
                      json.dumps(sh["checks"]), sh["would_block"]))
        conn.execute("UPDATE calls SET chart_setup=? WHERE id=?",
                     (sh["setup"], r["id"]))
        n += 1
    conn.commit()
    return n


def nifty_now() -> float | None:
    """NIFTY 50's latest close, stored on a value tranche the moment it
    fills. It used to be left empty and looked up later, so a missing price
    day changed the benchmark a tranche was judged against."""
    try:
        import prices
        v = prices.last_close(["^NSEI"]).get("^NSEI")
        return round(float(v), 2) if v else None
    except Exception:  # noqa: BLE001
        return None


def log_value_near_miss(conn, rep: dict, nm: dict,
                        nifty: float | None) -> int:
    """A value idea sent to YOUR CALL has no stop, so it cannot be a row in
    `calls` (evaluate() needs one). It becomes one paper row in
    value_tranches with setup 'near_miss': priced from publication, never in
    the value book or the committed-rupees total."""
    i = nm.get("idea") or nm
    v = i.get("value") or {}
    price = v.get("price") or i.get("current_price")
    if not price:
        return 0
    if conn.execute(
            "SELECT 1 FROM value_tranches WHERE ticker=? AND status IN "
            "('PENDING','FILLED')", (nm["ticker"],)).fetchone():
        return 0                        # already a live value or paper row
    conn.execute(
        """INSERT INTO value_tranches (pub_date, ticker, name, setup,
           tranche_no, planned_inr, level_price, drop_pct, deadline,
           ref_price, fair_mid, status, fill_date, fill_price, fill_reason,
           nifty_at_fill, updated)
           VALUES (?,?,?, 'near_miss', 1, 0, ?, 0, ?, ?, ?, 'FILLED', ?, ?,
                   ?, ?, ?)""",
        (rep["date"], nm["ticker"], i.get("name", ""), price, rep["date"],
         price, v.get("fair_mid"), rep["date"], price,
         ("paper: YOUR CALL (" + str(nm.get("failed_rule") or "")[:80]
          + ")"), nifty, rep["date"]))
    return 1


def log_near_misses(conn, rep: dict, nifty: float | None = None) -> int:
    """Track YOUR CALL ideas as paper calls (tier near_miss, tracked=0 so
    they never touch the model book). This is how the system learns whether a
    quality gate is too strict: near-misses that beat published ideas over 20+
    closed calls mean a gate is wrong.

    A value near-miss has no stop and used to be skipped here without a
    word; it is now a paper row in value_tranches (log_value_near_miss)."""
    n = 0
    for nm in rep.get("near_misses") or []:
        i = nm.get("idea") or nm
        if (i.get("section") or nm.get("section")) == "value":
            n += log_value_near_miss(conn, rep, nm, nifty)
            continue
        z = i.get("entry_zone") or nm.get("entry_zone")
        if not z or i.get("stop_loss") is None or i.get("target_1") is None:
            continue
        if conn.execute(
                "SELECT 1 FROM calls WHERE ticker=? AND status IN "
                "('PENDING','TRIGGERED')", (nm["ticker"],)).fetchone():
            continue                    # never stack on any live call
        conn.execute(
            """INSERT INTO calls (pub_date, section, ticker, name, action,
               currency, entry_lo, entry_hi, stop_loss, target_1, target_2,
               validity_days, alloc_pct, risk_tier, conviction, updated,
               ruleset_version, tracked, hold_days, setup, tier, regime_state)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,'near_miss',?)""",
            (rep["date"], i.get("section", "trade"), nm["ticker"],
             i.get("name", ""), i.get("action", "BUY"),
             i.get("currency", "INR"), z[0], z[1], i["stop_loss"],
             i["target_1"], i.get("target_2"),
             0 if i.get("section") == "short" else i.get("validity_days", 5),
             i.get("alloc_pct", 5), i.get("risk_tier", "MEDIUM"),
             i.get("conviction", "MEDIUM"), rep["date"], EPOCH,
             i.get("hold_days"),
             "post_earnings" if i.get("setup") == "post_earnings"
             else "general", i.get("regime_state")))
        n += 1
    return n




# ----------------------------------------------------------- value tranches
def log_value(conn, rep: dict, nifty: float | None = None) -> int:
    """A value idea has no swing stop and no hit-rate target, so it is NOT a
    row in `calls` (evaluate() would crash on a missing stop). Each staged
    buy is its own row here, tracked separately, because the question is how
    each entry did against NIFTY, not whether a target was touched."""
    n = 0
    for i in rep.get("ideas") or []:
        v = i.get("value") or {}
        if i.get("section") != "value" or not v.get("tranches"):
            continue
        if conn.execute(
                "SELECT 1 FROM value_tranches WHERE ticker=? AND status IN "
                "('PENDING','FILLED') AND COALESCE(setup,'value')='value'",
                (i["ticker"],)).fetchone():
            continue                    # one live staged buy per name
        deadline = (dt.date.fromisoformat(rep["date"])
                    + dt.timedelta(days=int(v.get("tranche_days", 30)))
                    ).isoformat()
        for t in v["tranches"]:
            now = t.get("drop_pct", 0) == 0
            conn.execute(
                """INSERT INTO value_tranches (pub_date, ticker, name, setup,
                   tranche_no, planned_inr, level_price, drop_pct, deadline,
                   ref_price, fair_mid, status, fill_date, fill_price,
                   fill_reason, nifty_at_fill, updated)
                   VALUES (?,?,?, 'value', ?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rep["date"], i["ticker"], i.get("name", ""), t["n"],
                 t["amount_inr"], t["level"], t.get("drop_pct", 0), deadline,
                 v.get("price"), v.get("fair_mid"),
                 "FILLED" if now else "PENDING",
                 rep["date"] if now else None,
                 t["level"] if now else None,
                 "at publication" if now else None,
                 nifty if now else None, rep["date"]))
            n += 1
    return n


def fill_decision(tr: dict, bars: list, today: str):
    """(fill_date, fill_price, reason) or None, for one PENDING tranche.

    `bars` = [(iso_date, open, low, close)] after publication. A tranche is
    filled when the price reaches its level (low <= level; a gap below the
    level fills at the open), or at the close of the first session on/after
    its deadline, whichever comes first. Pure, so it is testable."""
    for d, o, lo, c in bars:
        if d <= tr["pub_date"]:
            continue
        if lo <= tr["level_price"]:
            return d, min(tr["level_price"], o), "price reached its level"
        if d >= tr["deadline"]:
            return d, c, "time limit reached"
    return None


def bench_return(series: list, fill_date: str, months: int):
    """% move of [(iso_date, close)] from the fill date to `months` later,
    or None if that date has not arrived yet (never a partial figure)."""
    start = next((c for d, c in series if d >= fill_date), None)
    end_d = (dt.date.fromisoformat(fill_date)
             + dt.timedelta(days=round(months * 30.4))).isoformat()
    if start is None or not series or series[-1][0] < end_d:
        return None
    end = next((c for d, c in series if d >= end_d), None)
    return round((end / start - 1) * 100, 2) if end else None


def evaluate_value() -> None:
    conn = db()
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM value_tranches WHERE status IN ('PENDING','FILLED') "
        "AND COALESCE(setup,'value') IN ('value','near_miss')")]
    if not rows:
        return
    today = dt.date.today().isoformat()
    # one batched read through the shared price store (task 12) for every
    # tranche and NIFTY, instead of a download per tranche
    import prices
    try:
        got = prices.frames(sorted({r["ticker"] for r in rows} | {"^NSEI"}),
                            start=min(r["pub_date"] for r in rows))
    except Exception:  # noqa: BLE001
        got = {}

    def bars_of(sym, start):
        try:
            h = got.get(sym)
            if h is None:
                return []
            h = h[h.index >= start].dropna()
            return [(i.date().isoformat(), float(r["Open"]), float(r["Low"]),
                     float(r["Close"])) for i, r in h.iterrows()]
        except Exception:  # noqa: BLE001
            return []
    nifty = None
    for r in rows:
        bars = bars_of(r["ticker"], r["pub_date"])
        if not bars:
            continue
        last = bars[-1][3]
        if r["status"] == "PENDING":
            hit = fill_decision(r, bars, today)
            if hit:
                if nifty is None:
                    nifty = bars_of("^NSEI", min(x["pub_date"] for x in rows))
                nf = next((c for d, o, lo, c in nifty if d >= hit[0]), None)
                conn.execute(
                    "UPDATE value_tranches SET status='FILLED', fill_date=?, "
                    "fill_price=?, fill_reason=?, nifty_at_fill=? WHERE id=?",
                    (hit[0], hit[1], hit[2], nf, r["id"]))
        conn.execute("UPDATE value_tranches SET last_price=?, updated=? "
                     "WHERE id=?", (round(last, 4), today, r["id"]))
    conn.commit()
    print(f"[tracker] value tranches evaluated: {len(rows)}")


def value_book() -> list:
    """Filled tranches with return since fill and vs NIFTY since fill, plus
    the 3/6/12-month figures once those dates have arrived."""
    conn = db()
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM value_tranches WHERE status='FILLED' "
        "AND fill_price IS NOT NULL AND COALESCE(setup,'value')='value' "
        "ORDER BY fill_date")]
    if not rows:
        return []
    try:
        import prices                    # the shared price store (task 12)
        h = prices.frames(["^NSEI"],
                          start=min(r["fill_date"] for r in rows))["^NSEI"]
        h = h.dropna()
        ser = [(i.date().isoformat(), float(v)) for i, v in h["Close"].items()]
    except Exception:  # noqa: BLE001
        ser = []
    out = []
    for r in rows:
        ret = (round((r["last_price"] / r["fill_price"] - 1) * 100, 2)
               if r.get("last_price") and r["fill_price"] else None)
        nf = r.get("nifty_at_fill") or next(
            (c for d, c in ser if d >= r["fill_date"]), None)
        nret = (round((ser[-1][1] / nf - 1) * 100, 2)
                if ser and nf else None)
        out.append({"ticker": r["ticker"], "tranche": r["tranche_no"],
                    "fill_date": r["fill_date"], "fill_price": r["fill_price"],
                    "return_pct": ret, "nifty_pct": nret,
                    "vs_nifty_pts": (round(ret - nret, 2)
                                     if ret is not None and nret is not None
                                     else None),
                    "planned_inr": r["planned_inr"]})
    return out


# ------------------------------------------------- split / bonus rescaling
def apply_corporate_actions(conn, actions: dict, today: str) -> list:
    """Rescale the levels of OPEN calls across a split or bonus ex-date, once.

    Yahoo's history is back-adjusted for splits, so a call written in
    pre-split prices would show a fake stop hit the day after the ex-date.
    `actions` is {ticker: [{ex_date, type, factor}]} (official.json). The
    NSE adjustmentFactor is new/old price (1:1 bonus = 0.5). Dividends are
    never scaled. Keyed on (call_id, ex_date): a second run changes nothing.
    Returns the log lines."""
    log = []
    rows = conn.execute("SELECT * FROM calls WHERE status IN "
                        "('PENDING','TRIGGERED')").fetchall()
    for r in rows:
        acts = (actions.get(r["ticker"])
                or actions.get(yahoo_symbol(r["ticker"], r["section"])) or [])
        for a in acts:
            f, ex = a.get("factor"), a.get("ex_date") or ""
            if (a.get("type") not in ("SPLIT", "BONUS") or not f
                    or not 0 < f < 1 or not ex or ex > today
                    or ex < (r["pub_date"] or "")):
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO call_adjustments VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?)",
                (r["id"], ex, a["type"], f, r["entry_lo"], r["entry_hi"],
                 r["stop_loss"], r["target_1"], r["target_2"],
                 r["entry_fill"], today))
            if cur.rowcount != 1:
                continue
            def sc(v):
                return None if v is None else round(v * f, 2)
            conn.execute(
                "UPDATE calls SET entry_lo=?, entry_hi=?, stop_loss=?, "
                "target_1=?, target_2=?, entry_fill=? WHERE id=?",
                (sc(r["entry_lo"]), sc(r["entry_hi"]), sc(r["stop_loss"]),
                 sc(r["target_1"]), sc(r["target_2"]), sc(r["entry_fill"]),
                 r["id"]))
            log.append(f"[tracker] {r['ticker']} call {r['id']}: "
                       f"{a['type'].lower()} ex {ex}, levels x{f} "
                       f"(stop {r['stop_loss']} -> {sc(r['stop_loss'])})")
    conn.commit()
    return log


def _apply_actions_from_official(conn) -> None:
    try:
        with open(os.path.join(OUT, "official.json")) as f:
            acts = json.load(f).get("corporate_actions") or {}
        for line in apply_corporate_actions(conn, acts,
                                            dt.date.today().isoformat()):
            print(line)
    except (OSError, ValueError):
        pass
    except Exception as e:  # noqa: BLE001
        print(f"[tracker] corporate-action rescaling failed: {e}")


# -------------------------------------------------------------- evaluate
def evaluate() -> None:
    conn = db()
    _apply_actions_from_official(conn)
    try:
        evaluate_value()
    except Exception as e:  # noqa: BLE001
        print(f"[tracker] value tranche evaluation failed: {e}")
    rows = conn.execute(
        "SELECT * FROM calls WHERE status IN ('PENDING','TRIGGERED')"
    ).fetchall()
    if not rows:
        print("[tracker] no live calls")
        return
    today = dt.date.today()

    # ---- one batched read through the shared price store (task 12). It
    #      retries the names that come back empty once, which replaces the
    #      old per-symbol retry downloads.
    syms = sorted({yahoo_symbol(r["ticker"], r["section"]) for r in rows})
    earliest = min(r["trigger_date"] or r["pub_date"] for r in rows)
    batch = None
    for attempt in range(3):
        try:
            import prices
            batch = prices.frames(syms, start=earliest)
            break
        except Exception as e:  # noqa: BLE001
            print(f"[tracker] batch fetch attempt {attempt+1} failed: {e}")
            time.sleep(10)

    def hist_for(sym: str, start: str):
        try:
            df = batch.get(sym)
            if df is None:
                return None
            df = df.dropna(how="all")
            df = df[df.index >= start]
            return df if not df.empty else None
        except Exception:  # noqa: BLE001
            return None

    stale = []
    for r in rows:
        sym = yahoo_symbol(r["ticker"], r["section"])
        start = r["trigger_date"] or r["pub_date"]
        hist = hist_for(sym, start) if batch is not None else None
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

        timing = None
        if close_price and entry_fill and trigger_date and close_date:
            # closing now: its entry timing is final, store it once
            timing = timing_of(hist, trigger_date, entry_fill, is_short,
                               close_date)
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
        if timing:
            store_timing(conn, r["id"], timing)
    conn.commit()
    msg = f"[tracker] evaluated {len(rows)} live calls"
    if stale:
        msg += f" | STALE (no price data, stops NOT checked): {', '.join(stale)}"
    print(msg)


def store_timing(conn, call_id: int, t: dict) -> None:
    conn.execute("UPDATE calls SET day1_pct=?, mae_pct=?, mfe_pct=?, "
                 "timing_days=? WHERE id=?",
                 (t["day1_pct"], t["mae_pct"], t["mfe_pct"],
                  t["days_tracked"], call_id))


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
        "AND COALESCE(tier,'published')='published' ORDER BY pub_date"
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
        "SELECT * FROM calls WHERE COALESCE(tier,'published')='published' "
        "AND (close_date >= ? OR "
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
