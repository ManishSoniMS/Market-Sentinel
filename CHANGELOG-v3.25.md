# v3.25 — Sentinel Desk, part 1: the local API server

No `ruleset_version` change: nothing about which ideas are published changed.

## Added
- `scripts/gui_server.py` and `scripts/gui_api.py`: a loopback-only server
  (standard library, no new dependency) with read, write and job endpoints.
  See [docs/gui.md](docs/gui.md). The screens come later; `gui/index.html` is a
  placeholder.
- `scripts/gui.sh`, and `scripts/archive_reports.py`, which the three run
  scripts call so past reports can be shown. No backfill.
- `gui:` block in `config.yaml`.
- `docs/gui-design.md`.

## Changed
- Printers that the API needs are now data functions plus a printer:
  `plan.taxbook_data` (CLI output identical, pinned by a test),
  `plan.plan_buy_qty`, `portfolio.ledger_entries` (used by `/list`),
  `portfolio.day_change`, `portfolio.totals_by_currency`,
  `shadow_review.closed_shadow_rows` and `review`.
- `attribution.diagnose` loads `plan.py` through `attribution._plan()`. Without
  this an offline read fetched the USD rate from the network.
- `.gitignore` covers `config.local.yaml.bak`, which holds personal values.

## Not changed, found on the way
- `portfolio.py export` and `/holdings` add dollar and rupee holdings together
  without converting. The GUI totals per currency instead. Harmless while every
  holding is in rupees.
