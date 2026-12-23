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
import html
import json
import os
import re
import shutil
import sys
import time
from urllib.parse import urljoin, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402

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

CACHE_ROOT = os.path.join(OUT, "fetch_cache")

# Discovery reads SEBI's own listings. It used to read NSE's website API,
# which scrape.not_allowed forbids, and found nothing on every logged run
# from 3 Nov 2026 on, so cards said "could not be found" with no lookup made.
SEBI_HOST = "www.sebi.gov.in"
SEBI_LISTING = ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do"
                "?doListing=yes&sid=3&ssid=15&smid={smid}")
SEBI_PAGING = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
SMID_RHP, SMID_DRAFT = 11, 10
PAGE_GAP_S = 2.0
CHUNK_BYTES = 1 << 20
FETCH_LOG_LINES = 500
ANALYST_SOURCE = "analyst search"
HINT_RE = re.compile(r"https://www\.sebi\.gov\.in/filings/public-issues/"
                     r"[a-z]{3}-\d{4}/[a-z0-9-]+_\d+\.html")

# every reason a document can be missing; each yields a capped card.
# "not_found" is no longer written; old log rows still carry it.
FAIL_REASONS = ("not_found", "not_looked_up", "not_in_listing",
                "listing_unreachable", "ambiguous_match", "sme_issue",
                "download_failed", "not_a_pdf", "text_extraction_failed")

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


def name_tokens(name: str) -> list:
    """A company name or a SEBI slug reduced to the words that identify it."""
    s = html.unescape(name or "").lower().strip()
    if s.endswith(".html"):
        s = re.sub(r"_\d+$", "", s[:-5])
    # "(OYO / PRISM)" and "(formerly ...)" are notes, not part of the name
    s = re.sub(r"\([^)]*(?:/|,|formerly)[^)]*\)", " ", s)
    s = s.replace("&", " and ").replace("'", "").replace("\u2019", "")
    s = " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())
    # everything from the first document word on describes the filing
    s = re.sub(r"\b(addendum|corrigendum|abridged|rhp|drhp|udrhp|red herring|"
               r"prospectus)\b.*$", "", s)
    s = re.sub(r"\bto the\b", " ", s)
    out, run = [], ""
    for t in s.split():
        if len(t) == 1 and t.isalpha():
            run += t                  # "K.P.R." and "k-p-r" both become "kpr"
            continue
        if run:
            out.append(run)
            run = ""
        if t not in ("limited", "ltd", "private", "pvt", "ipo", "sme"):
            out.append(t)
    if run:
        out.append(run)
    if len(out) > 1 and out[-1] == "india":
        out.pop()
    return out


def match_key(name: str) -> str:
    """Identity of a company across sources that spell it differently."""
    return "".join(name_tokens(name))


def match_type(a: str, b: str) -> str | None:
    """'exact', 'prefix' or None. The one rule every lookup here uses. A
    prefix is a leading run of whole words, at least 2 words or 6 letters."""
    x, y = name_tokens(a), name_tokens(b)
    if not x or not y:
        return None
    if "".join(x) == "".join(y):
        return "exact"
    short, long = sorted((x, y), key=len)
    if long[:len(short)] == short and (len(short) >= 2
                                       or len(short[0]) >= 6):
        return "prefix"
    return None


def same_company(a: str, b: str) -> bool:
    return match_type(a, b) is not None


def find_slug(name: str, root: str | None = None) -> str:
    """Folder of an already-looked-up issue whose name matches (exactly, or
    by the only prefix match), else the default slug."""
    base = root or DOCS_DIR
    prefix = []
    try:
        for d in sorted(os.listdir(base)):
            if not os.path.isdir(os.path.join(base, d)):
                continue
            kind = match_type(name, load_status(d, base).get("name") or d)
            if kind == "exact":
                return d
            if kind:
                prefix.append(d)
    except OSError:
        pass
    return prefix[0] if len(prefix) == 1 else slugify(name)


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
        return {"status": "not_looked_up"}       # no folder: never looked up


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
    st = status.get("status", "not_looked_up")
    original = ipo.get("verdict")
    doc = ipo.get("doc") if isinstance(ipo.get("doc"), dict) else {}
    raw_facts = doc.get("facts") if isinstance(doc.get("facts"), dict) else {}
    periods = [p for p in (doc.get("periods") or []) if isinstance(p, str)]
    latest_fy = doc.get("latest_fy")
    # fetched after today's analysis: it exists, but nobody has read it
    if (st == "ok" and status.get("late_on") == dt.date.today().isoformat()
            and not raw_facts):
        st = "found_late"
    elif st == "ok" and status.get("doc_type") == "DRHP":
        st = "ok_drhp"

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
        "doc_page_url": status.get("page_url"),
        "doc_detail": status.get("detail"),
        "listing_from": status.get("listing_from"),
        "listing_to": status.get("listing_to"),
        "matched_name": status.get("matched_name"),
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
# Every request below goes through _get(): it refuses hosts on
# scrape.not_allowed, follows redirects by hand so none can bounce onto a
# refused (or, for analyst-supplied links, a non-SEBI) host, and logs every
# SEBI request so a failure can be read after the fact.
def _not_allowed_hosts() -> set:
    try:
        cfg = load_config()
        return {str(e.get("domain", "")).lower()
                for e in (cfg.get("scrape") or {}).get("not_allowed") or []
                if isinstance(e, dict)}
    except Exception:  # noqa: BLE001
        # fail closed on the two hosts this module used to call
        return {"www.nseindia.com", "api.bseindia.com"}


