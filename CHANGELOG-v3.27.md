# v3.27 — Sentinel Desk, part 3: the remaining screens

No `ruleset_version` change: nothing about which ideas are published changed.

## Added
- Twelve screens: Value book, IPOs, Tax, International, Scorecard, Shadow
  checks, Markets, Terminal, Pipeline, Runs & logs, Health and Settings. See
  [docs/gui.md](docs/gui.md#screens).
- Job runner: spending jobs ask first and state the cost; logs stream and
  resume after a dropped connection.
- Settings: your values with a preview of the file change before it is
  written, every config key with its source, reduced motion and compact
  density.
- API: `GET /api/health`, `GET /api/intl/routes`, `preview` on
  `POST /api/config/local`, and the fields the screens need.
- Data functions shared with the CLI and Telegram: `plan.realised_sales`,
  `intl.ranked_routes`, `terminal.top_movers`,
  `shadow_review.per_check_summary`, `scorecard.r_distribution`,
  `value.tranche_state`, `send_telegram.fact_sheet`.
- Tests: the new data against CLI output, `gui_routes_complete`,
  `gui_no_hex_outside_tokens`, and vitest for jobs, IPO facts, shadow,
  settings, terminal and axe on every screen.

## Changed
- Each screen loads as its own chunk. `PriceChart` is created once and then
  updated.
- `plan.realised_this_fy` and the new per-sale list use one FIFO walk. Its
  output is unchanged, and so are the IPO cards.
- GUI jobs run with `PYTHONUNBUFFERED=1`, so their logs appear as they are
  written instead of in lumps.

## Install commands
```bash
cd gui
npm install --save-dev axe-core@4.14.1
```

## Build size (gzipped)
Initial load about 224 KB of JavaScript and 7 KB of CSS (budget 400 KB). The
chart chunk is about 55 KB and loads only where a chart is shown.

## Pre-flight (task 18 list, run on the new screens)
- [x] No emoji in `gui/src` markup or copy.
- [x] Geist and Geist Mono only.
- [x] One blue accent; green, red and amber only carry meaning; no `#000`.
- [x] No equal three-card row.
- [x] No `h-screen`; layout is CSS Grid.
- [x] Every screen has loading, empty and error states.
- [x] Animation on transform and opacity only; reduced motion honoured.
- [x] No new z-index values.
- [x] No money arithmetic in TypeScript.
- [x] Every ledger write shows its Telegram command and is off on readers.
- [x] No filler words.

## Short of the spec
- The main chunk is over Vite's 500 kB (uncompressed) warning size.
- Settings changes are not ledger writes, so they show a file diff rather
  than a Telegram command, and work on a reader.
