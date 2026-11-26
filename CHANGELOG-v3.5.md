# v3.5.1 — self-test severity tiers

The v3.5 self-test gate blocked a morning report over a **gitignore problem**.
That was a design error on my part: withholding the useful output to report a
side issue is its own bug. Fixed:

- Tests are now **critical** or **advisory**. Critical = the system computes
  wrong numbers or cannot deliver, so nothing is published. Advisory = setup
  and hygiene, which never blocks a report.
- Advisory warnings are not swallowed either: they ride along into the daily
  and weekly Telegram message under **🔧 SYSTEM HEALTH**, with the actual fix
  rather than a test name. A warning that only lands in a log file is a
  warning nobody reads.
- `.env` is no longer scanned for secrets — that is where secrets *belong*.
  Replaced with the check that actually matters: **is `.env` tracked by
  git?** `.gitignore` does not untrack a file that was already committed, so
  this is the real leak path, and it is advisory because it does not affect
  today's figures.
- Documentation may show `STATE_PASSPHRASE=<example>` without failing the
  suite. A test that punishes you for documenting things teaches you to stop
  documenting things.

Now 49 tests.

---

# v3.5 — tax-exact deployment, wallet, past/present/future, and tests

## New

**`tests/run_tests.py` — 46 regression tests, zero dependencies.**
Fees, tax (112A allowance boundaries, set-off order, crypto no-set-off),
FIFO lot matching, holding periods, the geometry/classification gates, the
Telegram chunker, the measurement invariants, and whole-system guards (no
secrets committed, no ANTHROPIC_API_KEY, venv activation, no GNU-only
`stat -c`). Needs no network and never touches your real database.
**Both run scripts execute it first**, so a broken script costs two seconds
instead of a ten-minute screen plus an LLM call. `doctor.sh` reports it too.

**`scripts/lifecycle.py` — past/present/future, computed.**
Per-asset dossiers: multi-year revenue and margin trajectory, loss years,
one-off-profit detection, worst drawdown and recovery time, valuation versus
the asset's OWN 5-year median (plus sector median), debt direction, interest
coverage, consensus spread, and an 8-component durability score shown
component by component. The analyst must fill a `lifecycle` block on every
invest idea, say whether it agrees with the computed grade, and address every
flag. Sunday adds a rotating deep dive on one holding.

**`/fx` — the exchange rate used for US trades.**
`/fx 88.50` stamps an exact SBI TTBR rate on the transactions you register
next, so a dollar cost basis stays reconcilable with your ITR years later.
`/fx` alone shows the rate and source; `/fx off` returns to live spot.

## Fixed — these were costing money

1. **US prices were treated as rupees.** A ₹10,000 buy of a $200 stock
   computed 50 shares instead of 0.56; a $20 gain entered the rupee tax
   bucket as ₹20 instead of ~₹1,780. Every leg now converts at its own
   stored rate, so what is taxed is the rupee gain including currency
   movement — which is what the law taxes.
2. **Crypto losses were netting against crypto gains.** Sec 115BBH allows no
   set-off at all. Only positive gains are taxed now, and the unusable loss
   is reported separately.
3. **An unknown ticker was silently assumed to be NSE.** That one guess
   changes asset class, long-term holding period (365 vs 730 days), tax rate
   and FX treatment. It now says so on the confirmation and tells you how to
   fix it.
4. **`fmt_idea` crashed on a report with a missing `entry_zone`** — a
   degraded 07:15 run would have delivered nothing. Every field is now read
   defensively. (Found by the new tests on their first run.)
5. **`send_telegram.py` exited at import time without `.env`**, making it
   untestable. The credential check moved to the point of sending.
6. **Two blocks quoted different profits for the same trade** (+₹311 vs
   +₹355). The exact figure wins; the older estimate is suppressed.
7. **Tax-wait advice fired on trivial amounts.** It now needs ₹200 or 0.5%
   of gross to speak up — tax tails should not wag theses.
8. **The cumulative-counter invariant guard** was inline and untestable; it
   is now a function with tests.

## Not changed on purpose

The **ruleset epoch stays at v2.5**. This release changes arithmetic and
research depth, not the filters that decide which ideas get published, so
bumping the epoch would reset a 4-call sample and measure nothing. The
selection gates are byte-identical.

## Read next

`HARDENING.md` — what is still wrong, ranked. The top item is entry timing:
69.3% of calls close red on day one across 88 calls. Diagnosed, not fixed,
because the fix changes what the system recommends and that is your call.
