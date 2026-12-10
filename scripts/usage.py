#!/usr/bin/env python3
"""
Usage log: what a run costs, so optimisation is measured and not guessed.

One line per run is appended to out/usage.jsonl:

  {"kind": "india", "date": "...", "wall_s": 463, "ok": true,
   "stages": [{"name": "screener", "s": 291, "rc": 0, "requests": 30,
               "rows": 9000, "net_bytes": 4100000}, ...],
   "claude": {"calls": 1, "turns": 31, "input_tokens": ..., "output_tokens": ...,
              "cache_read": ..., "cache_write": ..., "cost_usd": ...,
              "duration_ms": ..., "model": "...", "max_turns": 40,
              "hit_turn_cap": false},
   "output": {"candidates": 5, "published": 0, "holdings": 4}}

How a run script uses it (see scripts/run_daily.sh):

  python3 scripts/usage.py begin india
  stage screener python3 scripts/screener.py ...     # shell function, times it
  python3 scripts/usage.py claude MODEL out/claude_last.json MAXTURNS
  python3 scripts/usage.py end india ok|fail

Python code that downloads calls `note(requests=, rows=)`; the figures land
on the stage that is running (environment MS_STAGE).

Bytes: yfinance does not expose them. On Linux (the phone) the stage wrapper
reads /proc/net/dev before and after; elsewhere net_bytes is null and the
log says so rather than guessing.

The CLI's JSON field names were read from a real call on this machine
(claude 2.1.x): num_turns, duration_ms, duration_api_ms, total_cost_usd,
subtype, is_error, result, and usage{input_tokens, output_tokens,
cache_read_input_tokens, cache_creation_input_tokens}.

  python3 scripts/usage.py show        # last 10 runs and averages
  python3 scripts/usage.py line [N]    # the weekly one-liner
  python3 scripts/usage.py turns KIND   # right-sized --max-turns
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import load as load_config  # noqa: E402  (config.yaml + config.local.yaml)
OUT = os.path.join(ROOT, "out")
LOG = "usage.jsonl"
RUN = "usage_run.json"
KEEP_LINES = 400                  # ~ a year of runs; the file stays small


def _p(name: str, out: str | None = None) -> str:
    return os.path.join(out or OUT, name)


def _read(path: str, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def _write(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


# ---------------------------------------------------------------- recording
def begin(kind: str, out: str | None = None) -> None:
    os.makedirs(out or OUT, exist_ok=True)
    _write(_p(RUN, out), {"kind": kind, "t0": dt.datetime.now().timestamp(),
                          "stages": [], "claude": []})


def note(requests: int = 0, rows: int = 0, out: str | None = None) -> None:
    """Called by download code. Adds to the running stage; silent when no
    run is open (tests, manual use)."""
    run = _read(_p(RUN, out), None)
    if run is None:
        return
    name = os.environ.get("MS_STAGE", "other")
    net = run.setdefault("net", {})
    cur = net.setdefault(name, {"requests": 0, "rows": 0})
    cur["requests"] += int(requests)
    cur["rows"] += int(rows)
    _write(_p(RUN, out), run)


def stage(name: str, rc: int, seconds: float, net_bytes=None,
          out: str | None = None) -> None:
    run = _read(_p(RUN, out), None)
    if run is None:
        return
    net = (run.get("net") or {}).get(name, {})
    run["stages"].append({
        "name": name, "s": round(float(seconds), 1), "rc": int(rc),
        "requests": net.get("requests", 0), "rows": net.get("rows", 0),
        "net_bytes": net_bytes})
    _write(_p(RUN, out), run)


def parse_cli_json(text: str) -> dict:
    """The record of one `claude -p --output-format json` call. Tolerant: a
    CLI that printed an error or plain text yields ok=False with the raw
    start of it, never an exception (the run must not die on its own log)."""
    text = (text or "").strip()
    d = None
    for cand in (text, text.splitlines()[-1] if text else ""):
        try:
            d = json.loads(cand)
            break
        except ValueError:
            continue
    if d is None:
        return {"ok": False, "raw": text[:200]}
    if isinstance(d, list):          # some CLI versions emit an event list
        d = next((x for x in reversed(d)
                  if isinstance(x, dict) and x.get("type") == "result"), {})
    if not isinstance(d, dict) or "num_turns" not in d:
        return {"ok": False, "raw": str(d)[:200]}
    u = d.get("usage") or {}
    return {
        "ok": not d.get("is_error", False) and d.get("subtype") == "success",
        "subtype": d.get("subtype"),
        "turns": int(d.get("num_turns") or 0),
        "input_tokens": int(u.get("input_tokens") or 0),
        "output_tokens": int(u.get("output_tokens") or 0),
        "cache_read": int(u.get("cache_read_input_tokens") or 0),
        "cache_write": int(u.get("cache_creation_input_tokens") or 0),
        "cost_usd": round(float(d.get("total_cost_usd") or 0), 4),
        "duration_ms": int(d.get("duration_ms") or 0),
        "web_searches": int((u.get("server_tool_use") or {}).get(
            "web_search_requests") or 0),
    }


def claude(model: str, path: str, max_turns: int = 0,
           out: str | None = None) -> dict:
    run = _read(_p(RUN, out), None)
    try:
        with open(path) as f:
            text = f.read()
    except OSError:
        text = ""
    rec = parse_cli_json(text)
    rec["model"] = model
    rec["max_turns"] = int(max_turns or 0)
    rec["hit_turn_cap"] = (rec.get("subtype") == "error_max_turns" or (
        bool(max_turns) and rec.get("turns", 0) >= int(max_turns)))
    if run is not None:
        run["claude"].append(rec)
        _write(_p(RUN, out), run)
    return rec


def _claude_total(calls: list) -> dict:
    ok = [c for c in calls if c.get("turns") is not None and "raw" not in c]
    if not ok:
        return {"calls": len(calls), "turns": 0, "tokens": 0}
    last = ok[-1]               # the call that produced the report
    toks = (last["input_tokens"] + last["output_tokens"]
            + last["cache_read"] + last["cache_write"])
    return {"calls": len(calls), "turns": sum(c["turns"] for c in ok),
            "input_tokens": sum(c["input_tokens"] for c in ok),
            "output_tokens": sum(c["output_tokens"] for c in ok),
            "cache_read": sum(c["cache_read"] for c in ok),
            "cache_write": sum(c["cache_write"] for c in ok),
            "tokens": sum(c["input_tokens"] + c["output_tokens"]
                          + c["cache_read"] + c["cache_write"] for c in ok),
            "last_call_tokens": toks,
            "cost_usd": round(sum(c["cost_usd"] for c in ok), 4),
            "duration_ms": sum(c["duration_ms"] for c in ok),
            "model": last.get("model"), "max_turns": last.get("max_turns"),
            "hit_turn_cap": any(c.get("hit_turn_cap") for c in ok)}


def output_measures(kind: str, out: str | None = None) -> dict:
    """The three numbers that must not fall when a run gets cheaper:
    candidates researched, ideas published, holdings covered."""
    name = {"india": "report.json", "us": "report_us.json"}.get(kind)
    if not name:
        return {}
    rep = _read(_p(name, out), {})
    ideas = rep.get("ideas") or []
    fun = rep.get("funnel") or {}
    return {"candidates": int(fun.get("considered") or 0),
            "published": len(ideas),
            "holdings": len(rep.get("holdings_review") or []),
            "pre_gate": int(((fun.get("dropped_by_gate") or {})
                             .get("pre_gate")) or 0)}


def end(kind: str, ok: bool, out: str | None = None) -> dict:
    run = _read(_p(RUN, out), None)
    if run is None:
        return {}
    rec = {"kind": kind, "date": dt.date.today().isoformat(),
           "wall_s": round(dt.datetime.now().timestamp() - run["t0"], 1),
           "ok": bool(ok), "stages": run.get("stages", []),
           "claude": _claude_total(run.get("claude", [])),
           "output": output_measures(kind, out)}
    path = _p(LOG, out)
    lines = []
    try:
        with open(path) as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        pass
    lines.append(json.dumps(rec, separators=(",", ":")))
    with open(path, "w") as f:
        f.write("\n".join(lines[-KEEP_LINES:]) + "\n")
    try:
        os.remove(_p(RUN, out))
    except OSError:
        pass
    return rec


# ------------------------------------------------------------------ reading
def runs(out: str | None = None, kind: str | None = None) -> list:
    rows = []
    try:
        with open(_p(LOG, out)) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if kind is None or r.get("kind") == kind:
                    rows.append(r)
    except OSError:
        pass
    return rows


def _avg(vals: list) -> float:
    vals = [v for v in vals if isinstance(v, (int, float))]
    return sum(vals) / len(vals) if vals else 0.0


def fmt_s(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}m{s % 60:02d}s"


def fmt_tokens(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def line(n: int = 5, out: str | None = None) -> str:
    """The weekly review's one line. Empty when there is nothing logged."""
    last = [r for r in runs(out) if r.get("ok")][-n:]
    if not last:
        return ""
    cl = [r.get("claude") or {} for r in last]
    outm = [r.get("output") or {} for r in last]
    return (f"⚙️ Last {len(last)} runs: avg "
            f"{fmt_s(_avg([r['wall_s'] for r in last]))}, "
            f"{_avg([c.get('turns') for c in cl]):.0f} Claude turns, "
            f"~{fmt_tokens(_avg([c.get('tokens') for c in cl]))} tokens; "
            f"per run {_avg([o.get('published') for o in outm]):.1f} ideas, "
            f"{_avg([o.get('candidates') for o in outm]):.1f} candidates "
            f"researched, {_avg([o.get('holdings') for o in outm]):.1f} "
            f"holdings covered")


