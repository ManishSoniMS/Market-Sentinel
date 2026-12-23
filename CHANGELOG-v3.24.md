# v3.24 — IPO offer documents are looked up on SEBI

No `ruleset_version` change: IPO verdicts are not in `calls`, and the
fail-closed gate is unchanged.

## Why cards said "no RHP or DRHP could be found" (measured 2026-12-23)

- `data/ipo_log.jsonl`, 39 rows: 17 `not_found`, 1 `ok`, 21 older rows with no
  document check.
- Every logged run from 3 Nov to 23 Dec printed `no live mainboard issue found`
  (only 2 Nov found one). No folder was created, and a missing folder was
  reported as "not found". No HTTP error was logged: NSE's API answered, but no
  issue came out of it.
- The 17 `not_found` rows, matched against SEBI's lists with the new rule:

| Result | Issues | Cause in the task's numbering |
|---|---|---|
| RHP is in SEBI's list | Mahanadi Coalfields, Crystal Crop, Matangi Rubber, Swara Baby, Monomark, Encube, TMC Transformers, Integris, Sagar Defence, Supreet, Krishna Buildspace, Anjali Labtech | 1 (never looked up) |
| RHP is in SEBI's list | Oravel Stays (OYO / PRISM) | 1, and 5 (the old match also failed on the bracket) |
| Still no match | M.K. Sons, InCred Holdings, Lalbaba Engineering, PRISM (parent alias) | not established |

- None of the 17 is explained by causes 2, 3, 4 or 6. 2 to 5 are faults in the
  code and are fixed; no download failure appears in the logs.

## Changed
- Issues come from SEBI's RHP list, stored links and yesterday's analysis. No
  request to `www.nseindia.com` or `api.bseindia.com`.
- The listing decides the document type, not the URL slug. The draft list is
  read for a known name with no RHP.
- Listing pages are read back `ipo.rhp_lookback_days`.
- One company-matching rule; a match on several filings fetches nothing.
- Statuses say what happened (see `docs/reports.md`).
- New `ipo_docs_late` stage and `doc_url_hint` from the analyst.
- `ipo_doc.py diagnose`, `/ipo why NAME`.
- Downloads stream to disk, resume, and check the length. SEBI requests are
  logged to `out/ipo_docs/fetch_log.jsonl`.

## Found while doing it
- Ordinary RHP rows say "Abridged Prospectus" in a second link, so only the
  row's own link text decides "addendum".
- A corrigendum can link straight to a PDF; the old parser skipped those rows.
- `run_daily.sh` deleted `ipo_analysis.json` before the docs stage; it now keeps
  a copy as `ipo_analysis_prev.json`.
- SEBI truncates some names ("Sagar Defence Engineering Limite").

## Measured on the Mac
SEBI list: 24 issue rows on page 1, 2026-11-29 to 2026-12-23; page 2 works by
form POST and reaches 2026-09-23. Six documents (436 to 1224 pages) took 3 min
54 s: 13 to 48 s download and 8 to 21 s extraction each.

## Full run
`run_daily.sh --force` on the Mac, 2026-12-23: exit 0, Telegram report sent.
All three open issues were read from their RHPs (Supreet 34/34 facts verified,
Krishna Buildspace 30/30, Sagar Defence 35/35). Every analysed issue had a
document, so the late stage had nothing to fetch on real data; it is covered
by tests during that run (checked separately below). The log ends with a `STATE_PASSPHRASE missing` traceback from
the state dump, as the 12:22 run that day also did.

Checked afterwards against real SEBI, writing to a scratch folder:
- A download cut at about 3 MB resumed with `Range` (HTTP 206) and matched the
  stored PDF byte for byte.
- The late stage fetched a deferred issue (Svatantra Microfin, 622 pages).

## Known limits
- Six new documents a day: with a busy list, later names wait. A document that
  keeps failing is retried daily and uses one of the six.
- The RHP list includes issues already closed; they are fetched too.
- An `ok` DRHP folder is not replaced by a later RHP until it is deleted.
- An owner link stays a known name until removed from `data/ipo_doc_urls.json`.
- `pypdf` missing shows as `text_extraction_failed`.
- The 4-minute late cap stops new downloads; extraction can run past it.

## Not verified
- Timing, disk use and `pypdf` on the phone.
- A drop by SEBI's server itself (the cut above was forced on this side).
