# v3.26 — Sentinel Desk, part 2: the screens

No `ruleset_version` change: nothing about which ideas are published changed.

## Added
- `gui/`: design system, app shell (sidebar, toolbar, inspector, tab bar,
  command palette) and six screens: Today, Reports, Ideas, Calls, Portfolio,
  Ledger. The rest show "Arrives in the next update". See
  [docs/gui.md](docs/gui.md#screens).
- `gui/dist/`, the committed build, and `scripts/gui_build_hash.mjs`.
- Test `gui_dist_matches_source` fails when the build is stale, and
  `gui_emoji_map_covers_scripts` when a script gains an unmapped emoji.
- API fields the screens need: report blocks, nearest open calls, calls
  summary per market and ruleset (`epoch=current`), FIFO lots, allocation
  weights, realised this year, price dates, days held, last runs, IPO rows.

## Changed
- Wording and verdicts that lived inside Telegram formatters are now shared
  functions and constants in `send_telegram.py`. Rendered messages were
  compared before and after and are identical.
- `scorecard.closed_summary` is new.
- The daily archive also keeps the files the report sections read.
- The server fills the page's token placeholder.
- Today counts the same warnings Telegram's health block does.
- `docs_check.py` skips `node_modules` at any depth.
- `docs/gui-design.md`: the colours in section 4 failed the spec's own 4.5:1
  contrast rule for text. Darker text and fill variants were added, and
  `--label-3` changed in both themes.

## Install commands
Node v24.11.1, npm 11.6.2. `npm create vite` was not run, because it prompts
in a folder that is not empty; the files were written by hand.

```bash
cd gui
npm install react react-dom react-router @tanstack/react-query framer-motion \
  @phosphor-icons/react lightweight-charts clsx \
  @fontsource-variable/geist @fontsource-variable/geist-mono
npm install -D typescript vite @vitejs/plugin-react tailwindcss \
  @tailwindcss/vite vitest @testing-library/react @testing-library/dom \
  @testing-library/jest-dom jsdom @types/node @types/react @types/react-dom
```

## Pre-flight
- [x] No emoji in `gui/src` markup or copy.
- [x] Geist and Geist Mono only.
- [x] One blue accent; green, red and amber only carry meaning; no `#000`.
- [x] No equal three-card row; Today is asymmetric and one column on narrow
  screens.
- [x] No `h-screen`; layout is CSS Grid. The sidebar column is a flex stack.
- [x] Every built screen has loading, empty and error states.
- [x] Animation on transform and opacity only; reduced motion honoured.
- [x] z-index values are 10, 20, 30, 40 and 50.
- [x] No money arithmetic in TypeScript; what arithmetic there is scales
  charts and lists.
- [x] Every write shows its Telegram command and is off on readers.
- [x] No filler words.

## Short of the spec
- The inspector does not share a `layoutId` with the selected row, and rows do
  not animate when re-sorted.
- Idea rows show "passed the gates" or the failed rule, because the report
  carries no list of passed gates.
- Today has no value sparkline: the API sends no value series.
- The calls summary comes from `/api/calls`, since `/api/scorecard` has no
  per-market figures for each ruleset.
- The main script chunk is over Vite's 500 kB warning size.

## Fixed
- Dollar and rupee amounts were added together. A US holding showed about a
  ninetieth of its real weight, and totals were wrong wherever both currencies
  appeared: `/holdings`, the realised figure, `portfolio.json` (which planning
  capital reads), the weekly scorecard segments and the system-call versus
  own-pick attribution, the risk report's weights and the gold and silver
  rebalance line. All now sum in rupees. Cost converts at the rate stored
  on each transaction, value at today's rate. A rupee-only book gives the same
  figures as before.
