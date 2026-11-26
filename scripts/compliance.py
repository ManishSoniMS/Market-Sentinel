#!/usr/bin/env python3
"""
Foreign-asset compliance — Schedule FA tracking for Indian ITR.

Holding any foreign share makes Schedule FA disclosure mandatory, and it is
the one part of the return a retail investor is most likely to get wrong,
for three reasons:

  1. Schedule FA runs on the CALENDAR year (1 Jan - 31 Dec). The rest of
     your ITR runs on the financial year. People report the wrong window.
  2. It wants the PEAK value during that calendar year, not just the
     closing value. Peak is unknowable after the fact unless something
     recorded it as it happened — which is exactly what this does, because
     the pipeline already prices your holdings every day.
  3. Disclosure is mandatory regardless of value. The Finance (No. 2) Act
     2024 raised the penalty threshold to Rs 20 lakh aggregate, so a small
     holding is unlikely to attract the Rs 10 lakh penalty — but that is
     penalty relief, not a reporting exemption.

  compliance.py snapshot   record today's foreign holdings (daily run)
  compliance.py report     Schedule FA figures per calendar year
  compliance.py status     obligations, deadlines, LRS headroom

NOT TAX ADVICE. Official filing must use the SBI TT buying rate on each
relevant date; this uses a market USD/INR rate as a close approximation and
labels every figure accordingly. Confirm with a CA before filing.
"""
import datetime as dt
import json
import os
import sqlite3
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DB = os.path.join(ROOT, "data", "compliance.db")

with open(os.path.join(ROOT, "config.yaml")) as f:
    CFG = yaml.safe_load(f)
ICFG = CFG.get("intl", {})
COMP = ICFG.get("compliance", {})

SCHEMA = """
CREATE TABLE IF NOT EXISTS fa_snapshots (
  snap_date TEXT, ticker TEXT, qty REAL, price_usd REAL,
  usdinr REAL, value_inr REAL,
  PRIMARY KEY (snap_date, ticker)
);
CREATE TABLE IF NOT EXISTS lrs_remittances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  remit_date TEXT, amount_inr REAL, amount_usd REAL, note TEXT
);
"""

FOREIGN_CURRENCIES = {"USD"}


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
    conn.row_factory = sqlite3.Row
    return conn


def usdinr_rate() -> float:
    """Market rate. Official Schedule FA filing uses the SBI TT buying rate
    for each date; this is an approximation and is labelled as such."""
    try:
        import yfinance as yf
        h = yf.download("INR=X", period="5d", interval="1d",
                        progress=False, auto_adjust=True)
        if hasattr(h.columns, "levels"):
            h.columns = h.columns.get_level_values(0)
        c = h["Close"].dropna()
        if len(c):
            return float(c.iloc[-1])
    except Exception:  # noqa: BLE001
        pass
    return 89.0


def foreign_positions() -> list:
    p = os.path.join(OUT, "portfolio.json")
    if not os.path.exists(p):
        return []
    try:
        with open(p) as f:
            pos = json.load(f).get("positions", [])
    except Exception:  # noqa: BLE001
        return []
    return [x for x in pos
            if (x.get("currency") or "INR").upper() in FOREIGN_CURRENCIES]


# -------------------------------------------------------------- snapshot
def snapshot() -> None:
    """Record today's foreign holdings. Run daily; peak value depends on it."""
    pos = foreign_positions()
    if not pos:
        print("[compliance] no foreign holdings to snapshot")
        return
    rate = usdinr_rate()
    today = dt.date.today().isoformat()
    conn = db()
    for p in pos:
        px = p.get("last_price")
        if px is None:
            print(f"[compliance] ⚠️  no price for {p['ticker']} — today's "
                  f"peak-value record will be incomplete")
            continue
        conn.execute(
            "INSERT OR REPLACE INTO fa_snapshots VALUES (?,?,?,?,?,?)",
            (today, p["ticker"], p["qty"], px, rate,
             round(px * p["qty"] * rate, 2)))
    conn.commit()
    n = conn.execute("SELECT COUNT(*) c FROM fa_snapshots WHERE snap_date=?",
                     (today,)).fetchone()["c"]
    print(f"[compliance] snapshotted {n} foreign holding(s) at "
          f"USDINR {rate:.2f}")


# ---------------------------------------------------------------- report
def schedule_fa(year: int | None = None) -> dict:
    """Initial / peak / closing value per holding for one calendar year."""
    year = year or dt.date.today().year
    lo, hi = f"{year}-01-01", f"{year}-12-31"
    conn = db()
    rows = conn.execute(
        "SELECT * FROM fa_snapshots WHERE snap_date BETWEEN ? AND ? "
        "ORDER BY snap_date", (lo, hi)).fetchall()
    if not rows:
        return {"calendar_year": year, "holdings": [], "days_recorded": 0}

    by_ticker: dict = {}
    for r in rows:
        by_ticker.setdefault(r["ticker"], []).append(dict(r))

    holdings = []
    for ticker, snaps in by_ticker.items():
        peak = max(snaps, key=lambda s: s["value_inr"])
        closing = snaps[-1]
        first = snaps[0]
        holdings.append({
            "ticker": ticker,
            "initial_value_inr": round(first["value_inr"], 2),
            "initial_date": first["snap_date"],
            "peak_value_inr": round(peak["value_inr"], 2),
            "peak_date": peak["snap_date"],
            "closing_value_inr": round(closing["value_inr"], 2),
            "closing_date": closing["snap_date"],
            "days_recorded": len(snaps),
        })
    holdings.sort(key=lambda h: -h["peak_value_inr"])
    agg_peak = sum(h["peak_value_inr"] for h in holdings)
    return {
        "calendar_year": year,
        "holdings": holdings,
        "days_recorded": len({r["snap_date"] for r in rows}),
        "aggregate_peak_inr": round(agg_peak, 2),
        "complete_through": max(r["snap_date"] for r in rows),
    }


