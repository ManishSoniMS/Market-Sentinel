# v3.13 — IPOs judged from the offer document

**Problem fixed:** IPO verdicts rested on figures found by web search, and
those disagree (a card read "sources disagree on P/E (31x-50x)"). A verdict
built on unverified secondary numbers is a guess with a confident tone.

## Changed
- `scripts/ipo_doc.py` (new). `ipo.py docs` finds each live mainboard issue
  (NSE upcoming/current-issue feed), looks up its RHP in the SEBI public-issue
  filings (DRHP only if no RHP; addenda downloaded too), downloads the PDF to
  `out/ipo_docs/<slug>/rhp.pdf`, extracts text per page with `pypdf`
  (`pages.json`, plus `pages/<N>.txt` because the analyst's Read tool cannot
  open one 2 MB line), and records the start of each standard section in
  `sections.json`. Failure reasons: `not_found`, `download_failed`,
  `not_a_pdf`, `text_extraction_failed`. A flaky SEBI connection is retried
  (it dropped 6-10 MB downloads mid-stream about one attempt in three).
  Folders are deleted 7 days after listing.
- `ipo.py enrich` first checks every analyst fact: the cited page must
  contain the quote (spaces, commas, case, line breaks ignored) and the
  value must be a number in the quote, else `unverified`. Money converts to
  Rs crore from the stated unit (million, lakh, crore, rupees); a missing or
  unknown unit is `unverified`. Python computes P/E at the upper band (the
  analyst's own P/E is ignored), PAT margin, lot cost, the fresh + OFS =
  issue-size check (1%), pre-IPO markup (flag at `pre_ipo_markup_flag_pct`),
  and document-vs-web differences (5% money, exact for band and lot).
  The document's band and lot override web figures before affordability.
- **Verdict gate, fail closed.** `APPLY` needs the document read and the
  fresh/OFS split, latest revenue and PAT, EPS and the peer table verified;
  otherwise `NEUTRAL` with `cannot apply: <fact> not verified against the
  offer document`. `data/ipo_log.jsonl` now stores the analyst's verdict, the
  gated one, the full fact sheet and every check.
- Telegram: two cards per issue after the main report
  (`fmt_ipo_card1/2` in `send_telegram.py`): decision summary, then the fact
  sheet. No document: card opens with the capped-verdict warning and
  `/ipo doc <NAME> <URL>`. The IPO WATCH block shrinks to one line per carded
  issue. Card delivery failure never fails the report that already landed.
- `/ipo doc NAME URL` stores an owner-supplied link in
  `data/ipo_doc_urls.json` (RHP PDF or the SEBI page framing it).
- `analyst_prompt_daily.md`: document first, page + exact quote + stated unit
  per fact, no conversions or sums, web values only for comparison.
- `run_daily.sh`: `ipo.py docs` runs before the analyst; a failure only warns.
- Config: `ipo.pre_ipo_markup_flag_pct: 25`.
- **New dependency: `pypdf`** (pure Python, no compiled parts, installs on
  Termux/proot). Imported lazily, so a missing package degrades to
  `text_extraction_failed` and a capped card, never a crash.
- Docs: `reference.md`, `reports.md`, `how-it-works.md`, `run-india.md`,
  `portfolio-and-tax.md`, `operations.md`.
- Tests: 15 critical, all on fixtures (no PDF in the repo, no network).

## Deliberately not changed
- `ruleset_version` (IPO verdicts are not in the calls table).
- How GMP is used. SME issues stay off.
- Name matching is deliberately loose (`Ltd`/`Limited`, `&`/`and`, dots):
  the analyst's spelling differed from NSE's on the first real data.

## Not verified
- No full `bash scripts/run_daily.sh --force` (it sends Telegram, runs the
  10-minute screen and spends Pro quota). Pieces were run for real: `ipo.py
  docs` on live issues, `check_ipo` and both cards on a real RHP's text,
  `ipo.py enrich` on a temp copy.
- The analyst has not yet written a `doc` block itself; the prompt change is
  untested against a live Claude run.
- Extraction timing on the phone (measured on a laptop only).
- SEBI's first listing page only covers recent filings; an older issue
  (M. K. Sons today) is `not_found` until `/ipo doc` supplies it. Its search
  endpoint refuses scripts.
