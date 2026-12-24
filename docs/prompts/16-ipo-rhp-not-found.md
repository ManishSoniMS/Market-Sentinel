# Task 16 — Fix "no RHP or DRHP could be found" on IPO cards

Prerequisite: `CLAUDE.md` Part B rules. Branch `v10` (HEAD `e7a12e3`,
v3.23). New version: **v3.24**. Main file: `scripts/ipo_doc.py`. Also
touches `scripts/ipo.py`, `scripts/run_daily.sh`, `scripts/send_telegram.py`
and `scripts/analyst_prompt_daily.md`.

Run it as: `read CLAUDE.md, then docs/prompts/16-ipo-rhp-not-found.md, then do the task`.

---

## The symptom

IPO cards often open with the capped-verdict warning "no RHP or DRHP could
be found". The issue then goes out as NEUTRAL with `/ipo doc NAME URL`, even
when SEBI has published the RHP.

## What the planning session found (2026-12-23, by reading the code and SEBI's pages)

There are six causes, roughly in order of impact. **Step 0 must confirm them
on real data before you change anything.**

1. **The issue list comes from NSE's website API, and NSE refuses it.**
    - `run_docs()` only fetches documents for names returned by
      `live_issues()`, plus owner overrides.
    - `live_issues()` calls `www.nseindia.com/api/all-upcoming-issues` and
      `/api/ipo-current-issue` with a browser User-Agent.
    - NSE's API answers scripts without its session cookies with 401/403.
      The project has also put `www.nseindia.com` in `scrape.not_allowed`
      (v3.19), yet `ipo_doc.py` calls it directly and skips `fetch.policy`.
    - When it fails, the stage logs `no live mainboard issue found`, and no
      folder is created.
    - The analyst then finds the IPOs by web search. `load_status()` returns
      `{"status": "not_found"}` for a folder that was never created, so the
      card says "could not be found" when **nothing was looked up**.

2. **Real RHP rows are thrown away by the slug classifier.**
    - `SEBI_LISTING` (`smid=11`) is SEBI's **"Red Herring Documents filed
      with ROC"** listing. Every row on it is an RHP (or an addendum or
      corrigendum).
    - Yet `sebi_listing()` decides the kind from the URL slug and keeps a row
      only if the slug ends `-rhp_<id>.html`.
    - Many RHP slugs have no `rhp` in them. Real example:
      `.../public-issues/dec-2025/ksh-international-limited_98375.html` is
      listed under "Red Herring Documents filed with ROC", but the classifier
      returns `None` and drops it.
    - Older ones look the same (`vrl-logistics-limited_29564.html`,
      `muthoot-finance-limited_19709.html`).
    - Others do carry it: `wakefit-innovations-limited-rhp_98126.html`.

3. **The DRHP fallback cannot work.**
    - DRHPs and UDRHPs live in a different listing, `smid=10`, "Draft Offer
      Documents filed with SEBI", which is never fetched. Example:
      `acevector-limited-udrhp_98252.html`.
    - The category index is `https://www.sebi.gov.in/filings/public-issues.html`:
      `smid=10` draft, `smid=11` RHP, `smid=12` final offer documents,
      `smid=78` other.

4. **Only the first listing page is read.**
    - CHANGELOG-v3.13 already says "SEBI's first listing page only covers
      recent filings".
    - December is a busy IPO month, so an RHP filed a week earlier can fall
      off page 1.

5. **Name matching is brittle.**
    - `match_filings()` requires `slug.startswith(_core_name(name) + "-")`.
    - That fails for dots and initials ("K.P.R. Mill" becomes `k-p-r-mill`,
      the slug is `kpr-mill`), for "&" against "and", and for names the
      analyst writes with "IPO" or a brand instead of the legal name.
    - `find_slug()` uses `match_key` equality, which is a different rule
      again. The two must agree.

6. **Downloads and status.**
    - `download_pdf()` holds a 6–15 MB PDF in memory with one 180 s GET,
      retried from zero. SEBI drops large downloads mid-stream about one time
      in three (CHANGELOG-v3.13). On the phone this ends as `download_failed`.
    - The `%PDF-` check is on byte 0 only.
    - An owner override re-downloads every day, even after `ok`.

What still works:
- The PDF link on a SEBI filing page is a
  `../../../web/?file=https://www.sebi.gov.in/sebi_data/attachdocs/dec-2025/<n>.PDF`
  link (upper-case `.PDF`). `pdf_url_from_page()` handles it already, since
  its regex is case-insensitive. Keep it and add a fixture for it.
