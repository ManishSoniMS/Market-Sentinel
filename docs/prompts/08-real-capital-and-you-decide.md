# Task 08 — Your real capital, "you decide" mode, and a true loss diagnosis

Prerequisite: the development rules in `CLAUDE.md` Part B (added by task 05).
If task 05 has not been done, read `docs/prompts/00-context.md` instead and
obey every invariant in it.

This is the first of four tasks (08–11). Do only this one in this session.

---

## Why

Three complaints from the owner, each with a mechanical cause:

1. **"It says no trade because I'm short of capital, but I have plenty of
   money."** The system uses **portfolio value** (about ₹24,000, the money
   already invested) as the owner's capital. So:
    - `max_alloc_pct_per_trade: 10` gives about ₹2,400 per trade, which is
      **below its own `min_ticket_inr: 3000`**;
    - at ₹2,000–3,000 orders the round-trip cost is about 1.3%, so the
      net-profit gate (`min_net_target_pct`, `min_net_rr`) drops ideas that
      would pass at a normal ticket size;
    - the IPO card said "your capital ₹23,838 → max lot ₹5,959".
      Money the owner has but has not invested yet is invisible.
2. **"Let me decide whether to invest or save."** Some ideas are dropped for
   reasons that are the owner's business (how much he puts in, how many
   positions he holds). Those should be shown with a flag, not hidden.
3. **"Why is my portfolio at a loss?"** The weekly review gives totals and an
   attribution split, but not a per-position answer to "how much of this is
   the market falling, and how much is the picks?"

## Part A — One capital number, used everywhere

### Config

```yaml
capital:
  investable_inr: 0      # ← OWNER SETS THIS: total money willing to invest,
                         #   EXCLUDING emergency savings. 0 = not set.
  source: "auto"         # auto: investable_inr if set, else wallet + portfolio,
                         #       else portfolio value (the old behaviour)
                         # config | wallet | portfolio: force one source
  reserve_pct: 0         # share of investable capital never suggested for use
```

### One function

Add `effective_capital()` in a single module (`scripts/plan.py` is the
natural home; it already owns the wallet). It returns a dict:
`{"capital_inr", "source", "invested_inr", "cash_inr", "unallocated_inr"}`.

Then **grep for every place that treats portfolio value as capital** and
route it through this function. At minimum check: `ipo.py` (affordability),
`costs.py` (risk budget, ticket size), `plan.py` (deployment block,
affordability), `intl.py` (`planned_allocation_pct`, `assumed_capital_inr`),
`risk.py` (rupee stress figures), `send_telegram.py` (every "% of your
capital" line), and what the analyst prompts are told about capital. List
every call site you changed in your summary. Missing one means two parts of
the same report disagree about how much money the owner has.

`assumed_capital_inr` in the `ipo` and `intl` sections becomes a fallback
used only when `effective_capital()` cannot compute anything. Keep the keys.

### Ticket size follows capital

`costs.assumed_ticket_inr` is a fixed ₹3,000 today. Replace its use with:
`ticket = clamp(capital × alloc_pct / 100, min_ticket_inr, capital ×
max_alloc_pct / 100)`, computed per idea from that idea's own `alloc_pct`.
Keep `min_ticket_inr` as the floor. The cost model already varies by ticket
size, so the net figures become correct for the money actually being used.

### Daily header

Add one line near the top of the India and US reports:

```
💼 Planning capital ₹1,50,000 (from config) · invested ₹23,969 · cash ₹40,000 · unallocated ₹86,031
```

If `investable_inr` is 0 and no wallet exists, say so once:
`Planning capital = portfolio value (₹23,969). Set capital.investable_inr in
config.yaml to plan with your real budget.`

## Part B — "You decide" mode

Split the gates into two kinds. This split is the core of the task.

**Owner's-choice limits** — about how much money and how many positions.
These must **never hide an idea**. They attach a flag and the idea is shown:

- portfolio governor / book full (already advisory — keep it so)
- `max_alloc_pct_per_trade` / `_per_invest` (show the full-size and the
  capped figure)
- the IPO budget (task 03)
- concentration warnings

**Quality gates** — about whether the setup is sound: geometry,
patient-entry, classification, stop cap, net edge, net R:R, regime,
lifecycle/value checks, ETF premium. These **still decide what the system
endorses**. But when `decision_mode: "advise"`, the best ideas that failed
one of them are shown in a separate, clearly labelled section instead of
disappearing:

```
🗳 YOUR CALL — the system would NOT take these, here is why
├ TICKER · BUY ₹98–99 · SL 92 · T 112 · net +4.1% · failed: net R:R 1.05 < 1.2
├ TICKER · BUY …       · failed: target 11% unreachable in 21d at 2% ATR
```

Rules:

- At most `max_near_misses` lines (default 3), best net R:R first, so the
  report stays short.
- Each line shows the levels and **the one rule it failed, with both
  numbers**. No full card; the owner can ask for one with
  `/card TICKER` (add it — it renders the full idea card from today's
  report data, marked "NOT ENDORSED").
- **Never shown, even here**: anything that breaks a hard invariant in
  `CLAUDE.md` — F&O, leverage, penny stocks, leveraged/inverse ETFs,
  pending fraud or regulatory action. Those are not "the owner's call".
- Near-misses are **tracked as paper calls** with `tier: "near_miss"` (add a
  `tier` column to the calls table through the existing migration list;
  existing rows get `"published"`). The scorecard reports them separately.
  This is how the system learns whether its gates are too strict: if
  near-misses beat published ideas over 20+ closed calls, a gate is wrong.
  Say so in the weekly review when that happens.

Config:

```yaml
decision_mode: "advise"   # advise = show near-misses; strict = hide them (old)
max_near_misses: 3
```

### The "keep it" baseline

The owner wants to weigh investing against saving. On every endorsed idea
card add one line comparing it with leaving the money in a liquid fund for
the same holding period:

```
🏦 Or keep it: ₹15,000 in a liquid fund for ~3 weeks ≈ +₹56 after tax
```

`liquid_fund_rate_pct` goes in config (default 6.5, with a comment to update
it). Tax on that interest is at the owner's slab (`intraday_slab_pct` is the
existing slab setting; reuse it). **Python computes this**, never the
analyst.

