# Task 19 — Sentinel Desk, part 3 of 3: the remaining screens, jobs, settings, polish

Prerequisites:
- `CLAUDE.md` Part B rules
- **tasks 17 and 18 merged**
- `docs/gui-design.md` read in full
- the components in `gui/src/ui/`, reused rather than duplicated

New version: **v3.27**.

Run it as: `read CLAUDE.md, then docs/gui-design.md, then docs/prompts/19-gui-remaining-screens.md, then do the task`.

This task replaces the "Arrives in the next update" placeholders with the
12 remaining screens, adds the job runner and settings, and finishes with
an accessibility and performance pass. Where a screen needs data that only
exists inside a printer or formatter, add a Python data function with a
test and expose it through the API. **Never copy calculation logic into
TypeScript.**

---

## Screens

### 7. Value book (`/value`)

- **Table:** ticker, fair value (with method and as-of), price, margin of
  safety, tranche plan (tranches bought vs planned, next tranche trigger),
  value_verdict.
- **Flag** any fair value the API marks as sanity-capped or suspicious, as
  v3.20 does. Show the reason. This came from the inflated-fair-value bug.
- **Metals rebalance** block, as `fmt_rebalance_lines` shows it, from data.

### 8. IPOs (`/ipos`)

- **Live and upcoming:** name, open and close, band, lot cost, budget fit
  (from Python), verdict pill (gated, with the analyst's verdict as a
  footnote when it differs), document status pill using the v3.24 reasons.
- **Inspector**, in the same order as the two Telegram cards:
    - decision summary
    - fact sheet, where each fact shows verified or unverified, page and
      quote (the quote in mono), and doc-vs-web differences
    - P/E at the upper band, PAT margin, pre-IPO markup flag
- **Why** button: shows `/api/ipo/why` steps as a numbered list. "Fetch
  now" runs the `ipo_why_fetch` job with the name.
- **Actions** (writer only, through `/api/command`):
    - Applied (name, amount)
    - Released
    - Allotted (qty, price)
    - Supply document (name, URL, validated as http(s)); the reply shows
      what was stored
- **Applications:** open applications and the budget they block.
- **History:** past verdicts from `ipo_log`, read-only.
- GMP is shown only where the report has it, labelled "unofficial, never
  a target".

### 9. Tax (`/tax`)

- FY selector from `/api/tax`.
- **Realised gains table:** sale, lots matched (FIFO), holding days,
  short or long term, gain, tax.
- **Summary:** STCG, LTCG, the Sec 112A ₹1.25L allowance used and left
  (Indian listed equity only, stated), crypto under 115BBH (stated: no
  set-off), and estimated tax at the marginal rate from config. Every
  figure comes from Python.
- **Next to long-term:** holdings within 60 days of crossing, from the
  portfolio API's days-to-long-term.

### 10. International (`/international`)

- Route costs for an amount the owner types; Python computes them through
  an endpoint that wraps `intl.py routes AMOUNT`.
- ETF premium against NAV, fail-closed: missing NAV reads "blocked", not
  zero.
- **LRS headroom** and **Schedule FA** status from `/api/compliance`. Add
  the plain line from the existing reports: "Foreign holdings are
  reportable; nothing here hides them."

### 11. Scorecard (`/scorecard`)

- **Per epoch and per market** (never combined): calls, hit rate, average
  return, expectancy in R, an R distribution (BarList), invariants
  (pass/fail list).
- Attribution: follow-through, MAE, and the P&L split, from
  `/api/attribution`.

### 12. Shadow checks (`/shadow`)

- **Chart checks:** for each check, closed calls with would_block = 1
  against 0, giving count, hit rate and average return. Under 20 closed
  calls in a group, the API's "not enough data" note shows instead of the
  rates.
- **Breadth regime:** days where the shadow and live regimes disagreed,
  and NIFTY's next-10-session return after each, as a table plus a dot
  plot (SVG).
- Banner: "Shadow features never change live calls. Promoting one is your
  decision and bumps the ruleset epoch."

### 13. Markets (`/markets`)

- Segments: World, Movers, Calendar, News, Official.
- **World:** indices, FX, commodities, crypto, regimes (`/wei` data).
- **Movers:** gainers, losers, volume spikes (`/most`).
- **Calendar:** economic events and results (`/eco`, `earnings.json`
  upcoming).
- **News:** story clusters with sources, channels (pills), sectors, tagged
  holdings, links, and the GDELT tone where present.
- **Official:** each official source's status (fetched, blocked with the
  reason from `sources.md`, failed), NSE context (breadth, NIFTY
  valuation, n/60 days), close mismatches, corporate actions.

### 14. Terminal (`/terminal`)

- A console made for the GUI:
    - a mono input with the Terminal codes (`des fa rv gp hp eqs wei most
    eco ern n port dvd ask`) and completion from `/api/help`
    - history with ↑/↓, kept per session in memory
- Each reply renders through TelegramText in a scrollback of result
  blocks. `gp` shows its PNG (`/api/file/<name>`) with a link to "Open as
  live chart", which goes to the Ideas inspector PriceChart.
- `/ask` shows its Pro-usage cost and its daily cap left before sending,
  and is off when the config turns it off.
- Quick-pick chips for the common codes on the selected ticker.

### 15. Pipeline (`/pipeline`)

- **Funnel** for a date (archive picker): universe → shortlist → pre-gate
  removed (grouped by reason, expandable to tickers) → brief → ideas and
  near-misses. Show it as a horizontal BarList with counts, not a fake
  sankey.
- **Funnel history:** the last 60 days of counts (Sparkline per stage).
- **Lessons:** the active lessons from `data/lessons.md` with date, scope
  and staleness from `lessons.py check`. Read-only (the weekly run writes
  them).
