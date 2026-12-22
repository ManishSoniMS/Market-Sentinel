#!/usr/bin/env python3
"""
Official exchange data, through the fetch policy (task 13).

The better data for Indian companies is what the exchanges themselves
publish: results as filed (XBRL), daily FII/DII flows, quarterly
shareholding, bulk and block deals, and the daily price file. Every request
goes through scripts/fetch.py, so a source whose domain is not on
`scrape.allowed_domains` is NOT fetched; it is reported as "not allowed" with
the reason from config. As shipped, the NSE domains are not allowed (NSE's
terms of use prohibit automated collection): the parsers, comparisons and
flags below are complete and tested on fixtures, and switching a source on is
the owner's decision in config.

Python owns every number here. The analyst sees the flags and the figures,
never a value it has to compute.

  python3 scripts/official.py run        # fetch what is allowed -> out/official.json
  python3 scripts/official.py status     # each source: allowed? reachable today?
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402

OUT = os.path.join(ROOT, "out")
FLOWS_HISTORY = os.path.join(ROOT, "data", "flows.json")


def _f(x):
    """A number from an exchange field: '1,234.5', '(0.75)', '-', ''."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _ocfg(cfg: dict) -> dict:
    return cfg.get("official") or {}


def _date_iso(s: str) -> str | None:
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y"):
        try:
            return dt.datetime.strptime(s.strip(), fmt).date().isoformat()
        except (ValueError, AttributeError):
            continue
    return None


# ============================================================ FII / DII flows
def parse_fiidii(js) -> dict | None:
    """NSE fiidiiTradeReact: a list of {category, date, buyValue, sellValue,
    netValue} rows in INR crore, one for FII/FPI and one for DII."""
    if not isinstance(js, list):
        return None
    row = {}
    for r in js:
        if not isinstance(r, dict):
            continue
        cat = str(r.get("category", "")).upper()
        key = "fii" if ("FII" in cat or "FPI" in cat) else (
            "dii" if "DII" in cat else None)
        if not key:
            continue
        d = _date_iso(str(r.get("date", "")))
        if d:
            row["date"] = d
        row[f"{key}_buy"] = _f(r.get("buyValue"))
        row[f"{key}_sell"] = _f(r.get("sellValue"))
        row[f"{key}_net"] = _f(r.get("netValue"))
    if "date" not in row or row.get("fii_net") is None or row.get(
            "dii_net") is None:
        return None
    return row


def merge_flow_history(history: list, row: dict | None, keep: int = 20) -> list:
    """Add one day (replacing a row for the same date), oldest first, the
    last `keep` days only."""
    by = {h["date"]: h for h in history or [] if isinstance(h, dict)
          and h.get("date")}
    if row and row.get("date"):
        by[row["date"]] = row
    return [by[d] for d in sorted(by)][-keep:]


def _streak(vals: list) -> int:
    """+n: the last n days were net buying; -n: net selling."""
    n = 0
    for v in reversed(vals):
        if v is None or v == 0:
            break
        if n == 0:
            n = 1 if v > 0 else -1
        elif (v > 0) == (n > 0):
            n += 1 if n > 0 else -1
        else:
            break
    return n


def flows_summary(history: list) -> dict:
    """Totals and streaks the analyst can quote; Python did the sums."""
    if not history:
        return {"available": False, "days": 0, "history": []}
    fii = [h.get("fii_net") for h in history]
    dii = [h.get("dii_net") for h in history]

    def tot(xs, n):
        xs = [x for x in xs[-n:] if x is not None]
        return round(sum(xs), 2) if xs else None
    return {
        "available": True, "unit": "INR crore, net (buy minus sell), "
        "exchange provisional cash-market data",
        "days": len(history), "latest_date": history[-1]["date"],
        "fii_net_latest": fii[-1], "dii_net_latest": dii[-1],
        "fii_net_5d": tot(fii, 5), "dii_net_5d": tot(dii, 5),
        "fii_net_total": tot(fii, len(fii)),
        "dii_net_total": tot(dii, len(dii)),
        "fii_streak_days": _streak(fii), "dii_streak_days": _streak(dii),
        "history": history,
    }


def _load_history(path: str) -> list:
    try:
        with open(path) as f:
            h = json.load(f)
        return h if isinstance(h, list) else []
    except Exception:  # noqa: BLE001
        return []


