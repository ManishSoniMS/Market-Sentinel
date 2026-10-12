# Making Market Sentinel bulletproof — assessment and roadmap

You asked what would make this system more robust. Here is the honest
assessment, worst problem first. Items marked **DONE (v3.5)** are implemented
in this package; the rest are ranked by how much money they protect per hour
of work.

---

## The pattern behind every bug this system has shipped

Go back through the failures:

| Bug | How it announced itself |
|---|---|
| News feeds 403-blocked | `headlines=0` in a log nobody read |
| Telegram message sliced mid-`<b>` tag | "done" in the log, no message on the phone |
| Lifetime trade count fell week over week | A plausible-looking smaller number |
| Geometry gate failed open on unknown ATR | Ideas that passed a check that never ran |
| Classification drift (2-week swings as "invest") | A correctly-formatted report |
| `stat -c` on macOS | Worked on one machine, not the other |
| USD prices in rupee tax buckets | Tax understated ~89x, silently |

**Not one of them raised an error at the point of damage.** Every single one
produced output that looked right. That is the real risk profile of this
system: it does not crash, it lies quietly, and you find out weeks later from
a scorecard.

So robustness here does not mean more try/except. It means **making wrong
answers loud**.

---

## 1. Automated tests — **DONE (v3.5)**

6,200 lines of money code had zero tests. That was the single largest risk in
the project.

`tests/run_tests.py` now carries **45 tests**, zero dependencies (no pytest to
install on the phone), no network, and it never touches your real database.
Run it any time:

```bash
python3 tests/run_tests.py          # all
python3 tests/run_tests.py plan     # just the money maths
python3 tests/run_tests.py -v       # show each pass
```

It covers:

- **Fees**: every itemised line sums to the stated total; costs fall as the
  ticket grows; no fee line is ever negative.
- **Tax**: the ₹1.25 lakh Sec 112A allowance applies to Indian listed equity
  **only** and is exact at the boundary; STCL offsets STCG before LTCG; LTCL
  may never touch STCG; crypto losses offset nothing.
- **FIFO**: the oldest lot goes first; a sale retires exactly the right lot.
- **Holding periods**: 365 days for Indian equity, 730 for foreign shares and
  gold/silver ETFs.
- **Round trips**: net can never exceed gross; net equals gross − fees − tax
  to the paisa.
- **The gates that ended the 0W/7L run**: geometry fails *closed* on unknown
  volatility, rejects unreachable targets and stops inside daily noise;
  classification catches "invest" labels on two-week trades.
- **Delivery**: the chunker never splits an HTML tag, never loses a
  character, never exceeds Telegram's limit.
- **Measurement honesty**: cumulative counters cannot decrease.
- **Whole-system**: every script compiles; config rates are inside plausible
  ranges; no credentials in tracked files; `ANTHROPIC_API_KEY` is never set
  by our own code (that would bill the API instead of your Pro plan); run
  scripts activate their venv; no GNU-only `stat -c`.

**The tests now run before anything expensive.** `run_daily.sh` and
`run_weekly.sh` self-test first, so a broken script fails in two seconds
instead of after a ten-minute screen and an LLM call. `doctor.sh` reports the
result too.

Writing these found two real bugs immediately:

1. `fmt_idea` crashed on a report with a missing `entry_zone` — a degraded
   07:15 run would have delivered nothing at all.
2. `send_telegram.py` called `sys.exit(1)` at import time with no `.env`,
   which made the module untestable and would have taken down anything that
   imported it.

Both fixed.

## 1b. Severity tiers — **DONE (v3.5.1)**

The first version of this gate blocked a morning report because `.env` was
tracked by git. The tax maths was fine; the briefing was withheld anyway.
That is the same failure mode in reverse: instead of a quiet wrong answer, a
loud irrelevant stop.

Tests are now **critical** (wrong numbers, cannot deliver → publish nothing)
or **advisory** (setup, hygiene → always publish, but say so). Advisory
warnings travel into the Telegram message under **🔧 SYSTEM HEALTH** with the
actual fix, because a warning that lives only in a log file is a warning
nobody reads.

The lesson generalises: **match the severity of the response to the severity
of the fault.** Over-blocking trains you to disable the check.

## 2. The FX bug — **DONE (v3.5)**, and it was expensive

Since you joined INDmoney, US prices enter the system in **dollars**. The
code was treating them as rupees:

- A ₹10,000 buy of a $200 stock computed **50 shares** instead of 0.56.
- A $20 gain went into the rupee tax bucket as ₹20 instead of ₹1,780 —
  understating tax by roughly the exchange rate.
- The wallet debited ₹100 for a $100 purchase.

Now every leg converts at its own rate: each transaction stores the USD/INR
rate used, cost basis converts at the **purchase** rate and proceeds at the
**sale** rate, so what gets taxed is the rupee gain including currency
movement — which is what the law actually taxes.

Indian law values a foreign-share transaction at the **SBI TTBR of the last
day of the preceding month**, not the spot rate. Use the new command before
registering a US trade and your ITR will reconcile exactly:

```
/fx            → shows the rate in use and its source
/fx 88.50      → stamp this TTBR on trades you register from now on
/fx off        → back to live spot
```

Also fixed: an unknown ticker used to be silently assumed to be NSE. Guessing
the wrong market changes the asset class, the long-term holding period
(365 vs 730 days), the tax rate and the FX treatment all at once. It now says
so on the confirmation and tells you how to correct it.

## 3. Crypto loss set-off — **DONE (v3.5)**

