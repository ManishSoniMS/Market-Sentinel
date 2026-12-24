# Task 18 — Sentinel Desk, part 2 of 3: design system, app shell, core screens

Prerequisites:
- `CLAUDE.md` Part B rules
- **task 17 merged** (the API in `scripts/gui_server.py` and
  `scripts/gui_api.py`)
- **`docs/gui-design.md` read in full before writing any code.** It is the
  design contract: dials, tokens, type ramp, layout, components, motion,
  emoji map, formatting, copy and accessibility.

New version: **v3.26**.

Run it as: `read CLAUDE.md, then docs/gui-design.md, then docs/prompts/18-gui-shell-and-core-screens.md, then do the task`.

This task builds the frontend in `gui/`:
- the design system
- the app shell (sidebar, toolbar, inspector, tab bar, command palette)
- six screens: **Today, Reports, Ideas, Calls, Portfolio, Ledger**

Task 19 adds the rest.

---

## Step 0 — Setup (write the exact commands into the changelog)

```bash
node -v        # need a current LTS; Vite states its minimum Node version, check it
cd gui && npm create vite@latest . -- --template react-ts   # into the existing gui/ (keep the placeholder until the build replaces it)
npm view react version; npm view vite version; npm view tailwindcss version   # use current stable, not memory
npm install react-router @tanstack/react-query framer-motion @phosphor-icons/react lightweight-charts clsx @fontsource-variable/geist @fontsource-variable/geist-mono
npm install -D tailwindcss @tailwindcss/vite vitest @testing-library/react @testing-library/jest-dom jsdom @types/node
```

- Before importing any package, confirm it is in `package.json`.
- If Tailwind's major version is not 4, follow that version's own setup.
  With v4, use the `@tailwindcss/vite` plugin and **no**
  `postcss.config.js` `tailwindcss` plugin.
- Commit `package.json` and `package-lock.json`. Add `gui/node_modules/`
  to `.gitignore`.
- Vite dev server: proxy `/api` to `http://127.0.0.1:8765` and pass the
  token from the env var `SENTINEL_TOKEN`, so `npm run dev` works against
  the running Python server.

## Structure

```
gui/
  src/
    main.tsx, App.tsx, routes.tsx
    styles/tokens.css        CSS variables from gui-design.md §4, light + dark + manual override
    styles/index.css         @import "tailwindcss"; @theme mapping tokens; font faces; base
    lib/api.ts               fetch wrapper: token from <meta name="sentinel-token">, envelope parse, typed errors
    lib/format.ts            §10 rules (INR en-IN, USD, U+2212 minus, IST dates)
    lib/queries.ts           TanStack Query hooks per endpoint (staleTime 30 s; status polls 30 s)
    lib/telegram.ts          TelegramText sanitiser + emoji map (§9)
    ui/                      every component in §7, one file each, with stories-like usage in the tests
    shell/                   Sidebar, Toolbar, Inspector, TabBar, CommandPalette, ReaderBanner, StaleStamp
    screens/                 Today, Reports, Ideas, Calls, Portfolio, Ledger (+ placeholders for task 19 routes)
    types/api.ts             types for every envelope and data shape used
  index.html                 has <meta name="sentinel-token" content="__SENTINEL_TOKEN__"> (the server replaces it)
  dist/                      built output, COMMITTED, with dist/BUILD_HASH
```

## Design system (build and test this first)

1. **Tokens.**
    - Put the tokens in CSS variables, mapped into Tailwind `@theme`
      (`--color-label`, `--color-accent`, …), so classes read `text-label`,
      `bg-content` and so on.
    - The theme follows `prefers-color-scheme`. A manual override (System,
      Light, Dark) is stored in `localStorage`; wrap it in try/catch.
    - Apply `prefers-reduced-transparency` and `prefers-contrast` as in
      §6/§12.
2. **Type ramp.** Use §5 as Tailwind utilities (`text-headline`,
   `text-metric`, …). Set `font-variant-numeric: tabular-nums` on every
   numeric cell and metric. Use Geist Mono through a `font-mono` utility.