def flows_block(cfg: dict | None = None, fetcher=None,
                hist_path: str | None = None) -> dict:
    """market_context.json `flows`. Fetches today's row when the source is
    allowed, keeps a rolling history (data/flows.json, local, regenerable
    only by waiting), and always says why when it has nothing."""
    import fetch
    cfg = cfg if cfg is not None else load_config()
    path = hist_path or FLOWS_HISTORY
    keep = int(_ocfg(cfg).get("flows_history_days", 20))
    url = (_ocfg(cfg).get("sources") or {}).get("fii_dii")
    hist = _load_history(path)
    note = None
    if not url:
        note = "no official.sources.fii_dii URL in config"
    else:
        try:
            f = fetcher or fetch.Fetcher(cfg)
            row = parse_fiidii(json.loads(f.get(url)))
            if row is None:
                note = "the flows answer had an unexpected shape"
            else:
                hist = merge_flow_history(hist, row, keep)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".tmp", "w") as fh:
                    json.dump(hist, fh, indent=1)
                os.replace(path + ".tmp", path)
        except fetch.Refused as e:
            note = f"not fetched: {e}"
        except Exception as e:  # noqa: BLE001
            note = f"fetch failed: {str(e)[:120]}"
    hist = hist[-keep:]
    out = flows_summary(hist)
    if note:
        out["note"] = note
    if hist and hist[-1]["date"] < (dt.date.today()
                                    - dt.timedelta(days=5)).isoformat():
        out["stale"] = True
    return out


# ===================================================== bulk and block deals
def parse_deals_csv(text: str, kind: str) -> list:
    """NSE bulk.csv / block.csv rows -> dicts. Value in INR crore."""
    rows = []
    rd = csv.DictReader(io.StringIO(text))
    for r in rd:
        r = {str(k).strip(): (v or "").strip() for k, v in r.items() if k}
        sym = r.get("Symbol")
        qty = _f(r.get("Quantity Traded"))
        px = _f(r.get("Trade Price / Wght. Avg. Price"))
        if not sym or qty is None or px is None:
            continue
        rows.append({
            "kind": kind, "date": _date_iso(r.get("Date", "")),
            "symbol": sym, "name": r.get("Security Name"),
            "client": r.get("Client Name"),
            "side": (r.get("Buy/Sell") or "").upper(),
            "qty": qty, "price": px,
            "value_cr": round(qty * px / 1e7, 2)})
    return rows


def _base(ticker: str) -> str:
    t = (ticker or "").upper()
    for suf in (".NS", ".BO"):
        if t.endswith(suf):
            return t[: -len(suf)]
    return t


def tag_deals(rows: list, watch: dict) -> list:
    """Deals in a watched name (holding, open call, candidate), each with the
    roles it has. `watch` is {ticker: {"roles": [...]}} as news.watch_names."""
    by_base = {_base(t): (t, w) for t, w in watch.items()
               if t.upper().endswith((".NS", ".BO"))}
    out = []
    for r in rows:
        hit = by_base.get(r["symbol"].upper())
        if hit:
            out.append({**r, "ticker": hit[0],
                        "roles": hit[1].get("roles") or []})
    return out


# ================================================ exchange close cross-check
def parse_bhavcopy(text: str) -> dict:
    """NSE sec_bhavdata_full: {SYMBOL: close} for the EQ series (the columns
    carry leading spaces)."""
    out = {}
    rd = csv.DictReader(io.StringIO(text))
    for r in rd:
        r = {str(k).strip(): (v or "").strip() for k, v in r.items() if k}
        if r.get("SERIES") not in ("EQ", "BE"):
            continue
        c = _f(r.get("CLOSE_PRICE"))
        if r.get("SYMBOL") and c:
            out[r["SYMBOL"]] = c
    return out


def close_mismatches(exchange: dict, yahoo: dict, tol_pct: float = 0.5) -> list:
    """Indian tickers whose Yahoo close differs from the exchange's own close
    by more than tol_pct. Either side missing is not a mismatch."""
    out = []
    for tk, yc in sorted(yahoo.items()):
        ec = exchange.get(_base(tk))
        if not ec or not yc:
            continue
        diff = (yc / ec - 1) * 100
        if abs(diff) > tol_pct:
            out.append({"ticker": tk, "exchange_close": round(ec, 2),
                        "yahoo_close": round(yc, 2),
                        "diff_pct": round(diff, 2)})
    return out


