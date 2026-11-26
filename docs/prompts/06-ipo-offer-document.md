# Task 06 — IPOs judged from the offer document, not from the internet

Prerequisite: the rules in `CLAUDE.md` Part B (after task 05) or
`docs/prompts/00-context.md`. Builds on the IPO work in task 03; if task 03
has not been done, do this anyway and leave the budget logic as it is.

---

## The problem

IPO verdicts today come from figures the analyst finds by web search:
broker notes, IPO blogs, GMP sites. These disagree with each other often
(the HD Fire Protect card said "sources disagree on P/E (31x–50x)" and
"individual multiples unverified"). A verdict built on unverified secondary
numbers is a guess with a confident tone.

The owner wants every IPO judged from the **company's own offer document**,
with every fact matched against it before a conclusion is reached, and the
Telegram card showing all the facts needed to decide.

## Which document

- **DRHP** (Draft Red Herring Prospectus): filed with SEBI months before the
  issue. Financials can be a year old; issue size and structure can change.
- **RHP** (Red Herring Prospectus): the final version, filed just before the
  issue opens, with updated financials and the real issue structure. For a
  live IPO it always exists.
- **Addenda/corrigenda** may update either.

Rule: **use the RHP**; fall back to the DRHP only if no RHP can be found;
read any addendum that is listed. The card must say which document was used,
its date, and where it was found. If only the DRHP was read, say "figures
from the DRHP dated …; the final RHP may differ".

## Design — who does what

Same split as the rest of the project: Python fetches, extracts, checks and
computes; the analyst reads and judges.

### Step 1 — Python fetches the document (`scripts/ipo.py docs`)

For each mainboard issue that is live or opens within 3 days:

1. Find the RHP PDF. In this order:
    - a URL already recorded in `data/ipo_doc_urls.json` (from an earlier day,
      or supplied by the owner, below);
    - the SEBI public-issue filings listing, then the NSE and BSE issue pages
      for that company. Implement whichever of these actually works from this
      machine, test it against a real live issue, and **report which source
      worked**. They block plain clients; use a browser `User-Agent`, as the
      RSS feeds needed.
2. Download to `out/ipo_docs/<slug>/rhp.pdf`. These are 5–20 MB; keep only
   live issues and delete folders 7 days after listing.
3. Extract text **per page** with `pypdf` (new dependency: pure Python, works
   on Termux/proot; add it to `requirements.txt` and say why in the
   changelog). Save `pages.json` as `{page_number: text}`.
4. Locate the sections that matter by their standard headings, and save the
   page ranges to `sections.json`:
    - Summary of the Offer / The Offer (fresh issue vs offer for sale)
    - Objects of the Offer (use of proceeds, with ₹ amounts)
    - Basis for Offer Price (EPS, RoNW, NAV, **the official peer table**)
    - Summary of Restated Financial Information / Restated Financial
      Statements (3 years plus the latest stub period)
    - Capital Structure (shares issued in the last year and their prices;
      promoter holding before and after)
    - Risk Factors (the first part)
    - Outstanding Litigation and Material Developments
    - Related Party Transactions; contingent liabilities
5. Owner override: a Telegram command `/ipo doc <NAME> <URL>` stores a URL in
   `data/ipo_doc_urls.json` for the next run. Add it to the command registry
   from task 04 if that exists.

If the document cannot be obtained, record why
(`not_found`, `download_failed`, `not_a_pdf`, `text_extraction_failed`) and
carry on. Never block the daily run on it.

### Step 2 — the analyst reads and extracts, with page numbers

In `scripts/analyst_prompt_daily.md`, rewrite the IPO task so that, **when
`out/ipo_docs/<slug>/sections.json` exists**, the analyst:

- reads the listed pages from `pages.json` (Read tool), not web summaries;
- writes every fact into `out/ipo_analysis.json` as
  `{"value": ..., "unit": "...", "page": N, "quote": "exact text"}`, where
  `quote` is the exact characters copied from that page;
- records the **unit stated in the document**. RHPs commonly report in
  ₹ million, sometimes ₹ lakh, sometimes ₹ crore. Never convert; Python does;
- **then** searches the web for the same facts and records each web value
  with its source, for comparison only;
- forms its verdict from the document values. Web figures may raise a
  question; they may not overrule the document.

Facts to extract (the card shows all of them):

| Group                     | Facts                                                                                                                                                       |
|---------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Issue                     | price band, lot size, total issue size, fresh issue amount, OFS amount, who is selling in the OFS, open/close/allotment/listing dates, retail/QIB/NII split |
| Use of money              | each object of the issue with its ₹ amount; "general corporate purposes" amount                                                                             |
| Financials (3 yrs + stub) | revenue from operations, EBITDA, PAT, net worth, total borrowings, cash flow from operations                                                                |
| Per share                 | EPS (basic, latest full year), RoNW, NAV per share                                                                                                          |
| Valuation                 | the **official peer table** from Basis for Offer Price: each peer's name, EPS, P/E, RoNW                                                                    |
| Ownership                 | promoter holding pre and post issue, pledged shares, **shares issued in the last 12 months and the price paid**                                             |
| Risks                     | the 3 most material risk factors, in one line each                                                                                                          |
| Legal                     | count and total ₹ of outstanding litigation against the company and promoters; contingent liabilities                                                       |
| Live data (web)           | anchor investors, subscription by category, GMP with its source                                                                                             |

### Step 3 — Python checks and computes (`scripts/ipo.py enrich`)

After the analyst writes its file:

1. **Quote check.** For every document fact, confirm the `quote` really
   appears on the cited page (normalise spaces, commas and line breaks
   before comparing), and that the number in `value` appears in the quote.
   A fact that fails is marked `unverified` and shown as such.
