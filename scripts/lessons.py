#!/usr/bin/env python3
"""
Lessons check — are the lessons dated, scoped to the market state they were
learned in, and fresh? Python only, no model, and it NEVER edits the file:
data/lessons.md belongs to the Sunday analyst.

Why this exists: lessons L2 and L10 were learned in a falling market and were
being applied in a rising one (Nov 2026). A lesson now carries the regime
state(s) it was learned in:

    L10 [2026-09-12, 4 cases, BEARISH]: ...
    L7  [2026-11-13, 25 cases, BEARISH/NEUTRAL]: ...
    C2  [2026-10-11, candidate, 1 case, RECOVERY]: ...

A lesson with no state is treated as applying everywhere (and is reported as
unscoped so the Sunday run adds one). One older than 8 weeks without a fresh
date has not been re-confirmed and is reported as stale.

  lessons.py check     print the table and the problems
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "lessons.md")
STATES = ("BEARISH", "NEUTRAL", "RECOVERY", "BULLISH")
STALE_DAYS = 56          # 8 weeks, the rule already in the weekly prompt

_LINE = re.compile(r"^\s*([LC]\d+)\s*\[([^\]]*)\]\s*:\s*(.*)$")


def parse_lessons(text: str) -> list:
    """[{id, date, cases, candidate, states, scoped, text}] from the file.

    States are read from the bracket as any of BEARISH/NEUTRAL/RECOVERY/
    BULLISH, separated by commas, slashes or '+'. No state = applies in all
    (scoped False). Lines that are not lessons are ignored."""
    out = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        lid, head, body = m.groups()
        date = re.search(r"\d{4}-\d{2}-\d{2}", head)
        cases = re.search(r"(\d+)\s*cases?", head, re.I)
        states = [s for s in STATES if re.search(rf"\b{s}\b", head, re.I)]
        out.append({
            "id": lid,
            "date": date.group(0) if date else None,
            "cases": int(cases.group(1)) if cases else None,
            "candidate": bool(re.search(r"\bcandidate\b", head, re.I))
            or lid.startswith("C"),
            "states": states,
            "scoped": bool(states),
            "text": body.strip(),
        })
    return out


def applies_in(lesson: dict, state: str) -> bool:
    """May this lesson be cited as a reason today? An unscoped lesson
    applies everywhere; a scoped one only in its own states."""
    return (not lesson["states"]) or state in lesson["states"]


def check(lessons: list, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    rows, stale, unscoped, undated = [], [], [], []
    for l in lessons:
        age = None
        if l["date"]:
            age = (today - dt.date.fromisoformat(l["date"])).days
        row = {**l, "age_days": age,
               "stale": age is not None and age > STALE_DAYS}
        rows.append(row)
        if l["date"] is None:
            undated.append(l["id"])
        if row["stale"]:
            stale.append(l["id"])
        if not l["scoped"]:
            unscoped.append(l["id"])
    return {"rows": rows, "stale": stale, "unscoped": unscoped,
            "undated": undated,
            "ok": not (stale or unscoped or undated)}


def run() -> int:
    if not os.path.exists(PATH):
        print("[lessons] no data/lessons.md yet")
        return 0
    res = check(parse_lessons(open(PATH).read()))
    print(f"{'id':<5}{'date':<12}{'cases':>6}  {'age':>5}  states")
    for r in res["rows"]:
        print(f"{r['id']:<5}{(r['date'] or 'UNDATED'):<12}"
              f"{(r['cases'] if r['cases'] is not None else '?'):>6}  "
              f"{(str(r['age_days']) + 'd') if r['age_days'] is not None else '?':>5}"
              f"  {'/'.join(r['states']) or 'ALL (unscoped)'}"
              f"{'  STALE' if r['stale'] else ''}"
              f"{'  candidate' if r['candidate'] else ''}")
    if res["stale"]:
        print(f"\nSTALE (older than {STALE_DAYS // 7} weeks, not "
              f"re-confirmed): {', '.join(res['stale'])}")
    if res["unscoped"]:
        print(f"UNSCOPED (no regime state, applies everywhere): "
              f"{', '.join(res['unscoped'])}")
    if res["undated"]:
        print(f"UNDATED: {', '.join(res['undated'])}")
    if res["ok"]:
        print("\nAll lessons are dated, scoped and fresh.")
    return 0


if __name__ == "__main__":
    sys.exit(run())