def turns_for(kind: str, default: int, min_runs: int = 5,
              out: str | None = None) -> int:
    """--max-turns right-sized to the 90th percentile of real runs plus 25%.
    Never above the configured default (this can only tighten), never below
    12, and never tightened while any recent run hit the cap: a run that was
    cut off tells nothing about how many turns it needed."""
    rs = [r for r in runs(out, kind) if r.get("ok")][-20:]
    if len(rs) < min_runs:
        return default
    if any((r.get("claude") or {}).get("hit_turn_cap") for r in rs):
        return default
    t = sorted(int((r.get("claude") or {}).get("turns") or 0) for r in rs)
    t = [x for x in t if x > 0]
    if len(t) < min_runs:
        return default
    p90 = t[min(len(t) - 1, int(0.9 * len(t)))]
    return max(12, min(default, int(round(p90 * 1.25 + 0.4999))))


def max_turns(kind: str, out: str | None = None) -> int:
    """The --max-turns for a run kind: config ceiling (usage.max_turns),
    tightened by turns_for() when usage.auto_turns is on."""
    try:
        cfg = load_config()
    except Exception:  # noqa: BLE001
        cfg = {}
    u = cfg.get("usage") or {}
    ceiling = int((u.get("max_turns") or {}).get(
        kind, {"india": 40, "us": 35, "weekly": 30}.get(kind, 35)))
    if not u.get("auto_turns", False):
        return ceiling
    return turns_for(kind, ceiling, int(u.get("auto_turns_min_runs", 5)), out)


