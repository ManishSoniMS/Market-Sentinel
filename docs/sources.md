# Data sources and their terms

What each outside source allows, quoted from the source itself, so a later
session can see why a domain is on or off `scrape.allowed_domains`. Terms
change: re-read before relying on a quote. This is the owner's reading of
public terms, not legal advice.

## NSE's MCP servers: allowed (`mcp.nseindia.in`)

Page: <https://www.nseindia.in/nse-mcp> (checked 2026-12-21). Endpoints:
`https://mcp.nseindia.in/bhavcopy/cm/mcp` and
`https://mcp.nseindia.in/cmmkt/mcp`. No key or registration.

Quoted from the page:

- Purpose: "The MCP facilitates access to the Data by third party
  applications and artificial intelligence (“AI”) systems."
- Use: "... to access information and data (“Data”) already available on the
  website of NSEIL, for informational purpose only and not using it for any
  commercial purposes."
- Scope: "NSE provides this data for information and learning. It is not
  meant for real-time trading, investment advice or commercial products."
- AI: "Access to Data through the MCP shall not be construed as granting any
  license, right or permission to commercially exploit, train or fine-tune any
  AI systems, models, algorithms ..."
- Governing terms: "Access to and use of the MCP and Data shall be subject to
  applicable law and NSEIL’s applicable Terms of Use ... Disclaimer ... and
  Privacy Policy".
- Data: end-of-day history; "Intraday data is near real time delayed by 1-3
  minutes. There is no tick-by-tick or order book data."

How Market Sentinel stays inside that: one owner, personal research, end-of-day
numbers read once or twice a day (at most `nse_mcp.max_calls_per_run`, one
request at a time, `gap_s: 1`), cached for the day, nothing resold or
republished, and no model is trained on the data. The headless analyst gets
no MCP tools; Python calls the servers.

**Not verified:** the full NSE Terms of Use page could not be fetched in the
session that built this (the site timed out). The MCP page's own clauses
above were read. Read the Terms of Use before widening use.

robots.txt: `https://mcp.nseindia.in/robots.txt` answers `302` to the MCP
HTML page, not a robots file, so there are no rules for the MCP paths.

Still blocked (`scrape.not_allowed`), unchanged: `www.nseindia.com`,
`www.nseindia.in`, `nsearchives.nseindia.com` (their terms prohibit
automated collection from the website).

What the servers do **not** have (checked 2026-12-21, 43 tools across both):
no FII/DII flows, no delivery quantity or percentage (`get_stock_history`
returns `deliveryQty: 0`). So flows stay unavailable, with their reason.

## SCMP: not allowed (`www.scmp.com`)

Task 15 Part C (SCMP headlines through its public RSS feeds) was **stopped at
Step 0**. Read on 2026-12-21 from
<https://www.scmp.com/terms-conditions> (last updated 15 September 2026):

- 3.2.1: "You are expressly prohibited from using any automated system
  (including web crawlers, spiders, or scrapers)" "to access, extract, or
  index SCMP Content for any purpose."
- 3.2.1 also lists "ingesting, scraping, or crawling the SCMP Content for
  retrieval-augmented generation (RAG) or similar systems" and use "for any
  machine learning or artificial intelligence purposes".
- 3.2.6: use is "for your own personal and non-commercial use only."
- `https://www.scmp.com/robots.txt` has no `Disallow` for `/rss` under
  `User-agent: *` and sets `Crawl-delay: 10`; the RSS page
  (`https://www.scmp.com/rss`) carries no usage terms beyond a copyright line.

Headlines read automatically and handed to a model are automated access to
SCMP Content for an AI system, which clause 3.2.1 prohibits whatever
robots.txt says. Nothing was added to `news_feeds_world`. To reconsider,
get SCMP's written permission and move the domain to `allowed_domains`.

## SEBI public-issue filings (`www.sebi.gov.in`): used for IPO offer documents

Checked 2026-12-23. `ipo_doc.py` reads the "Red Herring Documents filed with
ROC" list (`smid=11`), the draft list (`smid=10`) when a known name has no RHP,
the filing page and the PDF. Page 1 is a plain GET; later pages are a form POST
to `/sebiweb/ajax/home/getnewslistinfo.jsp`. One request at a time, 2 s between
listing requests, each listing cached for the day.

`https://www.sebi.gov.in/robots.txt`, in full:

```
User-agent: *
Disallow:
Disallow: /js
Disallow: /hindi/js
Disallow: /css
Disallow: /hindi/css
```

`/sebiweb/` and `/filings/` are not disallowed. `/js` is, so the pagination
script was not read.

Terms (<https://www.sebi.gov.in/website-policy.html>): nothing on automated
access was found. On reuse: "Material featured on this Website may be
reproduced free of charge after taking proper permission by sending a mail to
us", and the permission does not extend to third-party copyright material (an
offer document is the company's). The PDFs stay in `out/` and are deleted; the
test fixtures hold a few trimmed listing rows.

User-Agent: the project's own `scrape.user_agent` got HTTP 200 on robots.txt
(one request; the listing and PDF paths were not tried with it). `ipo_doc.py`
still sends its browser-style `HEADERS`; changing that is the owner's call.

NSE's website API, used before v3.24 for the live-issue list, is no longer
called: `www.nseindia.com` is on `scrape.not_allowed`, and none of the NSE MCP
tools lists IPOs. `api.bseindia.com` is no longer requested either.
