# v3.10 - separate IPO budget in rupees

`ruleset_version` is **not** bumped (stays v2.6). IPO verdicts are logged to
`data/ipo_log.jsonl`, not the calls table, so no published trading or investing
idea changes and the scorecard epoch stays comparable.

**The decision to raise the IPO budget was the owner's:** up to ₹20,000 may go
into a single IPO application, as a budget separate from the trading portfolio.
It is implemented as given, not argued down.

## The problem

`ipo.py` sized one lot against 25% of portfolio value. With a book near ₹24,000
that is a ceiling near ₹6,000 while mainboard lots cost ₹13,000-15,000, so every
live IPO read `NOT SIZEABLE FOR YOU` even when the cash to apply existed.

## What changed

- `config.yaml` `ipo:` gains `budget_mode` (`absolute` default, `percent` = old
  rule), `max_application_inr` (20000), `require_wallet_cash`,
  `max_concurrent_applications`, plus `blocked_days` and
  `listing_window_trading_days` so no rate or window is hard-coded.
- `ipo.assess()` (pure, tested) returns one of `NOT SIZEABLE`,
  `FUND WALLET FIRST` (exact shortfall in rupees), `BUDGET IN USE` (names the
  IPO holding the cash and its release date) or `SIZEABLE` (lots, rupees and days
  blocked). Lots are always priced at the upper band. Wallet lots and budget lots
  are both reported.
- 1 lot is recommended whenever retail is oversubscribed or demand is unknown
  (lottery allotment: extra lots block cash without improving odds); undersubscribed
  issues show `max_lots`. Expected value is computed on the recommended lots.
- Concentration is printed, never gating, in absolute mode: "If allotted, this
  becomes X% of your book...".
- An unset wallet (no `/deposit` ever) does not block and is not assumed funded;
  the card says "Wallet not set". A wallet drained to zero counts as set.
- `/ipo`, `/ipo applied`, `/ipo released`, `/ipo allotted` in `portfolio.py`;
  open applications in `data/ipo_applications.json`; an application past its
  `release_by` date counts as released and the next report says so once.
  `/ipo allotted` books through the ordinary buy path, so FIFO, fees, tax and
  the wallet cannot drift. `ipo` is an accepted purpose everywhere, including
  the scorecard P&L split.
- `portfolio.json` flags `ipo` holdings within 10 trading days
  (`ipo_listing_window`, `ipo_if_sold_now` from `plan.plan_sell`, STCG rate from
  config). Both analyst prompts turn that window into a listing-day decision
  (SELL ON LISTING / HOLD / PARTIAL) instead of a 25% cap breach.
- Daily prompt: removed any suggestion that an IPO must fit 25% of capital;
  affordability is Python's, against the IPO budget.
- Docs: `reports.md`, `reference.md`, `portfolio-and-tax.md`.

## Tests

12 new critical tests (the 11 specified plus `ipo_trading_days_skip_weekends_and_
holidays`), all built in temp directories. `budget_mode: "percent"` is pinned to
the old formula.

## Deliberately not changed

- `CLAUDE.md`: it never stated the 25% IPO rule.
- GMP handling, trading/investing gates, tax engine, calendars, SME analysis.
- `max_position_pct` stays; percent mode and the concentration line use it.
- Release date is an estimate (`blocked_days`), not read from the issue's refund
  date; `/ipo released` is the precise way to free the budget.