# ---------------------------------------------------------------- status
def status_obj() -> dict:
    pos = foreign_positions()
    today = dt.date.today()
    fa = schedule_fa(today.year)
    conn = db()
    fy_start = dt.date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    used = conn.execute(
        "SELECT COALESCE(SUM(amount_usd),0) s FROM lrs_remittances "
        "WHERE remit_date >= ?", (fy_start.isoformat(),)).fetchone()["s"]
    limit = COMP.get("lrs_annual_limit_usd", 250000)

    due = COMP.get("itr_due_date")
    days_to_due = None
    if due:
        try:
            days_to_due = (dt.date.fromisoformat(due) - today).days
        except ValueError:
            pass
    remind_from = COMP.get("remind_from_date")
    remind = False
    if remind_from:
        try:
            remind = today >= dt.date.fromisoformat(remind_from)
        except ValueError:
            pass

    return {
        "as_of": today.isoformat(),
        "holds_foreign_assets": bool(pos),
        "foreign_position_count": len(pos),
        "schedule_fa_required": bool(pos),
        "itr_form": "ITR-2 or ITR-3 (ITR-1 and ITR-4 cannot carry Schedule FA)",
        "reporting_period": f"calendar year {today.year} (1 Jan - 31 Dec)",
        "days_recorded_this_year": fa["days_recorded"],
        "aggregate_peak_inr": fa.get("aggregate_peak_inr", 0),
        "penalty_threshold_inr": 2000000,
        "above_penalty_threshold": fa.get("aggregate_peak_inr", 0) > 2000000,
        "itr_due_date": due,
        "days_to_itr_due": days_to_due,
        "reminder_active": remind,
        "lrs_used_usd_this_fy": round(used, 2),
        "lrs_limit_usd": limit,
        "lrs_headroom_usd": round(limit - used, 2),
    }


def status() -> None:
    s = status_obj()
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "compliance.json"), "w") as f:
        json.dump({"status": s, "schedule_fa": schedule_fa()}, f, indent=1)

    print("=" * 66)
    print("FOREIGN-ASSET COMPLIANCE")
    print("=" * 66)
    if not s["holds_foreign_assets"]:
        print("No foreign holdings registered — Schedule FA not triggered.")
        print("(Register US positions with /buy so this can track them.)")
        print("=" * 66)
        return
    print(f"Foreign holdings        : {s['foreign_position_count']}")
    print(f"Schedule FA             : REQUIRED — {s['itr_form']}")
    print(f"Reporting period        : {s['reporting_period']}")
    print(f"Days of price history   : {s['days_recorded_this_year']} "
          f"(peak value needs daily records)")
    print(f"Aggregate peak value    : Rs {s['aggregate_peak_inr']:,.0f}")
    print(f"Penalty threshold       : Rs {s['penalty_threshold_inr']:,} "
          f"aggregate — "
          + ("ABOVE: Black Money Act penalties can apply"
             if s["above_penalty_threshold"]
             else "below, so penalty relief applies"))
    print("                          (disclosure is mandatory either way)")
    if s["days_to_itr_due"] is not None:
        print(f"ITR due                 : {s['itr_due_date']} "
              f"({s['days_to_itr_due']} days)")
    print(f"LRS used this FY        : ${s['lrs_used_usd_this_fy']:,.0f} of "
          f"${s['lrs_limit_usd']:,} — ${s['lrs_headroom_usd']:,.0f} left")
    fa = schedule_fa()
    if fa["holdings"]:
        print("-" * 66)
        print("SCHEDULE FA FIGURES (approximate — filing needs SBI TT rates)")
        for h in fa["holdings"]:
            print(f"  {h['ticker']:<12} initial Rs {h['initial_value_inr']:>9,.0f}"
                  f" | peak Rs {h['peak_value_inr']:>9,.0f} "
                  f"({h['peak_date']}) | closing Rs "
                  f"{h['closing_value_inr']:>9,.0f}")
    print("=" * 66)
    print("Not tax advice. Confirm every figure with a CA before filing.")


def log_remittance(amount_inr: float, amount_usd: float, note: str = "") -> None:
    conn = db()
    conn.execute(
        "INSERT INTO lrs_remittances (remit_date, amount_inr, amount_usd, "
        "note) VALUES (?,?,?,?)",
        (dt.date.today().isoformat(), amount_inr, amount_usd, note))
    conn.commit()
    print(f"[compliance] logged LRS remittance Rs {amount_inr:,.0f} "
          f"(${amount_usd:,.2f})")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "snapshot":
        snapshot()
    elif cmd == "report":
        print(json.dumps(schedule_fa(
            int(sys.argv[2]) if len(sys.argv) > 2 else None), indent=1))
    elif cmd == "remit" and len(sys.argv) >= 4:
        log_remittance(float(sys.argv[2]), float(sys.argv[3]),
                       " ".join(sys.argv[4:]))
    else:
        status()