- **Searching works.** A web search for
  `sebi.gov.in filings public-issues <name> rhp` returned the right SEBI page
  for every December issue tried.

---

## Step 0 — Measure before fixing (put the results in the changelog)

1. **Count every past reason.** Using `data/ipo_log.jsonl`, count
   `doc_check.doc_status` by value across all rows.
2. **Read the logs.** `grep -h "\[ipo-docs\]" out/run_*.log` (whatever logs
   still exist) and list each line.
3. **Re-run each "not found" issue.** For each issue that ended `not_found`
   in the last 60 days, run the new `diagnose` command (Part A6) and record
   which cause (1–6) applied.
4. **Save real SEBI pages as fixtures** under `tests/fixtures/sebi/`:
    - one `smid=11` listing page
    - one `smid=10` listing page
    - one filing page (trim them to a few rows, and keep the raw markup)
      Also record how many rows a listing page shows, the date range it covers,
      and whether a page-2 request works with a plain GET or form POST. Look at
      the pagination control in the HTML.
5. **Check SEBI's robots.txt and terms.** Fetch
   `https://www.sebi.gov.in/robots.txt` and quote what it says about
   `/sebiweb/` and `/filings/`. Find SEBI's website terms and quote anything
   on automated access. Put both in `docs/sources.md`.
    - If robots.txt disallows the listing or filing paths, **stop and report**.
      Do not get around it.
6. **Test whether SEBI accepts an honest name.** Make **one** request with
   the project's own `scrape.user_agent` and record whether SEBI answers it.
   Do not change `HEADERS` in this task; the owner will decide later.

If Step 0 shows a cause that is not listed, fix it in the same style (named,
tested, never silent) and report it.

---

## Part A — Fixes in `scripts/ipo_doc.py`

### A1. Discovery no longer depends on NSE

Build the issue list from these sources, merged by `same_company()` (A3):

1. **SEBI RHP listing (`smid=11`).** Take every row dated within
   `ipo.rhp_lookback_days` (default 21). An RHP filed with ROC means a
   mainboard issue is days away, so this list is the primary source.
2. Owner overrides from `data/ipo_doc_urls.json`, as today.
3. Names from yesterday's `out/ipo_analysis.json` that are still open, and
   from `data/ipo_doc_urls.json` entries whose `source` is `analyst search`
   (A5).
4. **NSE live issues only through permitted channels.**
    - If `out/nse_mcp_tools.json` lists an IPO or issue tool on NSE's MCP
      server, use it through `nse_mcp.py` for names and open/close dates.
    - Otherwise drop the `www.nseindia.com` calls from `live_issues()`. They
      contradict `scrape.not_allowed`.
    - Do **not** add cookies or a cookie warm-up.

Limits:
- Fetch at most `ipo.max_docs_per_run` new documents (default 6).
- Priority order: names known from sources 2 and 3, then the newest RHP rows.
- An `ok` folder is never fetched again.
- Skip rows whose title marks an InvIT or REIT; log them as skipped.

### A2. Classify by listing, not by slug

- **Rows from `smid=11`.** The kind is `rhp`, unless the slug or title says
  `addendum`, `corrigendum` or `abridged`; those are `addendum`.
- **Rows from `smid=10`.** The kind is `drhp`; a UDRHP also counts as
  `drhp`. Fetch `smid=10` only when a known name has no RHP, at most once
  per run.
- **Titles.** Parse the row's title text (the link text) as well as the
  slug, and match on both.
- **Pagination.** If Step 0 shows a working plain GET or POST for later
  pages, read pages until the oldest row is older than
  `rhp_lookback_days`, capped at `ipo.sebi_listing_pages` (default 4), one
  request at a time with a 2 s gap.
    - If pagination needs JavaScript or SEBI refuses it, keep page 1 and
      record the covered date range for the card (A4).
- Cache each listing once per day in the fetch cache directory.

### A3. One company-matching rule everywhere

Write `same_company(a, b) -> bool` and use it in `match_filings`,
`find_slug`, `_override_for` and the discovery merge.

1. Normalise both names:
    - lowercase
    - "&" → "and"
    - remove dots between single letters ("k.p.r." → "kpr")
    - remove punctuation
    - remove the words limited, ltd, private, pvt, india (only when it is the
      last word), ipo, sme, rhp, drhp, udrhp, addendum, corrigendum, "to the"
    - for a slug, remove the trailing `_<digits>.html`
2. They match when the normalised strings are equal (an **exact** match),
   or when one name's tokens are a leading run of the other's, covering at
   least 2 tokens or 6 characters (a **prefix** match).
3. Test cases:

