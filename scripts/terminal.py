#!/usr/bin/env python3
"""
Sentinel Terminal: short codes, dense answers, from local caches.

Python only. No command here calls Claude except /ask, which is off by
default and capped per day. Every answer is facts (no advice wording), fits
one Telegram message, and ends with an "as of" line naming its source.

  python3 scripts/terminal.py des RELIANCE      # same answers in a shell
  python3 scripts/terminal.py wei

Cache first: out/*.json, the lifecycle dossiers and out/price_cache.json.
The network is used only on a miss (one price history, one dividend
history), with a short timeout, and the reply says so.

Why not a "real" terminal clone: the value of a terminal is its licensed
data feeds. This answers from the data the pipeline already collects.
"""
from __future__ import annotations

import datetime as dt
import difflib
import html
import json
import os
import re
import subprocess
import sys

try:
    import yaml
except Exception:  # noqa: BLE001
    yaml = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pricecache  # noqa: E402
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)

LIMIT = 3800                      # Telegram's cap is 4096; leave headroom
NET_TIMEOUT = 10
PHOTO_MAX_BYTES = 200 * 1024
ADVICE_WORDS = ("buy", "sell", "avoid", "recommend", "should", "must ",
                "outperform", "underperform")      # a test scans replies


def cfg() -> dict:
    """terminal: block of config.yaml, with safe defaults."""
    d = {"ask_enabled": False, "ask_model": "haiku", "ask_daily_limit": 5,
         "listen_hours": "07:00-23:30"}
    try:
        d.update(load_config().get("terminal") or {})
    except Exception:  # noqa: BLE001
        pass
    return d


def _full_cfg() -> dict:
    try:
        return load_config()
    except Exception:  # noqa: BLE001
        return {}


class Reply:
    """text always; photo is a local PNG path for /gp when charts work."""

    def __init__(self, text: str, photo: str | None = None):
        self.text = text
        self.photo = photo

    def __str__(self) -> str:
        return self.text


# ------------------------------------------------------------ small helpers
def _load(name: str):
    try:
        with open(os.path.join(OUT, name)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def _mtime(name: str) -> str | None:
    try:
        t = os.path.getmtime(os.path.join(OUT, name))
        return dt.datetime.fromtimestamp(t).isoformat(timespec="minutes")
    except OSError:
        return None


def stamp(as_of: str | None) -> str:
    """'2026-11-25T10:59:56' -> '2026-11-25 10:59'; a bare date stays."""
    if not as_of:
        return "unknown time"
    s = str(as_of).replace("T", " ")
    return s[:16] if len(s) > 10 else s


def esc(x) -> str:
    return html.escape(str(x))


def is_inr(ticker: str) -> bool:
    return ticker.upper().endswith((".NS", ".BO"))


def money(v, inr: bool) -> str:
    """Compact money for big figures. INR in crore / lakh crore, USD in M/B/T."""
    if not isinstance(v, (int, float)):
        return "n/a"
    a = abs(v)
    sign = "-" if v < 0 else ""
    if inr:
        if a >= 1e12:
            return f"{sign}₹{a / 1e12:,.2f} lakh cr"
        return f"{sign}₹{a / 1e7:,.0f} cr"
    if a >= 1e12:
        return f"{sign}${a / 1e12:,.2f}T"
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.1f}B"
    return f"{sign}${a / 1e6:,.0f}M"


def rs(inr: bool) -> str:
    return "\u20b9" if inr else "$"


def px(v, inr: bool) -> str:
    if not isinstance(v, (int, float)):
        return "n/a"
    return f"{'₹' if inr else '$'}{v:,.2f}"


def num(v, nd=1, suffix="") -> str:
    return "n/a" if not isinstance(v, (int, float)) else f"{v:,.{nd}f}{suffix}"


def pct(v, nd=1) -> str:
    return "n/a" if not isinstance(v, (int, float)) else f"{v:+.{nd}f}%"


def finish(body: list[str], as_of, source: str) -> str:
    """Join, guarantee one message, end with the as-of line. A reply that is
    too long loses trailing lines (and a dangling <pre> is closed) rather
    than failing to send."""
    foot = f"<i>as of {esc(stamp(as_of))} · {esc(source)}</i>"
    text = "\n".join(body)
    if len(text) + len(foot) + 1 > LIMIT:
        keep, used = [], len(foot) + 12
        for ln in body:
            if used + len(ln) + 1 > LIMIT:
                keep.append("…")
                break
            keep.append(ln)
            used += len(ln) + 1
        text = "\n".join(keep)
        if text.count("<pre>") > text.count("</pre>"):
            text += "</pre>"
    return f"{text}\n{foot}"


def pre(rows: list[str]) -> str:
    return "<pre>" + "\n".join(esc(r) for r in rows) + "</pre>"


# ---------------------------------------------------------------- universe
def _universe_names() -> dict:
    out = {}
    for fn in ("universe_india.csv", "universe_us.csv"):
        try:
            with open(os.path.join(ROOT, "data", fn)) as f:
                next(f, None)
                for ln in f:
                    t, _, n = ln.strip().partition(",")
                    if t:
                        out[t.upper()] = n.strip().strip('"')
        except OSError:
            continue
    return out


def dossiers() -> tuple[dict, dict]:
    """(ticker -> dossier, ticker -> as_of). The shortlist build is fresher
    than the weekly universe cache, so it wins on overlap."""
    docs, when = {}, {}
    uni = _load("lifecycle_universe.json")
    if isinstance(uni, dict):
        stamp_u = _mtime("lifecycle_universe.json")
        for t, d in uni.items():
            if isinstance(d, dict) and d.get("ticker"):
                docs[t.upper()] = d
                when[t.upper()] = stamp_u
    lc = _load("lifecycle.json")
    if isinstance(lc, dict):
        for t, d in (lc.get("assets") or {}).items():
            if isinstance(d, dict):
                docs[t.upper()] = d
                when[t.upper()] = lc.get("as_of")
    return docs, when