2. **Units.** Convert every money figure to ₹ crore from the stated unit.
   An unknown or missing unit → `unverified`.
3. **Internal consistency**, each shown as pass/fail:
    - fresh issue + OFS = total issue size (within 1%);
    - PAT margin = PAT / revenue, reported per year;
    - lot cost = lot size × upper band;
    - P/E at upper band = upper band ÷ the document's latest full-year EPS.
      **Python computes this; the analyst never does.**
4. **Document vs web.** For each fact with both values, compare within a
   tolerance (5% for money, exact for lot size and band) and mark
   `match`, `differs` (show both), or `web only`.
5. **Pre-IPO price check.** If shares were issued in the last 12 months at a
   price well below the upper band, compute the markup %. A large markup to
   IPO buyers is a red flag the card must state.
6. **Verdict gate (fail closed).** An `APPLY` verdict is allowed only when:
   the RHP (or DRHP) was read, and these facts are `verified`: the
   fresh/OFS split, latest PAT and revenue, EPS, and the peer table. If any
   is missing or unverified, downgrade to `NEUTRAL` with the reason
   `"cannot apply: <fact> not verified against the offer document"`. Record
   the original and the gated verdict, so the log shows what was overruled.
7. Append the full fact sheet, the checks, and both verdicts to
   `data/ipo_log.jsonl`, so listing outcomes can later be compared with what
   was known at the time.

### Step 4 — the Telegram card

Two messages per live IPO (use the existing chunker):

**Message 1 — the decision summary**, readable in 30 seconds:

```
🏛 <Company> — <VERDICT> (<budget verdict from task 03>)
📄 Checked against RHP dated <date> · 21/24 facts verified · 2 differ from web
├ Band ₹258–271 · lot 55 = ₹14,905 · closes <date> · lists <date>
├ Issue ₹712 Cr: fresh ₹0 / OFS ₹712 (100% to selling shareholders)
├ P/E at upper band 40.7 (EPS ₹6.66, RHP p.112) vs peers 31–63
├ PAT ₹87.9 → 109.7 → 116.8 Cr · margin 22% → 23% → 21%
├ Pre-IPO: shares issued at ₹180 in Mar 2026 → 51% markup to you
├ 🚩 <top red flag> · <second>
└ Would change if: <one fact>
```

**Message 2 — the fact sheet**: every fact in the table above, each with
`✅ verified (p.N)`, `⚠️ unverified`, or `🌐 web only`, then the consistency
checks, then every document-vs-web difference showing both values, then GMP
last with its usual warning (unofficial, often manipulated, never a target).

If no document was obtained, message 1 starts with
`⚠️ Offer document not read (<reason>) — verdict capped at NEUTRAL. Send
/ipo doc <NAME> <URL> to supply it.`

## Tests

Use small fixture files only: a fake `pages.json` and `ipo_analysis.json` in
a temp directory. **Do not put a real RHP PDF in the repo.** Critical tier
(code and config only):

1. `ipo_quote_check_catches_a_number_not_on_the_page` — value 116.8 cited to
   a page that says 119.2 → `unverified`.
2. `ipo_quote_check_ignores_formatting` — "1,16,80" vs "116.80" style
   differences and line breaks inside the quote still match when the text is
   the same.
3. `ipo_units_convert_million_lakh_crore` — ₹1,168 million = ₹116.8 crore;
   ₹11,680 lakh = ₹116.8 crore; unknown unit → `unverified`.
4. `ipo_pe_is_computed_by_python` — band 271, EPS 6.66 → 40.69; the
   analyst's own P/E field, if present, is ignored.
5. `ipo_fresh_plus_ofs_must_equal_issue_size`.
6. `ipo_pre_ipo_markup_is_flagged` — shares issued at ₹180, band top ₹271 →
   markup 50.6%, flag present.
7. `ipo_apply_is_downgraded_without_the_document` — no RHP → `APPLY`
   becomes `NEUTRAL`, original verdict kept in the log.
8. `ipo_apply_is_downgraded_when_key_fact_unverified` — PAT unverified →
   `NEUTRAL` with the named reason.
9. `ipo_web_vs_document_difference_is_reported_with_both_values`.
10. `ipo_card_states_which_document_and_date`, and says "DRHP … final RHP may
    differ" when only the DRHP was used.
11. `ipo_doc_failure_never_blocks_the_daily_run` — every failure reason
    produces a capped card, not an exception.
12. `ipo_section_finder_locates_standard_headings` — on a fixture
    `pages.json`, the finder returns the right page for "Basis for Offer
    Price" and "Objects of the Offer", case- and spacing-insensitive.

## Do not do these

- Do not let web figures overrule document figures in the verdict.
- Do not let the analyst compute P/E, margins, markups or unit conversions.
- Do not change how GMP is used.
- Do not bump `ruleset_version` (IPO verdicts are not in the calls table).
- Do not enable SME issues.
- Do not keep PDFs after the 7-day post-listing window, and never commit
  them.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/ipo.py docs         # on a real live issue if one exists
bash scripts/run_daily.sh --force
```

Report: which source found the RHP, how long download and extraction took
**on the phone** if you can test there (PDF parsing on an old phone may be
slow — measure it), how many facts were verified for the live issue, and
every document-vs-web difference found. If no mainboard IPO is live, test
against the most recent one whose RHP is still available and say so.

## Deliver

Full implementation, tests and output, changelog (note the new `pypdf`
dependency), and doc updates per the `CLAUDE.md` impact map —
`docs/reports.md` (IPO card), `docs/reference.md` (commands, files, config),
`docs/how-it-works.md` (division of labour), `docs/run-india.md` (new step).
