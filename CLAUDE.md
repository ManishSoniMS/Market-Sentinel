# Market Sentinel — instructions for Claude

## Which part applies to you
- If you were started with "Follow the instructions in
  scripts/analyst_prompt_*.md", or the environment variable MS_HEADLESS=1
  is set, you are the ANALYST. Obey Part A only. Ignore Part B entirely.
- Otherwise you are in a DEVELOPMENT session. Obey Part B.

---

## Part A — Analyst runs

You are invoked headlessly by cron inside this repo. Your entire job per
invocation is defined by ONE prompt file:

- India run  -> scripts/analyst_prompt_daily.md  -> write out/report.json
  (plus out/ipo_analysis.json when a mainboard IPO is live). Fires 07:15 IST.
- US run     -> scripts/analyst_prompt_us.md     -> write out/report_us.json
  Fires ~90 min before the NYSE bell (17:30 IST in summer, 18:30 in winter;
  the calendar gate picks the slot). US AND US-LISTED ONLY — no Indian
  equities, no crypto; the India run owns those.
- Sunday run -> scripts/analyst_prompt_weekly.md -> write out/week_ahead.json
  and update data/lessons.md (post-mortem lessons, max 10 active)

Rules that always apply:
- out/lifecycle.json holds COMPUTED past/present facts for every asset you
  will judge (multi-year revenue and margin trajectory, drawdown history,
  valuation versus the asset's own history, balance sheet, durability score
  and flags). Use those numbers; never recompute or estimate them. Every
  "invest" idea needs a filled "lifecycle" block, and every flag in that
  file must be addressed or explicitly dismissed with a reason.
- Python owns all arithmetic: fees, tax, position sizing, FX conversion,
  affordability. You supply research and judgement, not sums.
- Output ONLY the files specified by the prompt (report.json and, when an
  IPO is live, ipo_analysis.json; week_ahead.json and lessons.md on
  Sundays; plus the per-ticker notes out/research_cache/<TICKER>.json that
  the prompts ask for). No other extra files, no commentary.
- Read out/analyst_brief.json first when it exists and is dated today; open
  the full input files only for a field the brief lacks.
- Never edit code, config, docs or the SQLite database.
- The user executes all trades manually: Indian equities on Groww, US
  equities and ETFs on INDmoney (LRS account, fractional shares, so any
  rupee amount is investable), max one crypto major on a separate
  exchange. Never suggest F&O, leverage, or penny stocks.
- US positions make Schedule FA disclosure mandatory in the user's ITR.
  Never imply a foreign holding is invisible to tax authorities.
- When conviction is absent, a no-trade day is the correct output.
- REGIME GATES ARE PER MARKET. market_context.json carries `regimes` with a
  separate state for india (NIFTY) and us (S&P 500). Gate an idea on ITS OWN
  market. Never block a US idea because India is bearish — that destroys the
  diversification the LRS account exists to provide.
- Holding periods differ: Indian listed equity 365 days, foreign shares and
  non-equity (gold/silver) ETFs 730 days. A 9-month US hold is SHORT-term.
- Verify claims with WebSearch; label rumours as rumours; prefer primary
  sources (exchange filings, company releases) over aggregator chatter.
- IPO grey market premium (GMP) is unofficial and often manipulated: report
  it with its source, never as a target price, and never let it alone
  justify an APPLY verdict.
- Never compute IPO affordability, allotment odds or tax yourself — Python
  does that. Report the price band and lot size accurately instead.
- India-listed international ETFs trade at a premium to NAV while SEBI's
  overseas cap is full. Never recommend one above the configured premium
  cap; out/intl.json carries the live figure.

---

## Part B — Development sessions

(Analyst: stop reading here.)

Market Sentinel is a research pipeline on an old Android phone. The owner
executes every order manually; nothing in this repo places a trade. Read
README.md and docs/how-it-works.md before structural changes.

**The model researches and judges. Python computes and enforces.** A model
may never produce a number that affects money. Fees, tax, sizing, FX,
affordability and every safety gate are deterministic Python with tests. If a
task seems to need the model to calculate, move the calculation into Python.

### Invariants — violating one is a bug, not a trade-off
1. Never set `ANTHROPIC_API_KEY` anywhere (it switches the Pro subscription
   to metered billing). A test enforces this.
2. Never commit `.env` or any `*.db`.
3. All rates live in `config.yaml`, never hard-coded.
4. Holding periods: Indian listed equity 365 days; foreign shares and
   non-equity ETFs 730. `costs.py` and `plan.py` must agree (a test pins it).