def _ipo_cfg(key: str, default: int) -> int:
    try:
        return int((load_config().get("ipo") or {}).get(key, default))
    except Exception:  # noqa: BLE001
        return default


def _log_request(method: str, url: str, status, seconds: float) -> None:
    path = os.path.join(DOCS_DIR, "fetch_log.jsonl")
    try:
        os.makedirs(DOCS_DIR, exist_ok=True)
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            lines = []
        lines.append(json.dumps({
            "at": dt.datetime.now().isoformat(timespec="seconds"),
            "method": method, "url": url, "status": status,
            "seconds": round(seconds, 2)}))
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines[-FETCH_LOG_LINES:]) + "\n")
    except OSError:
        pass                                # a log never breaks a fetch


def _get(url: str, session=None, timeout: int = 40, headers: dict | None = None,
         stream: bool = False, data: dict | None = None,
         sebi_only: bool = False):
    """GET, or POST when `data` is given. With a stream, the logged time is
    the time to the first byte."""
    import requests
    s = session or requests
    method = "POST" if data is not None else "GET"
    for _hop in range(4):
        host = (urlsplit(url).hostname or "").lower()
        if host in _not_allowed_hosts():
            raise RuntimeError(f"{host} is on scrape.not_allowed")
        if sebi_only and (host != SEBI_HOST or urlsplit(url).scheme != "https"):
            raise RuntimeError(f"refused: {host or url} is not {SEBI_HOST}")
        kw = {"headers": dict(HEADERS, **(headers or {})), "timeout": timeout,
              "allow_redirects": False}
        if stream:
            kw["stream"] = True
        t0 = time.time()
        try:
            r = (s.post(url, data=data, **kw) if method == "POST"
                 else s.get(url, **kw))
        except Exception as e:
            if host == SEBI_HOST:
                _log_request(method, url, type(e).__name__, time.time() - t0)
            raise
        if host == SEBI_HOST:
            _log_request(method, url, r.status_code, time.time() - t0)
        if r.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, (r.headers or {}).get("Location", ""))
            method, data = "GET", None
            continue
        return r
    raise RuntimeError("too many redirects")


def _new_session():
    """One session per run: SEBI's page-2 request wants page 1's cookie."""
    import requests
    return requests.Session()


# ----------------------------------------------------------- SEBI listings
class ListingError(RuntimeError):
    pass


def filing_company(title: str, slug: str) -> str:
    """The company's name as SEBI wrote it, without the document words."""
    name = re.split(r"\s*[-–—_]?\s*\b(?:addendum|corrigendum|abridged|"
                    r"red\s+herring|udrhp|drhp|rhp|prospectus)\b",
                    title or "", maxsplit=1, flags=re.I)[0].strip(" -–—_")
    if name:
        return name
    return " ".join(name_tokens(slug)).title()