| Matches | Does not match |
|---|---|
| `KSH International Ltd` ↔ `ksh-international-limited_98375.html` (exact) | `Shree Ram Twistex` ↔ `shree-ram-finance-limited` |
| `K.P.R. Mill` ↔ `kpr-mill-limited` (exact) | `Om Freight` ↔ `om-metallogic-limited` |
| `M & B Engineering` ↔ `m-and-b-engineering-limited-rhp_...` (exact) | `Ace` ↔ `acevector-limited` (not a token run) |
| `Wakefit IPO` ↔ `wakefit-innovations-limited-rhp_98126` (prefix) | |

4. **Ambiguity.**
    - An exact match always wins.
    - A prefix match is accepted only when it is the **only** filing in the
      lookback window that matches. Example: `Tata Capital` with both
      `tata-capital-limited` and `tata-capital-housing-finance-limited`
      listed picks the exact one. With only the second listed, it is
      accepted, and the card shows the matched legal name so the owner can
      see it.
    - Two or more prefix matches and no exact match: mark `ambiguous_match`
      with the candidates, and fetch none.

### A4. Honest statuses

Replace the single `not_found` with reasons a reader can act on:

| Status | Meaning | Card text (`_DOC_REASON`) |
|---|---|---|
| `not_looked_up` | the docs stage never saw this name (no folder) | "the document was not looked up for this name (it was not in SEBI's recent RHP list): send /ipo doc NAME URL" |
| `not_in_listing` | looked up; not in the SEBI rows read | "no RHP in SEBI's RHP filings from DATE to DATE" |
| `listing_unreachable` | SEBI listing failed | "SEBI's filing list could not be reached (HTTP n)" |
| `ambiguous_match` | several filings match | "several SEBI filings match this name: send /ipo doc with the right link" |
| `sme_issue` | analyst marked it SME, or the name only matches NSE/BSE SME | "SME offer documents are filed with the exchange, not SEBI" |
| `download_failed`, `not_a_pdf`, `text_extraction_failed`, `check_failed` | unchanged | unchanged |

- `load_status()` returns `not_looked_up` for a missing folder, never
  `not_found`.
- Keep `not_found` readable in old log rows, mapped to its old text.
- `gate_verdict()` still caps every non-`ok` status. **The fail-closed rule
  does not change.**
- `ipo.py enrich` logs the new status to `data/ipo_log.jsonl`.

### A5. A second chance after the analyst

The analyst often names an issue before its RHP shows up in Python's list.
Two changes close that gap without an extra Claude session.

1. **`analyst_prompt_daily.md`.** For each live IPO with no `ok` document in
   `out/ipo_docs/index.json`, the analyst runs one WebSearch:
   `sebi.gov.in filings public-issues "<company>" rhp`. When a result is a
   `https://www.sebi.gov.in/filings/public-issues/...html` page, the analyst
   puts that URL in a new field `doc_url_hint`. The analyst never guesses a
   URL and never uses a non-SEBI link there.
2. **New stage `ipo_docs_late`.** It runs in `run_daily.sh` after the
   analyst and before `ipo_enrich`, as `python3 scripts/ipo.py docs --late`.
   For each analysed IPO without an `ok` document:
    - re-match its name against today's cached listing;
    - else take `doc_url_hint`, which must match
      `^https://www\.sebi\.gov\.in/filings/public-issues/[a-z]{3}-\d{4}/[a-z0-9-]+_\d+\.html$`.
      Reject anything else and log the rejection.
    - Fetch and extract it.
    - Store the hint in `data/ipo_doc_urls.json` with
      `source: "analyst search"`. Owner entries always win over analyst
      entries.

   The verdict stays capped today, because the analyst did not read the
   document. The card says: "RHP found after analysis (link); tomorrow's run
   reads it and checks the facts". The next morning's docs stage already has
   the folder.

   Caps: at most 3 late fetches, 4 minutes in total. The stage can never
   fail the run (`|| true`, same as `ipo_docs`).

### A6. `diagnose` command

`python3 scripts/ipo_doc.py diagnose "NAME"` prints each step:
- the sources consulted
- the listing rows read (count and date range)
- the `same_company` candidates, with the reason each matched or did not
- the filing page status, the PDF URL
- the download attempts and bytes
- the extraction character count
- the final status

It makes no writes unless `--fetch` is given. Add a Telegram command
`/ipo why NAME`, which replies with the same summary, trimmed, through the
command registry, and update `/help`.

### A7. Downloads