def slowest_stages(n: int = 5, last: int = 10,
                   out: str | None = None) -> dict:
    """{kind: [(stage, avg_s, max_s, runs)]}: the `n` slowest stages per run
    kind, averaged over that kind's last `last` runs (task 12: measure
    before optimising, and fix what this table names, slowest first)."""
    res = {}
    for kind in sorted({r.get("kind") for r in runs(out) if r.get("kind")}):
        agg = {}
        for r in runs(out, kind)[-last:]:
            for st in r.get("stages") or []:
                if isinstance(st.get("s"), (int, float)):
                    agg.setdefault(st["name"], []).append(float(st["s"]))
        rows = [(name, sum(v) / len(v), max(v), len(v))
                for name, v in agg.items()]
        res[kind] = sorted(rows, key=lambda x: -x[1])[:n]
    return res


def show(out: str | None = None) -> str:
    rows = runs(out)[-10:]
    if not rows:
        return "usage: no runs logged yet (out/usage.jsonl)"
    lines = ["last runs (newest last)"]
    for r in rows:
        c = r.get("claude") or {}
        o = r.get("output") or {}
        st = {s["name"]: s["s"] for s in r.get("stages", [])}
        slow = max(st, key=st.get) if st else "-"
        lines.append(
            f"{r.get('date')} {r.get('kind'):<6} "
            f"{'ok  ' if r.get('ok') else 'FAIL'} {fmt_s(r.get('wall_s', 0)):>7} "
            f"claude {c.get('turns', 0):>3} turns "
            f"{fmt_tokens(c.get('tokens', 0)):>6} tok  "
            f"ideas {o.get('published', '-')}  cand {o.get('candidates', '-')} "
            f" hold {o.get('holdings', '-')}  slowest: {slow}")
    for kind in sorted({r.get("kind") for r in rows}):
        ks = [r for r in rows if r.get("kind") == kind and r.get("ok")]
        if ks:
            lines.append(
                f"avg {kind:<6} {fmt_s(_avg([r['wall_s'] for r in ks]))}, "
                f"{_avg([(r.get('claude') or {}).get('turns') for r in ks]):.0f}"
                f" turns, "
                f"{fmt_tokens(_avg([(r.get('claude') or {}).get('tokens') for r in ks]))}"
                f" tokens")
    for kind, rows_ in slowest_stages(out=out).items():
        if not rows_:
            continue
        lines.append(f"slowest stages, {kind} (avg of last "
                     f"{min(10, len(runs(out, kind)))} runs):")
        for name, avg, mx, nruns in rows_:
            lines.append(f"  {name:<24} avg {avg:6.1f}s  max {mx:6.1f}s  "
                         f"({nruns} runs)")
    return "\n".join(lines)