def parse_listing(page: str, smid: int) -> list:
    """[{slug, page_url, kind, date, title, company}] from one listing page.

    The listing decides the kind, not the slug: many RHP slugs carry no "rhp"
    (ksh-international-limited_98375.html), and the old slug test dropped
    them. Only the row's own link text is read. Its title attribute and its
    second link both say "Abridged Prospectus" on ordinary RHP rows."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        a = re.search(
            r"<a\s+href=[\"']([^\"']*(?:public-issues/[^\"']+\.html|"
            r"sebi_data/[^\"']+\.pdf))[\"']"
            r"(?:\s+[\w-]+=(?:\"[^\"]*\"|'[^']*'))*\s*>([^<]*)", row)
        if not a:
            continue
        url, title = a.group(1), " ".join(html.unescape(a.group(2)).split())
        slug = url.rsplit("/", 1)[-1]
        both = f"{slug} {title}".lower()
        if re.search(r"addendum|corrigendum|abridged", both):
            kind = "addendum"
        elif smid == SMID_RHP:
            kind = "rhp"
        elif re.search(r"(?<![a-z])rhp(?![a-z])", both):
            kind = "rhp"                  # SEBI files a few RHPs under drafts
        else:
            kind = "drhp"
        if url.lower().endswith(".pdf") and kind != "addendum":
            print(f"[ipo-docs] SEBI row links a bare PDF, not read: {title[:80]}")
            continue
        d = re.search(r"<td[^>]*>\s*([A-Z][a-z]{2} \d{1,2}, \d{4})", row)
        try:
            date = dt.datetime.strptime(d.group(1), "%b %d, %Y").date().isoformat()
        except (AttributeError, ValueError):
            date = None
        out.append({"slug": slug, "page_url": url, "kind": kind, "date": date,
                    "title": title, "company": filing_company(title, slug),
                    "explicit": bool(re.search(r"rhp|red[- ]herring", both))})
    return out


def _listing_page(smid: int, page: int, session) -> list:
    first = SEBI_LISTING.format(smid=smid)
    if page == 1:
        r = _get(first, session, sebi_only=True)
    else:
        r = _get(SEBI_PAGING, session, sebi_only=True,
                 headers={"Referer": first},
                 data={"nextValue": str(page - 1), "next": "n", "search": "",
                       "fromDate": "", "toDate": "", "fromYear": "",
                       "toYear": "", "deptId": "-1", "sid": "3", "ssid": "15",
                       "smid": str(smid), "ssidhidden": "15", "intmid": "-1",
                       "sText": "Filings", "ssText": "Public Issues",
                       "smText": "", "doDirect": str(page - 1)})
    if not r.ok:
        raise ListingError(f"HTTP {r.status_code}")
    return parse_listing(r.text, smid)


def sebi_listing(smid: int = 11, session=None, today: dt.date | None = None,
                 write_cache: bool = True) -> dict:
    """{rows, from, to}: listing pages back to the lookback cutoff, cached
    once per day. Page 1 failing raises; a later page failing keeps what was
    read, and `from` then says how far back that goes."""
    today = today or dt.date.today()
    cache = os.path.join(CACHE_ROOT, today.isoformat(), f"sebi_smid{smid}.json")
    try:
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    session = session or _new_session()
    cutoff = (today - dt.timedelta(days=_ipo_cfg("rhp_lookback_days", 21))
              ).isoformat()
    rows, seen = [], set()
    for page in range(1, max(1, _ipo_cfg("sebi_listing_pages", 4)) + 1):
        if page > 1:
            time.sleep(PAGE_GAP_S)
        try:
            got = _listing_page(smid, page, session)
        except Exception as e:  # noqa: BLE001
            why = str(e) if isinstance(e, ListingError) else "no response"
            if page == 1:
                raise ListingError(why) from e
            print(f"[ipo-docs] SEBI listing page {page} failed ({why})")
            break
        new = [x for x in got if x["page_url"] not in seen]
        rows += new
        seen.update(x["page_url"] for x in new)
        dates = [x["date"] for x in new if x["date"]]
        if not dates or min(dates) < cutoff:
            break
    if not rows:
        # an empty parse is a changed page, not an empty market
        raise ListingError("no rows could be read")
    dates = [x["date"] for x in rows if x["date"]]
    result = {"rows": rows, "from": min(dates, default=None),
              "to": max(dates, default=None)}
    if write_cache:
        _write_json(cache, result)
    return result


def _in_window(row: dict, today: dt.date) -> bool:
    cutoff = today - dt.timedelta(days=_ipo_cfg("rhp_lookback_days", 21))
    return not row.get("date") or row["date"] >= cutoff.isoformat()


def _row_match(name: str, row: dict) -> str | None:
    kinds = {match_type(name, row["slug"]), match_type(name, row.get("company"))}
    return "exact" if "exact" in kinds else "prefix" if "prefix" in kinds else None


def match_filings(name: str, rows: list, today: dt.date | None = None) -> dict:
    """An exact match wins. A prefix match counts only when it is the only
    company in the lookback window that matches; two or more is ambiguous and
    nothing is picked."""
    today = today or dt.date.today()
    mine = [x for x in rows if _row_match(name, x) == "exact"]
    exact, ambiguous = bool(mine), []
    if not mine:
        groups: dict = {}
        for x in rows:
            if _in_window(x, today) and _row_match(name, x):
                groups.setdefault(match_key(x["company"]), []).append(x)
        if len(groups) == 1:
            mine = next(iter(groups.values()))
        elif groups:
            ambiguous = sorted(g[0]["company"] for g in groups.values())

    def pick(kind):
        hits = [x for x in mine if x["kind"] == kind]
        # a row that says "RHP" beats a final "Prospectus"; then the newest
        hits.sort(key=lambda x: (x.get("explicit", False), x["date"] or ""),
                  reverse=True)
        return hits[0] if hits else None

    return {"rhp": pick("rhp"), "drhp": pick("drhp"),
            "addenda": [x for x in mine if x["kind"] == "addendum"],
            "exact": exact, "ambiguous": ambiguous}


# ------------------------------------------------------------------- files
def pdf_url_from_page(html_text: str, base: str) -> str | None:
    m = re.search(r"file=(https?://[^'\"&\s]+\.pdf)", html_text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"href=[\"']([^\"']+\.pdf)[\"']", html_text, re.I)
    if m:
        u = m.group(1)
        return u if u.startswith("http") else urljoin(base, u)
    return None


def download_pdf(url: str, dest: str, session=None, attempts: int = 5,
                 pause: float = 3.0, info: dict | None = None,
                 deadline: float | None = None,
                 sebi_only: bool = False) -> str:
    """'ok' or a FAIL_REASONS value. SEBI's server drops large downloads
    mid-stream now and then (IncompleteRead on a 6 MB file, seen live), so the
    file is streamed to disk and, where the server allows ranges, resumed
    instead of restarted. A file shorter than Content-Length is never ok."""
    info = info if info is not None else {}
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    if os.path.exists(part):
        os.remove(part)
    have, resumable, complete = 0, False, False
    info.update(attempts=0, bytes=0)
    for n in range(attempts):
        if deadline and time.time() > deadline:
            break
        info["attempts"] = n + 1
        head = {"Accept-Encoding": "identity"}
        if have and resumable:
            head["Range"] = f"bytes={have}-"
        try:
            r = _get(url, session, 180, headers=head, stream=True,
                     sebi_only=sebi_only)
            if not r.ok:
                break
            appending = "Range" in head and r.status_code == 206
            if not appending:
                have = 0
            h = r.headers or {}
            resumable = (r.status_code == 206
                         or "bytes" in h.get("Accept-Ranges", "").lower())
            total = None
            if appending:
                m = re.search(r"/(\d+)$", h.get("Content-Range", ""))
                total = int(m.group(1)) if m else None
            elif str(h.get("Content-Length", "")).isdigit():
                total = int(h["Content-Length"])
            with open(part, "ab" if appending else "wb") as f:
                for chunk in r.iter_content(CHUNK_BYTES):
                    f.write(chunk)
                    have += len(chunk)
                    if deadline and time.time() > deadline:
                        raise OSError("out of time")
            if total and have < total:
                raise OSError(f"truncated at {have} of {total} bytes")
            complete = True
            break
        except Exception as e:  # noqa: BLE001
            info["error"] = str(e)[:120]
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if n + 1 < attempts:
                time.sleep(pause * (n + 1))
    info["bytes"] = have
    result = "download_failed"
    if complete:
        with open(part, "rb") as f:
            result = "ok" if b"%PDF-" in f.read(1024) else "not_a_pdf"
    if result == "ok":
        os.replace(part, dest)
    elif os.path.exists(part):
        os.remove(part)
    return result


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


def resolve_pdf_url(url: str, session=None,
                    sebi_only: bool = False) -> str | None:
    """A supplied URL may be the PDF or the SEBI page that frames it."""
    if url.lower().split("?")[0].endswith(".pdf"):
        return url
    try:
        r = _get(url, session, sebi_only=sebi_only)
        return pdf_url_from_page(r.text, url) if r.ok else None
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------ owner and analyst links
def valid_hint(url) -> bool:
    """An analyst-supplied link may only be a SEBI public-issue filing page."""
    return bool(isinstance(url, str) and HINT_RE.fullmatch(url))


def _read_urls() -> dict:
    try:
        with open(URLS_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_urls(d: dict) -> None:
    os.makedirs(os.path.dirname(URLS_PATH), exist_ok=True)
    with open(URLS_PATH, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)


def set_override(name: str, url: str) -> dict:
    """/ipo doc NAME URL. Keyed by name slug; the next docs run uses it."""
    d = _read_urls()
    d[slugify(name)] = {"name": name, "url": url, "source": "owner",
                        "added": dt.date.today().isoformat()}
    _save_urls(d)
    return d[slugify(name)]


def _is_owner(entry: dict) -> bool:
    return entry.get("source") != ANALYST_SOURCE    # old entries have none


def _entry_for(name: str) -> dict | None:
    """The stored link for this company: the owner's always beats the
    analyst's, and an exact name beats a prefix."""
    hits = [(not _is_owner(v), match_type(name, v.get("name")) != "exact", i, v)
            for i, v in enumerate(_read_urls().values())
            if match_type(name, v.get("name"))]
    return min(hits)[3] if hits else None