def known_symbols() -> dict:
    """ticker -> name over every source the terminal can answer from."""
    names = _universe_names()
    docs, _ = dossiers()
    for t, d in docs.items():
        names.setdefault(t, d.get("name") or t)
    for t in (pricecache.load(_cache_path()).get("tickers") or {}):
        names.setdefault(t.upper(), t)
    return names


def _cache_path() -> str:
    return os.path.join(OUT, "price_cache.json")


def resolve(arg: str) -> tuple[str | None, list[str]]:
    """(ticker, []) when found; (None, three closest) when not. A bare
    'RELIANCE' finds RELIANCE.NS; US tickers match as typed."""
    key = (arg or "").strip().upper()
    names = known_symbols()
    for cand in (key, key + ".NS", key + ".BO"):
        if cand in names:
            return cand, []
    base = {t: t.split(".")[0] for t in names}
    pool = sorted(set(base.values()))
    close = difflib.get_close_matches(key.split(".")[0], pool, n=3,
                                      cutoff=0.4)
    out = []
    for c in close:
        out += [t for t, b in base.items() if b == c][:1]
    if len(out) < 3:                  # also match on company name text
        low = key.lower()
        for t, n in names.items():
            if len(out) >= 3:
                break
            if low and low in str(n).lower() and t not in out:
                out.append(t)
    return None, out[:3]


def unknown_reply(arg: str, close: list[str]) -> Reply:
    names = known_symbols()
    if close:
        hint = ", ".join(f"<code>{esc(t)}</code> ({esc(names.get(t, ''))[:24]})"
                         for t in close)
        txt = f"No symbol <code>{esc(arg)}</code> in the universe. Closest: {hint}"
    else:
        txt = f"No symbol <code>{esc(arg)}</code> in the universe and nothing close."
    return Reply(finish([txt], _mtime("lifecycle.json") or dt.date.today()
                        .isoformat(), "universe lists"))


def holding_for(ticker: str) -> dict | None:
    p = _load("portfolio.json") or {}
    for pos in p.get("positions") or []:
        if str(pos.get("ticker", "")).upper() == ticker.upper():
            return pos
    return None


def cached_bars(ticker: str, allow_net: bool = True) -> tuple[list, str | None, bool]:
    """(bars, as_of, fetched_now). Cache first; one short fetch on a miss.
    A failed fetch returns no bars rather than raising: the caller says so."""
    cache = pricecache.load(_cache_path())
    ent = (cache.get("tickers") or {}).get(ticker.upper())
    if ent:
        return pricecache.bars(ent), ent.get("t") or cache.get("as_of"), False
    if not allow_net:
        return [], None, False
    try:
        p = pricecache.fetch(ticker, NET_TIMEOUT)
        try:
            pricecache.merge_one(ticker.upper(), p, _cache_path())
        except Exception:  # noqa: BLE001
            pass
        return pricecache.bars(p), p.get("t"), True
    except Exception:  # noqa: BLE001
        return [], None, False


def sma(vals: list, n: int) -> float | None:
    return sum(vals[-n:]) / n if len(vals) >= n else None


def need_arg(cmd: str, usage: str) -> Reply:
    return Reply(f"Usage: <code>/{cmd} {esc(usage)}</code>")


