# Standing context block

**Paste this above every task prompt**, or tell Claude Code:
`read docs/prompts/00-context.md and docs/prompts/NN-task.md, then do the task`.

Claude Code starts with no memory of this project. Everything below is a
non-negotiable invariant that has already cost real money or a missed report
when violated. None of it is discoverable from a quick skim of the code.

---

## What this project is

Market Sentinel: a market research pipeline on an old Android phone. Twice a
weekday it screens Indian equities, US stocks and crypto, has Claude research
them, does all money arithmetic in Python, and sends ideas to Telegram. **The
owner executes every order manually.** Nothing in this repo places a trade.

Read `README.md` and `docs/how-it-works.md` before changing anything
structural. `CLAUDE.md` is the contract the headless analyst reads each run.

## The one rule everything else follows from

> **The model researches and judges. Python computes and enforces.**

A language model may never produce a number that affects money. Fees, tax,
position sizing, FX, affordability and every safety gate are deterministic
Python with tests behind them. If a task seems to need the model to calculate
something, that is a sign the task is wrong — move the calculation into
Python and give the model the result.

## Hard invariants — violating any of these is a bug, not a trade-off

1. **Never set `ANTHROPIC_API_KEY`** anywhere, in any script, comment or
   example. The project runs on a Claude Pro subscription; that variable
   switches it to metered API billing. A test enforces this.
2. **Never commit `.env` or any `*.db`.** The repo is private but holdings
   and a bot token are still secrets. `.gitignore` does not untrack an
   already-committed file.
3. **All rates live in `config.yaml`**, never hard-coded. A Budget change
   must be a config edit.
4. **Holding periods differ by asset.** Indian listed equity 365 days;
   foreign shares and non-equity (gold/silver) ETFs 730 days. A nine-month US
   hold is SHORT-term. `costs.py` and `plan.py` must agree — a test pins them.
5. **The ₹1.25 lakh Sec 112A allowance is Indian listed equity only.** Not
   foreign shares, not gold ETFs, not crypto. Tax is computed **marginally**
   against the real annual book, never as a flat per-trade rate.
6. **Crypto losses offset nothing** (Sec 115BBH) — not other coins, not
   equity, no carry-forward.
7. **Regime gates are per market.** `out/market_context.json` carries
   `regimes` with separate states for `india` (NIFTY) and `us` (S&P 500).
   Gate an idea on its own market. **Never** block a US idea because India is
   bearish — that destroys the diversification the LRS account exists for.
8. **Fail closed on unknowns.** No ATR means no idea. The geometry gate once
   failed open and published unverified levels.
9. **Never suggest** F&O, leverage, penny stocks (< ₹50 / < $5), MCX
   instruments, multi-day equity shorts, or leveraged/inverse ETFs.
10. **Never imply a foreign holding is invisible to tax authorities.** US
    positions make Schedule FA disclosure mandatory.
11. **IPO grey market premium (GMP)** is unofficial and routinely
    manipulated: report with source, never as a target price, never as the
    sole justification for a verdict.
12. **Never delete or rewrite the owner's data.** `data/*.db` are append-only
    ledgers; positions are always derived with FIFO, never stored.

## The test suite is the contract

```bash
python3 tests/run_tests.py        # must be green before and after your change
python3 tests/run_tests.py -v     # show passes
bash scripts/doctor.sh            # environment + delivery + self-test
```

63 tests, zero dependencies, no network, never touch real data.

**Every bug this project has shipped was silent** — a counter that decreased,
a gate that failed open, an HTML tag sliced in half, dollar prices written
into rupee tax buckets. None raised an exception. So:

- **Anything touching money or safety gets a test.**
- **Every bug you fix gets a test named after it** so it cannot return.
- Tests have two tiers, and the distinction matters:
  - `@test` = **critical**. Wrong arithmetic or broken delivery. The run
    publishes nothing.
  - `@advisory` = setup, hygiene, environment. **Never blocks a report** —
    it rides along to Telegram under 🔧 SYSTEM HEALTH.