Crypto losses were netting against crypto gains inside the bucket. Section
115BBH allows **no set-off at all** — not between coins, not against equity,
and no carry-forward. Only positive gains are now taxed, and the lost amount
is reported separately as dead money, because seeing that number is the best
argument against trading crypto actively.

## 4. Past / present / future — **DONE (v3.5)**

`scripts/lifecycle.py` builds a dossier per asset before the analyst runs:

- **Past**: revenue and profit trajectory across statement years, operating
  margin direction, loss-making years, worst peak-to-trough drawdown and
  recovery time, calendar-year returns, and a flag when profit more than
  doubles on flat revenue (usually a one-off, and a PE built on it is
  fiction).
- **Present**: PE against the asset's **own** 5-year median — not just the
  sector — plus P/B, ROE, debt direction, interest coverage, distance from
  the 52-week high, and a sector PE median computed across your universe.
- **Future inputs**: next earnings date, consensus target and spread, implied
  EPS growth. Only facts; the narrative is the analyst's job.
- **Durability**: a 0–100 score from eight named components, every one shown
  so you can disagree with any of them. It is a checklist, not a forecast.

The analyst must now fill a `lifecycle` block on every invest idea, must say
whether it **agrees** with the computed durability grade, and must address
every flag. Your Telegram card shows both views and says when they conflict —
a system that hides its own doubt is worse than one with no opinion.

Sunday adds a **rotating deep dive**: one holding per week, chosen by rupee
value and staleness, researched properly, ending in a verdict and a
*sell condition you can check in three months without re-reading it*.

Drawdown history now feeds sizing advice explicitly. This matters more than it
sounds: a holder who panics at −30% on a stock that routinely does −50% loses
money on a correct thesis.

---

# Still open — ranked

## 5. Entry timing (the biggest remaining money leak)

Diagnosed, not fixed, because it changes what the system recommends and that
is your call:

> **69.3% of calls closed red on day one** across 88 calls (chance ≈ 50%).
> Average worst drawdown −11.66%. **75% came within 75% of their stop.**

This is not thesis quality. A coin flip would do better on day one. It says
entries are triggering into the wrong part of the move — buying strength that
immediately mean-reverts.

Three candidate fixes, cheapest first:

1. **Patient entries.** Require the entry zone to sit *below* the current
   price for longs (buy the pullback, not the print). Mechanical, testable,
   and the 69.3% figure predicts it helps. Costs you some ideas that never
   fill — which the funnel will show honestly.
2. **Confirmation bar.** No entry on day one of a signal; require the second
   day to hold the level. Halves the whipsaw rate in most published research
   on retail momentum, at the cost of a slightly worse average price.
3. **Volatility-timed entries.** Use the ATR to place the zone at
   `price − 0.5 × ATR` and let it fill or expire.

My recommendation: **(1) plus (3)**, then measure for four weeks against the
MAE statistic already being tracked. Say the word and I will implement it
behind a config flag with a ruleset epoch bump, so the before/after is
measurable rather than a matter of opinion.

## 6. State integrity — the split-brain risk

Right now the encrypted GitHub sync assumes one writer. If you ever run the
pipeline on both the phone and a laptop, whichever pushes last wins and the
other device's transactions vanish silently.

Fix: a monotonic `state_version` in the database, incremented on every write,
checked before push. A push whose parent version is not the remote's HEAD
refuses and tells you to pull. Half a day's work; prevents losing your
transaction history, which is the one thing in this system that cannot be
rebuilt from the market.

## 7. A dry-run mode

There is no way to exercise the full pipeline without burning an LLM call and
sending a real Telegram message. A `--dry-run` flag that uses a recorded
`report.json` fixture and prints the message instead of sending it would make
every change safe to test. Two hours.

## 8. Price-feed quarantine

A single bad quote (a split not yet adjusted, a stale manual price) propagates
into entries, stops, P&L and the scorecard. A sanity gate — reject any quote
that moved more than N× ATR since the last observation, and mark the ticker
`price_suspect` instead of trading it — would stop that class of error. This
has already bitten you once with TATASIL.

## 9. An alert when the system goes quiet

You noticed yourself that weeks passed with no recommendations. The funnel now
explains *why*, but nothing proactively tells you "14 consecutive no-trade
days, 9 of them blocked by the regime gate". A weekly line that states it
plainly would have saved you asking.

## 10. Rate-limit and model-failure resilience

The fallback chain handles an unavailable model. It does not handle *partial*
degradation: a model that answers but truncates, or returns valid JSON with
two ideas when it screened forty. A completeness check on the report (does the
funnel add up? did every shortlist candidate get a verdict?) would catch a
half-finished run rather than publishing it.

---

## What I would not add

- **More data sources.** The constraint is judgement quality, not data volume.
- **Backtesting.** Tempting, and it would be dishonest: the system's edge (if
  any) comes from news and context an LLM reads today, which cannot be
  reconstructed historically without lookahead bias. A backtest would produce
  an encouraging number that means nothing.
- **Automatic execution.** You execute manually, and given a −8.74% portfolio
  and 41.2% hit rate, that is the correct arrangement. Nothing here has earned
  the right to place orders.

---

## The honest summary

The system's engineering is now reasonably sound: the arithmetic is tested,
the tax treatment is defensible, the gates fail closed, and failures announce
themselves. **Its predictions are still not good enough to allocate money
against.** 41.2% hit rate, +0.02R all-time, and 69.3% of calls underwater on
day one.

Those are different problems and the second one is the one that matters. Item
5 is where the next hour of work belongs.