- **Stream to `rhp.pdf.part`** in 1 MB chunks. On a broken connection, if
  the server sent `Accept-Ranges: bytes`, resume with `Range: bytes=<n>-`.
  Otherwise restart. Keep the existing attempts and back-off.
- Record `attempts` and `bytes` in `status.json`.
- Accept `%PDF-` anywhere in the first 1024 bytes.
- Check `Content-Length` when sent, so a truncated file never becomes
  `ok`.
- Do not re-download an override whose resolved URL equals the URL of a
  previous `ok`.

### A8. Small consistency fixes

- `ipo.py calendar` calls `api.bseindia.com`, which is in
  `scrape.not_allowed`. Route it through `fetch.policy`. It will be refused
  and say so in one log line, so remove the useless request.
- Every `sebi.gov.in` request is logged with its status code and time to
  `out/ipo_docs/fetch_log.jsonl` (trimmed to 500 lines).

---

## Config (document in `docs/reference.md`)

```yaml
ipo:
  rhp_lookback_days: 21
  max_docs_per_run: 6
  sebi_listing_pages: 4
  late_fetch_max: 3
  late_fetch_seconds: 240
```

## Epoch

IPO verdicts are not in the `calls` table, and the fail-closed gate does not
change. Do not bump `ruleset_version`.

## Tests (critical tier, fixtures only, no network)

1. `rhp_listing_row_without_rhp_in_slug_is_an_rhp` (the KSH slug)
2. `addendum_and_corrigendum_rows_are_addenda`
3. `udrhp_from_draft_listing_is_drhp_and_only_used_without_rhp`
4. `listing_title_text_is_parsed_and_matched`
5. `same_company_table` (every row of the A3 table, both directions)
6. `ambiguous_match_fetches_nothing`
7. `find_slug_and_match_filings_use_the_same_rule`
8. `missing_folder_is_not_looked_up_not_not_found`
9. `old_not_found_log_rows_still_render`
10. `discovery_works_with_nse_unreachable` (fake session: NSE 403, SEBI ok, so the RHP is fetched)
11. `no_request_to_nseindia_com_or_bse_api` (a fake session records hosts)
12. `doc_url_hint_must_be_a_sebi_filing_page` (rejects other hosts, paths and `javascript:`)
13. `late_stage_fetches_hint_and_card_says_found_after_analysis`
14. `owner_override_beats_analyst_hint`
15. `ok_override_is_not_redownloaded`
16. `download_resumes_with_range_and_rejects_truncated`
17. `pdf_magic_within_first_kb_is_accepted`
18. `pdf_link_with_uppercase_PDF_is_found` (the real filing-page fixture)
19. `lookback_and_max_docs_cap_respected_with_priority`
20. `every_non_ok_status_still_caps_apply` (loop over the new statuses)

## Do not do these

- Do not add NSE cookies, cookie warm-ups, or new browser-impersonation
  tricks. Do not call `www.nseindia.com` or `api.bseindia.com`.
- Do not loosen the verdict gate. A document that the analyst did not read
  still cannot support APPLY.
- Do not let an analyst-supplied URL reach any host other than
  `www.sebi.gov.in` filing pages.
- Do not use third-party IPO sites (Chittorgarh, IPO Central and others) as
  document sources.
- Do not keep PDFs past `delete_after`, and do not commit any PDF, `out/`
  or `data/` file. Trimmed HTML fixtures are fine.
- Do not change `HEADERS` (see Step 0.6).

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/ipo_doc.py diagnose "<a current mainboard IPO>"
python3 scripts/ipo.py docs
cat out/ipo_docs/index.json
bash scripts/run_daily.sh --force      # check the IPO cards and the late stage
python3 scripts/docs_check.py
```

Report:
- the Step 0 counts and the cause behind each past failure
- the listing coverage (rows, dates, whether pagination works)
- the robots.txt and terms quotes, and whether SEBI answers the honest
  User-Agent
- each current IPO with its new status
- the download time on the Mac
- a plain list of anything you could not verify, such as phone timing

## Deliver

- Full implementation (no TODOs), tests and their output, and
  `CHANGELOG-v3.24.md`.
- Docs per the `CLAUDE.md` impact map:
    - `docs/reference.md`: config keys, `diagnose` CLI, `/ipo why`, the
      `ipo_docs_late` stage
    - `docs/run-india.md` and the `docs/how-it-works.md` diagram: the new stage
    - `docs/reports.md`: the new card reasons
    - `docs/portfolio-and-tax.md`: `/ipo why`, `/ipo doc`
    - `docs/sources.md`: SEBI robots.txt and terms
- Commit message: plain and specific, with no Co-Authored-By or any Claude
  attribution.