def _override_for(name: str) -> str | None:
    e = _entry_for(name)
    return e.get("url") if e else None


def set_analyst_hint(name: str, url: str, close_date: str | None) -> bool:
    """Remember the analyst's SEBI link for tomorrow. Never over an owner
    entry, and never over a file that exists but cannot be read."""
    if not valid_hint(url):
        return False
    d = _read_urls()
    if not d and os.path.exists(URLS_PATH) and os.path.getsize(URLS_PATH) > 2:
        print("[ipo-docs] data/ipo_doc_urls.json is unreadable — not touched")
        return False
    old = _entry_for(name)
    if old and _is_owner(old):
        return False
    d[slugify(name)] = {"name": name, "url": url, "source": ANALYST_SOURCE,
                        "close_date": close_date,
                        "added": dt.date.today().isoformat()}
    _save_urls(d)
    return True


# ------------------------------------------------------------- one issue
def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def _is_sme(issue: dict) -> bool:
    return bool(re.search(r"\bsme\b|emerge",
                          str(issue.get("exchange") or ""), re.I))


def _delete_after(close: str | None, filed: str | None) -> str:
    today = dt.date.today()
    try:
        return (dt.date.fromisoformat(close) + dt.timedelta(days=10)).isoformat()
    except (TypeError, ValueError):
        pass
    after = today + dt.timedelta(days=14)
    try:        # outlive the lookback window, or it is downloaded all again
        after = max(after, dt.date.fromisoformat(filed) + dt.timedelta(
            days=_ipo_cfg("rhp_lookback_days", 21) + 1))
    except (TypeError, ValueError):
        pass
    return after.isoformat()