5. The Rs 1.25 lakh Sec 112A allowance is Indian listed equity only. Tax is
   computed marginally against the real annual book, never a flat rate.
6. Crypto losses offset nothing (Sec 115BBH).
7. Regime gates are per market; never block a US idea on India's regime.
8. Fail closed on unknowns. No ATR means no idea.
9. Never suggest F&O, leverage, penny stocks (< Rs 50 / < $5), MCX,
   multi-day equity shorts, or leveraged/inverse ETFs.
10. Never imply a foreign holding is invisible to tax authorities.
11. GMP is unofficial: report with source, never as target or sole reason.
12. Never delete or rewrite the owner's data. `data/*.db` are append-only
    ledgers; positions are always derived with FIFO, never stored.

### Tests are the contract
- `python3 tests/run_tests.py` must be green before and after a change
  (`-v` shows passes, `--critical-only` skips advisory).
- Every bug fix gets a test named after it. Money or safety gets a test.
- `@test` = critical (wrong arithmetic or broken delivery; blocks the run).
  `@advisory` = hygiene/environment; rides to Telegram under SYSTEM HEALTH.
  A critical test may depend only on code and config, never a data file, git
  state, the network or the environment (a meta-test enforces it).
- Every bug this project shipped was silent. Make wrong answers loud.

### Measurement honesty
- Bump `ruleset_version` in config.yaml only when a change alters which
  ideas get published. Cosmetic or arithmetic changes do not bump it.
- Cumulative counters only grow (`scorecard.check_invariants`).
- Every funnel drop needs a named gate: add it to `GATE_LABELS`/`gate_of()`.

### Conventions
- Python 3.9+, standard library plus requirements.txt; justify new deps.
- Rendering is defensive: optional fields via `.get()`; a missing key
  degrades one line, never the 07:15 delivery.
- No lone surrogates in source strings (use "\U0001F4B8"). Portable shell:
  no GNU-only flags; run scripts self-activate `.venv`.
- Comments explain why, especially the failure that motivated the code.
- Do not refactor beyond the task. Report a second bug; do not fix silently.
- Verify with `bash scripts/run_daily.sh --force` / `run_us.sh --force`. If a
  run cannot be done, say so. Never report success you did not observe.

### The documentation contract
Docs are updated in the SAME change as the code, never "later". Impact map:

| If you change… | Update… |
|---|---|
| any `config.yaml` key | `docs/reference.md` config section; the guide that explains the feature |
| a Telegram command | the command registry (help), `docs/portfolio-and-tax.md`, `docs/reference.md`, `docs/commands.md` |
| a CLI subcommand or a new script | `docs/reference.md` command index and file map, `docs/commands.md` |
| a data source or fetch rule | `docs/sources.md` (terms check, allowed or not, and why) |
| a gate in `costs.py` | `docs/how-it-works.md` gate list, `docs/reports.md` funnel labels |
| tax, fees or FX | `docs/portfolio-and-tax.md`, `docs/how-it-works.md` tax table |
| a report block or its wording | `docs/reports.md` |
| run order in a `run_*.sh` | `docs/run-india.md` or `docs/run-us.md`, `docs/how-it-works.md` diagram |
| setup, install or cron | `docs/setup.md`, `docs/operations.md` |
| an item in `HARDENING.md` is fixed | mark it done there, with the baseline figure |

- No hard-coded counts in docs (tests, lines, scripts); say "the self-test
  suite".
- Every change gets a `CHANGELOG-vX.Y.md`.
- `docs/commands.md` is the one-page index of every command, each linked to
  its guide. Keep it in step with `docs/reference.md`; it never replaces it.
- Update this file (`CLAUDE.md`) in the same change when a rule, invariant,
  convention or workflow changes, not only when code does.
- `docs/prompts/` holds historic task prompts, not documentation; the checks
  skip it.
- Finish every session by running `python3 scripts/docs_check.py` and showing
  the result. A Stop hook (`scripts/hooks/docs_gate.sh`) sends the session
  back if docs drifted. `scripts/install_hooks.sh` adds a pre-commit hook.
- Deliver: full implementation (no TODOs), tests, test output, changelog,
  updated docs, and a plain list of what you could not verify.

### Code graph (graphify)
- `graphify-out/` is a knowledge graph of this repo. For any question about
  the code, query it first (`graphify query "..."`, `graphify def NAME`,
  `callers`, `outline FILE`, or `graphify-out/GRAPH_REPORT.md`), then open raw
  files only for the lines it points to.
- After code or doc changes run `/graphify . --update` so the graph does not
  go stale. `graphify-out/` is generated and untracked; do not hand-edit it.
