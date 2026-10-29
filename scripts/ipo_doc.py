#!/usr/bin/env python3
"""
IPO offer-document pipeline — fetch, locate, verify.

Why this exists: IPO verdicts were built from figures the analyst found by web
search, and those disagree with each other (one card said "sources disagree on
P/E (31x-50x)"). A verdict resting on unverified secondary numbers is a guess
with a confident tone. Here Python fetches the company's own RHP, the analyst
reads it and quotes it with page numbers, and Python checks every quote
against the page text before any fact is trusted.

  ipo.py docs      -> run_docs(): download RHP, extract pages, find sections
  ipo.py enrich    -> check_ipo(): quote check, units, consistency, gate

Nothing here may block the daily run: every failure becomes a status string
and a capped card, never an exception.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
DOCS_DIR = os.path.join(OUT, "ipo_docs")
URLS_PATH = os.path.join(ROOT, "data", "ipo_doc_urls.json")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/html, application/pdf, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

NSE_UPCOMING = "https://www.nseindia.com/api/all-upcoming-issues?category=ipo"
NSE_CURRENT = "https://www.nseindia.com/api/ipo-current-issue"
SEBI_LISTING = ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do"
                "?doListing=yes&sid=3&ssid=15&smid=11")

# every reason a document can be missing; each yields a capped card
FAIL_REASONS = ("not_found", "download_failed", "not_a_pdf",
                "text_extraction_failed")

# a PDF under this many extracted characters is a scan or an empty shell
MIN_TEXT_CHARS = 5000

# money facts that need a unit; everything else is a rupee-per-share, a
# percentage, a count or text and is never converted
MONEY_PREFIXES = ("revenue.", "ebitda.", "pat.", "net_worth.", "borrowings.",
                  "cfo.", "object.")
MONEY_KEYS = {"total_issue", "fresh_issue", "ofs", "gcp_amount",
              "litigation_amount", "contingent_liabilities"}
PER_SHARE_KEYS = {"eps_basic", "nav_per_share", "price_band_low",
                  "price_band_high", "pre_ipo_price"}
COUNT_KEYS = {"lot_size", "litigation_count"}
EXACT_KEYS = {"lot_size", "price_band_low", "price_band_high"}


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "unknown"


def match_key(name: str) -> str:
    """Identity of a company across sources that spell it differently:
    'BLS Polymers Ltd' / 'BLS Polymers Limited', 'M.K. Sons' / 'M. K. Sons',
    '&' / 'and'. The analyst's spelling is not NSE's, and a miss here silently
    turns a read document into 'not found'."""
    s = (name or "").lower().replace("&", " and ").replace(".", "")
    s = re.sub(r"\b(limited|ltd|private|pvt)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def find_slug(name: str, root: str | None = None) -> str:
    """Folder of an already-fetched issue whose name matches, else the
    default slug."""
    base = root or DOCS_DIR
    want = match_key(name)
    try:
        for d in sorted(os.listdir(base)):
            st = load_status(d, base)
            if match_key(st.get("name") or d) == want:
                return d
    except OSError:
        pass
    return slugify(name)


def _core_name(name: str) -> str:
    """Company name without the legal suffix, for matching across sources
    that disagree on 'Limited' vs 'Ltd.'."""
    s = re.sub(r"\b(limited|ltd|private|pvt)\b\.?", " ", (name or "").lower())
    return slugify(s)


# ============================================================ fact checks
def norm_for_match(s: str) -> str:
    """Quote and page are compared with whitespace, commas and case removed,
    so line breaks and '1,168' vs '1168' never decide the outcome."""
    s = (s or "").replace(" ", " ").replace("−", "-")
    s = re.sub(r"[\s,]+", "", s)
    return s.casefold()


def numbers_in(text: str) -> list:
    t = re.sub(r"(?<=\d),(?=\d)", "", text or "")
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]


def number_in_quote(value, quote: str) -> bool:
    try:
        v = abs(float(value))
    except (TypeError, ValueError):
        return False
    return any(abs(n - v) <= max(1e-9, abs(v) * 1e-9)
               for n in numbers_in(quote))


def classify(key: str) -> str:
    if key.startswith(MONEY_PREFIXES) or key in MONEY_KEYS:
        return "money"
    if key in PER_SHARE_KEYS:
        return "per_share"
    if key in COUNT_KEYS:
        return "count"
    if key.endswith("_pct"):
        return "pct"
    return "text"


def to_crore(value, unit):
    """Rupee amount in the document's own unit -> Rs crore. None when the
    unit is missing or unrecognised: guessing a scale is how a Rs 116 crore
    profit becomes Rs 11,680 crore."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    u = re.sub(r"[^a-z]", "", str(unit or "").lower())
    if u in ("inr", "rs", "rupees", "rupee"):
        return round(v / 1e7, 4)                  # absolute rupees
    for pre in ("inr", "rs", "rupees", "in"):    # "INR million", "in lakh"
        if u.startswith(pre) and len(u) > len(pre):
            u = u[len(pre):]
            break
    scale = {"million": 0.1, "millions": 0.1, "mn": 0.1, "mm": 0.1,
             "lakh": 0.01, "lakhs": 0.01, "lac": 0.01, "lacs": 0.01,
             "crore": 1.0, "crores": 1.0, "cr": 1.0, "crs": 1.0,
             "billion": 100.0, "billions": 100.0, "bn": 100.0}.get(u)
    return None if scale is None else round(v * scale, 4)


