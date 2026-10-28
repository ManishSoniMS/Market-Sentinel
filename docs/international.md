[← Back to README](../README.md)

# International investing

Three separate problems, often confused with each other: **which route** to
own global equity, **what it costs**, and **what you must disclose**.

- [Which route, at your size](#which-route-at-your-size)
- [The premium trap](#the-premium-trap)
- [Tax on global exposure](#tax-on-global-exposure)
- [LRS and TCS](#lrs-and-tcs)
- [Schedule FA compliance](#schedule-fa-compliance)

---

## Which route, at your size

```bash
python3 scripts/intl.py routes 50000   # all-in cost of every route
python3 scripts/intl.py premium        # live ETF premium vs NAV
```

`scripts/intl.py` answers one question properly: what is the cheapest and
safest way for **you**, at **your** capital, to own global equity. It runs in
both the daily and weekly jobs and writes `out/intl.json`.

**The answer changes with the amount**, because some routes carry flat costs:

| Amount    | Fund of funds | India-listed ETF | Direct US (LRS) |
|-----------|---------------|------------------|-----------------|
| ₹3,900    | 1.0%          | 18.7%            | 26.4%           |
| ₹50,000   | 1.0%          | 18.7%            | 2.8%            |
| ₹5,00,000 | 1.0%          | 18.6%            | 1.0%            |

A ₹1,000 wire fee is 26% of ₹3,900 and 0.2% of ₹5,00,000. GIFT City funds
need about ₹4.3 lakh (USD 5,000) minimum, so below that they are not an
option at all.

The crossover matters: the module reports which year direct US ownership
overtakes the fund-of-funds route once the annual expense ratio compounds.
For meaningful amounts held for years, direct beats the FoF from roughly year
two — which is why an INDmoney LRS account is worth having even though its
first-year cost looks worse.

**Note the middle column never improves.** That is the next section.

---

## The premium trap

This is the single most important thing in this document, and it is the
reason the system will refuse to recommend certain ETFs.

SEBI caps the mutual fund industry at **$7bn** of overseas investment, and
**$1bn** specifically for overseas ETFs. Both have been full since 2022, so
fund houses **cannot create new units** to meet demand.

India-listed global ETFs therefore trade **above the value of what they
actually hold** — commonly 15–20%, and one was reported at **235%** in
September 2026.

That premium is a **potential loss, not a fee.** Buy at +18% and you lose
about 15% when it normalises, even if the Nasdaq rises in the meantime. You
are paying ₹118 for ₹100 of assets, and nothing structural guarantees the gap
closes in your favour.

So the module:

- fetches official NAVs from **AMFI's daily file**
- compares them against live market prices
- **enforces the cap in code** (`intl_etf_premium_verdict` in `costs.py`,
  v3.9): an idea on a watchlist ETF is dropped when its premium is above
  `max_acceptable_premium_pct` **or cannot be measured**. Unknown fails
  closed (`intl.block_unknown_premium: true`), so an unmatched NAV can never
  again let a 15-60% premium through. The funnel names it as
  `ETF premium unverified or above cap`. Each row in `out/intl.json` carries
  `nav_source`: `amfi`, `fetch_failed` or `name_unmatched`.
- flags a **buy window** in the daily report when a premium does normalise:

```
🌍 GLOBAL WINDOW OPEN — MON100.NS at +1.2% to NAV
```

When the window is shut, the honest answer is to use the fund-of-funds route
or direct US, not to pay the premium.

---

## Tax on global exposure

Verified October 2026. **Recheck after each Budget.**

|                        | International fund (FoF) | Direct foreign shares          |
|------------------------|--------------------------|--------------------------------|
| Long-term after        | 24 months                | 24 months                      |
| Long-term rate         | 12.5%                    | 12.5% (Sec 112)                |
| Short-term rate        | Your slab                | Your slab                      |
| ₹1.25L allowance       | No                       | No                             |
| Schedule FA disclosure | **Not required**         | **Required every year**        |
| US estate tax exposure | No                       | **Above $60,000 of US assets** |

Two things to take from this table.

**24 months, not 12.** A nine-month US holding is short-term and taxed at
your slab, not 12.5%. The system gets this right per asset class — it was
wrong before v3.6 and understated the bill by roughly eighteen points of the
gain.

**The domestic fund route carries no FA obligation and no US estate-tax
exposure.** For small amounts that administrative simplicity is worth real
money, even at a slightly higher expense ratio.

All rates live in `config.yaml` under `intl.rates`.

---

## LRS and TCS

The Liberalised Remittance Scheme allows **$250,000 per financial year** per
person for permitted purposes, including overseas investment.

**TCS** (tax collected at source) is a flat **2% above ₹10 lakh** of
remittance in a financial year. It is **creditable against your income tax**,
not an extra cost — you get it back when you file. It is a cash-flow cost,
not a real one, and the system treats it that way rather than inflating the
route comparison.

Record each funding so headroom and the TCS threshold stay accurate:

```bash
python3 scripts/compliance.py remit 50000 560 "INDmoney funding"
#                                   ↑INR   ↑USD  ↑note
```

`out/intl.json` carries the live headroom, and the report mentions it only
when it is close to binding.

---

## Schedule FA compliance

`scripts/compliance.py` exists because holding **any** foreign share creates
an annual ITR obligation that is easy to get wrong in three specific ways.

```bash
python3 scripts/compliance.py status       # obligations, peak values, LRS headroom
python3 scripts/compliance.py report 2026  # Schedule FA figures for one year
```

### 1. It runs on the calendar year

Schedule FA covers **1 January to 31 December**, while the rest of your
return runs on the financial year (1 April to 31 March). Mixing them up
produces wrong figures that look plausible.

### 2. It wants the peak value

Not just the closing value — the **highest** value during that calendar year.

**Peak value cannot be reconstructed afterwards** unless something recorded
it along the way. The daily run takes a snapshot automatically for exactly
this reason:

```
python3 scripts/compliance.py snapshot   # runs inside run_daily.sh
```

This is why the compliance database is encrypted and backed up with the rest
of your state — that history is irreplaceable. If you lose it, you cannot
recompute it from anything.

### 3. Disclosure is mandatory regardless of size

The Finance (No. 2) Act 2024 raised the **penalty** threshold to ₹20 lakh
aggregate, so a small holding is unlikely to attract the ₹10 lakh Black Money
Act penalty.

**That is penalty relief, not a reporting exemption.** The disclosure is
still required.

Schedule FA also requires **ITR-2 or ITR-3**. ITR-1 and ITR-4 cannot carry
it, so a single US share changes which form you file.

### What the system will never do

It will never imply a foreign holding is invisible to tax authorities. That
rule is written into `CLAUDE.md` and applies to every report.

Figures use a market USD/INR rate; **official filing needs the SBI TT buying
rate on each relevant date.** The numbers here are for planning and for
making sure you have the peak value at all — not for copying into the form
unchecked.

> ⚠️ **Not tax advice.** Confirm with a CA, especially the first year you
> file with foreign assets.

---

## Practical summary for a small account

1. **Below about ₹50,000 a year** going abroad: the fund-of-funds route is
   simplest and cheapest, with no FA obligation.
2. **Above that, held for years**: direct US via LRS wins from roughly year
   two, and gives you fractional shares and real price discovery.
3. **India-listed global ETFs**: only when the premium has normalised. The
   report tells you when that window opens.
4. **Record every remittance** with `compliance.py remit` so TCS and headroom
   stay right.
5. **Never skip the FA disclosure** because the amount is small. The penalty
   threshold moved; the reporting requirement did not.

---

[← Back to README](../README.md) · [Operations and troubleshooting →](operations.md)