## Part C — "Why is my portfolio at a loss?" from the real data

Add `python3 scripts/attribution.py diagnose` and a Telegram `/diagnose`
command. For every current holding, from the ledger:

| Column | Meaning |
|---|---|
| bought | first buy date |
| before system | yes if bought before the system's first run (read the first `pub_date` in the calls table; the reports say 2026-07-06) |
| source | system call or own pick (reuse the attribution matching) |
| cost, value, P&L ₹ and % | from FIFO lots |
| benchmark return | the relevant benchmark over **the same holding window**: NIFTY 50 for Indian equity, S&P 500 for US, the commodity price for gold/silver ETFs |
| market part | `beta × benchmark return` (beta from `risk.py` if available, else 1.0, and say which) |
| stock part | P&L % minus market part |

Then a three-line summary:

```
Of your ₹-1,950: about ₹-1,4xx came from the market falling, ₹-5xx from the picks.
Biggest drag: TATSILV.NS (bought 2026-01-xx, before the system existed).
System picks vs your picks over the same windows: …
```

Python computes every number. Rupee splits must add up to the total P&L
(test this). This also goes into the weekly review as a short block.

## Measurement and epoch

Ticket size changes the cost figures, which changes which ideas pass the
net-profit gate. That **changes selection**, so bump `ruleset_version` to
`"v2.7"`, and say in the changelog that v2.6's sample stays visible in the
scorecard. Task 09 also changes selection: tell the owner in your summary
that task 09 should run under the same v2.7 if it is done before the first
v2.7 call closes.

## Tests (critical tier — code and config only, fixtures in a temp dir)

1. `capital_uses_config_when_set`
2. `capital_falls_back_to_wallet_plus_portfolio_then_portfolio`
3. `capital_reserve_pct_is_excluded`
4. `every_capital_consumer_uses_effective_capital` — grep-style source check
   that the old portfolio-value-as-capital expressions are gone from the
   modules you changed.
5. `ticket_size_follows_capital_and_alloc` — capital ₹1,50,000, alloc 10% →
   ticket ₹15,000; capital ₹24,000 → floor ₹3,000.
6. `bigger_ticket_lowers_cost_pct` — the same idea's net target improves.
7. `owner_choice_limits_flag_not_drop` — a book-full idea is shown with a
   flag.
8. `quality_failure_goes_to_your_call_section` — and carries the failed
   rule with both numbers.
9. `near_miss_never_includes_hard_invariant_breaks` — a penny stock or
   leveraged ETF never appears.
10. `near_misses_are_tracked_with_tier` and the migration leaves old rows as
    `published`.
11. `strict_mode_hides_near_misses`.
12. `keep_it_baseline_is_computed_and_taxed`.
13. `diagnose_splits_add_up_to_total_pnl`.
14. `diagnose_uses_same_window_benchmark` — a holding bought 30 days ago is
    compared with the index's last 30 days, not since July.
15. `config_capital_keys_are_sane`.

## Do not do these

- Do not remove or loosen any quality gate. Near-misses are shown, not
  endorsed.
- Do not change tax, FX, or fee arithmetic — only the ticket size fed into it.
- Do not set `investable_inr` yourself. Leave it 0 with the comment; the
  owner fills it in.
- Do not let the analyst compute capital, tickets, the keep-it baseline, or
  the diagnosis.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/attribution.py diagnose
# set capital.investable_inr to a test value, then:
bash scripts/run_daily.sh --force
```

Report: the diagnose output for the real portfolio, the list of capital
call sites changed, how many ideas reached "YOUR CALL" on the live run, and
whether any idea that used to be dropped for cost now passes at the bigger
ticket. Then set `investable_inr` back to 0.

## Deliver

Full implementation, tests and output, `CHANGELOG-vX.Y.md`, and doc updates
per the `CLAUDE.md` impact map: `docs/reports.md` (new header line, YOUR
CALL section, keep-it line, diagnose block), `docs/portfolio-and-tax.md`
(capital setting, `/diagnose`, `/card`), `docs/how-it-works.md` (the two
kinds of gates), `docs/reference.md` (config keys, commands).