3. **Components.** Build every component in §7, keyboard-complete, with
   the states each needs:
    - default, hover, active (`scale(.98)`), focus ring, disabled (with the
      reason as a tooltip)
    - loading (skeleton), empty, error
4. **Motion.** Follow §8: one shared `spring` constant, `useReducedMotion()`
   honoured everywhere, and perpetual animations only in the three
   memoised leaf components.

## The shell

- **Sidebar.**
    - Groups and items as in §6, with routes for all 18 screens.
    - Task-19 screens show a neat EmptyState saying "Arrives in the next
      update", **not** a broken page.
    - The selected item uses a `layoutId` highlight.
    - Footer: role, version, listener dot.
- **Toolbar:**
    - screen title (`largeTitle`)
    - StaleStamp from the envelope's `as_of`, amber past `stale_hours`
    - India|US segmented control where the screen supports it, persisted in
      the URL (`?m=us`)
    - refresh (invalidates the screen's queries)
    - palette button (⌘K)
    - inspector toggle (⌘I)
- **Inspector.** Selecting a row anywhere sets `?sel=<kind>:<id>` and opens
  it. Esc closes it. The browser back button works.
- **TabBar** under 768px: Today, Reports, Portfolio, IPOs, More (More is a
  list of the rest).
- **CommandPalette** (⌘K):
    - screens
    - tickers from `/api/help` + the shortlist + holdings
    - Terminal codes (`des TCS` runs through `/api/command` and shows the
      reply in a sheet with TelegramText)
    - ledger verbs (`buy RELIANCE 12 1418` opens the Buy sheet prefilled)
- **ReaderBanner.** When `/api/status` says reader: "This device is a
  reader. Trades, cash and voids are off here; register them on the writer
  device or by Telegram." Every write control is disabled and has the
  tooltip.
- **Global keys:** ⌘K palette, ⌘I inspector, `g` then `t`/`r`/`p`/`l`/`c`
  for go to Today/Reports/Portfolio/Ledger/Calls, `/` to focus table
  search, `?` for a shortcuts sheet.

## Screens

Every screen:
- names its sources in a footnote: file or table, plus as-of
- has a skeleton, an EmptyState with the command that fills it, and an
  ErrorState with Retry
- shows no number the API did not send

### 1. Today (`/`), asymmetric bento, `grid-template-columns: 2fr 1fr` at xl or wider, one column under md

- **Row 1, wide.** Market state for India and US:
    - open or closed, with the next session in IST
    - regime (live state as a large word, mechanical and shadow-breadth as
      footnotes with a `shadow` StatusPill)
    - NIFTY and S&P levels with deltas
- **Row 1, narrow.** Health:
    - last run per market (status, duration, Pro turns)
    - self-update line
    - warnings count, linking to Health
- **Row 2, narrow then wide** (`1fr 1.4fr`).
    - Portfolio total, day P&L, cash, with a Sparkline of value if the API
      sends a series.
    - Today's report headline: ideas count, value cards, **Your call**
      near-misses as compact rows; each opens the inspector.
- **Row 3, full width.** Next 5 events and live IPOs (name, dates,
  verdict pill, document status pill).
- **Row 4.** Open calls: the count by market, and the 5 nearest their stop
  or target. The API sends the distance in ATR or percent; do not compute
  it.

### 2. Reports (`/reports/:kind?date=`), kind = india, us or weekly

- Date picker over `archive_dates`.
- Render **every block** the Telegram report has, as structured sections
  in the same order as `send_telegram.py`: capital line, ideas, Your call,
  value cards, results, world, events, IPO, international, attribution,
  diagnose, value book, regime state, near-miss, compliance, US sections.
    - Read `send_telegram.py`'s `fmt_*` functions to know which fields each
      block uses and what each one means.
    - **Do not parse the Telegram text.** Read the report JSON fields.
    - Where a block's data is only built inside a formatter, add a small
      data function in Python (with a test) and expose it through the
      task-17 report endpoint, rather than copying logic into TypeScript.
- **Idea rows:** ticker (mono), setup label, entry band, stop, target, net
  R:R, net edge, holding days, gates passed (pills), thesis (body, 65ch).
  Clicking one opens the inspector.
- Footer: "Research automation, not SEBI-registered advice."

### 3. Ideas inspector and screen (`/ideas`, `?sel=idea:TICKER`)

- `/ideas`: a table of today's ideas and near-misses across both markets,
  sortable and filterable.
- **Inspector**, from `/api/idea/<T>` and `/api/prices/<T>`:
    - PriceChart: candles, DMAs, volume, lines for entry band, stop, target,
      and the three nearest levels with touch counts; range control
      3m/6m/1y/2y
    - CHART features as a grouped list
    - the lifecycle dossier summary
    - research note
    - tagged news (title, source, time, link)
    - pre-gate line
    - shadow checks
    - **Plan this buy**: opens the Buy sheet prefilled. The sheet calls
      `/api/plan/buy` and shows fees, tax and size from Python before
      registering.

### 4. Calls (`/calls`)

- Filters: market, status (open, pending, closed), epoch (ruleset
  version). Default is the current epoch. All-time is one click, and it is
  labelled as mixing epochs.
- Table: id, published, ticker, market, entry, stop, target, status,
  return, R multiple, days held, chart_setup.
- Inspector: the call, its adjustments (split or bonus scaling with the
  original values), and its shadow-check row.
- Per-epoch and per-market summary strip from `/api/scorecard`: hit rate,
  average return, expectancy in R. **Never combine markets in one figure.**

### 5. Portfolio (`/portfolio`)

- Summary row (Metric components): value, invested, unrealised P&L,
  realised this FY, cash INR, cash USD, Sec 112A allowance left.
- **Holdings table:**
    - ticker, purpose, qty, average cost, last price (with as-of), value,
      P&L and P&L %, days to long-term, IPO listing-window flag
    - expanding a row shows its FIFO lots
    - a "Live prices" toggle calls `?live=1` and says it fetches from the
      network
- Allocation: BarList by holding and by market, using the weights the API
  sends.
- **Diagnose** panel from `/api/attribution` (market part vs pick part),
  written as two plain sentences plus the two numbers.

### 6. Ledger (`/ledger`)

- Segmented control: All, Trades, Cash, IPO, Voided.
- **Table:** id (mono), date, kind, ticker, qty, price, amount, linked cash
  id, voided. Use the IDs exactly as `/list` shows them.
- **Toolbar actions:** Buy, Sell, Deposit, Withdraw, FX, Alias, Price,
  Undo. Each opens a **Sheet** with a labelled form (label above, helper,
  error below). The forms:
    - validate on the client for shape only (number, date, ticker pattern)
    - build the command text and show it live: "Same as Telegram:
      `/buy RELIANCE 12 1418 invest 2026-12-20`"
    - for Buy and Sell, call `/api/plan/*` first and show the Python preview
      (fees, tax, wallet after) before the **Register** button turns on
    - post to `/api/command` and render the reply with TelegramText
    - on success, invalidate ledger, portfolio and today, and show a Banner
- **Row actions** (context menu and inspector):
    - **Void**: Alert with the preview from `/api/ledger/void confirm:false`
      in a mono block; the destructive "Void entry" button sits on the right
      and Cancel is the default.
    - **Restore** for voided rows.
- Every write control is disabled on a reader device (ReaderBanner).

## Build and commit

- `npm run check` runs `tsc --noEmit`, `vitest run` and `vite build`.
- The build writes `gui/dist/BUILD_HASH`: the sha256 of the sorted
  contents of `gui/src/**`, `gui/index.html`, `package-lock.json` and
  `vite.config.ts`. Write it from a small `scripts/gui_build_hash.mjs` or a
  Python equivalent, so both sides compute it the same way.
- **Python critical test** `gui_dist_matches_source`: recompute the hash in
  Python and compare it with `gui/dist/BUILD_HASH`. It fails with
  "frontend source changed: run `cd gui && npm run check` and commit
  `gui/dist`". This stops a stale committed build.
- Commit `gui/dist/`. It must be under 1.5 MB without fonts. Fonts are
  subset to Latin (the fontsource Latin files only).
- Check that the server injects the token into `dist/index.html`.

## Frontend tests (vitest, jsdom)

1. `format`: INR uses lakh grouping; U+2212 minus; signed percent; null
   becomes an en dash with a reason tooltip; IST date format.
2. `telegram`: only the allowed tags survive; `<script>`, `onerror` and
   `javascript:` links are removed; links get `rel="noreferrer"` and
   `target="_blank"`; every emoji in the fixture maps to an icon and none
   reach the DOM.
3. Contrast: every text-token-on-surface pair in both themes is at least
   4.5:1 (compute relative luminance in the test).
4. Forms: the Buy sheet builds the exact command string for each optional
   argument combination; Register stays off until the plan preview loads.
5. Reader mode: every write control is disabled and has the tooltip.
6. Void flow: preview, then Alert, then confirm posts `confirm: true`; Esc
   and Cancel post nothing.
7. Envelope with `data: null` renders the EmptyState with the reason text.
8. Reduced motion: with `prefers-reduced-motion`, no element has a spring
   transition, and the pulse component renders static.
9. Keyboard: arrow keys move the table selection, Enter opens the
   inspector, Esc closes it.

**Python test** `gui_emoji_map_covers_scripts`: grep the emoji code points
in `scripts/*.py` and `scripts/*.md`, and fail if one is missing from
`gui/src/lib/telegram.ts`'s map.

## Pre-flight check (from the skill, adapted; tick each in the changelog)

- [ ] No emoji anywhere in `gui/src` markup or copy.
- [ ] Geist and Geist Mono only; no Inter, no serif.
- [ ] One accent (blue, saturation under 80%); green, red and amber are
  semantic only; no purple, glows or gradient text; no `#000`.
- [ ] No equal 3-column card row; Today is asymmetric and collapses to one
  column under md.
- [ ] `min-h-[100dvh]`, never `h-screen`; Grid, not flex percentages.
- [ ] Every screen has loading (skeleton), empty and error states.
- [ ] Animations only on transform and opacity; perpetual ones isolated
  and memoised; reduced motion honoured.
- [ ] z-index only from the §6 layer list.
- [ ] Every number came from the API; no money maths in TypeScript (grep
  for `+`/`-`/`*` on money fields in review).
- [ ] Every write shows its Telegram-equivalent command and is off on
  readers.
- [ ] Copy uses concrete verbs; no filler words (§11).

## Do not do these

- No Next.js, no server components, no CDN, no Google Fonts, no analytics.
- No component library in its default look. If you use a headless helper,
  style it to the tokens.
- Do not compute money, percentages or levels in the frontend.
- Do not use `localStorage` for anything except the theme and UI
  preferences such as column widths or the last market.
- Do not commit `node_modules/` or any `out/` or `data/` file.

## Verify

```bash
cd gui && npm run check && cd ..
python3 tests/run_tests.py
bash scripts/gui.sh
```

Then open the printed URL. Walk through every screen in light and dark, at
1440px, 1100px, 900px and 390px wide, with reduced motion on. Register a
test buy on the **writer** and void it. On a reader, confirm the writes are
off.

Report:
- a screenshot list (describe what you checked)
- the build size
- screens with missing data
- anything not verified (phone browser, VoiceOver)

## Deliver

- Full implementation (no TODOs), tests and their output, and
  `CHANGELOG-v3.26.md`, with the install commands and the pre-flight
  ticks.
- Docs:
    - `docs/gui.md`: screens, shortcuts, how to rebuild
    - `docs/reference.md`: `gui/` in the file map
    - `docs/operations.md`: the stale-build test failure and its fix
- Commit message: plain and specific, with no Co-Authored-By or any Claude
  attribution.