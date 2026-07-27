#!/usr/bin/env python3
"""
Market calendar — is each market open today?

  market_calendar.py gate    exit 0 if the daily run should proceed,
                             exit 3 if NSE is closed today (holiday/weekend)
  market_calendar.py status  print open/closed flags (also written into
                             out/market_status.json for the analyst)

Holiday lists live in data/nse_holidays.csv and data/us_holidays.csv —
one YYYY-MM-DD per line, # comments allowed. VERIFY THEM each January
against the official NSE circular and NYSE calendar.
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_holidays(name: str) -> set:
    path = os.path.join(ROOT, "data", name)
    days = set()
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#"):
                days.add(line)
    return days


def status(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    iso = today.isoformat()
    weekend = today.weekday() >= 5
    nse_open = (not weekend) and iso not in load_holidays("nse_holidays.csv")
    us_open = (not weekend) and iso not in load_holidays("us_holidays.csv")
    return {
        "date": iso,
        "weekend": weekend,
        "nse_open_today": nse_open,
        "us_open_today": us_open,   # note: US session is tonight IST
        "crypto_open": True,
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    s = status()
    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    with open(os.path.join(ROOT, "out", "market_status.json"), "w") as f:
        json.dump(s, f, indent=1)
    print(f"[calendar] {s}")
    if cmd == "gate":
        sys.exit(0 if s["nse_open_today"] else 3)