- **A critical test may depend only on code and config** — never on a data
  file, git state, the network, or the environment. A meta-test
  (`critical_tests_depend_only_on_code`) reads the source of every critical
  test and fails if it finds a forbidden dependency. This exists because
  over-strict tests blocked morning reports twice.

## Measurement honesty

- `config.yaml` has `ruleset_version`. **Bump it only when a change alters
  which ideas get published.** Bumping resets the current-epoch sample, so
  bumping for a cosmetic or arithmetic change measures nothing. Not bumping
  when selection changed makes before/after incomparable.
- Cumulative counters can only grow. `scorecard.check_invariants` guards this.
- The funnel (screened → considered → proposed → published) must attribute
  every drop to a **named gate**. A new gate that drops ideas silently is
  unacceptable — add it to `GATE_LABELS` and `gate_of()`.

## Code conventions

- Python 3.9+ compatible, standard library plus what is in
  `requirements.txt`. Do not add a dependency without saying why.
- **Rendering is defensive**: a missing key degrades one line of one card,
  never the whole 07:15 delivery. Read optional fields with `.get()`.
- No lone surrogates in source strings — use `"\U0001F4B8"`, not
  `"💸"`. A test checks this.
- Shell must be portable: no GNU-only `stat -c` (a test checks), and run
  scripts self-activate `.venv` because cron does not read `.bashrc`.
- Comments explain **why**, especially the failure that motivated the code.
  Match the existing tone: direct, specific, no filler.

## File map, abbreviated

```
config.yaml                      every rate, cap, threshold, gate
CLAUDE.md                        rules the headless analyst reads each run
scripts/run_daily.sh             India orchestrator (07:15 IST)
scripts/run_us.sh                US orchestrator (17:30/18:30 IST, self-gating)
scripts/run_weekly.sh            Sunday orchestrator
scripts/analyst_prompt_daily.md  India research contract → out/report.json
scripts/analyst_prompt_us.md     US research contract → out/report_us.json
scripts/analyst_prompt_weekly.md Sunday contract → out/week_ahead.json
scripts/screener.py              quant screen, market context, per-market regimes
scripts/lifecycle.py             past/present/future dossiers
scripts/costs.py                 cost models + ALL safety gates + funnel
scripts/plan.py                  fees, tax, FIFO, FX, cash ledger
scripts/tracker.py               call log, fills, daily evaluation, time exits
scripts/scorecard.py             weekly performance, epochs, invariants
scripts/attribution.py           follow-through, MAE, day-one-red, P&L split
scripts/send_telegram.py         rendering + chunked delivery
scripts/market_calendar.py       NSE/NYSE calendars + the US slot gate
tests/run_tests.py               the 63 self-tests
docs/                            the guides
```

The three enrichers take `--report <file>` so the US run reuses them on
`report_us.json` without touching the India report.

## How to verify a change

```bash
python3 tests/run_tests.py                 # 1. must be green
bash scripts/run_daily.sh --force          # 2. full India run, ignore calendar
bash scripts/run_us.sh --force             # 3. full US run, ignore the clock
```

If a run cannot be done (no credentials, no network), say so explicitly
rather than claiming it passed. **Never report success you did not observe.**

## What to deliver

1. The complete implementation — no scaffolds, no `TODO`, no placeholders.
2. Tests for every behaviour you added or fixed, in the correct tier.
3. `python3 tests/run_tests.py` output pasted in your summary.
4. A `CHANGELOG-vX.Y.md` entry: what changed, which bug it fixes, and
   anything deliberately **not** changed, with the reason.
5. Any documentation in `docs/` that your change makes wrong, updated. All
   internal links must still resolve.
6. A plain statement of what you could **not** verify.

Do not refactor beyond the task. Do not "improve" unrelated code. If you find
a second bug, report it separately rather than fixing it silently.