def fetch_issue(issue: dict, listing: dict | None, listing_err: str | None,
                session=None, root: str | None = None, draft=None,
                allow_download: bool = True,
                deadline: float | None = None) -> dict:
    """Get, extract and index one issue's offer document. Never raises.
    `draft` is a callable returning the draft-offer listing (read only for a
    known name that has no RHP). `st["attempted"]` marks a spent fetch."""
    base = root or DOCS_DIR
    name = issue["name"]
    slug = find_slug(name, base)
    folder = os.path.join(base, slug)
    status_path = os.path.join(folder, "status.json")
    close = issue.get("close_date")
    st = {"name": name, "slug": slug, "status": "not_in_listing",
          "fetched_on": dt.date.today().isoformat(), "close_date": close,
          "delete_after": _delete_after(close, None)}
    attempted = False
    entry = _entry_for(name)
    owner = entry if entry and _is_owner(entry) else None
    hint = issue.get("hint") or (entry.get("url") if entry and not owner
                                 else None)
    hint = hint if valid_hint(hint) else None

    prev = load_status(slug, base)
    done = prev.get("status") == "ok" and os.path.exists(
        os.path.join(folder, "sections.json"))
    if done and (not owner or owner.get("url") in
                 (prev.get("override"), prev.get("url"))):
        if close and prev.get("close_date") != close:
            prev.update(close_date=close,
                        delete_after=_delete_after(close, None))
            _write_json(status_path, prev)
        return prev                       # already done on an earlier day

    t0 = time.time()
    try:
        url = doc_type = date = source = page = matched = None
        sebi_only, addenda = False, []
        if owner:
            url = resolve_pdf_url(owner["url"], session)
            if url:
                doc_type, source = "RHP", "owner (/ipo doc)"
                st["override"] = owner["url"]
                if done and url == prev.get("url"):
                    return prev
            else:
                st.update(status="download_failed",
                          detail="no PDF link could be read from the owner URL")
        if not url and _is_sme(issue):
            st.update(status="sme_issue")
            _write_json(status_path, st)
            return st
        if not url:
            m = match_filings(name, (listing or {}).get("rows") or [])
            hit = m["rhp"]
            if not hit and not m["ambiguous"] and draft and issue.get("known"):
                drafts = draft()
                dm = match_filings(name, (drafts or {}).get("rows") or [])
                hit = dm["rhp"] or dm["drhp"]
                if hit:
                    m["exact"] = dm["exact"]
                elif dm["ambiguous"]:
                    m["ambiguous"] = dm["ambiguous"]
            if m["ambiguous"] and not hit:
                st.update(status="ambiguous_match", candidates=m["ambiguous"])
                _write_json(status_path, st)
                return st
            if hit:
                doc_type = "RHP" if hit["kind"] == "rhp" else "DRHP"
                date, source = hit["date"], "SEBI public-issue filings"
                page, addenda = hit["page_url"], m["addenda"]
                matched = None if m["exact"] else hit["company"]
            elif hint:
                doc_type = ("DRHP" if re.search(r"drhp", hint) else "RHP")
                source, page = ANALYST_SOURCE, hint
                company = filing_company("", hint.rsplit("/", 1)[-1])
                matched = (None if match_type(name, company) == "exact"
                           else company)
            if page:
                sebi_only = True
                if not allow_download:
                    st.update(status="not_looked_up", deferred=True)
                    return st                  # no folder: nothing was fetched
                attempted = True
                try:
                    r = _get(page, session, sebi_only=True)
                    url = pdf_url_from_page(r.text, page) if r.ok else None
                    why = None if r.ok else f"filing page HTTP {r.status_code}"
                except Exception as e:  # noqa: BLE001
                    url, why = None, f"filing page: {str(e)[:80]}"
                if not url:
                    st.update(status="download_failed", page_url=page,
                              detail=why or "no PDF link on the filing page")
            elif listing_err:
                st.update(status="listing_unreachable", detail=listing_err)
            else:
                st.update(listing_from=(listing or {}).get("from"),
                          listing_to=(listing or {}).get("to"))
        if url:
            if not allow_download:
                st.update(status="not_looked_up", deferred=True)
                return st
            attempted = True
            info: dict = {}
            r = download_pdf(url, os.path.join(folder, "rhp.pdf"), session,
                             info=info, deadline=deadline, sebi_only=sebi_only)
            st.update({"url": url, "page_url": page, "doc_type": doc_type,
                       "doc_date": date, "source": source,
                       "matched_name": matched,
                       "delete_after": _delete_after(close, date),
                       "attempts": info.get("attempts"),
                       "bytes": info.get("bytes")})
            if r != "ok":
                st.update(status=r, detail=info.get("error"))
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
                            au = a["page_url"]
                            if not au.lower().endswith(".pdf"):
                                ar = _get(au, session, sebi_only=True)
                                au = pdf_url_from_page(ar.text, a["page_url"])
                            ap = os.path.join(folder, f"addendum_{n}.pdf")
                            if au and download_pdf(
                                    au, ap, session, sebi_only=True,
                                    deadline=deadline) == "ok":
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
                    st.pop("detail", None)
                    st.update(status="ok", page_count=len(pages),
                              chars=sum(len(t) for t in pages.values()),
                              sections_found=sorted(secs),
                              seconds_download=round(t1 - t0, 1),
                              seconds_extract=round(time.time() - t1, 1))
    except Exception as e:  # noqa: BLE001
        st["status"] = "download_failed"
        st["detail"] = str(e)[:120]
    _write_json(status_path, st)
    return dict(st, attempted=attempted)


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