def verify_fact(key: str, fact, pages: dict) -> dict:
    """One fact against the page text. Returns the fact plus status
    ('verified'|'unverified'), a reason, and value_cr for money."""
    out = dict(fact) if isinstance(fact, dict) else {}
    out["status"], out["reason"] = "unverified", ""
    if not isinstance(fact, dict) or fact.get("value") is None:
        out["reason"] = "no value given"
        return out
    page, quote = fact.get("page"), fact.get("quote")
    if not quote or page is None:
        out["reason"] = "no page or quote cited"
        return out
    text = pages.get(str(page))
    if text is None:
        out["reason"] = f"page {page} is not in the document"
        return out
    if norm_for_match(quote) not in norm_for_match(text):
        out["reason"] = f"quote not found on p.{page}"
        return out
    kind = classify(key)
    if kind != "text" and not number_in_quote(fact["value"], quote):
        out["reason"] = (f"value {fact['value']} does not appear in the "
                         f"quote on p.{page}")
        return out
    if kind == "money":
        cr = to_crore(fact["value"], fact.get("unit"))
        if cr is None:
            out["reason"] = (f"unit {fact.get('unit')!r} missing or not "
                             f"recognised")
            return out
        out["value_cr"] = cr
    out["status"] = "verified"
    return out


def verify_peer(peer, pages: dict) -> dict:
    """A peer-table row: one quote must hold every figure shown for it."""
    out = dict(peer) if isinstance(peer, dict) else {}
    out["status"], out["reason"] = "unverified", ""
    if not isinstance(peer, dict) or not peer.get("name"):
        out["reason"] = "no peer name"
        return out
    text = pages.get(str(peer.get("page")))
    if text is None or not peer.get("quote"):
        out["reason"] = "no page or quote cited"
        return out
    if norm_for_match(peer["quote"]) not in norm_for_match(text):
        out["reason"] = f"quote not found on p.{peer.get('page')}"
        return out
    for fld in ("eps", "pe", "ronw"):
        if peer.get(fld) is not None and not number_in_quote(
                peer[fld], peer["quote"]):
            out["reason"] = f"{fld} {peer[fld]} not in the quote"
            return out
    out["status"] = "verified"
    return out


# ===================================================== computed by Python
def pe_at_upper_band(band_high, eps):
    try:
        if band_high and eps and float(eps) > 0:
            return round(float(band_high) / float(eps), 2)
    except (TypeError, ValueError):
        pass
    return None


def _cr(facts: dict, key: str):
    f = facts.get(key)
    return f.get("value_cr") if f and f.get("status") == "verified" else None