# ===================================================== results as filed (XBRL)
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_results_xbrl(data: bytes) -> dict | None:
    """The latest quarter from an Ind-AS results XBRL filing: revenue,
    operating profit and PAT, in rupees.

    The quarter is the context with no segment whose period is about three
    months and ends last. Operating profit is not a filed line: it is
    profit before tax + finance costs - other income (EBIT without other
    income), computed here so the analyst never has to.
    """
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    ctx = {}
    for c in root.iter():
        if _local(c.tag) != "context":
            continue
        cid = c.get("id")
        start = end = None
        seg = False
        for el in c.iter():
            ln = _local(el.tag)
            if ln == "startDate":
                start = (el.text or "").strip()
            elif ln == "endDate":
                end = (el.text or "").strip()
            elif ln in ("segment", "scenario"):
                seg = True
        if cid and start and end and not seg:
            try:
                days = (dt.date.fromisoformat(end)
                        - dt.date.fromisoformat(start)).days
            except ValueError:
                continue
            ctx[cid] = (start, end, days)
    quarter = [(v[1], k) for k, v in ctx.items() if 80 <= v[2] <= 100]
    if not quarter:
        return None
    end, cid = max(quarter)
    facts = {}
    for el in root.iter():
        if el.get("contextRef") == cid:
            v = _f(el.text)
            if v is not None:
                facts[_local(el.tag)] = v

    def pick(*names):
        for n in names:
            if n in facts:
                return facts[n]
        return None
    rev = pick("RevenueFromOperations", "Revenue")
    pbt = pick("ProfitBeforeTax", "ProfitLossBeforeTax")
    fin = pick("FinanceCosts") or 0.0
    oth = pick("OtherIncome") or 0.0
    pat = pick("ProfitLossForPeriod",
               "ProfitLossForPeriodFromContinuingOperations", "ProfitLoss")
    op = None if pbt is None else pbt + fin - oth
    if rev is None and pat is None:
        return None
    return {"period_start": ctx[cid][0], "period_end": end,
            "revenue": rev, "op_profit": op, "pat": pat, "unit": "INR",
            "source": "exchange XBRL filing"}


def compare_results(filed: dict, other: dict, tol_pct: float = 2.0,
                    other_label: str = "Yahoo") -> list:
    """Flags where another source's quarter differs from the filed figures by
    more than tol_pct. Same unit on both sides (rupees)."""
    flags = []
    names = {"revenue": "revenue", "op_profit": "operating profit",
             "pat": "PAT"}
    for k, label in names.items():
        a, b = (filed or {}).get(k), (other or {}).get(k)
        if a is None or b is None or a == 0:
            continue
        diff = (b / a - 1) * 100
        if abs(diff) > tol_pct:
            flags.append(
                f"{other_label} {label} for the quarter to "
                f"{filed.get('period_end')} differs from the filed figure by "
                f"{diff:+.1f}% ({b / 1e7:,.1f} Cr vs filed {a / 1e7:,.1f} Cr)"
                " — use the filed number")
    return flags


# =========================================================== shareholding
def shareholding_flags(quarters: list, cfg: dict | None = None) -> dict:
    """quarters: newest first, each {quarter, promoter_pct, pledged_pct,
    fii_pct, mf_pct} (any may be None). Returns the latest figures, their
    change on the previous quarter, and flags for a rising pledge or a
    falling promoter holding."""
    oc = _ocfg(cfg or {})
    rise = float(oc.get("pledge_rise_pp", 1.0))
    fall = float(oc.get("promoter_fall_pp", 1.0))
    q = [x for x in quarters or [] if isinstance(x, dict)]
    if not q:
        return {"available": False, "flags": []}
    cur = q[0]
    prev = q[1] if len(q) > 1 else {}
    out = {"available": True, "quarter": cur.get("quarter"), "flags": []}
    for k in ("promoter_pct", "pledged_pct", "fii_pct", "mf_pct"):
        a, b = cur.get(k), prev.get(k)
        out[k] = a
        out[k.replace("_pct", "_qoq_pp")] = (
            round(a - b, 2) if a is not None and b is not None else None)
    d = out["pledged_qoq_pp"]
    if d is not None and d >= rise:
        out["flags"].append(
            f"promoter pledge rose {d:.2f} points to {cur['pledged_pct']:.2f}% "
            f"of promoter holding in {cur.get('quarter')}")
    d = out["promoter_qoq_pp"]
    if d is not None and d <= -fall:
        out["flags"].append(
            f"promoter holding fell {abs(d):.2f} points to "
            f"{cur['promoter_pct']:.2f}% in {cur.get('quarter')}")
    return out


