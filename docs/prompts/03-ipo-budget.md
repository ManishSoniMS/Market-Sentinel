# Task 03 — Separate IPO budget in rupees

Prerequisite: read `docs/prompts/00-context.md` first and obey every
invariant in it.

---

## Why

The IPO affordability gate sizes one lot against `ipo.max_position_pct`
(25%) of **portfolio value**. With a portfolio near ₹24,000 that gives a
ceiling near ₹6,000, while recent mainboard lots cost ₹13,000–15,000. So
every live IPO gets reported as `NOT SIZEABLE FOR YOU`, even when the owner
has the money to apply.

The owner has decided he can put **up to ₹20,000 into a single IPO
application**. That money is a separate budget, not a share of the trading
portfolio. The system should size IPOs against that budget, while still
showing honestly what an allotment would do to concentration.

This is the owner's decision. Implement it. Do not argue it down or bury it
under warnings.

## Changes

### 1. Config (`config.yaml`, `ipo:` section)

Add these keys, with comments that say why each one exists:

```yaml
ipo:
  budget_mode: "absolute"         # "absolute" = rupee budget below
                                  # "percent"  = old behaviour, % of portfolio
  max_application_inr: 20000      # most the owner will commit to ONE IPO
  max_position_pct: 25            # used only when budget_mode = "percent";
                                  # in absolute mode it is shown as info only
  require_wallet_cash: true       # application must fit the INR wallet balance
  max_concurrent_applications: 1  # ASBA blocks funds for ~5-7 days; two
                                  # overlapping IPOs block twice the cash
```

Keep `assumed_capital_inr`, `min_days_before_close`, `analyse_sme` and
`use_gmp_as_sentiment_only` unchanged.

### 2. Affordability logic (`scripts/ipo.py`)

Replace the single percent check with a mode switch. In `absolute` mode, the
verdict for an issue is:

| Condition                                                                                         | Verdict             | What the card says                                             |
|---------------------------------------------------------------------------------------------------|---------------------|----------------------------------------------------------------|
| 1 lot (at upper band) > `max_application_inr`                                                     | `NOT SIZEABLE`      | lot cost vs the ₹20,000 budget                                 |
| fits budget, but `require_wallet_cash` and lot > wallet INR balance                               | `FUND WALLET FIRST` | exact shortfall in rupees, and `/deposit` hint                 |
| fits budget, but another application is already open and `max_concurrent_applications` is reached | `BUDGET IN USE`     | which IPO is already holding the cash, and when it is released |
| otherwise                                                                                         | `SIZEABLE`          | lots that fit, rupees blocked, days blocked                    |

Rules for the calculation:

- Always price the lot at the **upper** end of the band. Retail bids at
  the cut-off price block the upper-band amount.
- Compute `max_lots = floor(max_application_inr / lot_cost)`, and also
  `wallet_lots` the same way against the wallet balance. Report both.
- **Recommend the minimum application (1 lot)** whenever retail is
  oversubscribed, or likely to be. When retail demand exceeds the shares
  available, allotment is decided by lottery for one minimum lot per
  applicant, so applying for extra lots blocks more cash without improving
  the odds. Put that sentence on the card when it applies. If retail is
  undersubscribed, extra lots can be allotted in full; say so and show
  `max_lots`.
- Keep showing what one lot would be as a share of the portfolio, as
  information. If it is above `max_position_pct`, add one line:
  `If allotted, this becomes X% of your book — above your 25% single-name
  cap. Decide your listing-day exit before applying.` It must **not**
  change the verdict in absolute mode.
- In `percent` mode, behave exactly as today. A test pins that.
- The expected-value figure (allotment odds × net listing gain after
  charges and STCG) stays as it is, and is computed on the recommended lot
  count, not on `max_lots`.

Wallet balance comes from `plan.cash_balance()`. If no wallet has been set
(no `/deposit` ever), treat `require_wallet_cash` as not enforceable for
that run and say `Wallet not set — use /deposit so the system can check
you have the cash.` Do not silently assume the cash exists, and do not
block on it either.

Concurrent applications: track open applications in a small JSON file,
`data/ipo_applications.json` (create it if missing), with
`{name, applied_on, amount_blocked, release_by}`. Add Telegram commands in
`scripts/portfolio.py`:

```
/ipo applied <NAME> <AMOUNT>       record an application (blocks budget)
/ipo released <NAME>               funds unblocked (not allotted, or refunded)
/ipo allotted <NAME> <QTY> <PRICE> allotted: records the release AND a /buy
/ipo                               list open applications
```

`/ipo allotted` must register the shares through the existing buy path with
purpose `ipo` so FIFO lots, fees, tax and the wallet all stay correct. Add
`ipo` as an accepted purpose everywhere `trade|invest|crypto` is accepted.
Entries whose `release_by` date has passed are treated as released
automatically, with a note in the next report.

