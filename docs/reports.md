[← Back to README](../README.md)

# Reading the reports

The messages are dense on purpose — a phone screen is expensive real estate
and every line is there because it changes a decision. This is the one-time
read that makes them fast forever.

- [The daily India briefing](#the-daily-india-briefing)
- [An idea card, line by line](#an-idea-card-line-by-line)
- [Why no ideas today: the funnel](#why-no-ideas-today-the-funnel)
- [The US pre-open briefing](#the-us-pre-open-briefing)
- [IPO cards](#ipo-cards)
- [The weekly review](#the-weekly-review)
- [System health warnings](#system-health-warnings)

---

## The daily India briefing

```
📡 MARKET SENTINEL — 2026-10-12

🌐 Regime: Mechanical regime BEARISH: NIFTY 22,520 sits below a falling
50DMA despite the +1.3% Oct 9 bounce... CPI print and Q2 earnings season
start this week. No momentum longs, no shorts into a rebound.
```

```
💼 Planning capital ₹1,50,000 (from config) · invested ₹23,969 · cash ₹40,000 · unallocated ₹86,031
```

The capital line sits at the top of the India and US reports. It comes from
`plan.effective_capital()`. When the source is the portfolio value or an
assumption, a second line tells you to set `capital.investable_inr`.

**Regime** is the frame for everything below it. If it says BEARISH, no new
swing longs will appear in that market — only invest-section accumulation,
defensive rotations, intraday shorts and exits. From v3.6 it names each
market separately, because India and the US are gated independently.

```
🚨 EXIT ALERT — CGCL.NS: Last 240.16 vs stop 238 (<1% away); RBI hike to
5.50% raises NBFC funding costs. Thesis stalled; exit rather than wait.
```

**Exit alerts come first and deserve action first.** Pruning is cheaper than
adding, and an alert means news or price action has broken the original
thesis — not merely that the price fell.

```
💼 YOUR HOLDINGS
✅ ADANIENSOL.NS HOLD — Transmission build-out intact. Weight 26.8%
   breaches 25% cap: add nothing. Q2 results Oct 22 decide.
✂️ TATSILV.NS TRIM — 18.8% of capital but 32.6% of risk (63% vol). With
   gold, 0.85-correlated metals carry ~52% of risk. Trim about half to cut
   concentrated risk, not on price. 🧾 At a loss: the realised loss can
   offset gains.
```

Your real positions, with **equal research effort to new ideas** — that is a
rule in the prompt, because holdings are actual money at risk while ideas are
hypothetical.

Read the verdicts literally:

|             | Meaning                                                                                                        |
|-------------|----------------------------------------------------------------------------------------------------------------|
| ✅ **HOLD** | Thesis intact. Note that HOLD next to an already-met exit trigger is forbidden — if you see it, that is a bug. |
| ➕ **ADD**  | Weekly only. Thesis strengthened and room exists under the caps.                                               |
| ✂️ **TRIM** | Usually *risk* concentration, not a price view. Read the reason.                                               |
| 🚪 **EXIT** | Thesis broken. Stated plainly, never softened.                                                                 |

The 🧾 tax note appears when timing matters — "302 days to 12-month LTCG"
means waiting cuts tax from 20.8% to 13% on an Indian equity gain. It never
overrides a broken thesis, and it will not nag about trivial amounts.

```
📐 Gold+silver ETFs are one bet: 40.9% of capital, ~52% of risk (corr 0.85).
India beta is 46.6% of factor risk; worst stress is an India selloff
(-6.49%, ~Rs 1,548). ADANIENSOL at 26.8% exceeds the 25% single-name cap.
```

The **risk X-ray**, from `risk.py`. The key insight it exists to deliver:
*risk share is not capital share.* A position at 19% of capital can be 33% of
your volatility. Correlated holdings are one bet however many tickers they
span.

Everything in that block comes from free data:

- **Effective bets** — four positions with correlated holdings may be 2.5
  real bets. Correlated pairs are named explicitly.
- **Risk contribution vs capital weight** — flagged when the ratio exceeds
  1.25. This is the headline insight.
- **Factor decomposition** — the book regressed against gold, silver, crude,
  NIFTY, S&P 500, USD/INR and the US 10-year, reporting which factor drives
  your risk, with what beta, and the model's R² so you can judge the fit.
- **Stress tests** — hot CPI, dovish surprise, oil shock, India selloff,
  risk-off, each as a percentage and a rupee move.
- **Daily VaR** at 95% and 99%, plus the worst single day of the past year.

This is exposure analysis, not forecasting. It will not improve stock
selection; it makes the bet you are already running legible, which matters
most when a book is concentrated.

---

### The NSE and CHART lines

Two lines in the analyst's brief (not separate blocks of the Telegram
message): `NSE breadth: A/D 1.8 (5d 1.3) · NIFTY PE 22.4 (pct n/a, 12/60 d)
· shadow breadth regime neutral`, and one `CHART TCS: up · pullback · S 3,412
(3x, -0.6 ATR) R 3,690 (4x, +2.9 ATR) · RSI 48 · RS20 +1.2% · vol 1.3` per
candidate, holding and open call. `S` and `R` are the nearest support and
resistance with the number of touches and the distance in ATRs; `vol` is
up-day volume over down-day volume for 20 sessions. `insufficient history`
means fewer than 200 sessions and no chart view. After the report, up to
`chart.images_max` PNGs (price with the entry band, stop and target) follow
for the published picks; without matplotlib they are skipped.

### The world block

Directly under the regime line (and under "US tape" in the US report):

```
🌍 WORLD
 • Fed signals a January hike → Fed / US rates → foreign selling pressure on banks; your HDFCBANK.NS
 • Brent jumps on Gulf strikes → oil → input costs up for paints; hurts ASIANPAINT.NS
 • India-EU trade deal set for Dec 16 → tariffs → helps textile and chemical exporters
```

At most three lines, each *event → channel → effect on your book*. The
analyst picks them from `out/news.json`, the day's news already grouped into
stories by Python and tagged with the channel each works through (rates,
dollar, oil, tariffs, China, geopolitics, rupee and foreign flows, RBI, other
central banks, the tech cycle, Indian policy) and the holdings it names. Any
level, change or flow quoted comes from `market_context.json` or
`news.json`, never from the analyst. A quiet day shows fewer lines, or no
block at all. Each idea and holding verdict also carries a `world_factor`
(helps, hurts or none) in the report file. See
[How it works](how-it-works.md#world-news-flows-and-official-data).

When a result in **Results just out** differs from the figure the company
filed with the exchange by more than 2%, the line gets a `⚠️ Reported
revenue … differs from the filed figure` note, and the filed number is the
one to trust. Exchange filings are fetched only from domains the owner has
allowed (none, as shipped).

## YOUR CALL: ideas the system would not take

```
🗳 YOUR CALL — the system would NOT take these, here is why
├ TICKER · BUY ₹98–99 · SL 92 · T 112 · net +4.1% · failed: net R:R 1.05 < 1.2
└ TICKER · BUY …       · failed: target 11% unreachable in 21d at 2% ATR
```

Ideas that failed a **quality** gate (geometry, patient entry, classification,
stop cap, net edge, net R:R, ETF premium, post-earnings rules) are listed here
when `decision_mode` is `advise`, best net R:R first, at most
`max_near_misses` lines, each with the one rule it failed and both numbers.
They are not endorsed and `/card TICKER` shows the full card marked NOT
ENDORSED. They are tracked as paper calls (`tier near_miss`) and reported
separately; the weekly review says when 20+ closed near-misses beat the
published ideas, which would mean a gate is too strict. Anything breaking a
hard invariant (F&O, leverage, penny stocks, leveraged or inverse ETFs,
multi-day equity shorts, pending fraud or regulatory action) never appears
here. Owner's-choice limits
(book full, allocation cap, IPO budget, concentration) never hide an idea;
they attach a flag to its card.

## Value cards and the rebalance line

```
💎 VALUE · HDFCBANK.NS · durability 78/100
├ Price ₹1,640 · fair value ₹1,850–2,050 (own median P/E 18.7, sector 21.0)
├ Upside to midpoint +19% · after LTCG tax ≈ +17% · horizon 1–3 years
├ Why it's cheap: … · Trap risk: low — …
├ Moat: … · Management: …
├ Buy in 3 parts: ₹6,000 now · ₹4,500 at ₹1,558 (−5%) · ₹4,500 at ₹1,476 (−10%) — each part also fires after 30 days, whichever comes first
├ Exit if: …
└ Index alternative: NIFTY 50 index fund, same ₹15,000 in 3 parts (expense ratio 0.20%)
```

A value idea has no swing stop: it is held 1–3 years and exited when the
**Exit if** sentence comes true. Every figure is Python's; the words (why
cheap, trap risk, moat, management, exit condition) are the analyst's. If the
analyst moved the fair-value range, the card shows the system's own range
beside it with the reason. A flag appears when the value book would pass the
total cap (your choice, shown anyway). The index alternative is on every
value card.

A cyclical company (metals, mining, energy and the other
`value.cyclical_sectors`) carries one more line, `cyclical — normalised EPS
(19.7, the average of the years on file)`: its fair value uses average
earnings, not a peak year. A value idea whose after-tax upside is above
`value.max_plausible_upside_pct` (60%) is not shown as a value card at all;
it appears in YOUR CALL as `fair value likely distorted (+X%)`, and is
followed as a paper row, never added to the value book.

```
⚖️ REBALANCE
└ Silver is 8.5% of your capital vs a 0% target: reduce about ₹2,986.
```

Gold and silver have no earnings, so there is no fair value; the line appears
only when a metal drifts more than `value.rebalance_band_pct` points from
`value.target_alloc`.

## Results just out

Placed after your holdings (India report) or after your US holdings (US report):

```
📊 RESULTS JUST OUT
PPLPHARMA.NS — Q2 FY27: revenue +14%, op. profit +22%, PAT +25% (from operations) · reacted +17.1% (+5.2 ATR, vol 50.8×, vs index +17.4%) · day 1 since result → 👀 WATCH (do not chase the jump; a pullback entry is sought)
```

One line per company that reported in the last few sessions and had a material
reaction or a material change in numbers. The analyst supplies the raw quarter
and year-ago figures with their unit and a source link; **Python computes the
growth percentages and the stance**, and measures the reaction (gap and return
in % and ATR units, return relative to its own index, volume against the
20-day average). "Day D" counts sessions since the reaction.

| Stance                 | Meaning                                                                                                                                       |
|------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| 👀 **WATCH**           | Good result, reaction happening or about to. Do not buy the jump; the system looks for a pullback. Shown the morning after an evening result. |
| 🎯 **SETUP**           | A pullback entry exists now; a full idea card follows.                                                                                        |
| ⚠️ **QUALITY CONCERN** | Headline profit up but from one-offs, or revenue or operating profit did not grow. Never a setup.                                             |
| 🔻 **NEGATIVE**        | Weak result. If you hold it, your holdings section also carries a 🔎 REVIEW row.                                                              |
| —                      | Reported, nothing material.                                                                                                                   |

A held company that reported always gets a line: if the analyst skipped it, the
block says so. If the results feeds were unreachable the block says that too
(`earnings_blind`). The **post-earnings setup** buys a pullback in sessions 2-10
after a real reaction with the stop under the reaction-day low; see
[How it works](how-it-works.md#the-post-earnings-setup).

## An idea card, line by line

```
🏦 1. RELIANCE.NS — Reliance Industries [INVEST] 🟡MEDIUM
BUY @ ₹1400–₹1425  (now ₹1420, Δentry 0.35%)
🎯 T1 ₹1560 | T2 ₹1620  (Δ 9.5%)
🛑 SL ₹1370  |  R:R 2.0  |  ⏱ 6-12 months
💼 Alloc 12% | min ₹5000 | Valuation: fair (PE 22.4 vs own median 19.1)
```

A card also carries a **keep it** line, computed by Python:
`🏦 Or keep it: ₹15,000 in a liquid fund for ~3 weeks ≈ +₹39 after tax`. It
uses `costs.liquid_fund_rate_pct` for the same holding period, taxed at your
slab. When an idea's `alloc_pct` is above your cap, the card shows the
full-size and the capped ticket.

| Line           | What it tells you                                                                                                                           |
|----------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| Section badge  | 🏦 INVEST (≥3 months) · ⚡ TRADE (≤2 months) · 🪙 CRYPTO · 🔻 SHORT. The label is enforced against the stated horizon — it cannot be gamed. |
| Risk tier      | 🟢 LOW · 🟡 MEDIUM · 🔴 HIGH                                                                                                                |
| **BUY @ zone** | The entry range. `Δentry` is how far the current price sits from the zone mid.                                                              |
| 🎯 **T1 / T2** | Targets. T1 is the one every gate and grade is computed against.                                                                            |
| 🛑 **SL**      | Stop-loss. Guaranteed to be ≥1.8× the stock's daily range, so noise alone cannot trigger it.                                                |
| **R:R**        | Gross reward-to-risk. The *net* figure below matters more.                                                                                  |
| ⏱              | Stated horizon. Drives the hold window, the geometry gate and the tax rate.                                                                 |
| **Alloc**      | Suggested share of capital, auto-reduced to keep ≤1.2% of capital at risk.                                                                  |
| **Valuation**  | Against the asset's *own* 5-year median first, then the sector.                                                                             |

```
🧾 Net after costs+tax: 6.21% (gross 8.07%, breakeven 0.93%, tax 13.0%,
   net R:R 1.61)
💸 If you put in ₹5,000: fees ₹12 → ₹4,988 invested = 3.5005 units
   breakeven ₹1,428.38
│  At target: gross ₹5,391 − fees ₹36 − tax ₹0 = ₹5,355 back
   (profit ₹+355, +7.1%)
```

**This is the part to actually read.** Gross 8.07% becomes 6.21% net. The
💸 block converts it to rupees at a real ticket, computed from your actual
FIFO lots and your actual annual tax position — not a flat rate.

Note the **breakeven above your entry price**. Fees are sunk on day one, so
the position must rise before it is level. At ₹3,000 that gap is over 1%,
which is why the system prefers fewer, larger, longer-held positions.

Only one profit figure ever appears per card. Two blocks once quoted
different numbers for the same trade; the exact one now wins and the estimate
is suppressed.

```
🕰 Past · Present · Future
│ Past: Revenue 12% CAGR 4y; op margin 13.8→15.1%; no loss years.
│ Has fallen: Fell 44% in 2020, recovered in 9 months — sit through 40%.
│ Now: PE 22.4 vs own 5y median 19.1; sector median 24.
│ Books: Net debt falling; interest cover 9.4x.
│ Durability: durable 72/100 — analyst disagrees: leverage score
│             understates the deleveraging trend.
│ Flags: Premium to own history justified by Jio ARPU reset.
│ Ahead: New energy capex live FY27; Jio tariff hike Nov (co. guidance).
│ Must go right: Jio ARPU holds above ₹200 post-hike.
│ Breaks if: Refining margins below $6/bbl for two quarters.
│ 3-year view: Consumer carries earnings; refining cyclical drag.
```

Mandatory on every invest idea. Three things to look for:

1. **"Has fallen"** is sizing information, not trivia. A holder who panics at
   −30% on a stock that routinely falls 50% loses money on a correct thesis.
2. **The durability score and whether the analyst agrees with it.** The score
   is a mechanical 8-component checklist; when the analyst overrides it, the
   reason is shown. A system that hides disagreement between its own layers
   is hiding its uncertainty.
3. **"Must go right" / "Breaks if"** are the two sentences to re-read in
   three months. They are written to be checkable without re-reading the
   whole report.

```
🔁 Swap: Exit NIACL.NS — hugging stop 3 weeks, thesis stale
⚠️ BOOK FULL: 11 open vs cap 10. Fund this only by exiting a position.
```

The **portfolio governor**, advisory by default: full information with an
honest flag, plus a specific swap suggestion. It advises rather than censors,
because a shortened list without explanation is its own failure.

```
📌 Thesis… ⚡ Catalysts… ⚠️ Risks… 🗞 Sentiment…
❗ Not on Groww — execute on your crypto exchange.
```

---

## Why no ideas today: the funnel

The most informative block in a quiet report.

```
🔍 WHY NO IDEAS TODAY (regime: BEARISH)
🌧 Market-driven: Claude considered 5 candidate(s) and rejected every one
   on research grounds.
├ Funnel: 50 screened → 5 considered → 0 proposed → 0 published
├ ✋ CYIENT.NS — market trend: 14.8% above 50DMA momentum in a BEARISH
│   regime; L2 bars momentum longs.
├ ✋ BBOX.NS — waiting on event: Oct 9 +6% spike with no stated reason;
│   Q2 results pending. L6: wait 5 sessions post-print.
├ ✋ TWLO — market trend: +133% in 6m; L2/L10 bar momentum chase; 2% FX
│   round trip worsens geometry.
```

Read the **cause line** first:

| Cause                                | Meaning                                                                                                                    |
|--------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| 🌧 **Market-driven**                 | Claude researched candidates and rejected them. The market offered nothing.                                                |
| ⚙️ **System-driven**                 | Claude proposed ideas and the gates removed them. Worth watching — if this happens repeatedly, the rules may be too tight. |
| 📭 **Nothing reached consideration** | The screen itself found nothing. Usually a dead tape or a data problem.                                                    |

Then the per-candidate stages: `regime`, `lesson` (a rule in
`data/lessons.md`, cited by number), `theme_cap`, `catalyst`, `valuation`,
`geometry`, `news`, `fx_cost`.

Gate labels you may see: `forbidden instrument or trade type` (`invariant`,
v3.23), `no setup could pass at this volatility` (`pre_gate`,
v3.18: removed by Python before Claude researched it, and counted in the funnel
so screened → pre-gate → considered adds up), `post-earnings setup rules not met` (v3.14),
`label didn't match holding period`, `target
unreachable / stop inside noise`, `entry not patient enough (chasing
strength)` (v3.8), `ETF premium unverified or above cap` (v3.9), `stop too far away`, `reward too small vs risk after costs`,
`profit too small after costs & tax`, `book already full`,
`US section switched off` (`us_section`, only when the owner narrows
`us.sections_allowed`).

The published count names value ideas separately: `2 published (1 of them
value ideas)`. Value ideas are a separate book, so a published count is
never read as a swing call.

The weekly 🔬 block also shows day-one redness per ruleset epoch, e.g.
`v2.5: 69.3% red day one (88 calls)` against `v2.6: ... — sample still
small`. Below 20 measured calls it refuses to quote a conclusion.

A **lite run** (v3.18) opens with `🪶 lite run — nothing needed full research
today` and the reason. It means Python found no viable candidate, no value
candidate, no holding with news, results or an alert, and no live IPO, so the
analyst reviewed your holdings and did not search for new ideas. The holdings
review and exit alerts are the same as on a full day.

Gate drops are listed separately, with plain-language labels — "target
unreachable / stop inside noise", "profit too small after costs & tax".

**A no-trade day is a valid output.** On small capital, five adequate ideas
is worse than one good one, because each incurs the same costs.

---

## The US pre-open briefing

```
🗽 US PRE-OPEN — 2026-10-12 — opens 19:00 IST, in 90 min

🌐 US tape: S&P 6,890 sits 0.9% above a flat 50DMA; breadth narrow but not
   broken. NEUTRAL, not bearish.
📅 Today: CPI 08:30 ET (before the bell); MSFT earnings Oct 28 after close.
🇮🇳 India BEARISH — does not gate these US ideas.
```

Headed 🗽 with the open time and a countdown, so it is never confused with
the morning briefing.

That third line exists because of a fixed bug: a weak NIFTY used to suppress
every US idea. The report now states the India regime only to confirm it does
**not** apply.

Idea cards are identical in shape, plus:

- `earnings_date` and whether the print is **before or after the bell**
- an `fx_note` justifying why the idea survives the ~2% FX round trip
- a footer restating the US tax facts: 730 days to long-term, no ₹1.25 lakh
  allowance, Schedule FA mandatory

On a blank evening:

```
🔍 WHY NO US IDEAS TONIGHT
├ ✋ TWLO — edge too thin after FX: 6% gross target too thin after 2% FX
🧘 No US setup worth the FX round trip tonight. A 2% cost floor means
   staying out is often correct.
```

---

## IPO cards

Only for mainboard issues, open or opening within three days.

```
🏛 IPO WATCH (IPO budget ₹20,000 per application)

🟡 HD Fire Protect Ltd — NEUTRAL
├ ₹258–271 | lot 55 = ₹14,905 (62.5% of your book) | closes 2026-10-15
├ ✅ 1 lot = ₹14,905 blocked for ~7 days (budget fits 1, wallet fits 1).
├ 🎟 Retail is oversubscribed or likely to be: allotment is a lottery for one
│    minimum lot per applicant, so extra lots block more cash without
│    improving your odds. Apply for 1 lot.
├ ⚖️ If allotted, this becomes 63% of your book — above your 25% single-name
│    cap. Decide your listing-day exit before applying.
├ PE 40.69 at upper band — discount vs peers...
├ Issue ₹712.3 Cr: 0% fresh / 100% OFS ⚠️ mostly promoters selling
├ RoE 30.17% | 87.9 → 109.7 → 116.8 cr; FY26 PAT +6.4% lagged revenue +13%
├ 🌫 GMP ₹72 → implied 26.57%, 20.74% net after charges + 20.8% STCG
├ 🚩 Pure promoter exit; PAT growth slowing; P/B 12.6x; no true comparable.
└ Funds blocked via ASBA: ₹14,905 for ~5-7 days
```

### The offer-document check

Every IPO is judged from the company's own **RHP** (the final prospectus filed
just before the issue opens), found through the SEBI public-issue filings.
Names are matched by one rule: exact, or a leading run of whole words when only
one recent filing fits. A card that matched that way says
`SEBI filing matched by name: <legal name>`; check it is your company.
Python downloads it and indexes the sections that matter; the analyst reads
those pages and writes each fact with its **page** (the PDF page index in
`pages.json`, not the number printed on the page), the **unit the document
states** and an **exact quote**. Python then checks that the quote is on that
page and the number is in the quote. A fact that fails shows as `⚠️ unverified`.
Units are converted to ₹ crore by Python; P/E, margins and the pre-IPO markup
are computed by Python too.

Two messages follow the main report for each issue. Message 1 is the decision
summary:

```
🏛 Example Industries Ltd — NEUTRAL (SIZEABLE)
Analyst said APPLY (LISTING GAIN); cannot apply: peer_table not verified against the offer document
📄 Checked against RHP dated 2026-10-19 · 21/24 facts verified · 2 differ from web
├ Band ₹258–271 · lot 55 = ₹14,905 · closes 2026-10-29 · lists 2026-11-03
├ Issue ₹712 Cr: fresh ₹0 / OFS ₹712 (100% to selling shareholders)
├ P/E at upper band 40.69 (EPS ₹6.66, RHP p.112) vs peers 31.2–63
├ PAT ₹87.9 → 109.7 → 116.8 Cr · margin 22% → 23% → 21%
├ Pre-IPO: shares issued at ₹180 in Mar 2026 → 50.6% markup to you
├ 🚩 <top red flag> · <second>
└ Would change if: <one fact>
```

Message 2 is the fact sheet: every fact with `✅ verified (p.N)` or
`⚠️ unverified (reason)`, the official peer table, the consistency checks
(fresh + OFS = issue size; PAT margin; lot cost = lot × upper band), every
**document-vs-web** difference with both values (money within 5%, lot size and
band exact), and GMP last with its usual warning.

**The verdict gate fails closed.** An `APPLY` stands only if the document was
read and these are verified: the fresh/OFS split, latest-year revenue and PAT,
EPS and the peer table. Otherwise it becomes `NEUTRAL` with
`cannot apply: <fact> not verified against the offer document`, and
`data/ipo_log.jsonl` records both verdicts. When no document could be read,
message 1 opens with `⚠️ Offer document not read (<reason>) — verdict capped at
NEUTRAL`, usually with the command to supply it, `/ipo doc <NAME> <URL>`:

| Reason on the card | Meaning |
|---|---|
| the document was not looked up for this name (it was not in SEBI's recent RHP list): send /ipo doc NAME URL | nothing was fetched for this name (also when the daily cap deferred it) |
| no RHP in SEBI's RHP filings from DATE to DATE | looked, not in the rows read |
| SEBI's filing list could not be reached (HTTP n) | the lookup itself failed |
| several SEBI filings match this name: send /ipo doc with the right link | ambiguous, so none was fetched |
| SME offer documents are filed with the exchange, not SEBI | the analyst marked it SME |
| the download failed / the link did not return a PDF / no text could be extracted from the PDF / the document check itself failed | found, not readable |
| RHP found after analysis (link); tomorrow's run reads it and checks the facts | fetched after the analyst ran |

Old log rows may carry "no RHP or DRHP could be found". `/ipo why <NAME>` shows
the lookup step by step. If only the
DRHP exists, the card says `figures from the DRHP …; the final RHP may differ`.
Web figures can raise a question; they never overrule the document.

**The affordability gate is absolute.** Python sizes one lot (always at the
upper band, which is what a cut-off bid blocks) against your IPO budget, not a
share of the trading book. Quality never overrides it; an issue that fails is
shown with its analysis kept for learning. In order:

| Verdict             | Meaning                                                                             |
|---------------------|-------------------------------------------------------------------------------------|
| `NOT SIZEABLE`      | One lot costs more than `max_application_inr`                                       |
| `FUND WALLET FIRST` | Fits the budget but not the INR wallet; shows the shortfall and `/deposit`          |
| `BUDGET IN USE`     | Another application already holds the cash; shows which, and when it frees          |
| `SIZEABLE`          | Shows lots that fit, rupees blocked and days blocked; the analyst's verdict follows |

**Why the card says 1 lot.** When retail demand exceeds the shares on offer,
allotment is a lottery for one minimum lot per applicant, so extra lots block
more cash without improving your odds. If retail is undersubscribed, extra lots
can be allotted in full and the card shows how many fit. Expected value is
computed on the recommended lots. With no `/deposit` ever made, the wallet
check is skipped and the card says so.

**Concentration is information, not a gate.** If one lot is above your 25%
single-name cap the card says so and tells you to decide your listing-day exit
first; the verdict does not change. With `budget_mode: "percent"` the old rule
applies instead (lot must be at most `max_position_pct` of portfolio value).

What to read, in order of decisiveness:

1. **Fresh issue vs OFS.** 100% OFS means every rupee goes to selling
   shareholders, not into the business. A majority-OFS issue with no growth
   capex is a liquidity event for promoters.
2. **P/E at the upper band vs named peers.** The single most decisive number
   — and check whether the "peers" are genuinely comparable.
3. **The profit trend.** A profit jump in the year right before filing is a
   common, usually non-persisting pattern.
4. **Red flags.** Auditor qualifications, litigation, pledged promoter
   shares, a recent pre-IPO placement at a much lower price.

**On GMP (grey market premium):** 🌫 marks it as weak sentiment. It is
unofficial, unregulated and routinely manipulated by operators who profit
from driving subscription. It is shown with its source and converted to a
net-of-tax figure so the real number is visible, and the analyst is
explicitly forbidden from letting it justify a verdict on its own.

```bash
python3 scripts/ipo.py check    # what lot size your capital can actually take
```

Verdicts are appended to `data/ipo_log.jsonl` so listing outcomes can later
be checked against what was said at the time.

---

## The weekly review

Sunday 09:00, or any time via `bash scripts/run_weekly.sh`.

**0. Resource line** — `⚙️ Last 5 runs: avg 7m40s, 41 Claude turns, ~2.1M
tokens; per run 0.8 ideas, 6.4 candidates researched, 4.0 holdings covered`.
The last three figures are the ones that must not fall when a run gets
cheaper. From `out/usage.jsonl`; absent until a run has been logged.

**1. Your real money** — portfolio value, P&L, and per-position verdicts for
the coming week.

**2. The scorecard** — the system grading itself:

| Figure            | What it means                                                                                       |
|-------------------|-----------------------------------------------------------------------------------------------------|
| **Hit rate**      | Share of closed calls that reached T1 before the stop.                                              |
| **Average R**     | Mean return in units of risk taken. +0.02 means essentially flat after a lot of activity.           |
| **By segment**    | LOCAL / GLOBAL / COMMODITIES / CRYPTO, judged separately.                                           |
| **By epoch**      | Current ruleset vs rolling 28 days vs all-time.                                                     |
| **vs benchmarks** | NIFTY 50, S&P 500, BTC over the same window. Beating the index is the only comparison that matters. |

**Ruleset epochs** exist so a rule change can be measured honestly. When
rules change materially the epoch is bumped and reported separately, while
all-time history is preserved. The epoch is deliberately *not* bumped for
changes that do not affect which ideas get published — that would reset the
sample and measure nothing.

**Day-one red by regime state** — the share of triggered calls that closed
red on day one, split by the market state each was published into
(BEARISH, NEUTRAL, RECOVERY, BULLISH), with "sample small" under 20. This is
how the 0.25 ATR patient-entry gap used in rising markets is judged.

**Value book** — each filled value tranche against NIFTY 50 since its fill
(3, 6 and 12-month figures are kept once those dates have passed). Judged on
return versus the index, never on a hit rate. The NIFTY level is stored at
the moment each tranche fills. In the two weeks after the fair-value method
was corrected (2026-12-11), a name already in the book that no longer passes
gets a line here: `Fair-value method corrected on 2026-12-11: LUPIN.NS no
longer meets the value test (was +109%, now no fair value). Review before
adding tranches.` Its tranches stay tracked; nothing is deleted.

**Health and the value book** — under the health verdict:
`💎 Value book: 5 name(s), 5 tranche(s) filled, average +2.1% since fill vs
NIFTY +0.8%`. The swing verdict ("too early to judge") no longer reads as if
nothing was bought.

**US closed calls by section** — after the per-market block: each section's
closed US calls, share won and average return. Once 20 US trade calls have
closed with a negative average, a line recommends restricting the US to
invest and value (`us.sections_allowed: [invest, value]`), with the numbers.
The code never changes that list itself.

**Idea funnel, shadow line** — `Shadow, not switched on: a trade could work
for 27 of 29 candidate-days at 21 days, 27 at 40 days`. It measures whether
a longer trade window would open ideas; switching it on is your decision.

**Why the portfolio is where it is** — from `attribution.py diagnose`: how
much of your P&L came from the market and how much from the picks, the biggest
drag, and system picks against your own over the same windows.

**3. Attribution** — the uncomfortable block, from `attribution.py`:

- **Follow-through** — what share of your real money sits in names the system
  recommended. If that is low, the scorecard and your P&L are measuring
  different things and cannot be compared.
- **Attribution** — P&L split between system calls and your own picks.
- **Entry timing** — maximum adverse excursion per call, and the share that
  closed red on day one. Around 50% is chance; **69.3% currently** means
  entries are genuinely early rather than merely feeling that way.

**4. The deep dive** — one holding per week, rotated by rupee value and
staleness:

```
🔬 Deep dive: HDFCBANK.NS — durability durable 78/100
Past: … did management do what they said three years ago?
Present: … where does earnings power actually come from today?
Future: … order book, capex, dated guidance, competitive threats
🎯 Must go right: …
🚪 Sell if: <a condition you can check in 3 months without re-reading this>
✅ Verdict: HOLD (confidence MEDIUM)
```

A deep dive that always ends in HOLD is one that is not being done.

**5. The week ahead** — first the 🌍 WORLD block (the week's 1-3 world
developments, same shape as the daily one), then **🗓 Central banks and
data**: FOMC, ECB, BoJ, RBI, US CPI and jobs dates for the next ten days,
shown by Python straight from `calendar/global_events.yaml`, with a warning
when that file needs its yearly update. Then the analyst's calendar by
segment, with events that hit *your* holdings marked 💼, plus key technical
levels.

**6. Lessons** — `data/lessons.md` is rewritten each Sunday: at most 10
active lessons, each with an evidence count and date, merged when reinforced
and **deleted when contradicted or stale beyond 8 weeks**. Superstition is
not allowed to accumulate.

---

### Shadow checks in the weekly review

A **SHADOW CHECKS** block compares closed calls whose chart checks would have
blocked them against the rest (hit rate and average return), says how many
more closed calls it needs (20 in each group), and lists days when the shadow
breadth regime disagreed with the live regime together with NIFTY's next 10
sessions. Nothing in it is a gate.

## System health warnings

```
🔧 SYSTEM HEALTH — needs your attention
• .env is tracked by git — your bot token is in the repo history. Run
  git rm --cached .env, commit, then rotate the token in @BotFather.
Today's numbers are unaffected — these are setup issues.
```

Advisory self-test failures. They never block a report, because withholding
the briefing to report a side issue is a worse failure than the side issue.
But a warning that only lands in a log file is a warning nobody reads, so
they travel to your phone with the actual fix.

The same block carries the self-update's warnings and the backup check
(India, US and weekly reports; the backup line is in the daily report only):

```
🔄 Updated to 1a2b3c4 "Fix the fee cap"
🔧 SYSTEM HEALTH — needs your attention
• Your holdings are not backed up: set STATE_PASSPHRASE in .env and run:
  echo writer > data/device_role
• ⚠️ New code failed its self-tests — running the previous version 9f8e7d6.
  Failing tests: plan_fee_lines_sum_to_total
• Self-update skipped: code was edited on this device and is not committed
  (scripts/costs.py). Commit it from the Mac instead; nothing was stashed or
  discarded.
```

- **🔄 Updated to** appears only on a run whose code changed; it names the
  commit pulled from GitHub.
- **Not backed up** stays until both `data/device_role` (writer) and
  `STATE_PASSPHRASE` exist. A `reader` device never shows it.
- **New code failed its self-tests** also arrives at once as its own
  message. The line repeats on each report (`New code … failed its
  self-tests; still running …`) until a fixed push arrives. See
  [Operations → Self-update](operations.md#self-update).

Critical failures behave in the opposite way: nothing is published at all,
because the arithmetic is wrong and a plausible report would be worse than
silence.

Other honest-signal lines worth knowing:

```
⚠️ News feeds returned nothing today — sentiment relied on web search only.
   Treat conviction with extra caution.
🌍 GLOBAL WINDOW OPEN — MON100.NS at +1.2% to NAV
📚 Book status: 11 open vs cap 10 — pruning phase: exits first, no new slots.
```

---

[← Back to README](../README.md) · [Portfolio, wallet and tax →](portfolio-and-tax.md)