def parse_nse_shareholding(js) -> list:
    """NSE shareholding master rows -> quarters, newest first. Only the
    promoter and public shares are in that answer; pledge, FII and mutual
    fund figures stay None unless a later source fills them."""
    rows = js if isinstance(js, list) else (js or {}).get("data") or []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = _date_iso(str(r.get("date", "")))
        if not d:
            continue
        out.append({"quarter": d, "promoter_pct": _f(r.get("pr_and_prgrp")),
                    "pledged_pct": _f(r.get("pledged_pct")),
                    "fii_pct": _f(r.get("fii_pct")),
                    "mf_pct": _f(r.get("mf_pct"))})
    return sorted(out, key=lambda x: x["quarter"], reverse=True)


# ===================================================== dossier attachment
def attach_to_dossiers(assets: dict, official_doc: dict, cfg: dict,
                       yahoo_quarter_fn=None) -> int:
    """Add filed results and shareholding to lifecycle dossiers, with their
    flags. yahoo_quarter_fn(ticker) -> {revenue, op_profit, pat, period_end}
    in rupees, or None. Returns the number of dossiers touched."""
    tol = float(_ocfg(cfg).get("results_diff_pct", 2.0))
    n = 0
    results = (official_doc or {}).get("results") or {}
    holdings = (official_doc or {}).get("shareholding") or {}
    for tk, d in assets.items():
        if not isinstance(d, dict):
            continue
        touched = False
        filed = results.get(tk)
        if filed:
            d["official_quarter"] = filed
            touched = True
            yq = None
            if yahoo_quarter_fn is not None:
                try:
                    yq = yahoo_quarter_fn(tk)
                except Exception:  # noqa: BLE001
                    yq = None
            if yq and yq.get("period_end") == filed.get("period_end"):
                for fl in compare_results(filed, yq, tol):
                    d.setdefault("flags", []).append(fl)
        for fl in ((official_doc or {}).get("action_flags") or {}).get(tk, []):
            d.setdefault("flags", []).append(fl)
            touched = True
        acts = ((official_doc or {}).get("corporate_actions") or {}).get(tk)
        if acts:
            d["corporate_actions"] = [
                {k: a.get(k) for k in ("ex_date", "type", "purpose", "factor")}
                for a in acts]
            touched = True
        hc = ((official_doc or {}).get("history_check") or {}).get(tk)
        if hc:
            d.setdefault("flags", []).append(
                f"data quality: our closes differ from NSE's on "
                f"{len(hc)} day(s), e.g. {hc[0]['date']} {hc[0]['diff_pct']}%")
            touched = True
        sh = holdings.get(tk)
        if sh and sh.get("available"):
            d["shareholding"] = {k: v for k, v in sh.items() if k != "flags"}
            d.setdefault("flags", []).extend(sh.get("flags") or [])
            touched = True
        n += touched
    return n


# ================================================================= run
def _watch() -> dict:
    try:
        import news
        return news.watch_names(OUT)
    except Exception:  # noqa: BLE001
        return {}


def _yahoo_closes(tickers: list) -> dict:
    """{ticker: newest Yahoo close} through the price store. last_close
    takes the whole list and returns a dict (one batched read)."""
    try:
        import prices
        return {t: float(c) for t, c in prices.last_close(tickers).items()
                if c}
    except Exception:  # noqa: BLE001
        return {}


def _our_closes(ticker: str) -> dict:
    """{ISO date: close} from the price store, for the MCP history check."""
    try:
        import prices
        df = prices.frames([ticker]).get(ticker)
        return {i.strftime("%Y-%m-%d"): float(c)
                for i, c in df["Close"].dropna().items()}
    except Exception:  # noqa: BLE001
        return {}