# --------------------------------------------------------------- discovery
def _analysed(path: str) -> list:
    try:
        with open(path, encoding="utf-8") as f:
            ipos = json.load(f).get("ipos")
        return [i for i in ipos if isinstance(i, dict) and i.get("name")]
    except Exception:  # noqa: BLE001
        return []


def known_names(today: dt.date) -> list:
    """Names already known from elsewhere: stored links, and the analyst's
    last list while the issue is still open. run_daily.sh keeps yesterday's
    analysis as ipo_analysis_prev.json before it clears today's."""
    found = []

    def add(name, close=None, exchange=None):
        for k in found:
            if match_type(k["name"], name) == "exact":
                k["close_date"] = k["close_date"] or close
                k["exchange"] = k["exchange"] or exchange
                return
        found.append({"name": name, "close_date": close,
                      "exchange": exchange, "known": True})

    iso = today.isoformat()
    for v in _read_urls().values():
        if v.get("name") and (_is_owner(v) or
                              (v.get("close_date") or v.get("added", "")) >= iso):
            add(v["name"], v.get("close_date"))
    for fn in ("ipo_analysis_prev.json", "ipo_analysis.json"):
        for i in _analysed(os.path.join(OUT, fn)):
            close = str(i.get("close_date") or "")
            if close >= iso:
                add(i["name"], close, i.get("exchange"))
    return found


def discover(listing: dict | None, today: dt.date) -> list:
    """Known names first, then the newest RHP rows nobody has claimed."""
    issues = known_names(today)
    rows = [x for x in (listing or {}).get("rows") or []
            if x["kind"] == "rhp" and _in_window(x, today)]
    rows.sort(key=lambda x: x["date"] or "", reverse=True)
    claimed = set()
    for k in issues:
        hit = match_filings(k["name"], rows, today)["rhp"]
        if hit:
            claimed.add(match_key(hit["company"]))
    for x in rows:
        key = match_key(x["company"])
        if key in claimed:
            continue
        claimed.add(key)
        if re.search(r"\b(invit|reit|(infrastructure|real[- ]estate)[- ]"
                     r"investment[- ]trust)\b", f"{x['title']} {x['slug']}", re.I):
            print(f"[ipo-docs] skipped (InvIT/REIT): {x['company']}")
            continue
        issues.append({"name": x["company"], "close_date": None})
    return issues


