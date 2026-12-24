#!/usr/bin/env python3
"""
Daily snapshots of the report files, so the GUI can show past days.

  python3 scripts/archive_reports.py

Copies the files written TODAY into out/archive/<YYYY-MM-DD>/ and deletes
folders older than gui.archive_days. Only today's files: the Sunday run must
not file Friday's report under Sunday. There is no backfill; history starts
with the first run after this script shipped.

It always exits 0. A snapshot is never worth failing a run over.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FILES = ["report.json", "report_us.json", "week_ahead.json",
         "scorecard.json", "ipo_analysis.json", "charts.json",
         "pre_gate.json", "market_context.json", "ipo.json", "intl.json",
         "value.json", "attribution.json", "compliance.json", "risk.json",
         "capital.json", "market_status.json"]
DEFAULT_DAYS = 90


def keep_days(root: str) -> int:
    try:
        from config_loader import load
        return int((load(root).get("gui") or {}).get("archive_days",
                                                     DEFAULT_DAYS))
    except Exception as e:  # noqa: BLE001
        print(f"[archive] config unreadable, keeping {DEFAULT_DAYS} days: {e}")
        return DEFAULT_DAYS


def archive(root: str = ROOT, today: dt.date | None = None,
            days: int | None = None) -> dict:
    today = today or dt.date.today()
    days = keep_days(root) if days is None else days
    out = os.path.join(root, "out")
    base = os.path.join(out, "archive")
    dest = os.path.join(base, today.isoformat())
    copied = []
    for name in FILES:
        src = os.path.join(out, name)
        try:
            if dt.date.fromtimestamp(os.path.getmtime(src)) != today:
                continue
            os.makedirs(dest, exist_ok=True)
            shutil.copy2(src, os.path.join(dest, name))
            copied.append(name)
        except FileNotFoundError:
            continue
        except OSError as e:
            print(f"[archive] could not copy {name}: {e}")
    removed = []
    # days <= 0 would delete today's folder too; treat it as "never prune"
    cutoff = (today - dt.timedelta(days=days)).isoformat() if days > 0 else ""
    for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d) and d <= cutoff:
            shutil.rmtree(os.path.join(base, d), ignore_errors=True)
            removed.append(d)
    return {"copied": copied, "removed": removed, "dir": dest}


def main() -> int:
    try:
        r = archive()
        print(f"[archive] {len(r['copied'])} file(s) saved, "
              f"{len(r['removed'])} old day(s) removed")
    except Exception as e:  # noqa: BLE001
        print(f"[archive] failed, the run continues: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