def _proc_net_bytes() -> int | None:
    """Total rx+tx bytes since boot, Linux only (phone). None elsewhere."""
    try:
        with open("/proc/net/dev") as f:
            tot = 0
            for ln in f.read().splitlines()[2:]:
                name, _, rest = ln.partition(":")
                if name.strip() == "lo":
                    continue
                v = rest.split()
                tot += int(v[0]) + int(v[8])
            return tot
    except Exception:  # noqa: BLE001
        return None


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else "show"
    if cmd == "begin":
        begin(a[1])
    elif cmd == "stage":              # stage NAME RC SECONDS [NET_BYTES]
        nb = int(a[4]) if len(a) > 4 and a[4].lstrip("-").isdigit() else None
        stage(a[1], int(a[2]), float(a[3]), nb)
    elif cmd == "netbytes":
        v = _proc_net_bytes()
        print("" if v is None else v)
    elif cmd == "claude":             # claude MODEL FILE [MAXTURNS]
        r = claude(a[1], a[2], int(a[3]) if len(a) > 3 else 0)
        print(f"[usage] claude: turns={r.get('turns')} "
              f"cost=${r.get('cost_usd')} ok={r.get('ok')}")
    elif cmd == "end":
        r = end(a[1], len(a) < 3 or a[2] == "ok")
        if r:
            print(f"[usage] {a[1]}: {fmt_s(r['wall_s'])}")
    elif cmd == "line":
        print(line(int(a[1]) if len(a) > 1 else 5))
    elif cmd == "turns":
        print(max_turns(a[1]))
    else:
        print(show())