def _draft_reader(session):
    """The draft-offer listing, read at most once per run and only if asked."""
    memo: list = []

    def read():
        if not memo:
            time.sleep(PAGE_GAP_S)
            try:
                memo.append(sebi_listing(SMID_DRAFT, session))
            except Exception as e:  # noqa: BLE001
                print(f"[ipo-docs] SEBI draft listing unreachable ({str(e)[:60]})")
                memo.append(None)
        return memo[0]
    return read


def _index_entry(name: str, st: dict) -> dict:
    return {"name": name, "slug": st.get("slug"), "status": st["status"],
            "doc_type": st.get("doc_type"), "doc_date": st.get("doc_date")}


def _status_line(name: str, st: dict) -> str:
    extra = ""
    if st["status"] == "ok":
        extra = (f" {st.get('doc_type')} dated {st.get('doc_date')} "
                 f"via {st.get('source')}, {st.get('page_count')} pp "
                 f"({st.get('seconds_download', '?')}s download, "
                 f"{st.get('seconds_extract', '?')}s extract)")
    elif st.get("deferred"):
        extra = " (deferred: ipo.max_docs_per_run reached)"
    elif st.get("detail") or st.get("candidates"):
        extra = f" ({st.get('detail') or ', '.join(st['candidates'])})"
    return f"[ipo-docs] {name}: {st['status']}{extra}"


def _load_listing(session) -> tuple:
    try:
        return sebi_listing(SMID_RHP, session), None
    except Exception as e:  # noqa: BLE001
        print(f"[ipo-docs] SEBI listing unreachable ({str(e)[:60]})")
        return None, str(e)[:60]


def run_docs(session=None, today: dt.date | None = None) -> None:
    """ipo.py docs. Always exits normally: documents are an enhancement."""
    today = today or dt.date.today()
    gone = cleanup()
    if gone:
        print(f"[ipo-docs] removed finished: {', '.join(gone)}")
    session = session or _new_session()
    listing, err = _load_listing(session)
    if listing:
        print(f"[ipo-docs] SEBI RHP list: {len(listing['rows'])} rows, "
              f"{listing['from']} to {listing['to']}")
    draft = _draft_reader(session)
    budget = _ipo_cfg("max_docs_per_run", 6)
    index = []
    for i in discover(listing, today):
        st = fetch_issue(i, listing, err, session, draft=draft,
                         allow_download=budget > 0)
        budget -= 1 if st.get("attempted") else 0
        index.append(_index_entry(i["name"], st))
        print(_status_line(i["name"], st))
    if not index:
        print("[ipo-docs] no RHP filed in the lookback window and no known name")
    _write_json(os.path.join(DOCS_DIR, "index.json"),
                {"as_of": today.isoformat(), "issues": index})


def run_late(session=None) -> None:
    """ipo.py docs --late: a second chance for issues the analyst named that
    have no document yet. The verdict stays capped today (nobody read it)."""
    ipos = _analysed(os.path.join(OUT, "ipo_analysis.json"))
    deadline = time.time() + _ipo_cfg("late_fetch_seconds", 240)
    left = _ipo_cfg("late_fetch_max", 3)
    listing, err, loaded = None, None, False
    session = session or _new_session()
    index_path = os.path.join(DOCS_DIR, "index.json")
    try:
        with open(index_path, encoding="utf-8") as f:
            index = json.load(f)
    except Exception:  # noqa: BLE001
        index = {"as_of": dt.date.today().isoformat(), "issues": []}
    for ipo in ipos:
        name = ipo["name"]
        if load_status(find_slug(name)).get("status") == "ok" or _is_sme(ipo):
            continue
        hint = ipo.get("doc_url_hint")
        if hint and not valid_hint(hint):
            print(f"[ipo-docs] late: {name}: doc_url_hint rejected (not a SEBI "
                  f"filing page): {str(hint)[:100]!r}")
            hint = None
        if hint:
            set_analyst_hint(name, hint, ipo.get("close_date"))
        if left <= 0 or time.time() > deadline:
            print(f"[ipo-docs] late: {name}: not tried (cap reached)")
            continue
        if not loaded:
            (listing, err), loaded = _load_listing(session), True
        st = fetch_issue({"name": name, "close_date": ipo.get("close_date"),
                          "known": True, "hint": hint},
                         listing, err, session, draft=_draft_reader(session),
                         deadline=deadline)
        left -= 1 if st.get("attempted") else 0
        if st["status"] == "ok":
            st["late_on"] = dt.date.today().isoformat()
            st.pop("attempted", None)
            _write_json(os.path.join(DOCS_DIR, st["slug"], "status.json"), st)
        index["issues"] = [x for x in index.get("issues") or []
                           if match_type(x.get("name"), name) != "exact"]
        index["issues"].append(_index_entry(name, st))
        print(_status_line(name, st).replace("[ipo-docs]", "[ipo-docs] late:"))
    _write_json(index_path, index)