def consistency(facts: dict, periods: list, flat: dict) -> list:
    """Each check is pass / fail / n/a. 'n/a' means a needed fact was not
    verified: it is never shown as a pass."""
    checks = []
    tot, fr, ofs = (_cr(facts, k) for k in ("total_issue", "fresh_issue", "ofs"))
    if None in (tot, fr, ofs):
        checks.append({"name": "fresh + OFS = issue size", "status": "n/a",
                       "detail": "a needed fact is not verified"})
    else:
        ok = tot > 0 and abs(fr + ofs - tot) / tot <= 0.01
        checks.append({"name": "fresh + OFS = issue size",
                       "status": "pass" if ok else "fail",
                       "detail": f"{fr:g} + {ofs:g} vs {tot:g} Cr"})
    margins = []
    for p in periods:
        rev, pat = _cr(facts, f"revenue.{p}"), _cr(facts, f"pat.{p}")
        if rev and pat is not None:
            margins.append((p, round(pat / rev * 100, 1)))
    checks.append({
        "name": "PAT margin = PAT / revenue",
        "status": "pass" if margins else "n/a",
        "detail": " · ".join(f"{p} {m}%" for p, m in margins)
        or "revenue or PAT not verified",
        "margins": margins})
    hi, lot = facts.get("price_band_high"), facts.get("lot_size")
    if (hi and lot and hi.get("status") == lot.get("status") == "verified"):
        cost = float(hi["value"]) * float(lot["value"])
        had = flat.get("lot_cost_before")
        if had is not None and abs(had - cost) > 0.5:
            checks.append({"name": "lot cost = lot × upper band",
                           "status": "fail",
                           "detail": f"document gives ₹{cost:,.0f}; web "
                                     f"figures gave ₹{had:,.0f}"})
        else:
            checks.append({"name": "lot cost = lot × upper band",
                           "status": "pass",
                           "detail": f"{lot['value']:g} × {hi['value']:g} = "
                                     f"₹{cost:,.0f}"})
    else:
        checks.append({"name": "lot cost = lot × upper band", "status": "n/a",
                       "detail": "band or lot not verified"})
    return checks


def pre_ipo_flags(issues, band_high, open_date: str | None,
                  pages: dict, threshold_pct: float) -> list:
    """Shares issued in the 12 months before the issue at a price far below
    the band. The markup is what the IPO buyer pays over the insider."""
    out = []
    try:
        ref = dt.date.fromisoformat(open_date) if open_date else dt.date.today()
    except ValueError:
        ref = dt.date.today()
    for it in issues if isinstance(issues, list) else []:
        if not isinstance(it, dict):
            continue
        v = verify_fact("pre_ipo_price", {
            "value": it.get("price"), "page": it.get("page"),
            "quote": it.get("quote")}, pages)
        if v["status"] != "verified" or not band_high:
            continue
        try:
            when = dt.date.fromisoformat(str(it.get("date")))
        except ValueError:
            continue
        if not (0 <= (ref - when).days <= 366):
            continue
        price = float(it["price"])
        if price <= 0:
            continue
        markup = round((float(band_high) / price - 1) * 100, 1)
        out.append({"date": str(it.get("date")), "price": price,
                    "shares": it.get("shares"), "page": it.get("page"),
                    "markup_pct": markup,
                    "flag": markup >= threshold_pct})
    return out


def web_vs_document(web: dict, facts: dict) -> list:
    rows = []
    for key, w in (web if isinstance(web, dict) else {}).items():
        if not isinstance(w, dict) or w.get("value") is None:
            continue
        f = facts.get(key)
        src = w.get("source") or "web"
        if not f or f.get("status") != "verified":
            rows.append({"key": key, "status": "web only", "web": w["value"],
                         "unit": w.get("unit"), "source": src})
            continue
        kind = classify(key)
        if kind == "money":
            wv = to_crore(w["value"], w.get("unit") or "crore")
            dv, shown = f["value_cr"], f"₹{f['value_cr']:g} Cr"
            wshown = f"₹{wv:g} Cr" if wv is not None else str(w["value"])
            tol = 0.05
        else:
            try:
                wv, dv = float(w["value"]), float(f["value"])
            except (TypeError, ValueError):
                wv, dv = str(w["value"]), str(f["value"])
            shown, wshown = f["value"], w["value"]
            tol = 0.0 if key in EXACT_KEYS else 0.05
        if wv is None:
            status = "differs"
        elif isinstance(dv, str) or isinstance(wv, str):
            status = "match" if dv == wv else "differs"
        else:
            status = ("match" if abs(wv - dv) <= abs(dv) * tol + 1e-9
                      else "differs")
        rows.append({"key": key, "status": status, "document": shown,
                     "web": wshown, "source": src})
    return rows


# ================================================================== gate
APPLY_VERDICTS = ("APPLY (LONG TERM)", "APPLY (LISTING GAIN)", "APPLY")


def required_facts(latest_fy: str | None) -> list:
    fy = latest_fy or "?"
    return ["fresh_issue", "ofs", f"revenue.{fy}", f"pat.{fy}", "eps_basic",
            "peer_table"]