# ------------------------------------------------------------------- /des
def cmd_des(arg: str) -> Reply:
    if not arg:
        return need_arg("des", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    docs, when = dossiers()
    d = docs.get(t) or {}
    inr = is_inr(t)
    names = known_symbols()
    bars, bars_asof, fetched = cached_bars(t)
    pr = d.get("present") or {}
    fut = d.get("future_inputs") or {}
    last = bars[-1][1] if bars else d.get("price")
    hdr = f"<b>{esc(t)}</b> · {esc(d.get('name') or names.get(t, ''))}"
    lines = [hdr]
    if d.get("sector") or d.get("industry"):
        lines.append(esc(" · ".join(x for x in (d.get("sector"),
                                                     d.get("industry")) if x)))
    lines.append(f"Price {px(last, inr)}" + (
        f" (close {bars[-1][0]})" if bars else " (dossier price)"))
    if len(bars) >= 200:
        cl = [b[1] for b in bars[-250:]]
        lines.append(f"52-week range {px(min(cl), inr)} – {px(max(cl), inr)}"
                     " (closing prices)")
    elif isinstance(pr.get("pct_from_52w_high"), (int, float)):
        lines.append(f"{pr['pct_from_52w_high']:+.1f}% from the 52-week high")
    lines.append(f"Market cap {money(d.get('market_cap'), inr)}")
    lines.append(f"P/E {num(pr.get('pe'))} · P/B {num(pr.get('pb'))} · "
                 f"dividend yield {num(pr.get('dividend_yield_pct'), 2, '%')}")
    nxt = fut.get("next_earnings_date")
    if not nxt:
        for u in (_load("earnings.json") or {}).get("upcoming") or []:
            if str(u.get("ticker", "")).upper() == t:
                nxt = u.get("date")
                break
    lines.append(f"Next results {esc(nxt) if nxt else 'not in cache'}")
    h = holding_for(t)
    if h:
        lines.append(f"Your holding: {h.get('qty'):g} @ {px(h.get('avg_cost'), inr)}"
                     f" · {pct(h.get('unrealized_pct'))} "
                     f"({h.get('days_held')}d held)")
    if not d and not bars:
        lines.append("No dossier or price history cached, and the fetch failed.")
    if fetched:
        lines.append("<i>price history fetched now (cache miss)</i>")
    return Reply(finish(lines, when.get(t) or bars_asof or _mtime("lifecycle.json"),
                        "lifecycle dossier + price cache"))


# ------------------------------------------------------------------- /fa
def _mon(date: str) -> str:
    try:
        d = dt.date.fromisoformat(date[:10])
        return d.strftime("%b%y")
    except Exception:  # noqa: BLE001
        return str(date)[:7]


def cmd_fa(arg: str) -> Reply:
    if not arg:
        return need_arg("fa", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    docs, when = dossiers()
    d = docs.get(t)
    if not d:
        return Reply(finish([f"<b>{esc(t)}</b>: no lifecycle dossier cached "
                             "yet (the Sunday run builds the universe)."],
                            _mtime("lifecycle_universe.json"), "lifecycle dossier"))
    inr = is_inr(t)
    past, pr = d.get("past") or {}, d.get("present") or {}
    years = (past.get("years") or [])[-5:]
    n = len(years)

    def row(label, key, fmt):
        vals = (past.get(key) or [])[-n:] if n else []
        return f"{label:<10}" + "".join(f"{fmt(v):>9}" for v in vals)

    def big(v):
        return "n/a" if not isinstance(v, (int, float)) else (
            f"{v / 1e7:,.0f}" if inr else f"{v / 1e6:,.0f}")
    unit = "₹ cr" if inr else "$ M"
    rows = [f"{'':<10}" + "".join(f"{_mon(y):>9}" for y in years),
            row(f"Revenue", "revenue", big),
            row("Net inc", "net_income", big),
            row("Op mgn %", "op_margin_pct", lambda v: num(v)),
            row("Net mgn %", "net_margin_pct", lambda v: num(v))]
    if past.get("op_cash_flow"):
        rows.append(row("Op cash", "op_cash_flow", big))
    dur = d.get("durability") or {}
    comp = dur.get("components") or {}
    short = {"revenue_growth": "rev", "margin_trend": "margin",
             "profit_consistency": "profit", "leverage": "debt",
             "interest_cover": "cover", "return_on_equity": "roe",
             "valuation_vs_own": "value", "drawdown_behaviour": "drawdn"}
    comps = " · ".join(f"{short.get(k, k)} {v:+d}" for k, v in comp.items()
                           if isinstance(v, int))
    lines = [f"<b>{esc(t)}</b> financials ({unit}, annual)", pre(rows),
             f"ROE {num(pr.get('roe_pct'), 1, '%')} · D/E "
             f"{num(pr.get('debt_to_equity'), 2)} · revenue CAGR "
             f"{num(past.get('revenue_cagr_pct'), 1, '%')} · profit CAGR "
             f"{num(past.get('profit_cagr_pct'), 1, '%')}",
             f"Durability {dur.get('score', 'n/a')}/100 ({esc(dur.get('grade', 'n/a'))})"
             + (f"\n{esc(comps)}" if comps else ""),
             "EBITDA is not in the dossier; operating margin is shown instead."]
    for fl in (d.get("flags") or [])[:3]:
        lines.append(f"flag: {esc(fl)}")
    return Reply(finish(lines, when.get(t), "lifecycle dossier"))


# ------------------------------------------------------------------- /rv
def peers_of(t: str, docs: dict) -> list[dict]:
    me = docs.get(t) or {}
    ind = me.get("industry")
    if not ind:
        return []
    return [d for k, d in docs.items()
            if k != t and d.get("industry") == ind
            and is_inr(k) == is_inr(t)]


def cmd_rv(arg: str) -> Reply:
    if not arg:
        return need_arg("rv", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    docs, when = dossiers()
    me = docs.get(t)
    if not me:
        return Reply(finish([f"<b>{esc(t)}</b>: no dossier cached, so no peer "
                             "table."], _mtime("lifecycle_universe.json"),
                            "lifecycle dossiers"))
    group = [me] + peers_of(t, docs)
    if len(group) < 2:
        return Reply(finish([f"<b>{esc(t)}</b> ({esc(me.get('industry'))}): no "
                             "other same-industry name in the universe."],
                            when.get(t), "lifecycle dossiers"))

    def key(d):
        v = (d.get("present") or {}).get("pe")
        return v if isinstance(v, (int, float)) and v > 0 else 1e9
    group.sort(key=key)
    rows = [f"{'':<12}{'P/E':>6}{'P/B':>6}{'ROE%':>6}{'Gr%':>6}"]
    for d in group[:9]:
        p, pa = d.get("present") or {}, d.get("past") or {}
        g = pa.get("profit_cagr_pct")
        if g is None:
            g = pa.get("revenue_cagr_pct")
        tk = str(d.get("ticker", "")).split(".")[0][:10]
        mark = ">" if d.get("ticker", "").upper() == t else " "
        rows.append(f"{mark}{tk:<11}{num(p.get('pe')):>6}{num(p.get('pb')):>6}"
                    f"{num(p.get('roe_pct'), 0):>6}{num(g, 0):>6}")
    pos = [i for i, d in enumerate(group) if d is me][0] + 1
    lines = [f"<b>{esc(t)}</b> vs same-industry names · {esc(me.get('industry'))}",
             pre(rows),
             f"Cheapest-to-dearest P/E rank: {pos} of {len(group)}. "
             "Gr% = profit CAGR, else revenue CAGR."]
    return Reply(finish(lines, when.get(t), "lifecycle dossiers"))


# ------------------------------------------------------------------- /gp
def _matplotlib():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        return plt
    except Exception:  # noqa: BLE001
        return None


PERIODS = {"3m": 63, "6m": 126, "1y": 252}


def levels(closes: list[float]) -> tuple[float | None, float | None]:
    """Nearest swing support below and resistance above the last close.
    A swing point is the lowest/highest of a 5-bar window either side; with
    none found it falls back to the window low/high."""
    last = closes[-1]
    lows, highs = [], []
    for i in range(5, len(closes) - 5):
        w = closes[i - 5:i + 6]
        if closes[i] == min(w):
            lows.append(closes[i])
        if closes[i] == max(w):
            highs.append(closes[i])
    sup = [v for v in lows if v < last]
    res = [v for v in highs if v > last]
    support = max(sup) if sup else (min(closes) if min(closes) < last else None)
    resist = min(res) if res else (max(closes) if max(closes) > last else None)
    return support, resist


def render_chart(t: str, bars: list, n: int) -> str | None:
    plt = _matplotlib()
    if plt is None:
        return None
    seg = bars[-n:]
    allc = [b[1] for b in bars]
    xs = [b[0] for b in seg]
    cl = [b[1] for b in seg]
    fig, ax = plt.subplots(figsize=(6, 3.2))
    ax.plot(xs, cl, color="#1f2937", linewidth=1.4, label="close")
    for w, col in ((20, "#2563eb"), (50, "#f59e0b"), (200, "#dc2626")):
        if len(allc) >= w:
            ma = [sum(allc[i - w + 1:i + 1]) / w
                  for i in range(len(allc) - len(seg), len(allc))
                  if i - w + 1 >= 0]
            ax.plot(xs[-len(ma):], ma, color=col, linewidth=1, label=f"{w}DMA")
    sup, res = levels(allc[-max(n, 30):])
    if sup:
        ax.axhline(sup, color="#16a34a", linestyle=":", linewidth=1)
    if res:
        ax.axhline(res, color="#7c3aed", linestyle=":", linewidth=1)
    ax.set_title(t, fontsize=9)
    ax.legend(fontsize=6, loc="upper left")
    ax.tick_params(labelsize=6)
    fig.autofmt_xdate()
    path = os.path.join(OUT, f"terminal_gp_{re.sub(r'[^A-Z0-9]', '_', t)}.png")
    for dpi in (80, 60, 45):          # keep the image small for the phone
        fig.savefig(path, dpi=dpi)
        if os.path.getsize(path) <= PHOTO_MAX_BYTES:
            break
    plt.close(fig)
    return path if os.path.getsize(path) <= PHOTO_MAX_BYTES else None


def cmd_gp(arg: str) -> Reply:
    parts = arg.split()
    if not parts:
        return need_arg("gp", "TICKER [3m|6m|1y]")
    t, close = resolve(parts[0])
    if not t:
        return unknown_reply(parts[0], close)
    per = (parts[1].lower() if len(parts) > 1 else "6m")
    if per not in PERIODS:
        return Reply("Period must be 3m, 6m or 1y.")
    inr = is_inr(t)
    bars, as_of, fetched = cached_bars(t)
    if len(bars) < 30:
        return Reply(finish([f"<b>{esc(t)}</b>: no price history cached and "
                             "the fetch failed."], None, "price cache"))
    closes = [b[1] for b in bars]
    n = min(PERIODS[per], len(bars))
    seg = closes[-n:]
    sup, res = levels(closes[-n:])
    last = closes[-1]
    ma = {w: sma(closes, w) for w in (20, 50, 200)}
    lines = [f"<b>{esc(t)}</b> {per} · close {px(last, inr)} ({bars[-1][0]})",
             f"Range {px(min(seg), inr)} – {px(max(seg), inr)}",
             "Averages: " + " · ".join(
                 f"{w}DMA {px(v, inr) if v else 'n/a'}" for w, v in ma.items()),
             f"Nearest support {px(sup, inr) if sup else 'none in window'} · "
             f"resistance {px(res, inr) if res else 'none in window'}"]
    path = render_chart(t, bars, n)
    if path is None:
        lines.append("<i>chart unavailable (matplotlib missing); levels above</i>")
    if fetched:
        lines.append("<i>price history fetched now (cache miss)</i>")
    text = finish(lines, as_of, "price cache")
    return Reply(text, path)


# ------------------------------------------------------------------- /hp
def cmd_hp(arg: str) -> Reply:
    if not arg:
        return need_arg("hp", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    bars, as_of, fetched = cached_bars(t)
    if len(bars) < 12:
        return Reply(finish([f"<b>{esc(t)}</b>: no price history cached and "
                             "the fetch failed."], None, "price cache"))
    inr = is_inr(t)
    vols = [b[2] for b in bars]
    rows = [f"{'date':<11}{'close':>10}{'chg%':>7}{'vol x20d':>9}"]
    for i in range(len(bars) - 10, len(bars)):
        prev = bars[i - 1][1]
        avg = sum(vols[max(0, i - 20):i]) / max(1, len(vols[max(0, i - 20):i]))
        vx = vols[i] / avg if avg else None
        rows.append(f"{str(bars[i][0]):<11}{bars[i][1]:>10,.2f}"
                    f"{(bars[i][1] / prev - 1) * 100:>+7.2f}"
                    f"{(f'{vx:.2f}' if vx is not None else 'n/a'):>9}")
    lines = [f"<b>{esc(t)}</b> last 10 sessions ({'₹' if inr else '$'})",
             pre(rows)]
    if fetched:
        lines.append("<i>price history fetched now (cache miss)</i>")
    return Reply(finish(lines, as_of, "price cache"))


# ------------------------------------------------------------------ /eqs
PRESETS = ("value", "quality", "momentum", "dividend", "near52wlow", "results")


def eqs_value() -> tuple[list[str], list[str], str, str | None]:
    v = _load("value.json") or {}
    cands = v.get("candidates") or []
    rows = [f"{'':<11}{'dur':>5}{'upside%':>9}{'P/E':>6}"]
    tks = []
    for c in cands[:10]:
        tks.append(c.get("ticker"))
        fv = c.get("fair_value") or {}
        rows.append(f"{str(c.get('ticker', '')).split('.')[0][:10]:<11}"
                    f"{c.get('durability', 'n/a'):>5}"
                    f"{num(fv.get('after_tax_upside_pct'), 0):>9}"
                    f"{num((c.get('metrics') or {}).get('pe')):>6}")
    head = ("Passed the value screen (durability, own-history valuation, "
            "after-tax upside). Screen result, not a verdict.")
    if not cands:
        return [], [head, "No name passes today."], "value.json", v.get("as_of")
    return tks, [head, pre(rows)], "value.json", v.get("as_of")


def eqs_quality() -> tuple[list[str], list[str], str, str | None]:
    docs, _ = dossiers()
    c = _full_cfg().get("value") or {}
    min_d, min_roe = c.get("min_durability", 65), c.get("min_roe_pct", 15)
    rows_src = []
    for t, d in docs.items():
        sc = (d.get("durability") or {}).get("score")
        roe = (d.get("present") or {}).get("roe_pct")
        if isinstance(sc, (int, float)) and sc >= min_d and \
                isinstance(roe, (int, float)) and roe >= min_roe:
            rows_src.append((sc, roe, t))
    rows_src.sort(reverse=True)
    rows = [f"{'':<11}{'dur':>5}{'ROE%':>7}"] + [
        f"{t.split('.')[0][:10]:<11}{sc:>5}{roe:>7.1f}"
        for sc, roe, t in rows_src[:12]]
    return ([r[2] for r in rows_src[:12]],
            [f"Durability ≥ {min_d} and ROE ≥ {min_roe}% "
             f"({len(rows_src)} names).", pre(rows)],
            "lifecycle dossiers", _mtime("lifecycle_universe.json"))


def eqs_momentum() -> tuple[list[str], list[str], str, str | None]:
    sl = _load("shortlist.json") or {}
    allr = [(r.get("trade_score", 0), r) for k in ("india", "us")
            for r in sl.get(k) or []]
    allr.sort(key=lambda x: -x[0])
    rows = [f"{'':<11}{'score':>6}{'1m%':>7}{'3m%':>7}{'RSI':>5}"]
    tks = []
    for sc, r in allr[:10]:
        tks.append(r.get("ticker"))
        rows.append(f"{str(r.get('ticker', '')).split('.')[0][:10]:<11}{sc:>6.1f}"
                    f"{num(r.get('ret_1m_pct')):>7}{num(r.get('ret_3m_pct')):>7}"
                    f"{num(r.get('rsi14'), 0):>5}")
    return (tks, ["Top trade scores in today's shortlist.", pre(rows)],
            "shortlist.json", sl.get("date"))


def eqs_dividend() -> tuple[list[str], list[str], str, str | None]:
    docs, _ = dossiers()
    src = []
    for t, d in docs.items():
        y = (d.get("present") or {}).get("dividend_yield_pct")
        if isinstance(y, (int, float)) and 0 < y <= 15:   # >15% is data noise
            src.append((y, t))
    src.sort(reverse=True)
    rows = [f"{'':<11}{'yield%':>7}{'P/E':>7}"] + [
        f"{t.split('.')[0][:10]:<11}{y:>7.2f}"
        f"{num((docs[t].get('present') or {}).get('pe')):>7}"
        for y, t in src[:12]]
    return ([t for _, t in src[:12]],
            ["Highest dividend yields among cached dossiers (above 15% "
             "dropped as data noise).", pre(rows)],
            "lifecycle dossiers", _mtime("lifecycle_universe.json"))


def eqs_near52wlow() -> tuple[list[str], list[str], str, str | None]:
    cache = pricecache.load(_cache_path())
    src = []
    for t, e in (cache.get("tickers") or {}).items():
        c = e.get("c") or []
        if len(c) >= 200:
            lo = min(c[-250:])
            src.append(((c[-1] / lo - 1) * 100, t, c[-1]))
    src.sort()
    rows = [f"{'':<11}{'above low%':>11}{'close':>10}"] + [
        f"{t.split('.')[0][:10]:<11}{a:>11.1f}{c:>10,.2f}"
        for a, t, c in src[:12]]
    return ([t for _, t, _ in src[:12]],
            ["Closest to the 52-week closing low.", pre(rows)],
            "price cache", cache.get("as_of"))


def eqs_results() -> tuple[list[str], list[str], str, str | None]:
    e = _load("earnings.json") or {}
    rows, tks = [], []
    for r in e.get("reporters") or []:
        if r.get("reacted"):
            tks.append(r.get("ticker"))
            rows.append(f"{str(r.get('ticker', '')).split('.')[0][:10]:<11}"
                        f"{pct(r.get('ret_pct')):>8}{pct(r.get('rel_ret_pct')):>9}"
                        f"{num(r.get('volume_x'), 1, 'x'):>7}")
    up = []
    horizon = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    for u in e.get("upcoming") or []:
        if str(u.get("date", "")) <= horizon:
            tks.append(u.get("ticker"))
            up.append(f"{str(u.get('ticker', '')).split('.')[0][:10]:<11}"
                      f"{u.get('date')}  {u.get('timing', '')}")
    lines = ["Reported (reaction) and reporting within 7 days."]
    if rows:
        lines.append(pre([f"{'':<11}{'move':>8}{'vs index':>9}{'vol':>7}"]
                         + rows[:10]))
    if up:
        lines.append(pre(up[:10]))
    if not rows and not up:
        lines.append("Nothing reported or due in the cache.")
    return tks, lines, "earnings.json", e.get("as_of")


_EQS = {"value": eqs_value, "quality": eqs_quality, "momentum": eqs_momentum,
        "dividend": eqs_dividend, "near52wlow": eqs_near52wlow,
        "results": eqs_results}


def eqs_tickers(preset: str) -> list[str]:
    """Used by tests: the tickers a preset returns."""
    return [t for t in _EQS[preset]()[0] if t]


def cmd_eqs(arg: str) -> Reply:
    p = (arg.split()[0].lower() if arg else "")
    if p not in _EQS:
        return Reply("Screens: " + " · ".join(f"<code>/eqs {x}</code>"
                                                 for x in PRESETS))
    _, lines, src, as_of = _EQS[p]()
    return Reply(finish([f"<b>/eqs {p}</b>"] + lines, as_of, src))


# ------------------------------------------------------------------ /wei
def cmd_wei(arg: str) -> Reply:
    m = _load("market_context.json")
    if not m:
        return Reply("No market context cached yet. Run the daily screen first.")
    lines = ["<b>World</b>"]
    rows = [f"{'':<13}{'last':>11}{'1d%':>7}{'1w%':>7}"]
    for i in m.get("indices") or []:
        rows.append(f"{str(i.get('index'))[:12]:<13}{i.get('last', 0):>11,.1f}"
                    f"{num(i.get('chg_1d_pct'), 2):>7}{num(i.get('chg_1w_pct'), 2):>7}")
    lines.append(pre(rows))
    crow = [f"{'':<13}{'USD':>11}{'1d%':>7}{'1m%':>7}"]
    for c in m.get("commodities") or []:
        crow.append(f"{str(c.get('commodity'))[:12]:<13}{c.get('last_usd', 0):>11,.2f}"
                    f"{num(c.get('chg_1d_pct'), 2):>7}{num(c.get('chg_1m_pct'), 2):>7}")
    fx = _load("fx_rate.json") or {}
    if fx.get("usd_inr"):
        crow.append(f"{'USD/INR':<13}{fx['usd_inr']:>11,.3f}")
    for c in m.get("crypto") or []:
        if str(c.get("coin", "")).upper() == "BTC":
            crow.append(f"{'BTC':<13}{c.get('price_usd', 0):>11,.0f}"
                        f"{num(c.get('chg_24h_pct'), 2):>7}{num(c.get('chg_30d_pct'), 2):>7}")
    lines.append(pre(crow))
    for mk, r in (m.get("regimes") or {}).items():
        if mk == "crypto":
            continue
        b = r.get("breadth_pct")
        lines.append(f"{mk.upper()} regime: <b>{esc(r.get('state'))}</b> · "
                     f"{esc(r.get('detail', ''))}"
                     + (f" · breadth {b:.0f}%" if isinstance(b, (int, float)) else ""))
    return Reply(finish(lines, m.get("date"), "market_context.json"))


# ----------------------------------------------------------------- /most
def movers(cache: dict) -> dict:
    out = {"india": [], "us": []}
    for t, e in (cache.get("tickers") or {}).items():
        c, v = e.get("c") or [], e.get("v") or []
        if len(c) < 22 or len(v) < 22 or c[-2] <= 0:
            continue
        avg = sum(v[-21:-1]) / 20
        out["india" if is_inr(t) else "us"].append(
            (t, (c[-1] / c[-2] - 1) * 100, (v[-1] / avg) if avg else 0.0, c[-1]))
    return out


def top_movers(rows: list, n: int = 5) -> dict:
    """Gainers, losers and volume spikes of one market's movers() rows."""
    return {"gainers": sorted(rows, key=lambda r: -r[1])[:n],
            "losers": sorted(rows, key=lambda r: r[1])[:n],
            "spikes": sorted([r for r in rows if r[2] >= 1.5],
                             key=lambda r: -r[2])[:n]}


def cmd_most(arg: str) -> Reply:
    cache = pricecache.load(_cache_path())
    if not cache.get("tickers"):
        return Reply("No price cache yet. The morning screen builds it.")
    mv = movers(cache)
    lines = []
    for mk in ("india", "us"):
        rows = mv[mk]
        if not rows:
            continue
        top = top_movers(rows)
        g, l, s = top["gainers"], top["losers"], top["spikes"]
        lines.append(f"<b>{mk.upper()}</b> ({len(rows)} names)")
        tbl = [f"{'gainers':<11}{'chg%':>7}  {'losers':<11}{'chg%':>7}"]
        for i in range(5):
            gl = (f"{g[i][0].split('.')[0][:10]:<11}{g[i][1]:>+7.2f}"
                  if i < len(g) else " " * 18)
            ll = (f"{l[i][0].split('.')[0][:10]:<11}{l[i][1]:>+7.2f}"
                  if i < len(l) else "")
            tbl.append(f"{gl}  {ll}")
        lines.append(pre(tbl))
        if s:
            lines.append(pre([f"{'volume spike':<14}{'x 20d':>6}{'chg%':>8}"] + [
                f"{r[0].split('.')[0][:13]:<14}{r[2]:>6.1f}{r[1]:>+8.2f}"
                for r in s]))
    return Reply(finish(lines, cache.get("as_of"), "price cache"))


# ------------------------------------------------------------------ /eco
def cmd_eco(arg: str) -> Reply:
    wk = _load("week_ahead.json") or {}
    e = _load("earnings.json") or {}
    held = {str(p.get("ticker", "")).upper()
            for p in (_load("portfolio.json") or {}).get("positions") or []}
    lines = ["<b>This week</b>"]
    for c in (wk.get("calendar") or [])[:10]:
        lines.append(f"{'• '}{esc(c.get('day'))}: {esc(str(c.get('event'))[:150])}"
                     + (" (holding)" if c.get("holding") else ""))
    if not wk.get("calendar"):
        lines.append("No week-ahead calendar cached (the Sunday run writes it).")
    horizon = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    up = [u for u in e.get("upcoming") or []
          if str(u.get("date", "")) <= horizon]
    if up:
        lines.append("<b>Results due</b>")
        rows = [f"{str(u.get('ticker')).split('.')[0][:11]:<12}{u.get('date')}  "
                f"{u.get('timing', ''):<12}"
                f"{'held' if str(u.get('ticker', '')).upper() in held else ''}"
                for u in up[:12]]
        lines.append(pre(rows))
    return Reply(finish(lines, e.get("as_of") or _mtime("week_ahead.json"),
                        "week_ahead.json + earnings.json"))


# ------------------------------------------------------------------ /ern
def cmd_ern(arg: str) -> Reply:
    if not arg:
        return need_arg("ern", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    e = _load("earnings.json") or {}
    r = next((x for x in e.get("reporters") or []
              if str(x.get("ticker", "")).upper() == t), None)
    blk = None
    for fn in ("report.json", "report_us.json"):
        rep = _load(fn) or {}
        blk = blk or next((x for x in rep.get("results_block") or []
                           if str(x.get("ticker", "")).upper() == t), None)
    up = next((u for u in e.get("upcoming") or []
               if str(u.get("ticker", "")).upper() == t), None)
    lines = [f"<b>{esc(t)}</b> results"]
    if blk:
        lines.append(f"Quarter {esc(blk.get('quarter') or 'n/a')}: revenue "
                     f"{pct(blk.get('revenue_growth_pct'))} · operating "
                     f"profit {pct(blk.get('op_profit_growth_pct'))} · PAT "
                     f"{pct(blk.get('pat_growth_pct'))}")
        if blk.get("guidance"):
            lines.append(f"Guidance: {esc(str(blk['guidance'])[:160])}")
        lines.append(f"Stance (computed): {esc(blk.get('stance'))}")
    else:
        lines.append("No analysed result in the latest report.")
    if r:
        lines.append(f"Announced {esc(stamp(r.get('announced')))} "
                     f"({esc(r.get('timing'))}). Reaction "
                     + (f"{pct(r.get('ret_pct'))} ({pct(r.get('rel_ret_pct'))} vs "
                        f"index), volume {num(r.get('volume_x'), 1, 'x')} average"
                        if r.get("reacted") else "not yet traded"))
    elif not blk:
        lines.append("Not among the recent reporters in the cache.")
    if up:
        lines.append(f"Next results {esc(up.get('date'))} ({esc(up.get('timing'))})")
    return Reply(finish(lines, e.get("as_of"), "earnings.json + report.json"))


# ------------------------------------------------------------------- /n
_NOISE = {"limited", "ltd", "ltd.", "inc", "inc.", "corporation", "corp",
          "company", "co", "the", "india", "indian", "of", "and", "&", "plc",
          "holdings", "group", "industries", "technologies", "services"}


def name_terms(t: str, name: str) -> list[str]:
    base = t.split(".")[0]
    terms = [base]
    toks = [w for w in re.split(r"[\s,]+", name or "") if w]
    keep = [w for w in toks if w.lower().strip(".") not in _NOISE]
    if keep:
        terms.append(keep[0])
        if len(keep) > 1:
            terms.append(" ".join(keep[:2]))
    return [x for x in dict.fromkeys(terms) if len(x) >= 3]


def cmd_n(arg: str) -> Reply:
    if not arg:
        return need_arg("n", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    m = _load("market_context.json") or {}
    docs, _ = dossiers()
    nm = (docs.get(t) or {}).get("name") or known_symbols().get(t, "")
    terms = name_terms(t, nm)
    pats = [re.compile(rf"\b{re.escape(x)}\b", re.I) for x in terms]
    hits = [h for h in m.get("headlines") or []
            if any(p.search(str(h.get("title", ""))) for p in pats)]
    lines = [f"<b>{esc(t)}</b> headlines (cached feeds)"]
    for h in hits[:8]:
        lines.append(f"• {esc(str(h.get('title'))[:170])} "
                     f"<i>({esc(str(h.get('source'))[:24])})</i>")
    if not hits:
        lines.append(f"None of the {len(m.get('headlines') or [])} cached "
                     "headlines mention it.")
    return Reply(finish(lines, m.get("date"), "market_context.json headlines"))


# ----------------------------------------------------------------- /port
def cmd_port(arg: str) -> Reply:
    r = _load("risk.json")
    if not r:
        return Reply("No risk analysis cached yet (it runs with the daily report).")
    lines = [f"<b>Portfolio</b> · value ₹{r.get('portfolio_value', 0):,.0f} "
             f"· {r.get('position_count')} positions",
             f"Volatility {num(r.get('annualised_vol_pct'))}% a year · "
             f"VaR 95% 1-day {num(r.get('var95_daily_pct'), 2)}% "
             f"(₹{abs(r.get('var95_daily_amt') or 0):,.0f}) · 99% "
             f"{num(r.get('var99_daily_pct'), 2)}%",
             f"Effective bets {num(r.get('effective_bets'))} · diversification "
             f"{num(r.get('diversification_ratio'), 2)}× · worst day (1y) "
             f"{num(r.get('worst_day_1y_pct'), 2)}%"]
    rows = [f"{'':<12}{'weight%':>8}{'risk%':>7}{'vol%':>6}"]
    for c in (r.get("risk_contribution") or [])[:8]:
        rows.append(f"{str(c.get('ticker')).split('.')[0][:11]:<12}"
                    f"{num(c.get('weight_pct')):>8}{num(c.get('risk_pct')):>7}"
                    f"{num(c.get('vol_pct'), 0):>6}")
    lines.append(pre(rows))
    fr = r.get("factor_risk_share_pct") or {}
    if fr:
        lines.append("Factor share of risk: " + " · ".join(
            f"{k} {v:.0f}%" for k, v in sorted(fr.items(), key=lambda x: -x[1])[:5]))
    if r.get("model_r2") is not None:
        lines.append(f"Model R² {r['model_r2']}")
    sc = r.get("scenarios") or []
    if sc:
        lines.append(pre([f"{s.get('scenario', '')[:26]:<27}{s.get('portfolio_pct'):>+6.1f}%"
                          f"{s.get('portfolio_amt', 0):>9,.0f}" for s in sc[:6]]))
    return Reply(finish(lines, r.get("as_of"), "risk.json"))


# ------------------------------------------------------------------ /dvd
DIV_CACHE_DAYS = 7


def _fetch_dividends(ticker: str) -> list[tuple[str, float]]:
    import yfinance as yf
    s = yf.Ticker(ticker).dividends
    return [(str(i.date()), float(v)) for i, v in s.items()]


def dividends_for(ticker: str) -> tuple[list, str | None, bool]:
    path = os.path.join(OUT, "dividends_cache.json")
    try:
        with open(path) as f:
            cache = json.load(f)
    except Exception:  # noqa: BLE001
        cache = {}
    ent = cache.get(ticker)
    if ent:
        try:
            age = (dt.datetime.now() - dt.datetime.fromisoformat(ent["t"])).days
            if age <= DIV_CACHE_DAYS:
                return ent["rows"], ent["t"], False
        except Exception:  # noqa: BLE001
            pass
    try:
        rows = _fetch_dividends(ticker)
    except Exception:  # noqa: BLE001
        return (ent or {}).get("rows", []), (ent or {}).get("t"), None
    now = dt.datetime.now().isoformat(timespec="minutes")
    cache[ticker] = {"t": now, "rows": rows}
    try:
        with open(path, "w") as f:
            json.dump(cache, f)
    except OSError:
        pass
    return rows, now, True


def cmd_dvd(arg: str) -> Reply:
    if not arg:
        return need_arg("dvd", "TICKER")
    t, close = resolve(arg.split()[0])
    if not t:
        return unknown_reply(arg.split()[0], close)
    docs, when = dossiers()
    y = (docs.get(t, {}).get("present") or {}).get("dividend_yield_pct")
    rows, as_of, fresh = dividends_for(t)
    inr = is_inr(t)
    lines = [f"<b>{esc(t)}</b> dividends · yield {num(y, 2, '%')} (dossier)"]
    if rows:
        last12 = dt.date.today() - dt.timedelta(days=365)
        ttm = sum(v for d, v in rows if d >= last12.isoformat())
        lines.append(f"Paid in the last 12 months: {px(ttm, inr)} per share")
        lines.append(pre([f"{d}  {v:>9.2f}" for d, v in rows[-8:][::-1]]))
        if fresh:
            lines.append("<i>history fetched now (cache miss)</i>")
    elif fresh is None:
        lines.append("History is not cached and the fetch failed.")
    else:
        lines.append("No dividends on record.")
    return Reply(finish(lines, as_of or when.get(t), "dividend cache / yfinance"))


# ------------------------------------------------------------------ /ask
def _ask_log_path() -> str:
    return os.path.join(OUT, "ask_log.json")


def ask_used_today() -> int:
    try:
        with open(_ask_log_path()) as f:
            return int(json.load(f).get(dt.date.today().isoformat(), 0))
    except Exception:  # noqa: BLE001
        return 0


def _run_claude(cmd: list[str], env: dict) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=240,
                       env=env, cwd=ROOT)
    return (r.stdout or "").strip()


def cmd_ask(arg: str) -> Reply:
    c = cfg()
    if not c.get("ask_enabled"):
        return Reply("<code>/ask</code> is off (terminal.ask_enabled: false). "
                     "It is the only terminal command that uses Claude (Pro "
                     "usage).")
    parts = arg.split(None, 1)
    if len(parts) < 2:
        return need_arg("ask", "TICKER question")
    limit = int(c.get("ask_daily_limit", 5))
    used = ask_used_today()
    if used >= limit:
        return Reply(f"<code>/ask</code> limit reached: {used}/{limit} today.")
    t, close = resolve(parts[0])
    if not t:
        return unknown_reply(parts[0], close)
    # count first: a crashed call must not become an unlimited loop
    try:
        log = json.load(open(_ask_log_path()))
    except Exception:  # noqa: BLE001
        log = {}
    today = dt.date.today().isoformat()
    log = {today: int(log.get(today, 0)) + 1}
    with open(_ask_log_path(), "w") as f:
        json.dump(log, f)
    prompt = (f"Answer in at most 120 words, with sources, about {t}: "
              f"{parts[1][:400]}. Facts only, no buy or sell wording. Use "
              "WebSearch and the files in out/ (Read). Do not write files.")
    cmd = ["claude", "-p", prompt, "--model", str(c.get("ask_model", "haiku")),
           "--allowedTools", "WebSearch,Read", "--max-turns", "6"]
    env = dict(os.environ, MS_HEADLESS="1")
    env.pop("ANTHROPIC_API_KEY", None)
    try:
        ans = _run_claude(cmd, env)
    except Exception as e:  # noqa: BLE001
        return Reply(f"/ask failed: {esc(str(e)[:120])}")
    if not ans:
        return Reply("/ask returned nothing (usage limit or model error).")
    foot = (f"<i>Used Pro usage · {log[today]}/{limit} today · "
            f"{esc(c.get('ask_model'))}</i>")
    return Reply(f"{esc(ans[:900])}\n{foot}")


# ----------------------------------------------------------------- router
COMMANDS = {
    "des": cmd_des, "fa": cmd_fa, "rv": cmd_rv, "gp": cmd_gp, "hp": cmd_hp,
    "eqs": cmd_eqs, "wei": cmd_wei, "most": cmd_most, "eco": cmd_eco,
    "ern": cmd_ern, "n": cmd_n, "port": cmd_port, "dvd": cmd_dvd,
    "ask": cmd_ask,
}
# Commands that read only; /ask spends usage but still writes no ledger
READ_ONLY = set(COMMANDS)


def is_terminal(text: str) -> bool:
    w = (text or "").strip().split()
    return bool(w) and w[0].split("@")[0].lstrip("/").lower() in COMMANDS \
        and w[0].startswith("/")


def answer(text: str) -> Reply | None:
    """None when `text` is not a terminal command. Never raises: a broken
    cache file degrades one reply, not the listener."""
    if not is_terminal(text):
        return None
    parts = text.strip().split(None, 1)
    name = parts[0].split("@")[0].lstrip("/").lower()
    try:
        return COMMANDS[name](parts[1].strip() if len(parts) > 1 else "")
    except Exception as e:  # noqa: BLE001
        return Reply(f"/{name} failed: {esc(str(e)[:160])}")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("usage: terminal.py " + "|".join(COMMANDS) + " [args]")
        sys.exit(1)
    r = answer("/" + " ".join(sys.argv[1:]))
    print(html.unescape(re.sub(r"<[^>]+>", "", r.text)))
    if r.photo:
        print(f"[chart: {r.photo}]")