# ---------------------------------------------------------------- diagnose
def diagnose(name: str, fetch: bool = False, session=None,
             today: dt.date | None = None) -> list:
    """Every step of the lookup for one name, as lines. Without `fetch` it
    writes nothing but the request log."""
    today = today or dt.date.today()
    session = session or _new_session()
    out = [f"diagnose: {name}",
           f"normalised: {' '.join(name_tokens(name)) or '(empty)'}"]
    entry = _entry_for(name)
    out.append("stored link: " + (
        f"{entry.get('source') or 'owner'}: {entry.get('url')}" if entry
        else "none"))
    slug = find_slug(name)
    prev = load_status(slug)
    out.append(f"folder {slug}: {prev.get('status')}")
    listings = {}
    for smid, label in ((SMID_RHP, "RHP (smid=11)"),
                        (SMID_DRAFT, "draft (smid=10)")):
        if smid == SMID_DRAFT:
            if match_filings(name, listings.get(SMID_RHP, []), today)["rhp"]:
                out.append("draft (smid=10): not needed, an RHP matched")
                break
            time.sleep(PAGE_GAP_S)
        try:
            got = sebi_listing(smid, session, today, write_cache=False)
        except Exception as e:  # noqa: BLE001
            out.append(f"{label}: unreachable ({str(e)[:60]})")
            continue
        listings[smid] = got["rows"]
        out.append(f"{label}: {len(got['rows'])} rows, {got['from']} to "
                   f"{got['to']}")
        first = (name_tokens(name) or [""])[0]
        for x in got["rows"]:
            kind = _row_match(name, x)
            if kind:
                why = f"{kind} match"
                if kind == "prefix" and not _in_window(x, today):
                    why += ", outside the lookback window"
            elif first and first in name_tokens(x["company"]):
                why = "no: shares a word, not a leading run of the name"
            else:
                continue
            out.append(f"  {x['date']} {x['kind']} {x['company']} -> {why}")
    hit = None
    for smid, rows in listings.items():
        m = match_filings(name, rows, today)
        if m["ambiguous"]:
            out.append(f"ambiguous: {', '.join(m['ambiguous'])}")
        hit = hit or m["rhp"] or (m["drhp"] if smid == SMID_DRAFT else None)
    page = hit["page_url"] if hit else (
        entry.get("url") if entry else None)
    if page and not page.lower().split("?")[0].endswith(".pdf"):
        try:
            r = _get(page, session)
            out.append(f"filing page: HTTP {r.status_code} {page}")
            out.append(f"PDF URL: {pdf_url_from_page(r.text, page) or 'none found'}")
        except Exception as e:  # noqa: BLE001
            out.append(f"filing page: failed ({str(e)[:80]})")
    elif not page:
        out.append("filing page: none to open")
    if fetch:
        listing = {"rows": listings.get(SMID_RHP, []), "from": None, "to": None}
        prev = fetch_issue(
            {"name": name, "known": True}, listing, None, session,
            draft=lambda: {"rows": listings.get(SMID_DRAFT, [])})
    else:
        out.append("download: not attempted (CLI: add --fetch); the figures "
                   "below are the folder's")
    out.append(f"attempts: {prev.get('attempts', '-')}, bytes: "
               f"{prev.get('bytes', '-')}, characters extracted: "
               f"{prev.get('chars', '-')}")
    if prev.get("detail"):
        out.append(f"detail: {prev['detail']}")
    out.append(f"final status: {prev.get('status')}")
    return out


def main(argv: list) -> None:
    if argv and argv[0] == "diagnose":
        names = [a for a in argv[1:] if a != "--fetch"]
        if not names:
            print('usage: ipo_doc.py diagnose "NAME" [--fetch]')
            return
        print("\n".join(diagnose(" ".join(names), fetch="--fetch" in argv)))
    else:
        run_docs()


if __name__ == "__main__":
    main(sys.argv[1:])
    sys.exit(0)
