# v3.6.1 — the NYSE calendar computes itself, and a guard against my own mistake

## What broke on your Mac

`bash scripts/run_us.sh --force` refused to run because
`data/us_early_close.csv` was not present on your machine. Two tests failed,
both of them CRITICAL, so the run stopped.

The file is in the v3.6 zip, so this was an upgrade artefact — but the file
being missing is not the bug. **The bug is that a missing data file could
stop a report at all.** That is the second time I have done this: on Sunday
it was a gitignore check, today a holiday list. Neither made a single number
wrong.

## Fixed properly: the calendar is derived, not looked up

Every NYSE closure follows a rule, so `market_calendar.py` now computes them:

- fixed dates with weekend shifting — New Year's Day, Juneteenth,
  Independence Day, Christmas (a Saturday holiday moves to the Friday, a
  Sunday one to the Monday; a Saturday New Year is not observed at all)
- nth-weekday rules — MLK, Washington's Birthday, Memorial Day, Labor Day,
  Thanksgiving
- Good Friday, from the Gregorian Easter algorithm
- the 13:00 ET half-days — the day after Thanksgiving, and Independence Day
  eve and Christmas Eve when each is a weekday and not itself the holiday

Cross-checked against the list that shipped with the project: the computed
2026 calendar matches all ten dates exactly.

The CSV files are now an optional **addition**, for the unscheduled closures
no rule can predict — a national day of mourning, a weather closure. Delete
them both and the calendar is still correct; there is a test that deletes
them and checks exactly that. It also removes the annual January chore for
the US side. (NSE holidays still need the CSV — they follow no rule — so the
suite now warns, advisory only, if that list looks too short.)

## And a guard so this cannot happen a third time

A new test reads the source of every CRITICAL test and fails if it depends on
a data file, on git, on the network, or on the environment. Critical tests
may read code and config only — if those are wrong the arithmetic is wrong.
Everything else is advisory and rides along in the report instead of blocking
it.

I verified the guard by planting the exact mistake I made today — a critical
test asserting `us_early_close.csv` exists — and confirming it is caught by
name.

63 tests, all green with `data/us_holidays.csv` and `data/us_early_close.csv`
deleted.
