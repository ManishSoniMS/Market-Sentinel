#!/usr/bin/env python3
"""
World and market news, sorted by Python so the analyst reads less (task 13).

More feeds would mean more tokens if the analyst read them raw. Instead,
with no model involved:

1. COLLECT every feed in `news_feeds` and `news_feeds_world` (browser
   User-Agent, one log line per feed), dropping entries older than
   news.max_age_hours.
2. DEDUPLICATE: the same story runs in many feeds. Headlines are clustered
   by word overlap of their normalised titles; one entry per cluster is kept
   with its source count. More sources means a bigger story.
3. TAG each cluster with the transmission channels in `news_channels`
   (keyword group -> channel -> Indian and US sectors), and with any holding,
   open call, value candidate or shortlist company it names.
4. SCORE (sources x recency x channel/holding weights) and write the top
   `news_max_clusters` to out/news.json, each with up to 3 source links.

Also in out/news.json: GDELT news volume and tone for a few saved
geopolitical queries (through scripts/fetch.py, cached for the day), and the
global events from calendar/global_events.yaml in the days ahead.

market_context.json keeps `headlines` (one per cluster) and
`data_quality.headline_count/news_blind` for the Python consumers (the
terminal's news command, the lite-run check, the news-blind warning).

  python3 scripts/news.py [india|us|weekly]
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402

OUT = os.path.join(ROOT, "out")
EVENTS_FILE = os.path.join(ROOT, "calendar", "global_events.yaml")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

STOP = set("""a an the and or of to in on for at by with from as is are was
were be been it its this that these those after before over under into
amid about up down new says say said will would could may might can how why
what when who than vs via per more most less after not no but""".split())


# ================================================================ feeds
def feed_urls(cfg: dict) -> list:
    """[(url, kind)] for every configured feed. Google News world queries
    are built from q + when:1d and the edition parameters."""
    out = [(u, "india") for u in cfg.get("news_feeds") or []]
    w = cfg.get("news_feeds_world") or {}
    gn = w.get("google_news") or {}
    eds = gn.get("editions") or {}
    for item in gn.get("queries") or []:
        q = item.get("q") if isinstance(item, dict) else str(item)
        for ed in (item.get("editions") if isinstance(item, dict) else None) \
                or list(eds)[:1]:
            if ed in eds and q:
                out.append(("https://news.google.com/rss/search?q="
                            + quote_plus(f"{q} when:1d") + "&" + eds[ed],
                            "world"))
    for p in w.get("publishers") or []:
        u = p.get("url") if isinstance(p, dict) else p
        if u:
            out.append((u, "world"))
    seen, uniq = set(), []
    for u, k in out:
        if u not in seen:
            seen.add(u)
            uniq.append((u, k))
    return uniq


_GN_SUFFIX = re.compile(r"\s+[-|–]\s+([^-|–]{2,60})$")


def split_publisher(title: str) -> tuple:
    """Google News titles end ' - Publisher'. (headline, publisher|None)."""
    m = _GN_SUFFIX.search(title or "")
    if m:
        return title[: m.start()].strip(), m.group(1).strip()
    return (title or "").strip(), None


def parse_feed(content: bytes, url: str, now: float, max_age_h: float,
               per_feed: int) -> tuple:
    """(entries, feed_title, total). Entries: {title, source, link, ts}."""
    import feedparser
    p = feedparser.parse(content)
    feed_title = (p.feed.get("title") or url.split("/")[2])[:40]
    rows = []
    for e in p.entries[:per_feed]:
        raw = (e.get("title") or "").strip()
        if not raw:
            continue
        ts = e.get("published_parsed") or e.get("updated_parsed")
        epoch = calendar.timegm(ts) if ts else None   # feedparser gives UTC
        if epoch is not None and (now - epoch) / 3600 > max_age_h:
            continue
        title, pub = split_publisher(raw) if "news.google." in url else (
            raw, None)
        src = pub or ((e.get("source") or {}).get("title")
                      if isinstance(e.get("source"), dict) else None) \
            or feed_title
        rows.append({"title": title[:220], "source": str(src)[:40],
                     "link": e.get("link") or "", "ts": epoch})
    return rows, feed_title, len(p.entries)


def collect(cfg: dict, getter=None, now: float | None = None,
            log=print) -> tuple:
    """(entries, feed_log). getter(url) -> bytes (tests pass a fake)."""
    ncfg = cfg.get("news") or {}
    max_age = float(ncfg.get("max_age_hours", 36))
    per_feed = int(ncfg.get("per_feed", 20))
    now = now or time.time()
    if getter is None:
        import requests

        def getter(u):
            r = requests.get(u, headers=HEADERS, timeout=25)
            r.raise_for_status()
            return r.content
    urls = feed_urls(cfg)
    gap = float(ncfg.get("per_host_gap_s", 1.0))
    last: dict = {}
    locks: dict = {}
    import threading
    guard = threading.Lock()

    def polite_get(u):
        # One request at a time per host, `gap` seconds apart. Four workers
        # on the same host (16 Google News queries) got a 429 back.
        host = u.split("/")[2]
        with guard:
            lk = locks.setdefault(host, threading.Lock())
        with lk:
            wait = last.get(host, 0) + gap - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                return getter(u)
            finally:
                last[host] = time.time()

    def one(item):
        u, kind = item
        try:
            rows, title, total = parse_feed(polite_get(u), u, now, max_age,
                                            per_feed)
            for r in rows:
                r["feed"] = kind
            return rows, {"feed": title, "url": u, "entries": total,
                          "used": len(rows)}
        except Exception as e:  # noqa: BLE001
            return [], {"feed": u.split("/")[2], "url": u,
                        "error": str(e)[:100]}
    workers = max(1, int(ncfg.get("workers", 4)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(one, urls))
    entries, flog = [], []
    for rows, rec in res:
        entries += rows
        flog.append(rec)
        if "error" in rec:
            log(f"[news] FAILED {rec['url']}: {rec['error']}")
        else:
            log(f"[news] {rec['feed']}: {rec['entries']} entries -> "
                f"{rec['used']} used")
    return entries, flog


# ============================================================ clustering
def norm_tokens(title: str) -> frozenset:
    t = re.sub(r"[^a-z0-9%$₹ ]+", " ", (title or "").lower())
    return frozenset(w for w in t.split() if w not in STOP and len(w) > 1)


def similarity(a: frozenset, b: frozenset) -> float:
    """Jaccard, with the overlap coefficient as a second chance for a short
    headline that is fully contained in a longer one."""
    if not a or not b:
        return 0.0
    inter = len(a & b)
    jac = inter / len(a | b)
    small = min(len(a), len(b))
    ov = inter / small if small >= 4 else 0.0
    return max(jac, ov * 0.8)


def cluster(entries: list, threshold: float = 0.5) -> list:
    """Greedy single pass, newest first: an entry joins the first cluster
    whose headline is similar enough, else starts one. Each cluster keeps the
    newest headline as its title, the distinct sources, and their links."""
    ordered = sorted(entries, key=lambda e: -(e.get("ts") or 0))
    clusters = []
    for e in ordered:
        tok = norm_tokens(e["title"])
        if not tok:
            continue
        home = None
        for c in clusters:
            if similarity(tok, c["_tok"]) >= threshold:
                home = c
                break
        if home is None:
            home = {"headline": e["title"], "_tok": tok, "sources": [],
                    "links": [], "newest_ts": e.get("ts"), "titles": [],
                    "feeds": set()}
            clusters.append(home)
        if e["source"] not in home["sources"]:
            home["sources"].append(e["source"])
            if e.get("link") and len(home["links"]) < 3:
                home["links"].append({"source": e["source"],
                                      "url": e["link"]})
        home["titles"].append(e["title"])
        home["feeds"].add(e.get("feed") or "")
        if e.get("ts") and (home["newest_ts"] or 0) < e["ts"]:
            home["newest_ts"] = e["ts"]
    return clusters


# ================================================================ tagging
def _kw_regex(kw: str):
    flags = 0 if any(ch.isupper() for ch in kw) else re.I
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])",
                      flags)


def compile_channels(channels: dict) -> dict:
    out = {}
    for name, spec in (channels or {}).items():
        spec = spec or {}
        out[name] = {"rx": [_kw_regex(k) for k in spec.get("keywords") or []],
                     "india": list(spec.get("india_sectors") or []),
                     "us": list(spec.get("us_sectors") or [])}
    return out


def tag_channels(text: str, compiled: dict) -> tuple:
    """(channels, india_sectors, us_sectors) a headline touches."""
    ch, ind, us = [], [], []
    for name, spec in compiled.items():
        if any(rx.search(text) for rx in spec["rx"]):
            ch.append(name)
            ind += [s for s in spec["india"] if s not in ind]
            us += [s for s in spec["us"] if s not in us]
    return ch, ind, us


# A first word that is also an ordinary word, or shared by many companies:
# the key then takes the next word too. "Shipping" alone tagged a story
# about a Greek shipping firm as Shipping Corporation of India.
GENERIC_FIRST = {"indian", "india", "bharat", "hindustan", "national",
                 "state", "united", "american", "general", "first", "global",
                 "international", "the", "new", "great", "southern",
                 "northern", "eastern", "western", "central", "power",
                 "bank", "royal", "capital", "advanced", "shipping", "oil",
                 "steel", "coal", "gas", "life", "energy", "housing",
                 "finance", "home", "gold", "green", "solar", "sun", "metro",
                 "union", "city", "data", "digital", "apollo", "jet",
                 "info", "tech", "auto", "motors", "consumer", "best",
                 "premier", "prime", "super", "star", "delta", "target",
                 "visa", "match", "block", "snap", "shop",
                 # business groups and fund houses: one name, many listed
                 # companies and ETFs ("Tata Sons" is not the Tata Gold ETF)
                 "tata", "adani", "bajaj", "birla", "aditya", "reliance",
                 "jsw", "jindal", "godrej", "mahindra", "hdfc", "icici",
                 "sbi", "kotak", "axis", "nippon", "mirae", "motilal",
                 "uti", "dsp", "edelweiss", "zerodha", "groww", "ishares",
                 "vanguard", "spdr", "invesco", "schwab", "ark"}
_LINK_WORDS = {"of", "and", "&", "for"}
_NAME_NOISE = re.compile(
    r"\b(limited|ltd|inc|corp|corporation|company|co|plc|holdings|group|"
    r"the|class [a-z])\b\.?", re.I)


def name_key(name: str) -> str | None:
    """The part of a company name a headline would use: the first word, or
    the first two when the first is generic ("Indian Oil", "State Bank")."""
    # only the name's LEADING words, up to the first noise word: removing
    # "Corporation" from the middle of "Shipping Corporation of India" made
    # a key ("Shipping of India") no headline ever contains
    words = []
    for w in re.sub(r"[^A-Za-z0-9& ]+", " ", name or "").split():
        if _NAME_NOISE.fullmatch(w):
            if not words and w.lower() == "the":
                continue
            break
        words.append(w)
    if not words:
        return None
    if words[0].lower() in GENERIC_FIRST:
        if len(words) < 2:
            return None                 # a common word alone: ticker only
        # "Bank of Maharashtra" -> "Bank of Maharashtra", not "Bank of",
        # which tagged every Bank of Japan story
        if words[1].lower() in _LINK_WORDS:
            return " ".join(words[:3]) if len(words) > 2 else None
        return f"{words[0]} {words[1]}"
    return words[0] if len(words[0]) >= 4 else None


def _base(ticker: str) -> str:
    return re.sub(r"\.(NS|BO)$", "", ticker or "", flags=re.I)


def watch_patterns(watch: dict) -> list:
    """[(ticker, compiled regex)]. A ticker symbol matches case-sensitively
    (3+ characters, so "ON" or "IT" never match), and so does the company
    name: it is a proper noun, and matching it in any case turned ordinary
    words into holdings."""
    out = []
    for tk, w in watch.items():
        pats = []
        b = _base(tk)
        if len(b) >= 3 and not b.startswith("^") and "-" not in b:
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(b) + r"(?![A-Za-z0-9])")
        key = name_key(w.get("name") or "")
        if key:
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(key)
                        + r"(?![A-Za-z0-9])")
        if pats:
            out.append((tk, re.compile("|".join(pats))))
    return out


def _read(name: str, out_dir: str, default=None):
    try:
        with open(os.path.join(out_dir, name)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def watch_names(out_dir: str | None = None) -> dict:
    """{ticker: {"name", "roles": [holding|open_call|value|shortlist]}} from
    portfolio.json, open_calls.json, value.json and shortlist.json, with
    names filled from lifecycle.json where a file lacks them."""
    out_dir = out_dir or OUT
    w: dict = {}

    def add(tk, name, role):
        if not tk:
            return
        e = w.setdefault(tk, {"name": name or "", "roles": []})
        if name and not e["name"]:
            e["name"] = name
        if role not in e["roles"]:
            e["roles"].append(role)
    for p in (_read("portfolio.json", out_dir, {}) or {}).get("positions") or []:
        add(p.get("ticker"), p.get("name"), "holding")
    for c in _read("open_calls.json", out_dir, []) or []:
        if isinstance(c, dict):
            add(c.get("ticker"), c.get("name"), "open_call")
    for v in (_read("value.json", out_dir, {}) or {}).get("candidates") or []:
        add(v.get("ticker"), v.get("name"), "value")
    sl = _read("shortlist.json", out_dir, {}) or {}
    for m in ("india", "us"):
        for c in sl.get(m) or []:
            add(c.get("ticker"), c.get("name"), "shortlist")
    lc = (_read("lifecycle.json", out_dir, {}) or {}).get("assets") or {}
    for tk, e in w.items():
        if not e["name"]:
            e["name"] = (lc.get(tk) or {}).get("name") or ""
    return w


# ================================================================ scoring
def score_cluster(n_sources: int, age_h: float | None, has_channel: bool,
                  touches_holding: bool, touches_candidate: bool,
                  ncfg: dict) -> float:
    half = float(ncfg.get("half_life_hours", 12))
    rec = 0.5 ** ((age_h if age_h is not None else half) / half)
    mult = (1 + float(ncfg.get("channel_weight", 0.5)) * has_channel
            + float(ncfg.get("holding_weight", 1.5)) * touches_holding
            + float(ncfg.get("candidate_weight", 0.75)) * touches_candidate)
    return round((1 + math.log2(max(1, n_sources)) * 1.5) * rec * mult, 3)


def build_clusters(entries: list, cfg: dict, watch: dict,
                   now: float | None = None) -> tuple:
    """(top clusters for news.json, every cluster headline for the
    market_context headline list)."""
    ncfg = cfg.get("news") or {}
    now = now or time.time()
    cl = cluster(entries, float(ncfg.get("cluster_similarity", 0.5)))
    compiled = compile_channels(cfg.get("news_channels") or {})
    pats = watch_patterns(watch)
    rows = []
    for c in cl:
        text = " | ".join(c["titles"][:6])
        ch, ind, us = tag_channels(text, compiled)
        hit = [tk for tk, rx in pats if rx.search(text)]
        holds = [t for t in hit if {"holding", "open_call"}
                 & set(watch[t]["roles"])]
        cands = [t for t in hit if t not in holds]
        age = (round((now - c["newest_ts"]) / 3600, 1)
               if c.get("newest_ts") else None)
        rows.append({
            "headline": c["headline"], "sources": len(c["sources"]),
            "channels": ch, "india_sectors": ind, "us_sectors": us,
            "holdings": holds, "candidates": cands, "age_h": age,
            "score": score_cluster(len(c["sources"]), age, bool(ch),
                                   bool(holds), bool(cands), ncfg),
            "links": c["links"],
        })
    rows.sort(key=lambda r: (-r["score"], r["headline"]))
    cap = int(cfg.get("news_max_clusters", 25))
    heads = [{"source": (r["links"][0]["source"] if r["links"] else ""),
              "title": r["headline"]} for r in rows]
    return rows[:cap], heads


# ================================================================== GDELT
def parse_tonechart(js) -> dict | None:
    """GDELT mode=tonechart: [{bin, count, toparts}] -> volume (articles) and
    the count-weighted average tone (negative = hostile coverage)."""
    bins = (js or {}).get("tonechart") if isinstance(js, dict) else None
    if not isinstance(bins, list):
        return None
    n = sum(int(b.get("count") or 0) for b in bins)
    if n == 0:
        return {"articles": 0, "avg_tone": None, "top": []}
    tone = sum(float(b.get("bin") or 0) * int(b.get("count") or 0)
               for b in bins) / n
    worst = sorted([b for b in bins if b.get("toparts")],
                   key=lambda b: float(b.get("bin") or 0))
    top = [a.get("title") for b in worst[:1] for a in (b.get("toparts")
                                                       or [])[:2]]
    return {"articles": n, "avg_tone": round(tone, 2),
            "top": [t for t in top if t]}


def gdelt_block(cfg: dict, fetcher=None) -> dict:
    g = cfg.get("gdelt") or {}
    if not g.get("enabled", True) or not g.get("queries"):
        return {"available": False, "note": "gdelt disabled in config"}
    import fetch
    f = fetcher or fetch.Fetcher(cfg)
    out = {"available": False, "queries": []}
    for q in g["queries"]:
        url = (g.get("url") or "https://api.gdeltproject.org/api/v2/doc/doc") \
            + "?query=" + quote_plus(q["query"]) \
            + "&mode=tonechart&format=json&timespan=1d"
        rec = {"name": q.get("name") or q["query"]}
        try:
            parsed = parse_tonechart(json.loads(f.get(url)))
            if parsed is None:
                rec["error"] = "unexpected answer"
            else:
                rec.update(parsed)
                out["available"] = True
        except fetch.Stopped as e:
            rec["error"] = f"stopped: {e}"
            out["queries"].append(rec)
            out["note"] = "GDELT rate-limited us; the rest skipped today"
            break
        except fetch.Refused as e:
            rec["error"] = f"not fetched: {e}"
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:100]
        out["queries"].append(rec)
    return out


# ========================================================= global events
def load_events(path: str | None = None) -> dict:
    """{"events": [...sorted], "covers_through": "YYYY-MM-DD"|None}."""
    from config_loader import read_yaml
    try:
        doc = read_yaml(path or EVENTS_FILE)
    except (OSError, ValueError):
        return {"events": [], "covers_through": None}
    out = []
    for e in doc.get("events") or []:
        try:
            d = dt.date.fromisoformat(str(e["date"]))
        except (KeyError, ValueError):
            continue
        out.append({"date": d.isoformat(), "event": e.get("event", ""),
                    "region": e.get("region", ""),
                    "channel": e.get("channel", "")})
    cov = doc.get("covers_through")
    return {"events": sorted(out, key=lambda x: x["date"]),
            "covers_through": str(cov) if cov else None}


def events_ahead(cal: dict, today: dt.date, days: int) -> dict:
    """Events from today to today+days, and whether the calendar still
    covers that window (it needs a refresh every January)."""
    end = (today + dt.timedelta(days=days)).isoformat()
    ahead = [e for e in cal.get("events") or []
             if today.isoformat() <= e["date"] <= end]
    cov = cal.get("covers_through")
    return {"days": days, "events": ahead, "covers_through": cov,
            "stale": cov is None or cov < end}


# ================================================================== main
def build(kind: str = "india", cfg: dict | None = None, out_dir: str | None = None,
          getter=None, gdelt_fetcher=None, now: float | None = None,
          today: dt.date | None = None, events_path: str | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    out_dir = out_dir or OUT
    now = now or time.time()
    today = today or dt.date.today()
    entries, flog = collect(cfg, getter=getter, now=now)
    watch = watch_names(out_dir)
    top, heads = build_clusters(entries, cfg, watch, now)
    days = int((cfg.get("news") or {}).get("events_ahead_days", 7))
    if kind == "weekly":
        days = max(days, 10)
    doc = {
        "as_of": dt.datetime.fromtimestamp(now).isoformat(timespec="minutes"),
        "date": today.isoformat(), "kind": kind,
        "entries_read": len(entries),
        "feeds_ok": sum(1 for r in flog if "error" not in r),
        "feeds_failed": [r["url"] for r in flog if "error" in r],
        "clusters_total": len(heads),
        "clusters": top,
        "geopolitics": gdelt_block(cfg, gdelt_fetcher),
        "events_ahead": events_ahead(load_events(events_path), today, days),
        "how_to_read": (
            "Each cluster is one story; `sources` is how many outlets ran "
            "it. `channels` is how it can reach prices (from config "
            "news_channels), with the Indian and US sectors that feel it. "
            "`holdings`/`candidates` are names it mentions. Quote no number "
            "that is not in this file or market_context.json."),
    }
    return doc, heads


def write(doc: dict, heads: list, out_dir: str | None = None) -> None:
    out_dir = out_dir or OUT
    p = os.path.join(out_dir, "news.json")
    with open(p + ".tmp", "w") as f:
        json.dump(doc, f, indent=1)
    os.replace(p + ".tmp", p)
    # the Python consumers of market_context.json (terminal news, the
    # lite-run check, the news-blind warning) read headlines from there
    mp = os.path.join(out_dir, "market_context.json")
    try:
        with open(mp) as f:
            ctx = json.load(f)
    except Exception:  # noqa: BLE001
        return
    ctx["headlines"] = heads[:150]
    dq = ctx.setdefault("data_quality", {})
    dq["headline_count"] = doc["entries_read"]
    dq["news_blind"] = doc["entries_read"] == 0
    dq["news_clusters"] = doc["clusters_total"]
    with open(mp + ".tmp", "w") as f:
        json.dump(ctx, f, indent=1)
    os.replace(mp + ".tmp", mp)


if __name__ == "__main__":
    kind = sys.argv[1] if len(sys.argv) > 1 else "india"
    doc, heads = build(kind)
    write(doc, heads)
    g = doc["geopolitics"]
    print(f"[news] {doc['entries_read']} entries from {doc['feeds_ok']} feeds "
          f"({len(doc['feeds_failed'])} failed) -> {doc['clusters_total']} "
          f"stories, top {len(doc['clusters'])} written")
    print(f"[news] gdelt: " + ("; ".join(
        f"{q['name']}: " + (f"{q.get('articles')} articles, tone "
                            f"{q.get('avg_tone')}" if "error" not in q
                            else q["error"]) for q in g.get("queries") or [])
        or g.get("note", "none")))
    ea = doc["events_ahead"]
    print(f"[news] events in the next {ea['days']} days: {len(ea['events'])}"
          + (" — calendar/global_events.yaml needs updating" if ea["stale"]
             else ""))
    if doc["entries_read"] == 0:
        print("[news] WARNING: zero headlines fetched — the news layer is "
              "BLIND today. Check network/feeds.")