### 3. After listing

A ₹15,000 allotment on a ₹24,000 book will trip the 25% concentration rule
in the very next holdings review, which would read as an alarm the owner
already accepted. So:

- For a holding with purpose `ipo` within **10 trading days** of its buy
  date, the analyst prompts (`analyst_prompt_daily.md` and
  `analyst_prompt_weekly.md`) must present a **listing-day decision**
  instead of a generic cap breach: SELL ON LISTING / HOLD / PARTIAL, with
  the reason, the net-of-tax figure from Python, and the concentration fact
  stated once.
- After 10 trading days it is an ordinary holding and the normal 25% cap
  rules apply.
- STCG on a listing-day sale is 20.8%. That number comes from `plan.py`;
  the prompt must not compute it.

### 4. Prompt and docs wording

- In `analyst_prompt_daily.md`, replace any sentence that says an IPO must
  fit within 25% of capital with: affordability is decided by Python
  against the owner's IPO budget, and the analyst reports lot size and
  price band accurately so that calculation is right.
- Update `CLAUDE.md` only if it states the 25% IPO rule.
- Update `docs/reports.md` (IPO cards section: new verdicts and the 1-lot
  explanation), `docs/reference.md` (new config keys and `/ipo` commands),
  `docs/portfolio-and-tax.md` (the `/ipo` commands and the `ipo` purpose).

## Tests (critical tier, code and config only)

Build every fixture in a temp directory. Do not read the real `out/` or
`data/`.

1. `ipo_absolute_budget_makes_a_15k_lot_sizeable` — lot ₹14,905, budget
   ₹20,000, wallet ₹25,000 → `SIZEABLE`, 1 lot recommended.
2. `ipo_lot_above_budget_is_not_sizeable` — lot ₹22,000 → `NOT SIZEABLE`,
   reason names the ₹20,000 budget.
3. `ipo_wallet_shortfall_is_reported_in_rupees` — wallet ₹10,000, lot
   ₹14,905 → `FUND WALLET FIRST`, shortfall ₹4,905.
4. `ipo_unset_wallet_does_not_block_or_pretend` — no wallet entries → verdict
   still computed against budget, and the "Wallet not set" line is present.
5. `ipo_concurrent_application_holds_the_budget` — one open application
   recorded → a second IPO returns `BUDGET IN USE`; after `release_by`
   passes, it no longer blocks.
6. `ipo_recommends_one_lot_when_retail_is_oversubscribed` — two lots fit
   the budget, retail subscription 3x → recommendation is 1 lot and the card
   carries the lottery sentence.
7. `ipo_concentration_is_shown_but_does_not_block_in_absolute_mode` — lot is
   62% of the portfolio → verdict `SIZEABLE`, concentration line present.
8. `ipo_percent_mode_matches_old_behaviour` — `budget_mode: "percent"` gives
   the same verdict as before for the same inputs. This is the regression
   guard for the switch.
9. `ipo_upper_band_is_always_used` — band 258–271, lot 55 → cost ₹14,905,
   never ₹14,190.
10. `portfolio_ipo_allotted_registers_a_buy` — `/ipo allotted X 55 271`
    creates a BUY with purpose `ipo`, moves the wallet by price plus fees,
    and closes the open application.
11. `config_ipo_budget_keys_are_sane` — `max_application_inr` > 0,
    `budget_mode` is one of the two allowed values,
    `max_concurrent_applications` >= 1.

## Do not do these

- **Do not bump `ruleset_version`.** IPO verdicts are logged to
  `data/ipo_log.jsonl`, not the calls table, so the scorecard epoch does not
  change.
- Do not change how GMP is used. It stays weak sentiment with its source,
  never a target, never the sole reason for APPLY.
- Do not touch the trading or investing gates, the tax engine, or the
  calendars.
- Do not remove `max_position_pct`; percent mode must keep working.
- Do not enable SME analysis.

## Verify

```bash
python3 tests/run_tests.py            # all existing tests + 11 new, green
python3 scripts/ipo.py check          # should report the ₹20,000 budget
bash scripts/run_daily.sh --force
```

Then in Telegram, against a test wallet:

```
/deposit 25000
/ipo applied TESTCO 14905
/ipo
/ipo released TESTCO
```

In the summary, state:

1. The `ipo.py check` output.
2. What the IPO block showed on the live run. If no mainboard IPO is open
   today, say so rather than implying the card was exercised.
3. Anything you could not verify.

## Deliver

Per `00-context.md`: full implementation, the 11 tests, pasted test output,
the next `CHANGELOG-vX.Y.md` entry (what changed and that the decision to
raise the budget was the owner's), and the doc updates listed above with all
internal links still resolving.