def run(cfg: dict | None = None, fetcher=None, today: dt.date | None = None,
        out_dir: str | None = None) -> dict:
    import fetch
    cfg = cfg if cfg is not None else load_config()
    oc = _ocfg(cfg)
    src = oc.get("sources") or {}
    f = fetcher or fetch.Fetcher(cfg)
    today = today or dt.date.today()
    doc = {"date": today.isoformat(), "sources": {}, "deals": [],
           "close_check": [], "results": {}, "shareholding": {}}

    def status(name, url, fn):
        if not url:
            doc["sources"][name] = {"status": "no URL in config"}
            return
        ok, why = fetch.policy(url, cfg)
        if not ok:
            doc["sources"][name] = {"status": "not allowed", "why": why,
                                    "url": url}
            return
        try:
            fn(url)
            doc["sources"][name] = {"status": "ok", "url": url}
        except fetch.Stopped as e:
            doc["sources"][name] = {"status": "stopped", "why": str(e),
                                    "url": url}
        except fetch.Refused as e:
            doc["sources"][name] = {"status": "refused", "why": str(e),
                                    "url": url}
        except Exception as e:  # noqa: BLE001
            doc["sources"][name] = {"status": "failed",
                                    "why": str(e)[:120], "url": url}

    watch = _watch()

    def deals(kind):
        def go(url):
            rows = parse_deals_csv(f.get(url).decode("utf-8", "replace"),
                                   kind)
            doc["deals"] += tag_deals(rows, watch)
        return go
    status("bulk_deals", src.get("bulk_deals"), deals("bulk"))
    status("block_deals", src.get("block_deals"), deals("block"))

    def bhav(url_tpl):
        india = [t for t in watch if t.upper().endswith(".NS")]
        # the last weekday on or before yesterday with a file
        last_err = None
        for back in range(1, 6):
            d = today - dt.timedelta(days=back)
            if d.weekday() >= 5:
                continue
            url = url_tpl.replace("{ddmmyyyy}", d.strftime("%d%m%Y"))
            try:
                ex = parse_bhavcopy(f.get(url).decode("utf-8", "replace"))
            except fetch.Refused:
                raise
            except Exception as e:  # noqa: BLE001
                last_err = e
                continue
            doc["close_check"] = close_mismatches(
                ex, _yahoo_closes(india), float(oc.get("close_diff_pct", 0.5)))
            doc["close_check_date"] = d.isoformat()
            return
        raise RuntimeError(f"no daily price file found ({last_err})")
    status("bhavcopy", src.get("bhavcopy"), bhav)

    def results(url):
        js = json.loads(f.get(url))
        rows = js if isinstance(js, list) else (js or {}).get("data") or []
        want = {_base(t): t for t in watch if t.upper().endswith(".NS")}
        for r in rows:
            tk = want.get(str(r.get("symbol", "")).upper())
            link = r.get("xbrl") or r.get("xbrlUrl")
            if not tk or not link or tk in doc["results"]:
                continue
            parsed = parse_results_xbrl(f.get(link))
            if parsed:
                doc["results"][tk] = parsed
    status("results", src.get("results"), results)

    def shareholding(url_tpl):
        for tk in [t for t in watch if t.upper().endswith(".NS")]:
            url = url_tpl.replace("{symbol}", _base(tk))
            q = parse_nse_shareholding(json.loads(f.get(url)))
            doc["shareholding"][tk] = shareholding_flags(q, cfg)
    status("shareholding", src.get("shareholding"), shareholding)

    # NSE's own MCP servers (task 15): official closes, corporate actions,
    # breadth and valuation. Never stops the run.
    if not (os.environ.get("MS_NO_MCP") or
            (cfg.get("nse_mcp") or {}).get("enabled") is False):
        try:
            import nse_context
            res = nse_context.run(cfg, doc, watch, today, _yahoo_closes,
                                  ours_fn=_our_closes)
            doc["sources"]["nse_mcp"] = {"status": "ok", "notes": res["notes"]}
            nse_context.merge_into_context(res.get("block"), res["notes"],
                                           out_dir or OUT)
        except Exception as e:  # noqa: BLE001
            doc["sources"]["nse_mcp"] = {"status": "failed",
                                         "why": str(e)[:120]}

    # flows are fetched by the screener into market_context.json; listed
    # here so `status` shows every official source in one place
    url = src.get("fii_dii")
    ok, why = fetch.policy(url or "", cfg)
    doc["sources"]["fii_dii"] = ({"status": "fetched by screener.py",
                                  "url": url} if ok else
                                 {"status": "not allowed", "why": why,
                                  "url": url})
    try:
        f.prune()
    except Exception:  # noqa: BLE001
        pass
    path = os.path.join(out_dir or OUT, "official.json")
    with open(path + ".tmp", "w") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(path + ".tmp", path)
    return doc


def load(out_dir: str | None = None) -> dict:
    try:
        with open(os.path.join(out_dir or OUT, "official.json")) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        d = run()
        for k, v in d["sources"].items():
            print(f"[official] {k}: {v['status']}"
                  + (f" ({v['why']})" if v.get("why") else ""))
        print(f"[official] deals in watched names: {len(d['deals'])}, "
              f"close mismatches: {len(d['close_check'])}, filed results: "
              f"{len(d['results'])}, shareholding: {len(d['shareholding'])}")
    elif cmd == "status":
        import fetch
        cfg = load_config()
        for k, url in ((cfg.get("official") or {}).get("sources") or {}).items():
            ok, why = fetch.policy(url, cfg)
            print(f"{k:13s} {'ALLOWED' if ok else 'not allowed'}: {why}")
    else:
        print(__doc__)