- **Brief:** the analyst brief's lines (CHART, NSE, world) as the analyst
  saw them, in mono.
- Lite-run flag when present.

### 16. Runs & logs (`/runs`)

- **Run controls:**
    - Grouped as "Spends Claude Pro usage": Run India, Run US, Run weekly,
      Resend report.
    - Grouped as "Checks, no usage": Tests, Critical tests, Doctor, Docs
      check, Self-update dry run, Market calendar, State status, Official
      status, NSE MCP status, Prices status, Usage, Lessons check, Fetch IPO
      documents.
- **Spending jobs open an Alert** that states the cost, for example:
  "Runs the full India pipeline now: uses Claude Pro usage (about one
  run's worth), sends the Telegram report, and takes about N minutes".
  N comes from the median wall time in `/api/usage`. The confirm phrase is
  sent for the owner; they do not type it.
- Disabled, with the reason, while `.run.lock` is alive, while the same
  job is running, or on a reader for writer-only jobs.
- **Job list:** status pill (the `running` pulse), started, duration, exit
  code. Opening a job streams its log over SSE into the LogViewer
  (follow-tail, search). It reconnects after a dropped stream and resumes
  from the last line.
- **Past runs** from `/api/usage`: per run, the date, market, wall time,
  Claude turns and tokens, and per-stage times (BarList). Open its
  `run_*.log`.

### 17. Health (`/health`)

- **Status list** (GroupedList) with a StatusPill and the fix command for
  each:
    - device role
    - version and HEAD
    - self-update result and rollback alert
    - last good commit
    - bad commit
    - backup state (`state.py status`)
    - `STATE_PASSPHRASE` set? (yes or no only, never the value)
    - Telegram listener
    - cron installed? (from doctor output if available)
    - health warnings
    - data freshness of every out file (age, stale or not)
    - fetch-policy stops (`STOPPED_<host>` markers)
- **Doctor** button runs the job and shows the result inline.

### 18. Settings (`/settings`)

- **Appearance:** theme (System, Light, Dark), reduced motion override,
  and compact density on or off. These are UI preferences in
  `localStorage`.
- **Your values:** the editable keys (those in `config.local.example.yaml`)
  as a grouped form, typed from `/api/config`. That includes
  `capital.investable_inr`, `decision_mode` and `ipo.max_application_inr`.
  Each key shows its default and whether it is overridden. Save calls
  `/api/config/local`, shows the diff in a sheet, and states that comments
  in `config.local.yaml` are rewritten.
- **All config:** a searchable read-only table of every key, its value,
  source (default or local), and type, with secrets redacted. Each key
  links to its section in `docs/reference.md` when docs_check knows the
  anchor.
- **About:** version, build hash, server PID, token file path (not the
  token), and the disclaimer.

## Polish pass (both tasks' screens)

1. **Accessibility:**
    - Keyboard-only walk through every screen and sheet.
    - Focus returns to the trigger when a sheet closes.
    - Every icon-only button has an `aria-label`.
    - Live regions announce job status and form results.
    - At 200% zoom there is no horizontal scroll.
    - Run axe in a test, or `@axe-core/react` in dev only, with no critical
      violations.
2. **Performance:**
    - Route-level code splitting (`React.lazy`).
    - Tables over 200 rows are virtualised.
    - PriceChart is created once and its data updated, not re-mounted.
    - Polling pauses when the tab is hidden.
    - Build budget: under 400 KB gzipped JS for the initial route.
3. **Consistency:** one spacing scale, one radius scale, one icon weight,
   no ad-hoc colours (a test greps `gui/src` for hex colours outside
   `tokens.css`).
4. **Empty and error states:** each screen with `data: null` from a fresh
   root shows the reason and the command that fills it.

## Tests

**Python, critical:**
1. Data functions added for value, intl routes, the funnel, shadow and
   health each match their CLI output.
2. `gui_routes_complete`: every sidebar route in `routes.tsx` has an
   endpoint it calls that exists in `gui_server.py routes`.
3. `gui_no_hex_outside_tokens`.
4. `gui_dist_matches_source` (from task 18) still passes.

**Vitest:**
1. Jobs: spending jobs need the Alert; disabled while running or locked;
   SSE reconnect resumes.
2. IPO fact list renders verified and unverified with page and quote.
3. Shadow screen shows "not enough data" under 20.
4. Settings: the type of a typed field is enforced; the diff sheet appears
   before save.
5. Terminal: history keys; `/ask` disabled when config turns it off.
6. axe has no critical violations on each screen with fixture data.

## Pre-flight check

Run task 18's full checklist again on the new screens, and tick it in the
changelog.

## Do not do these

- Do not add frontend maths on money.
- Do not let the GUI trigger a spending job without the Alert, or on a
  reader.
- Do not show secrets, and do not show the token in the UI.
- No new Python dependencies. New npm packages only when §13 allows,
  installed with the command noted.

## Verify

```bash
cd gui && npm run check && cd ..
python3 tests/run_tests.py
bash scripts/gui.sh
```

Walk through all 18 screens in both themes, at 1440px and 390px, keyboard
only once. Run one checks-only job and watch its log stream. On the writer,
open the Run India Alert and **cancel** it; do not run it unless the owner
wants a run. Change one `config.local.yaml` value and change it back.

Report:
- each screen's state on real data
- the bundle sizes
- the axe results
- anything not verified

## Deliver

- Full implementation (no TODOs), tests and their output, and
  `CHANGELOG-v3.27.md` with the pre-flight ticks.
- Docs:
    - `docs/gui.md`: every screen, the job costs, settings
    - `docs/reference.md`
    - `docs/commands.md`
    - `README.md`: one line plus a link under "Using it"
- Commit message: plain and specific, with no Co-Authored-By or any Claude
  attribution.