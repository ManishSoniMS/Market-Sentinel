[← Back to README](../README.md)

# Portfolio, wallet and tax

The system tracks its own signals by default. Registering your **real** trades
unlocks holdings-specific advice, a true cash balance, and honest attribution
between its picks and yours.

- [Registering trades](#registering-trades)
- [Every Telegram command](#every-telegram-command)
- [US trades and the exchange rate](#us-trades-and-the-exchange-rate)
- [The wallet](#the-wallet)
- [Verifying a registration landed](#verifying-a-registration-landed)
- [The fee and tax engine](#the-fee-and-tax-engine)
- [Planning a trade before you place it](#planning-a-trade-before-you-place-it)

---

## Registering trades

Message your bot. That is the whole interface.

```
/buy RELIANCE 12 1418 invest          register a purchase
/buy TATAMOTORS 15 682.5 trade        purpose: trade | invest | crypto | ipo
/buy INFY 10 1520 invest 2026-05-14   back-date an older holding
/sell RELIANCE 12 1620                register a sale (FIFO matched)
```

Format: `/buy TICKER QTY PRICE [purpose] [YYYY-MM-DD]`. Purpose defaults to
`trade`; use `invest` for anything long-term, since it changes the hold
window, the geometry gate and the tax treatment. `ipo` marks shares from an
IPO allotment (see [IPO commands](#ipo-commands)).

**Importing an existing portfolio:** send one `/buy` line per holding with
its **original purchase date**. Back-dating is what makes the tax-timing
advice correct — without it, a holding you have owned for two years looks
like a fresh one and the system will not tell you it is already long-term.

### What this unlocks

- A 💼 **YOUR HOLDINGS** block each morning: HOLD / TRIM / EXIT per position,
  with reasons from fresh news, technicals and the fundamentals dossier
- **Tax timing**: "302 days to long-term" — waiting can cut 20.8% to 13%.
  The countdown uses each asset's own holding period: 365 days for Indian
  listed equity, 730 for foreign shares and the gold/silver ETFs listed in
  `costs.non_equity_etfs`, none for crypto
- **Concentration warnings** when one position or sector dominates
- **Totals and weights in rupees**: US cost converts at the USD/INR stored on
  each purchase and US value at today's rate, so a rupee gain includes the
  currency move. Each holding's own price and P&L stay in dollars
- **Risk-share analysis**: the position that is 19% of capital but 33% of
  volatility
- **Exit alerts repeated** for anything you actually own
- **Honest attribution**: your P&L split between system picks and your own

### How the ledger works

`data/portfolio.db` is an **append-only transaction ledger**. Positions are
always *derived* with FIFO, never stored. This means history cannot drift, a
mistyped trade can be deleted cleanly, and tax lots always match what you
actually entered.

Commands are read when `poll` runs — every 15 minutes via cron, and at the
start of each run. Only messages from your own chat id are accepted.

> ⏰ **Telegram only retains unread updates for about 24 hours.** If cron is
> not running on that machine, nothing is registered until you run
> `python3 scripts/portfolio.py poll` manually — and if you leave it longer
> than a day, the message is gone.

---

## Every Telegram command

| Command                                  | Does                                                 |
|------------------------------------------|------------------------------------------------------|
| `/buy TICKER QTY PRICE [purpose] [date]` | Register a purchase                                  |
| `/sell TICKER QTY PRICE [date]`          | Register a sale, FIFO matched                        |
| `/holdings`                              | Positions, P&L, days to long-term                    |
| `/list [n\|trades\|cash\|ipo\|voided]`   | Recent entries across all ledgers, with IDs          |
| `/delete ID`                             | Preview what a delete would void                     |
| `/delete ID confirm`                     | Void it (and a trade's linked cash row)              |
| `/restore ID`                            | Un-void an entry                                     |
| `/undo`                                  | Void the last trade and its cash row                 |
| `/help [command\|cli]`                   | Every command, detail for one, or terminal commands  |
| `/wallet`                                | Cash balance plus this year's tax position           |
| `/deposit 25000`                         | Set or top up your cash balance                      |
| `/withdraw 5000`                         | Record a withdrawal                                  |
| `/fx`                                    | Show the USD/INR rate in use and its source          |
| `/fx 88.50`                              | Stamp an exact TTBR rate on trades you register next |
| `/fx off`                                | Return to live spot                                  |
| `/alias TICKER YAHOOSYM`                 | Fix a broken price feed                              |
| `/price TICKER VALUE`                    | Manual price when no feed exists                     |
| `/ipo`                                   | Open IPO applications and the budget they hold       |
| `/ipo applied NAME AMOUNT`               | Record an application (blocks the IPO budget)        |
| `/ipo released NAME`                     | Funds unblocked: not allotted, or refunded           |
| `/ipo allotted NAME QTY PRICE`           | Allotted: closes the application and registers a buy |
| `/ipo doc NAME URL`                      | Supply the offer document when it cannot be found    |
| `/ipo why NAME`                          | Show each step of the offer-document lookup          |
| `/diagnose`                              | Why the portfolio is at a loss: market vs picks      |
| `/card TICKER`                           | Full idea card from today's report                   |
| `/des TICKER`                            | Terminal: price, range, P/E, results date, holding   |
| `/fa TICKER`                             | Terminal: financials table and durability            |
| `/rv TICKER`                             | Terminal: same-industry peers ranked                 |
| `/gp TICKER [3m\|6m\|1y]`                | Terminal: chart with averages and levels             |
| `/hp TICKER`                             | Terminal: last 10 sessions                           |
| `/eqs [preset]`                          | Terminal: screens over the universe                  |
| `/wei`                                   | Terminal: world indices, FX, commodities, regimes    |
| `/most`                                  | Terminal: top gainers, losers, volume spikes         |
| `/eco`                                   | Terminal: this week's calendar                       |
| `/ern TICKER`                            | Terminal: last results and reaction                  |
| `/n TICKER`                              | Terminal: cached headlines                           |
| `/port`                                  | Terminal: portfolio risk                             |
| `/dvd TICKER`                            | Terminal: dividend history                           |
| `/ask TICKER question`                   | Terminal: one Claude answer (off by default)         |
| `/help`                                  | The command list                                     |

The Terminal commands are read-only and answer from local caches; see
[terminal.md](terminal.md).

Each `/buy` and `/sell` returns a confirmation with its transaction ID, the
cash movement including fees, and the resulting wallet balance.

### Your capital: one number everywhere

Set `capital.investable_inr` in `config.yaml` to the total you are willing to
invest, excluding emergency savings. It is `0` until you set it. Every sizing
and affordability figure (the ticket on each idea, IPO lot checks, the
international allocation, the "% of capital" lines) reads it through
`plan.effective_capital()`, so no two parts of a report disagree. With
`source: "auto"` and no figure set it falls back to wallet plus portfolio, then
to portfolio value (the old behaviour), and the report header says which.

The order size is capital × the idea's own `alloc_pct`, floored at
`min_ticket_inr` and capped by `max_alloc_pct_per_trade` / `_per_invest`. The
cost model follows the ticket, so a ₹15,000 order is judged on its real ~0.5%
round trip rather than the ~1.3% of a ₹3,000 one.

### Why is my portfolio at a loss? (`/diagnose`)

`/diagnose` (or `python3 scripts/attribution.py diagnose`) lists each holding
with its first-buy date, whether you bought before the system's first run,
whether it matched a system call or was your own pick, cost, value and P&L,
and the benchmark over the same holding window (NIFTY 50 for Indian equity,
S&P 500 for US, the metal price for gold and silver ETFs). The market part is
`beta × benchmark return` (beta 1.0 unless `risk.py` supplies one, and the
output says which), the stock part is the rest, and the rupee parts add up to
the total. It ends with a three-line summary and is repeated as a short block
in the weekly review. US holdings use the current USD/INR rate.

`/card TICKER` renders the full card for an idea in today's India or US
report. A ticker that appears under YOUR CALL is marked NOT ENDORSED with the
rule it failed.

### Listing, deleting and restoring entries

Every entry has a prefixed ID, so one command reaches any ledger:

| ID    | Entry                                         | Lives in                           |
|-------|-----------------------------------------------|------------------------------------|
| `T12` | trade (`/buy`, `/sell`, `/ipo allotted`)      | `txns` in `data/portfolio.db`      |
| `C5`  | cash (`/deposit`, `/withdraw`, trade mirrors) | `cash_txns` in `data/portfolio.db` |
| `I3`  | IPO application                               | `data/ipo_applications.json`       |

A bare number means a trade, so `/delete 12` is `/delete T12`.

```
/list                 last 10 across all ledgers, newest first
/list cash            C entries only (also: trades, ipo, voided; t c i v)
/delete T12           preview: the entry, its cash row, the exact confirm command
/delete T12 confirm   void it
/restore T12          bring it back
```

Deletion is **soft**: `voided_at` is stamped and nothing leaves the disk, so a
mistake is recoverable and `/list voided` shows the history. Positions, FIFO
lots, realised gains, the wallet, the IPO budget and `out/portfolio.json` all
skip voided rows.

- A trade's cash row is linked to it (`cash_txns.txn_id`), so voiding or
  restoring the trade moves the wallet back and forth with it.
- Trades registered before linking existed have no link. They are voided
  alone and the reply says to check `/list cash`; the system never matches a
  cash row by amount or date.
- A BUY that later sales depend on cannot be voided: the reply names the SELLs
  (`T12 bought 10 TCS.NS; T15 sold 6 of them. Delete T15 first.`).
- Voiding a deposit may leave the wallet negative. That is allowed (you may be
  correcting a real mistake) and the reply states the new balance.
- `/undo` voids the most recent trade and its cash row without the confirm
  step, because it shows what it removed and `/restore` reverses it.

The same logic runs from a terminal; see [reference.md](reference.md#portfolio-and-money).
Terminal changes are refused on a reader device
([operations.md](operations.md#running-on-a-laptop-as-a-reader-device)).

### IPO commands

An IPO is sized against its own rupee budget (`ipo.max_application_inr`, ₹20,000
by default), not against a share of your trading book. ASBA holds the cash for
days, so open applications are tracked in `data/ipo_applications.json`:

```
/deposit 25000                        so the wallet check has a balance
/ipo applied TESTCO 14905             budget now in use until the release date
/ipo                                  list open applications
/ipo released TESTCO                  not allotted: budget is free again
/ipo allotted TESTCO 55 271           allotted: closes it AND registers the buy
```

`/ipo doc NAME URL` hands the next run an offer document it could not find
itself. The URL may be the RHP PDF or the SEBI page that frames it; it is stored
in `data/ipo_doc_urls.json`. Your link always beats one the analyst found, and
a link already read is not downloaded again. `/ipo why NAME` replies with what
was looked up and why the document was or was not read. See
[IPO cards](reports.md#ipo-cards).

`/ipo allotted` goes through the ordinary buy path with purpose `ipo`, so FIFO
lots, fees, tax and the wallet stay correct. An application whose release date
(`ipo.blocked_days` after you applied) has passed is treated as released, and
the next report says so once.

For the first 10 trading days after the buy, an `ipo` holding gets a
**listing-day decision** (SELL ON LISTING / HOLD / PARTIAL) with the net-of-tax
figure from `plan.py` instead of a generic concentration warning. After that it
is an ordinary holding and the 25% single-name cap applies. A sale inside the
window is short-term: 20.8% STCG.

### Unknown tickers are flagged, not guessed

```
⚠️ Assumed NSE — I could not find ZZQQ in either universe, so it is booked
as ZZQQ.NS in rupees (365-day long-term). If this is a US holding,
/delete 5 confirm and re-enter the exact symbol.
```

Guessing the wrong market would silently change the asset class, the
long-term holding period (365 vs 730 days), the tax rate and the FX treatment
all at once. So it says so instead.

---

## US trades and the exchange rate

A US price is a **dollar** price, so every rupee figure — cost basis, gain,
tax, wallet — depends on the rate used.

Indian tax law values a foreign-share transaction at the **SBI TTBR of the
last day of the month preceding the trade**, not the spot rate on the day. So:

```
/fx 88.50                   # before registering the trade
/buy AAPL 0.5 200 invest    # the 88.50 rate is stamped on this transaction
```

The rate is stored **on that transaction permanently**. Cost basis converts
at the purchase rate and proceeds at the sale rate, so what gets taxed is the
rupee gain *including* currency movement — which is what the law taxes. Your
cost basis stays reconcilable with your ITR years later.

Without `/fx` the system uses live spot, which is close but not the legal
figure.

> This fixed a real and expensive bug. Before v3.6, a US price was treated as
> rupees: a ₹10,000 buy of a $200 stock computed **50 shares instead of
> 0.56**, and a $20 gain entered the tax bucket as ₹20 instead of ~₹1,780.

---

## The wallet

```
/deposit 25000
```

Every registered buy and sell then moves the balance automatically, fees
included. This matters for three reasons:

1. The daily header shows what you can **actually** deploy.
2. An idea you cannot afford is **marked** rather than silently recommended.
3. `/wallet` shows your running tax position for the financial year.

```
👛 WALLET
  INR: ₹25,790.05

🧾 FY 2026-27: estimated tax so far ₹179
Sec 112A allowance left: ₹1,25,000 of ₹1,25,000
```

A negative balance displays as negative. It never clamps to zero, because a
wrong wallet is worse than an obviously broken one.

---

## Verifying a registration landed

```bash
python3 scripts/portfolio.py poll     # read messages you sent the bot
python3 scripts/portfolio.py check    # full ledger diagnostic
```

`check` prints every transaction with its ID and registration timestamp, the
FIFO-derived positions, days held, days to long-term, and — most importantly
— **whether a live price resolves for each ticker.**

A holding whose price does not resolve cannot be tracked for P&L or stops, so
fix those immediately with `/alias` or `/price`.

---

## The fee and tax engine

`scripts/plan.py` owns all arithmetic. The analyst never computes a number.

### What it charges

Every statutory line, itemised, from `config.yaml`:

**India (Groww delivery)** — brokerage (0.1%, capped ₹20, min ₹5), STT 0.1%
on both sides, stamp duty 0.015% on buy, exchange transaction charges, SEBI
IPFT, 18% GST on brokerage and exchange charges, ₹20 + GST DP charge per ISIN
per sell day.

**US (INDmoney LRS)** — brokerage, FX markup ~1% **per conversion leg only**
(selling into your USD wallet to reinvest costs no FX), wire fee if any.

**Crypto** — exchange fee per side, plus 1% TDS under Sec 194S on sale.

Round-trip cost falls sharply with ticket size, which is the single most
important fact for a small account:

| Ticket  | India delivery round trip |
|---------|---------------------------|
| ₹3,000  | ~1.3%                     |
| ₹5,000  | ~0.9%                     |
| ₹25,000 | ~0.5%                     |

```bash
python3 scripts/costs.py table    # the full reference table
```

### What it taxes

| Asset class          | Long-term after | Long-term                  | Short-term   | ₹1.25L allowance       |
|----------------------|-----------------|----------------------------|--------------|------------------------|
| Indian listed equity | 365 days        | 13% (112A)                 | 20.8% (111A) | **Yes**                |
| Foreign shares       | **730 days**    | 12.5% (112)                | Slab ~31.2%  | **No**                 |
| Gold/silver ETFs     | **730 days**    | 12.5%                      | Slab ~31.2%  | **No**                 |
| Crypto (VDA)         | n/a             | 31.2% flat                 | 31.2% flat   | **No**, and no set-off |
| Intraday shorts      | n/a             | Speculative income at slab |              | No                     |

Four details that are easy to get wrong, all implemented:

**1. The ₹1.25 lakh Sec 112A allowance is annual and narrow.** Indian listed
equity only. So tax is computed **marginally** — the whole year with and
without the sale — because a flat per-trade rate is wrong the moment an
allowance or a carried loss is in play.

*This was missing before v3.5, so earlier reports overstated your tax.*

**2. Set-off ordering follows the Act.** Short-term losses offset short-term
gains first, then long-term. Long-term losses offset long-term only.
Eight-year carry-forward is tracked.

**3. Crypto losses offset nothing** — not other coins, not equity, no
carry-forward (Sec 115BBH). The unusable amount is reported explicitly,
because seeing that figure is the strongest argument against active crypto
trading.

**4. Holding periods differ by asset.** A nine-month US "investment" is
**short-term**, taxed at your slab, not at 12.5%.

*This was wrong before v3.6 — a 9-month US hold was taxed at 13%, understating
the bill by about eighteen points of the gain.*

### Wait-for-long-term advice

When waiting cuts the bill meaningfully, the card says so with the rupee
saving and the days remaining:

```
⏳ Waiting 165 more days makes this long-term: tax ₹499 → ₹0,
   saving ₹499 (1.68% of gross).
```

It only speaks up above ₹200 or 0.5% of gross. Tax tails should not wag
theses, and it will never override a broken one.

---

## Planning a trade before you place it

```bash
python3 scripts/plan.py buy  RELIANCE.NS 10000        # what gets deployed
python3 scripts/plan.py sell RELIANCE.NS 18 1650      # what lands back
python3 scripts/plan.py taxbook                       # the FY so far
python3 scripts/plan.py taxbook 2025-26               # a specific year
```

A **buy plan** shows what you spend, every fee line, what is actually
invested, the quantity, and your breakeven price:

```
BUY PLAN — RELIANCE.NS (indian equity)
You spend                 Rs    10,000.00
  brokerage               Rs        10.00
  stt                     Rs         9.98
  stamp_duty              Rs         1.50
  ...
  TOTAL FEES              Rs        23.63  (0.236%)
ACTUALLY INVESTED         Rs     9,976.37
Quantity at Rs 1,420.0              7.0256 units
Your breakeven price      Rs     1,423.36
```

A **sell plan** walks your actual FIFO lots, splits each one into short and
long term, and prices the tax marginally against your real annual book:

```
SELL 18 RELIANCE.NS @ 1650
Gross proceeds            Rs    29,700.00
  less TOTAL FEES         Rs        78.01
  less TAX (marginal)     Rs       499.20
      short-term gain     Rs     2,400.00
      long-term gain      Rs     4,700.00
NET INTO YOUR WALLET      Rs    29,122.79  (98.06% of gross)
⏳ Waiting 245 more days makes this long-term: tax Rs 499 -> Rs 0.
```

Add `usd` as a trailing argument for a US name so the FX conversion applies.

### Where the rates live

All of it in `config.yaml` under `costs:`, so a Budget change is a config
edit, not a code change:

```yaml
costs:
  india:
    brokerage_pct: 0.1
    stt_delivery_pct: 0.1
    ...
  tax:
    stcg_equity_pct: 20.8
    ltcg_equity_pct: 13.0
    crypto_pct: 31.2
    nonequity_etf_short_pct: 31.2     # ← set to YOUR slab
    intraday_slab_pct: 31.2           # ← set to YOUR slab
  fx:
    usd_inr_fallback: 89.0
```

Two of those are marked because they depend on *your* income: the slab rates.
Set them correctly or every short-term figure is wrong for you.

> ⚠️ **Not tax advice.** The engine implements the rates in `config.yaml` and
> the set-off rules of the Act as of FY 2026-27. Rates change every Budget,
> commodity-fund treatment has changed recently, and your slab is yours.
> Verify with a CA before filing — particularly for gold and silver ETFs.

---

[← Back to README](../README.md) · [International investing →](international.md)