def gate_verdict(verdict: str, doc_status: str, facts: dict,
                 peers_ok: bool, latest_fy: str | None) -> tuple:
    """(final_verdict, reason). Fail closed: an APPLY needs the offer
    document read and the facts that justify it verified against it."""
    if not str(verdict or "").upper().startswith("APPLY"):
        return verdict, None
    if doc_status not in ("ok", "ok_drhp"):
        return "NEUTRAL", ("cannot apply: offer document not read "
                           f"({doc_status})")
    for need in required_facts(latest_fy):
        good = (peers_ok if need == "peer_table"
                else facts.get(need, {}).get("status") == "verified")
        if not good:
            return "NEUTRAL", (f"cannot apply: {need} not verified against "
                               f"the offer document")
    return verdict, None


# ============================================================== per issue
def load_status(slug: str, root: str | None = None) -> dict:
    base = root or DOCS_DIR
    try:
        with open(os.path.join(base, slug, "status.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {"status": "not_found"}


def load_pages(slug: str, root: str | None = None) -> dict:
    base = root or DOCS_DIR
    try:
        with open(os.path.join(base, slug, "pages.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def check_ipo(ipo: dict, status: dict, pages: dict,
              markup_flag_pct: float = 25.0) -> dict:
    """Verify one issue against its document and apply the verdict gate.

    Mutates `ipo`: gated verdict, the document's band and lot when verified,
    the Python-computed P/E. Returns the doc_check record the card renders and
    the log stores. Never raises: a malformed analyst block degrades to an
    unverified one."""
    st = status.get("status", "not_found")
    if st == "ok" and status.get("doc_type") == "DRHP":
        st = "ok_drhp"
    original = ipo.get("verdict")
    doc = ipo.get("doc") if isinstance(ipo.get("doc"), dict) else {}
    raw_facts = doc.get("facts") if isinstance(doc.get("facts"), dict) else {}
    periods = [p for p in (doc.get("periods") or []) if isinstance(p, str)]
    latest_fy = doc.get("latest_fy")

    have_doc = st in ("ok", "ok_drhp") and bool(pages)
    facts = {}
    if have_doc:
        for k, f in raw_facts.items():
            facts[k] = verify_fact(k, f, pages)
    peers = []
    if have_doc:
        raw_peers = doc.get("peers")
        peers = [verify_peer(p, pages)
                 for p in (raw_peers if isinstance(raw_peers, list) else [])]
    peers_ok = bool(peers) and all(p["status"] == "verified" for p in peers)

    flat = {"lot_cost_before": (ipo["lot_size"] * ipo["price_band_high"]
                                if ipo.get("lot_size")
                                and ipo.get("price_band_high") else None)}
    checks = consistency(facts, periods, flat) if have_doc else []

    # the document is the authority for band and lot; web figures may not
    # overrule it. Affordability (assess) then runs on the document's numbers.
    overrides = []
    for key, fld in (("price_band_low", "price_band_low"),
                     ("price_band_high", "price_band_high"),
                     ("lot_size", "lot_size")):
        f = facts.get(key)
        if f and f["status"] == "verified" and ipo.get(fld) != f["value"]:
            overrides.append(f"{fld}: web {ipo.get(fld)} -> document "
                             f"{f['value']}")
            ipo[fld] = f["value"]

    eps = facts.get("eps_basic")
    pe = None
    if eps and eps["status"] == "verified":
        pe = pe_at_upper_band(ipo.get("price_band_high"), eps["value"])
    analyst_pe = ipo.get("pe_at_upper_band")
    if have_doc:
        ipo["pe_at_upper_band"] = pe     # the analyst's own P/E is ignored

    pre = (pre_ipo_flags(doc.get("pre_ipo_issues"), ipo.get("price_band_high"),
                         ipo.get("open_date"), pages, markup_flag_pct)
           if have_doc else [])
    diffs = web_vs_document(doc.get("web"), facts) if have_doc else []

    final, reason = gate_verdict(original, st, facts, peers_ok, latest_fy)
    if final != original:
        ipo["verdict_analyst"] = original
        ipo["verdict"] = final

    risks = []
    raw_risks = doc.get("risks")
    for r in raw_risks if isinstance(raw_risks, list) else []:
        if isinstance(r, dict) and r.get("text"):
            v = verify_fact("risk", {"value": r["text"], "page": r.get("page"),
                                     "quote": r.get("quote")}, pages)
            risks.append({"text": r["text"], "page": r.get("page"),
                          "status": v["status"]})

    n_total = len(facts)
    n_ok = sum(1 for f in facts.values() if f["status"] == "verified")
    return {
        "doc_status": st,
        "doc_type": status.get("doc_type"),
        "doc_date": status.get("doc_date"),
        "doc_source": status.get("source"),
        "doc_url": status.get("url"),
        "latest_fy": latest_fy, "periods": periods,
        "facts": facts, "peers": peers,
        "facts_total": n_total, "facts_verified": n_ok,
        "checks": checks, "pe_at_upper_band": pe, "pe_analyst": analyst_pe,
        "pre_ipo": pre, "web_vs_doc": diffs,
        "differs": sum(1 for d in diffs if d["status"] == "differs"),
        "risks": risks, "overrides": overrides,
        "verdict_original": original, "verdict_gated": final,
        "gate_reason": reason,
    }


# ================================================================ sections
SECTIONS = [
    # key, label, heading variants in priority order, pages to keep.
    # RHPs say "Offer" or "Issue" interchangeably; both are listed.
    ("offer", "Summary of the Offer",
     ("summaryoftheoffer", "summaryoftheissue", "theoffer", "theissue"), 4),
    ("objects", "Objects of the Offer",
     ("objectsoftheoffer", "objectsoftheissue", "objectsofthefreshissue"), 8),
    ("basis", "Basis for Offer Price",
     ("basisforofferprice", "basisforissueprice"), 8),
    ("financials", "Restated Financial Information",
     ("summaryofrestatedfinancialinformation",
      "summaryoffinancialinformation", "restatedfinancialstatements",
      "restatedfinancialinformation",
      "restatedconsolidatedfinancialinformation"), 14),
    ("capital", "Capital Structure", ("capitalstructure",), 14),
    ("risks", "Risk Factors", ("riskfactors",), 10),
    ("litigation", "Outstanding Litigation and Material Developments",
     ("outstandinglitigationandmaterialdevelopments",
      "outstandinglitigation"), 10),
    ("related", "Related Party Transactions",
     ("relatedpartytransactions", "contingentliabilities"), 6),
]


def _looks_like_heading(raw: str) -> bool:
    """ALL CAPS, or Title Case with only small words lower-cased. Body text
    ('...financial condition on page 85.') is neither."""
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", raw)
    if not words:
        return False
    small = {"of", "the", "and", "for", "to", "in", "on", "a", "an", "or"}
    if "".join(words).isupper():
        return True
    return all(w[0].isupper() or w.lower() in small for w in words)


def _heading_lines(text: str, n: int = 4) -> list:
    """Normalised candidate headings: the first `n` lines that carry words
    (page numbers and blanks do not count), plus each adjacent pair because a
    long heading wraps. A trailing page number or dot leader is stripped so a
    contents line matches too."""
    raw = [re.sub(r"[\s.\d]+$", "", x.strip())
           for x in (text or "").split("\n")]
    raw = [x for x in raw if re.search(r"[A-Za-z]", x)][:n]
    # the very first line may be any case; deeper lines must look like a
    # heading, because a wrapped sentence can end on a heading's exact words
    ok = [i == 0 or _looks_like_heading(x) for i, x in enumerate(raw)]
    out = [norm_for_match(x) for x, g in zip(raw, ok) if g]
    out += [norm_for_match(a + b) for (a, b), (g1, g2)
            in zip(zip(raw, raw[1:]), zip(ok, ok[1:])) if g1 and g2]
    return out


def _is_heading(line: str, variant: str) -> bool:
    """A page-opening heading, optionally prefixed 'SECTION VI -'. A
    cross-reference is a clause inside a sentence and never matches."""
    return bool(re.fullmatch(
        r"(?:section[ivxlc\d]+[-\u2013\u2014:]*)?(?:chapter\d+[-:]*)?"
        + re.escape(variant), line))


def find_sections(pages: dict) -> dict:
    """Where each standard section starts. Case and spacing insensitive.

    Only a heading standing on its own line near the top of a page counts.
    Matching the words anywhere found the definitions section for every
    section on a real RHP ('see Objects of the Issue on page 121'). A
    contents page, which lists many headings at once, is skipped. A section
    with no such heading is left out: no page is better than a wrong one."""
    numbered = sorted((int(k), v) for k, v in pages.items() if str(k).isdigit())
    heads = {n: _heading_lines(t) for n, t in numbered}
    allv = [v for _k, _l, vs, _s in SECTIONS for v in vs]
    toc = set()
    for n, t in numbered:               # whole page: a contents list is long
        ls = _heading_lines(t, n=400)
        if sum(1 for v in allv if any(_is_heading(x, v) for x in ls)) >= 4:
            toc.add(n)
    last = numbered[-1][0] if numbered else 0
    found = {}
    for key, label, variants, span in SECTIONS:
        hit = None
        for v in variants:                     # earlier variant wins
            for n, ls in heads.items():
                if n not in toc and any(_is_heading(x, v) for x in ls):
                    hit = n if hit is None else min(hit, n)
            if hit is not None:
                break
        if hit is not None:
            found[key] = {"label": label, "start": hit,
                          "pages": list(range(hit, min(hit + span, last + 1)))}
    return found


# ============================================================ network side
def _get(url: str, session=None, timeout: int = 40):
    import requests
    return (session or requests).get(url, headers=HEADERS, timeout=timeout)


def live_issues(today: dt.date | None = None, session=None) -> list:
    """Mainboard issues that are open or open within 3 days. NSE publishes
    this without a cookie; BSE returns 403 to scripts."""
    today = today or dt.date.today()
    rows, why = [], []
    for url in (NSE_UPCOMING, NSE_CURRENT):
        try:
            r = _get(url, session, 25)
            if r.ok:
                rows = r.json()
                break
            why.append(f"{url.rsplit('/', 1)[-1]}: HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            why.append(f"{url.rsplit('/', 1)[-1]}: {str(e)[:50]}")
    out = []
    for r in rows if isinstance(rows, list) else []:
        if r.get("series") != "EQ":
            continue                        # SME issues are not analysed
        try:
            o = dt.datetime.strptime(r["issueStartDate"], "%d-%b-%Y").date()
            c = dt.datetime.strptime(r["issueEndDate"], "%d-%b-%Y").date()
        except (KeyError, ValueError):
            continue
        if c >= today and (o - today).days <= 3:
            out.append({"name": r.get("companyName"), "symbol": r.get("symbol"),
                        "open_date": o.isoformat(), "close_date": c.isoformat()})
    if not out and why:
        print(f"[ipo-docs] live-issue feed unavailable ({'; '.join(why)})")
    return out


def sebi_listing(session=None) -> list:
    """Recent SEBI public-issue filings: [{title, date, page_url, kind}].
    kind comes from the URL slug, the only reliable part of a messy row."""
    r = _get(SEBI_LISTING, session)
    if not r.ok:
        raise RuntimeError(f"SEBI listing HTTP {r.status_code}")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.S):
        href = re.search(r"href=\"([^\"]*public-issues/[^\"]+\.html)\"", row)
        if not href:
            continue
        url = href.group(1)
        slug = url.rsplit("/", 1)[-1]
        kind = ("addendum" if "addendum" in slug or "corrigendum" in slug
                else "drhp" if re.search(r"drhp|draft-red", slug)
                else "rhp" if re.search(r"-rhp_\d+\.html$", slug)
                else None)
        if kind is None:
            continue
        d = re.search(r"([A-Z][a-z]{2} \d{1,2}, \d{4})", row)
        try:
            date = dt.datetime.strptime(d.group(1), "%b %d, %Y").date().isoformat()
        except (AttributeError, ValueError):
            date = None
        out.append({"slug": slug, "page_url": url, "kind": kind, "date": date})
    return out


def match_filings(name: str, listing: list) -> dict:
    core = _core_name(name)
    mine = [x for x in listing if x["slug"].startswith(core + "-")
            or x["slug"].startswith(core + "_")]
    pick = lambda k: next((x for x in mine if x["kind"] == k), None)  # noqa: E731
    return {"rhp": pick("rhp"), "drhp": pick("drhp"),
            "addenda": [x for x in mine if x["kind"] == "addendum"]}


def pdf_url_from_page(html: str, base: str) -> str | None:
    m = re.search(r"file=(https?://[^'\"&\s]+\.pdf)", html, re.I)
    if m:
        return m.group(1)
    m = re.search(r"href=[\"']([^\"']+\.pdf)[\"']", html, re.I)
    if m:
        u = m.group(1)
        if u.startswith("http"):
            return u
        from urllib.parse import urljoin
        return urljoin(base, u)
    return None


def download_pdf(url: str, dest: str, session=None, attempts: int = 5,
                 pause: float = 3.0) -> str:
    """'ok' or a FAIL_REASONS value. SEBI's server drops large downloads
    mid-stream now and then (IncompleteRead on a 6 MB file, seen live), so a
    broken connection is retried before it is called a failure. A page that
    is not a PDF is saved by nobody; a half-written file never stays."""
    r = None
    for n in range(attempts):
        try:
            r = _get(url, session, 180)
            break
        except Exception:  # noqa: BLE001
            r = None
            if n + 1 < attempts:
                time.sleep(pause * (n + 1))
    if r is None or not r.ok:
        return "download_failed"
    if r.content[:5] != b"%PDF-":
        return "not_a_pdf"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(r.content)
    os.replace(tmp, dest)
    return "ok"


def extract_pages(pdf_path: str) -> tuple:
    """({page: text}, 'ok'|'text_extraction_failed'). pypdf is imported here
    so a missing package degrades one feature, not the whole pipeline."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        pages = {}
        for i, p in enumerate(reader.pages, 1):
            try:
                pages[str(i)] = p.extract_text() or ""
            except Exception:  # noqa: BLE001
                pages[str(i)] = ""
    except Exception:  # noqa: BLE001
        return {}, "text_extraction_failed"
    if sum(len(t) for t in pages.values()) < MIN_TEXT_CHARS:
        return {}, "text_extraction_failed"
    return pages, "ok"


def resolve_pdf_url(url: str, session=None) -> str | None:
    """An owner-supplied URL may be the PDF or the SEBI page that frames it."""
    if url.lower().split("?")[0].endswith(".pdf"):
        return url
    try:
        r = _get(url, session)
        return pdf_url_from_page(r.text, url) if r.ok else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------- owner override
def _read_urls() -> dict:
    try:
        with open(URLS_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def set_override(name: str, url: str) -> dict:
    """/ipo doc NAME URL. Keyed by name slug; the next docs run uses it."""
    d = _read_urls()
    d[slugify(name)] = {"name": name, "url": url,
                        "added": dt.date.today().isoformat()}
    os.makedirs(os.path.dirname(URLS_PATH), exist_ok=True)
    with open(URLS_PATH, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    return d[slugify(name)]


def _override_for(name: str) -> str | None:
    want = match_key(name)
    for v in _read_urls().values():
        if match_key(v.get("name", "")) == want:
            return v.get("url")
    return None


# ------------------------------------------------------------- one issue
def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def fetch_issue(issue: dict, listing: list | None, listing_err: str | None,
                session=None, root: str | None = None) -> dict:
    """Get, extract and index one issue's offer document. Never raises."""
    base = root or DOCS_DIR
    name = issue["name"]
    slug = slugify(name)
    folder = os.path.join(base, slug)
    status_path = os.path.join(folder, "status.json")
    close = issue.get("close_date")
    try:
        delete_after = (dt.date.fromisoformat(close)
                        + dt.timedelta(days=10)).isoformat()
    except (TypeError, ValueError):
        delete_after = (dt.date.today() + dt.timedelta(days=14)).isoformat()
    st = {"name": name, "slug": slug, "status": "not_found",
          "fetched_on": dt.date.today().isoformat(),
          "close_date": close, "delete_after": delete_after}

    prev = load_status(slug, base)
    if prev.get("status") == "ok" and os.path.exists(
            os.path.join(folder, "sections.json")) and not _override_for(name):
        return prev                       # already done on an earlier day

    t0 = time.time()
    try:
        url = doc_type = date = source = None
        addenda = []
        ov = _override_for(name)
        if ov:
            url, doc_type, source = resolve_pdf_url(ov, session), "RHP", \
                "owner (/ipo doc)"
            if not url:
                st["status"] = "not_found"
        if not url and listing is not None:
            m = match_filings(name, listing)
            hit = m["rhp"] or m["drhp"]
            if hit:
                doc_type = "RHP" if hit["kind"] == "rhp" else "DRHP"
                date, source = hit["date"], "SEBI public-issue filings"
                try:
                    r = _get(hit["page_url"], session)
                    url = pdf_url_from_page(r.text, hit["page_url"]) \
                        if r.ok else None
                except Exception:  # noqa: BLE001
                    url = None
                if not url:
                    st["status"] = "download_failed"
            addenda = m["addenda"]
        elif not url and listing_err:
            st["status"] = "download_failed"
            st["detail"] = listing_err
        if url:
            r = download_pdf(url, os.path.join(folder, "rhp.pdf"), session)
            st.update({"url": url, "doc_type": doc_type, "doc_date": date,
                       "source": source})
            if r != "ok":
                st["status"] = r
            else:
                t1 = time.time()
                pages, why = extract_pages(os.path.join(folder, "rhp.pdf"))
                if why != "ok":
                    st["status"] = why
                else:
                    _write_json(os.path.join(folder, "pages.json"), pages)
                    write_page_files(folder, pages)
                    secs = find_sections(pages)
                    notes = []
                    for n, a in enumerate(addenda[:3], 1):
                        try:
                            ar = _get(a["page_url"], session)
                            au = pdf_url_from_page(ar.text, a["page_url"])
                            ap = os.path.join(folder, f"addendum_{n}.pdf")
                            if au and download_pdf(au, ap, session) == "ok":
                                apg, aw = extract_pages_any(ap)
                                if apg:
                                    _write_json(os.path.join(
                                        folder, f"addendum_{n}_pages.json"),
                                        apg)
                                    notes.append({"file": f"addendum_{n}_pages.json",
                                                  "date": a["date"]})
                        except Exception:  # noqa: BLE001
                            continue
                    _write_json(os.path.join(folder, "sections.json"),
                                {"sections": secs, "addenda": notes,
                                 "page_count": len(pages)})
                    st["status"] = "ok"
                    st["page_count"] = len(pages)
                    st["sections_found"] = sorted(secs)
                    st["seconds_download"] = round(t1 - t0, 1)
                    st["seconds_extract"] = round(time.time() - t1, 1)
        elif st["status"] == "not_found":
            st["detail"] = ("no RHP or DRHP in the SEBI listing and no "
                            "owner URL")
    except Exception as e:  # noqa: BLE001
        st["status"] = "download_failed"
        st["detail"] = str(e)[:120]
    _write_json(status_path, st)
    return st


def write_page_files(folder: str, pages: dict) -> None:
    """pages/<N>.txt with real line breaks. pages.json is one 2 MB line,
    which the analyst's Read tool cannot open; a single page file it can."""
    pdir = os.path.join(folder, "pages")
    os.makedirs(pdir, exist_ok=True)
    for n, text in pages.items():
        with open(os.path.join(pdir, f"{n}.txt"), "w", encoding="utf-8") as f:
            f.write(text)


def extract_pages_any(path: str) -> tuple:
    """Addenda are short; the text-size floor does not apply to them."""
    try:
        from pypdf import PdfReader
        return ({str(i): (p.extract_text() or "")
                 for i, p in enumerate(PdfReader(path).pages, 1)}, "ok")
    except Exception:  # noqa: BLE001
        return {}, "text_extraction_failed"


def cleanup(today: dt.date | None = None, root: str | None = None) -> list:
    """Delete folders past delete_after (7 days after listing). PDFs of
    finished issues are not kept and are never committed (out/ is ignored)."""
    base = root or DOCS_DIR
    iso = (today or dt.date.today()).isoformat()
    gone = []
    if not os.path.isdir(base):
        return gone
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d)
        if not os.path.isdir(p):
            continue
        da = load_status(d, base).get("delete_after")
        if da and da < iso:
            shutil.rmtree(p, ignore_errors=True)
            gone.append(d)
    return gone


def run_docs() -> None:
    """ipo.py docs. Always exits normally: documents are an enhancement."""
    issues = live_issues()
    seen = {match_key(i["name"]) for i in issues}
    for v in _read_urls().values():           # owner-supplied names count too
        if v.get("name") and match_key(v["name"]) not in seen:
            issues.append({"name": v["name"]})
            seen.add(match_key(v["name"]))
    gone = cleanup()
    if gone:
        print(f"[ipo-docs] removed finished: {', '.join(gone)}")
    index = []
    if issues:
        listing, err = None, None
        try:
            listing = sebi_listing()
        except Exception as e:  # noqa: BLE001
            err = f"SEBI listing unreachable ({str(e)[:60]})"
            print(f"[ipo-docs] {err}")
        for i in issues:
            st = fetch_issue(i, listing, err)
            index.append({"name": i["name"], "slug": st.get("slug"),
                          "status": st["status"], "doc_type": st.get("doc_type"),
                          "doc_date": st.get("doc_date")})
            extra = ""
            if st["status"] == "ok":
                extra = (f" {st.get('doc_type')} dated {st.get('doc_date')} "
                         f"via {st.get('source')}, {st.get('page_count')} pp "
                         f"({st.get('seconds_download', '?')}s download, "
                         f"{st.get('seconds_extract', '?')}s extract)")
            print(f"[ipo-docs] {i['name']}: {st['status']}{extra}")
    else:
        print("[ipo-docs] no live mainboard issue found")
    _write_json(os.path.join(DOCS_DIR, "index.json"),
                {"as_of": dt.date.today().isoformat(), "issues": index})


if __name__ == "__main__":
    run_docs()
    sys.exit(0)
