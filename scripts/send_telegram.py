#!/usr/bin/env python3
"""
Formats report/scorecard JSON into Telegram messages and sends them.

  send_telegram.py daily     out/report.json
  send_telegram.py weekly    out/scorecard.json + out/week_ahead.json
  send_telegram.py error "message"
  send_telegram.py alert "message"   a whole message (self-update rollback)
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
load_dotenv(os.path.join(ROOT, ".env"))

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
API = f"https://api.telegram.org/bot{TOKEN}/sendMessage"


def require_credentials() -> None:
    """Checked when we are about to SEND, not when the module is imported —
    so rendering and the test suite work on a machine with no .env."""
    if not TOKEN or not CHAT:
        print("[telegram] FATAL: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID "
              "missing from .env — nothing can be delivered.")
        sys.exit(1)

SECTION_ICON = {"trade": "⚡", "invest": "🏦", "crypto": "🪙", "short": "🔻"}
TIER_ICON = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🔴"}


def chunk_message(text: str, limit: int = 3500) -> list[str]:
    """Split on LINE boundaries, never mid-HTML-tag.

    The old code sliced raw characters every 4000 chars, which cut <b> tags
    in half and made Telegram reject the whole message with a 400
    'can't parse entities' error.
    """
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(line) > limit:              # pathological single line
            if cur:
                chunks.append(cur)
                cur = ""
            for i in range(0, len(line), limit):
                chunks.append(line[i:i + limit])
            continue
        if len(cur) + len(line) + 1 > limit:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    return chunks or [""]


def strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def send(text: str) -> bool:
    """Send to Telegram. Returns True only if EVERY chunk was delivered.

    On an HTML parse error, retries the same chunk as plain text so a
    formatting bug can never cost you the whole report.
    """
    all_ok = True
    for part in chunk_message(text):
        if not part.strip():
            continue
        ok = False
        for attempt, payload in enumerate((
            {"text": part, "parse_mode": "HTML"},
            {"text": strip_tags(part)},          # plain-text fallback
        )):
            try:
                r = requests.post(
                    API,
                    json={"chat_id": CHAT,
                          "disable_web_page_preview": True, **payload},
                    timeout=30,
                )
            except Exception as e:  # noqa: BLE001
                print(f"[telegram] NETWORK ERROR: {e}")
                break
            if r.ok:
                ok = True
                if attempt == 1:
                    print("[telegram] sent as plain text (HTML was rejected)")
                break
            print(f"[telegram] API {r.status_code}: {r.text[:300]}")
            if r.status_code == 400 and "parse" in r.text.lower():
                continue                          # try plain text
            break
        all_ok = all_ok and ok
    return all_ok


def esc(s) -> str:
    return html.escape(str(s or ""))


HEALTH_HINTS = {
    "env_file_is_not_tracked_by_git":
        "<code>.env</code> is tracked by git — your bot token is in the "
        "repo history. Run <code>git rm --cached .env</code>, commit, then "
        "rotate the token in @BotFather.",
}


def health_warning_lines(extra: list | None = None) -> list:
    """Advisory self-test warnings, carried to your phone, plus `extra`
    lines (already HTML) from the self-update and the backup check.

    These do not make today's figures wrong, which is why they did not stop
    the run — but a warning that only ever lands in a log file is a warning
    nobody reads.
    """
    names = []
    path = os.path.join(OUT, "health_warnings.txt")
    try:
        if os.path.exists(path):
            names = [n.strip() for n in open(path) if n.strip()]
    except OSError:
        names = []
    extra = [e for e in (extra or []) if e]
    if not names and not extra:
        return []
    lines = ["\n🔧 <b>SYSTEM HEALTH — needs your attention</b>"]
    lines += [f"• {e}" for e in extra]
    for n in names:
        lines.append(f"• {HEALTH_HINTS.get(n, f'self-test advisory: <code>{esc(n)}</code>')}")
    lines.append("<i>Today's numbers are unaffected — these are setup "
                 "issues. Run <code>bash scripts/doctor.sh</code> for the "
                 "exact fixes.</i>")
    return lines


def _self_update_status() -> dict:
    """out/self_update.json from TODAY's run (scripts/self_update.py), or {}.
    An older file says nothing about this run."""
    try:
        with open(os.path.join(OUT, "self_update.json")) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(d, dict) or d.get("dry_run") \
            or d.get("date") != dt.date.today().isoformat():
        return {}
    return d


def update_lines() -> list:
    """One line when this run's code changed: what it now runs."""
    u = _self_update_status().get("updated") or {}
    if not u.get("sha"):
        return []
    return [f"\n\U0001F504 Updated to <code>{esc(u['sha'])}</code> "
            f"\"{esc(u.get('subject', ''))}\""]


def self_update_health() -> list:
    """The self-update's warnings (rollback, dirty tree, no role ...)."""
    return [esc(h) for h in (_self_update_status().get("health") or [])]


def backup_health_lines(root: str | None = None,
                        env: dict | None = None) -> list:
    """The state backup (sync.sh, state.py) needs both a device role and a
    passphrase. Until both exist on the writer, the encrypted portfolio,
    compliance snapshots and lessons never reach GitHub, silently. A reader
    device (the Mac) is not expected to back anything up."""
    root = root or ROOT
    env = os.environ if env is None else env
    try:
        with open(os.path.join(root, "data", "device_role")) as f:
            role = f.read().strip().lower()
    except OSError:
        role = ""
    if role == "reader":
        return []
    if role == "writer" and env.get("STATE_PASSPHRASE"):
        return []
    return ["Your holdings are not backed up: set <code>STATE_PASSPHRASE</code>"
            " in <code>.env</code> and run: <code>echo writer &gt; "
            "data/device_role</code>"]


_LIFECYCLE_CACHE: dict | None = None


def _durability_of(ticker) -> dict | None:
    """The computed durability grade, so the card shows the machine's view
    next to the analyst's — and shows when the two disagree."""
    global _LIFECYCLE_CACHE
    if _LIFECYCLE_CACHE is None:
        try:
            with open(os.path.join(OUT, "lifecycle.json")) as f:
                _LIFECYCLE_CACHE = json.load(f).get("assets") or {}
        except Exception:  # noqa: BLE001
            _LIFECYCLE_CACHE = {}
    a = _LIFECYCLE_CACHE.get(ticker or "")
    d = (a or {}).get("durability") or {}
    return d if d.get("score") is not None else None


def inr(x) -> str:
    """Rupees with Indian digit grouping: 150000 -> 1,50,000."""
    try:
        n = int(round(float(x)))
    except (TypeError, ValueError):
        return "?"
    sign, d = ("-" if n < 0 else ""), str(abs(n))
    if len(d) > 3:
        head, tail = d[:-3], d[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        d = ",".join(parts + [tail])
    return f"{sign}\u20b9{d}"


# ------------------------------------------------- data shared with the GUI
# Sentinel Desk shows the same report blocks. The words and the rules behind
# them live here once, so the screen and the message cannot disagree.
CAPITAL_HOW = {"config": "from config", "wallet": "from wallet + portfolio",
               "portfolio": "from portfolio value", "fallback": "assumed"}
STAGE_LABELS = {"regime": "market trend", "lesson": "learned lesson",
                "theme_cap": "theme full", "catalyst": "waiting on event",
                "valuation": "too expensive", "geometry": "no sane levels",
                "news": "news risk", "other": "other"}
STAGE_LABELS_US = {"regime": "US trend", "lesson": "learned lesson",
                   "sector_cap": "sector full", "catalyst": "waiting on event",
                   "valuation": "too expensive", "geometry": "no sane levels",
                   "news": "news risk", "fx_cost": "edge too thin after FX",
                   "other": "other"}
STAGE_LABELS_WEEK = {"regime": "market trend", "lesson": "learned lessons",
                     "theme_cap": "theme limits",
                     "catalyst": "waiting on events", "valuation": "valuation",
                     "geometry": "no sane levels", "news": "news risk",
                     "other": "other"}
GATE_SHORT = {"pre_gate": "no setup could pass at this volatility",
              "classification": "label vs horizon",
              "geometry": "unreachable levels",
              "post_earnings": "post-earnings rules not met",
              "stop_cap": "stop too wide", "value": "value rules not met",
              "us_section": "US section switched off",
              "net_rr": "weak reward after costs",
              "net_edge": "profit too small after tax",
              "portfolio_full": "book full", "other": "other"}
# the weekly line never labelled post-earnings drops; kept as it was
GATE_WEEKLY = {"pre_gate": "no setup could pass at this volatility",
               "classification": "label vs horizon",
               "geometry": "unreachable levels", "stop_cap": "stop too wide",
               "net_rr": "weak reward after costs",
               "net_edge": "profit too small after tax",
               "value": "value rules not met",
               "us_section": "US section switched off",
               "portfolio_full": "book full", "other": "other"}
GLOBAL_WINDOW_MAX_PCT = 2.0


def cheap_etfs(intl: dict | None) -> list:
    """India-listed global ETFs trading close enough to NAV to be buyable."""
    return [p for p in ((intl or {}).get("etf_premiums") or [])
            if p.get("premium_pct") is not None
            and p["premium_pct"] <= GLOBAL_WINDOW_MAX_PCT]


def funnel_verdict(fw: dict) -> str:
    """Was a quiet week the market's doing or the filters'?"""
    c = fw.get("day_causes") or {}
    sys_days = c.get("filter", 0)
    mkt_days = c.get("judgment", 0) + c.get("empty", 0)
    if fw["published"] == 0 and sys_days > mkt_days:
        return ("mostly SYSTEM-driven: ideas were found but filters "
                "removed them. A rule may be too strict \u2014 review it.")
    if fw["published"] == 0:
        return ("mostly MARKET-driven: Claude found nothing worth "
                "buying. Silence is the correct output here.")
    return f"{fw['published']} idea(s) cleared every check."


def health_verdict(sc: dict) -> str:
    """The weekly review's plain-language verdict on the current ruleset."""
    ep = sc.get("epoch_stats") or {}
    er, n = ep.get("expectancy_r"), ep.get("closed", 0)
    if er is None or n < 3:
        return (f"too early to judge \u2014 only {n} closed call(s) under "
                    f"{sc.get('epoch', '')}. Need ~20 before the verdict "
                    f"means anything.")
    if er >= 0.3:
        return "healthy \u2014 edge is positive after risk"
    if er >= 0:
        return ("flat \u2014 wins aren't paying for losses yet; watch "
                "avg-loss size vs avg-win size")
    return ("negative \u2014 the system is currently destroying value; "
            "review lessons.md and cut position count")


def fmt_capital_line(rep: dict) -> list:
    """One line with the planning capital, so no two parts of a report can
    disagree about how much money the owner has. All numbers are Python's
    (plan.effective_capital); this only formats."""
    cap = rep.get("capital")
    if not cap:
        try:
            with open(os.path.join(OUT, "capital.json")) as f:
                cap = json.load(f)
        except Exception:  # noqa: BLE001
            return []
    if not cap.get("capital_inr"):
        return []
    how = CAPITAL_HOW.get(cap.get("source"), "")
    parts = [f"\U0001F4BC Planning capital {inr(cap['capital_inr'])} ({how})",
             f"invested {inr(cap.get('invested_inr', 0))}"]
    if cap.get("cash_inr") is not None:
        parts.append(f"cash {inr(cap['cash_inr'])}")
    parts.append(f"unallocated {inr(cap.get('unallocated_inr', 0))}")
    lines = [" \u00b7 ".join(parts)]
    if cap.get("source") in ("portfolio", "fallback"):
        lines.append(
            f"<i>Planning capital = portfolio value "
            f"({inr(cap['capital_inr'])}). Set capital.investable_inr in "
            f"config.yaml to plan with your real budget.</i>")
    return lines


def _short_levels(i: dict) -> str:
    cur = "\u20b9" if i.get("currency", "INR") == "INR" else "$"
    z = i.get("entry_zone") or []
    lo = z[0] if z else "?"
    hi = z[1] if len(z) > 1 else lo
    zone = f"{cur}{lo}" if lo == hi else f"{cur}{lo}\u2013{hi}"
    net = i.get("net_target_pct")
    return (f"{esc(i.get('ticker'))} \u00b7 {esc(i.get('action', 'BUY'))} "
            f"{zone} \u00b7 "
            + (f"SL {i.get('stop_loss')}" if i.get("stop_loss") is not None
               else "no stop") + " \u00b7 "
            f"T {i.get('target_1', '?')}"
            + (f" \u00b7 net {net:+.1f}%" if isinstance(net, (int, float))
               else ""))


def fmt_your_call(rep: dict) -> list:
    """Ideas that failed a QUALITY gate, shown but never endorsed. Owner's
    choice: the system would not take these; here is the one rule each
    failed. Empty in strict mode (costs.py leaves the list empty)."""
    nms = rep.get("near_misses") or []
    if not nms:
        return []
    lines = ["\n\U0001F5F3 <b>YOUR CALL \u2014 the system would NOT take "
             "these, here is why</b>"]
    for k, nm in enumerate(nms):
        mark = "\u2514" if k == len(nms) - 1 else "\u251c"
        lines.append(f"{mark} {_short_levels(nm)} \u00b7 failed: "
                     f"{esc(nm.get('failed_rule', ''))}")
    lines.append("<i>Not endorsed, tracked as paper calls. "
                 "<code>/card TICKER</code> for the full card.</i>")
    return lines


def fmt_value_card(i: dict) -> str:
    """The value card. Every number is Python's (costs.price_value_idea);
    the words (why cheap, trap check, moat, management, thesis-break) are
    the analyst's."""
    v = i.get("value") or {}
    dg = v.get("durability")
    lines = [f"\n\U0001F48E <b>VALUE \u00b7 {esc(i.get('ticker'))}</b>"
             + (f" \u00b7 durability {dg}/100" if dg is not None else "")
             + (f" \u2014 {esc(i.get('name'))}" if i.get("name") else "")]
    if v.get("price") is not None:
        sec = (f", sector {v['sector_pe']}" if v.get("sector_pe")
               else " (sector median unavailable)")
        lines.append(
            f"\u251c Price {inr(v['price'])} \u00b7 fair value "
            f"{inr(v['fair_low'])}\u2013{inr(v['fair_high'])} "
            f"(own median P/E {v.get('own_median_pe')}{sec})")
        if v.get("cyclical"):
            lines.append(
                f"├ <i>cyclical — normalised EPS</i>"
                + (f" ({v['eps_used']:g}, the average of the years on file)"
                   if isinstance(v.get("eps_used"), (int, float)) else ""))
        if v.get("adjusted"):
            o = v.get("original_fair") or {}
            lines.append(
                f"\u251c <i>Analyst adjusted the range (system's own: "
                f"{inr(o.get('low'))}\u2013{inr(o.get('high'))}): "
                f"{esc(v.get('adjust_reason', ''))}</i>")
        lines.append(
            f"\u251c Upside to midpoint {v['upside_pct']:+.0f}% \u00b7 after "
            f"LTCG tax \u2248 {v['after_tax_upside_pct']:+.0f}% \u00b7 "
            f"horizon 1\u20133 years")
    trap = str(i.get("trap_risk") or "").lower()
    lines.append(f"\u251c Why it's cheap: {esc(i.get('why_cheap', '?'))} "
                 f"\u00b7 Trap risk: {esc(trap or '?')}"
                 + (f" \u2014 {esc(i['trap_reason'])}"
                    if i.get("trap_reason") else ""))
    if i.get("moat") or i.get("management"):
        lines.append(f"\u251c Moat: {esc(i.get('moat', '?'))} \u00b7 "
                     f"Management: {esc(i.get('management', '?'))}")
    tr = v.get("tranches") or []
    if tr:
        parts = []
        for t in tr:
            if t.get("drop_pct", 0) == 0:
                parts.append(f"{inr(t['amount_inr'])} now")
            else:
                parts.append(f"{inr(t['amount_inr'])} at {inr(t['level'])} "
                             f"(\u2212{t['drop_pct']:g}%)")
        lines.append(f"\u251c Buy in {len(tr)} parts: " + " \u00b7 ".join(parts)
                     + f" \u2014 each part also fires after "
                       f"{v.get('tranche_days', 30)} days, whichever comes "
                       f"first")
    lines.append(f"\u251c Exit if: {esc(i.get('thesis_break', '?'))}")
    if i.get("value_cap_flag"):
        lines.append(f"\u251c \u2696\ufe0f <i>{esc(i['value_cap_flag'])}</i>")
    ia = v.get("index_alt") or {}
    er = ia.get("expense_ratio_pct")
    lines.append(
        f"\u2514 Index alternative: NIFTY 50 index fund, same "
        f"{inr(ia.get('amount_inr', v.get('planned_inr', 0)))} in "
        f"{ia.get('tranches', len(tr) or 3)} parts"
        + (f" (expense ratio {er:g}%)" if isinstance(er, (int, float))
           else "")
        + ". One stock adds company risk; the index is the lowest-risk way "
          "to own a recovery.")
    if i.get("thesis"):
        lines.append(f"\U0001F4CC {esc(i['thesis'])}")
    return "\n".join(lines)


def fmt_rebalance_lines() -> list:
    """Metals have no fair value, so the only honest instrument is a target
    weight. Python writes the lines (value.py); shown only past the band."""
    try:
        with open(os.path.join(OUT, "value.json")) as f:
            rows = json.load(f).get("rebalance") or []
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return []
    return (["\n\u2696\ufe0f <b>REBALANCE</b>"]
            + [f"\u2514 {esc(r.get('line', ''))}" for r in rows])


def fmt_idea(i: dict, n: int) -> str:
    if str(i.get("section")) == "value":
        return fmt_value_card(i)
    # Every field here is read DEFENSIVELY on purpose: a missing key must
    # degrade one line of one card, never kill the 07:15 delivery.
    section = str(i.get("section") or "trade")
    ic = SECTION_ICON.get(section, "•")
    tier = TIER_ICON.get(i.get("risk_tier", ""), "")
    cur = "₹" if i.get("currency") == "INR" else "$"
    zone = i.get("entry_zone") or []
    z_lo = zone[0] if len(zone) > 0 else i.get("current_price", "?")
    z_hi = zone[1] if len(zone) > 1 else z_lo
    lines = [
        f"\n{ic} <b>{n}. {esc(i.get('ticker'))} — {esc(i.get('name'))}</b> "
        f"[{esc(section).upper()}] {tier}{esc(i.get('risk_tier',''))}",
        f"<b>{esc(i.get('action','BUY'))}</b> @ {cur}{z_lo}–"
        f"{cur}{z_hi}  (now {cur}{i.get('current_price','?')}, "
        f"Δentry {i.get('delta_to_entry_pct','?')}%)",
        f"🎯 T1 {cur}{i.get('target_1','?')}"
        + (f" | T2 {cur}{i['target_2']}" if i.get("target_2") else "")
        + f"  (Δ {i.get('delta_to_target_pct','?')}%)",
        f"🛑 SL {cur}{i.get('stop_loss','?')}  |  "
        f"R:R {i.get('risk_reward','?')}  |  "
        f"⏱ {esc(i.get('horizon',''))}",
        f"💼 Alloc {i.get('alloc_pct','?')}% | min ₹{i.get('min_amount_inr','?')} | "
        f"Valuation: <b>{esc(i.get('valuation','?'))}</b> "
        f"({esc(i.get('valuation_basis',''))})",
    ]
    if i.get("net_target_pct") is not None:
        lines.append(
            f"🧾 Net after costs+tax: <b>{i['net_target_pct']}%</b> "
            f"(gross {i.get('gross_target_pct','?')}%, breakeven "
            f"{i.get('breakeven_move_pct','?')}%, tax "
            f"{i.get('tax_rate_applied_pct','?')}%"
            + (f", net R:R {i['net_risk_reward']}"
               if i.get("net_risk_reward") else "") + ")"
        )
    dep = i.get("deployment")
    if dep:
        lines.append(
            f"\U0001F4B8 <b>If you put in \u20b9{dep['you_spend_inr']:,.0f}:</b> "
            f"fees \u20b9{dep['entry_fees_inr']:,.0f} \u2192 "
            f"<b>\u20b9{dep['actually_invested_inr']:,.0f} invested</b>"
            + (f" = {dep['quantity']:,.4f} units" if dep.get("quantity") else "")
            + (f" | breakeven \u20b9{dep['breakeven_price']:,.2f}"
               if dep.get("breakeven_price") else ""))
        if dep.get("net_back_inr") is not None:
            lines.append(
                f"\u2502  At target: gross \u20b9{dep['at_target_gross_inr']:,.0f} "
                f"\u2212 fees \u20b9{dep['exit_fees_inr']:,.0f} \u2212 tax "
                f"\u20b9{dep['exit_tax_inr']:,.0f} = "
                f"<b>\u20b9{dep['net_back_inr']:,.0f} back</b> "
                f"(profit \u20b9{dep['net_profit_inr']:+,.0f}, "
                f"{dep['net_profit_pct']:+.1f}%)")
        if dep.get("affordable") is False:
            lines.append("\u2502  \u26a0\ufe0f Exceeds your wallet balance \u2014 "
                         "<code>/wallet</code> to check")
    # The older "money" estimate and the exact "deployment" block answer the
    # same question with slightly different numbers. Two profit figures on one
    # card is worse than one: show the exact one and suppress the estimate.
    m = None if dep else i.get("money")
    if m:
        lines.append(
            f"💰 Put in ₹{m['put_in_inr']:,} → charges ₹"
            f"{m['total_charges_inr']:,} → at target <b>+₹"
            f"{m['at_target_profit_inr']:,}</b> net | at stop "
            f"−₹{abs(m['at_stop_loss_inr']):,}"
        )
    ki = i.get("keep_it")
    if ki:
        wk = ki["days"] / 7
        span = (f"~{wk:.0f} weeks" if ki["days"] >= 10 else
                f"{ki['days']} days") if ki["days"] < 330 else \
            f"~{ki['days'] / 365:.1f} years"
        lines.append(
            f"\U0001F3E6 Or keep it: {inr(ki['amount_inr'])} in a liquid "
            f"fund for {span} \u2248 +{inr(ki['after_tax_inr'])} after tax")
    if i.get("alloc_flag"):
        lines.append(f"\u2696\ufe0f <i>{esc(i['alloc_flag'])}</i>")
    lc = i.get("lifecycle")
    if isinstance(lc, dict):
        past, pres, fut = (lc.get("past") or {}, lc.get("present") or {},
                           lc.get("future") or {})
        block = []
        if past.get("track_record"):
            block.append(f"│ <b>Past:</b> {esc(past['track_record'])}")
        if past.get("drawdown_behaviour"):
            block.append(f"│ <b>Has fallen:</b> "
                         f"{esc(past['drawdown_behaviour'])}")
        if pres.get("valuation_read"):
            block.append(f"│ <b>Now:</b> {esc(pres['valuation_read'])}")
        if pres.get("balance_sheet"):
            block.append(f"│ <b>Books:</b> {esc(pres['balance_sheet'])}")
        dg = _durability_of(i.get("ticker"))
        if dg:
            agree = pres.get("durability_agree")
            block.append(
                f"│ <b>Durability:</b> {esc(dg['grade'])} {dg['score']}/100"
                + (f" — analyst {esc(agree)}s"
                   f"{': ' + esc(pres.get('durability_comment','')) if agree == 'disagree' else ''}"
                   if agree else ""))
        if pres.get("flags_addressed") and \
                pres["flags_addressed"].lower() not in ("no flags", "none"):
            block.append(f"│ <b>Flags:</b> {esc(pres['flags_addressed'])}")
        if fut.get("drivers"):
            block.append(f"│ <b>Ahead:</b> {esc(fut['drivers'])}")
        if fut.get("what_must_go_right"):
            block.append(f"│ <b>Must go right:</b> "
                         f"{esc(fut['what_must_go_right'])}")
        if fut.get("what_would_break_it"):
            block.append(f"│ <b>Breaks if:</b> "
                         f"{esc(fut['what_would_break_it'])}")
        if fut.get("three_year_view"):
            block.append(f"│ <b>3-year view:</b> "
                         f"{esc(fut['three_year_view'])}")
        if lc.get("data_gap"):
            block.append(f"│ ⚠️ <i>{esc(lc['data_gap'])}</i>")
        if block:
            lines.append("🕰 <b>Past · Present · Future</b>")
            lines += block
    if i.get("swap_suggestion"):
        lines.append(f"🔁 <b>Swap:</b> {esc(i['swap_suggestion'])}")
    if i.get("governor_flag"):
        lines.append(f"⚠️ <i>{esc(i['governor_flag'])}</i>")
    if section == "short":
        lines.append(
            "🔻 <b>INTRADAY SHORT — must square off by 15:20 IST same day. "
            "High risk.</b>"
        )
    lines += [
        f"📌 {esc(i.get('thesis',''))}",
    ]
    if i.get("catalysts"):
        lines.append(f"⚡ Catalysts: {esc(i['catalysts'])}")
    if i.get("risks"):
        lines.append(f"⚠️ Risks: {esc(i['risks'])}")
    if i.get("sentiment"):
        lines.append(f"🗞 Sentiment: {esc(i['sentiment'])}")
    if i.get("off_groww"):
        lines.append("❗ <i>Not on Groww — execute on your crypto exchange.</i>")
    elif i.get("verify_on_groww"):
        lines.append("ℹ️ <i>US name — confirm availability on Groww first.</i>")
    return "\n".join(lines)




# ------------------------------------------------------ RESULTS JUST OUT
_STANCE_ICON = {"WATCH": "👀", "SETUP": "🎯", "QUALITY CONCERN": "⚠️",
                "NEGATIVE": "🔻", "—": "—"}


def _pct(x) -> str:
    return "n/m" if x is None else f"{x:+.0f}%"


def fmt_setup_lines(sc: dict) -> list:
    """The post_earnings line of the weekly review: shown once there is at
    least one closed call, and honest about sample size below 20."""
    st = (sc.get("by_setup") or {}).get("post_earnings")
    if not st or not st.get("closed"):
        return []
    hit = "n/a" if st["hit_rate_pct"] is None else f"{st['hit_rate_pct']}%"
    r = "n/a" if st["avg_r"] is None else f"{st['avg_r']}R"
    small = " — sample too small to conclude anything" if st.get(
        "sample_small") else ""
    return [f"\n<b>📊 Post-earnings setup</b> {st['closed']} closed "
            f"(✅{st['wins']}), hit {hit}, avg {r}{small}"]


def fmt_results_block(rep: dict, market: str) -> list:
    """The "RESULTS JUST OUT" lines for one market, from the computed
    rep["results_block"] (earnings.py enrich). Growth, stance and reaction
    are Python's; the analyst supplied only the raw quarter values.

    Also says so when the earnings feeds were blind, and never lets a held
    company's result pass without a line."""
    def mine(tk: str) -> bool:
        india = tk.endswith((".NS", ".BO"))
        return india if market == "india" else not india

    lines = [x for x in rep.get("results_block") or [] if mine(x["ticker"])]
    miss = [x for x in rep.get("results_unaddressed") or [] if mine(x["ticker"])]
    out = []
    if rep.get("earnings_blind"):
        out.append("\n⚠️ <i>Results feeds were unreachable today — fresh "
                   "results may be missing from this report.</i>")
    if not lines and not miss:
        return out
    out.append("\n📊 <b>RESULTS JUST OUT</b>")
    for x in lines:
        src = ("operations" if x.get("profit_from") in ("operations", None)
               else str(x["profit_from"]))
        head = (f"<b>{esc(x['ticker'])}</b> — {esc(x.get('quarter') or 'result')}: "
                f"revenue {_pct(x.get('revenue_growth_pct'))}, op. profit "
                f"{_pct(x.get('op_profit_growth_pct'))}, PAT "
                f"{_pct(x.get('pat_growth_pct'))} (from {esc(src)})")
        if x.get("reacted") and x.get("ret_pct") is not None:
            head += (f" · reacted {x['ret_pct']:+.1f}% ({x['ret_atr']:+.1f} "
                     f"ATR, vol {x.get('volume_x') or '?'}×, vs index "
                     f"{x['rel_ret_pct']:+.1f}%) · day "
                     f"{x.get('sessions_since', '?')} since result")
        else:
            head += " · price has not reacted yet"
        head += f" → {_STANCE_ICON.get(x['stance'], '')} <b>{esc(x['stance'])}</b>"
        if x["stance"] == "WATCH":
            head += " <i>(do not chase the jump; a pullback entry is sought)</i>"
        if x["stance"] == "QUALITY CONCERN" and x.get("quality_reason"):
            head += f" <i>({esc(x['quality_reason'])})</i>"
        if x.get("held"):
            head += " 💼 <i>you hold this</i>"
        out.append(head)
        for fl in x.get("filed_flags") or []:
            out.append(f"│ ⚠️ <i>{esc(fl)}</i>")
    for m in miss:
        out.append(f"⚠️ <b>{esc(m['ticker'])}</b> — you hold this and it just "
                   f"reported; this report has no review of the result. "
                   f"Check it before the open.")
    return out


WORLD_CHANNEL = {"fed_rates": "Fed / US rates", "dollar": "dollar",
                 "oil": "oil", "tariffs": "tariffs", "china": "China",
                 "geopolitics": "geopolitics", "rupee": "rupee / foreign flows",
                 "rbi": "RBI", "global_central_banks": "central banks",
                 "ai_tech": "tech / AI cycle", "india_policy": "India policy"}


def fmt_world_block(rep: dict) -> list:
    """The 🌍 WORLD block under the regime line: at most 3 lines, each
    event -> channel -> effect on the owner's book. The analyst writes them
    from news.json; nothing here is computed. Absent or empty: no block."""
    rows = [w for w in (rep.get("world") or []) if isinstance(w, dict)
            and (w.get("event") or w.get("effect"))][:3]
    if not rows:
        return []
    out = ["\U0001F30D <b>WORLD</b>"]
    for w in rows:
        ch = WORLD_CHANNEL.get(w.get("channel"), w.get("channel") or "?")
        out.append(f" • {esc(w.get('event', ''))} → {esc(ch)} → "
                   f"{esc(w.get('effect', ''))}")
    return out


def fmt_events_ahead(news: dict, limit: int = 8) -> list:
    """Weekly: the central-bank and US data dates from
    calendar/global_events.yaml (via news.json), shown by Python so a date
    never depends on the analyst copying it. Says so when the file needs its
    yearly update."""
    ea = (news or {}).get("events_ahead") or {}
    ev = ea.get("events") or []
    out = []
    if ev:
        out.append("\n\U0001F5D3 <b>Central banks and data</b>")
        for e in ev[:limit]:
            try:
                day = dt.date.fromisoformat(e["date"]).strftime("%a %b %d")
            except (KeyError, ValueError):
                day = str(e.get("date", "?"))
            out.append(f" • {esc(day)}: {esc(e.get('event', ''))} "
                       f"[{esc(e.get('region', ''))}]")
    if ea.get("stale"):
        out.append("⚠️ <i>calendar/global_events.yaml does not cover the "
                   "coming days: it needs its yearly update.</i>")
    return out


def fmt_ipo_block() -> list:
    """IPO section for the daily message. Affordability leads, because an
    excellent issue you cannot size is not an opportunity."""
    path = os.path.join(OUT, "ipo.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    ipos = d.get("ipos") or []
    released = [f"{a.get('name', '?')} (₹{a.get('amount_blocked', 0):,.0f}, "
                f"due {a.get('release_by', '?')})"
                for a in d.get("auto_released") or []]
    if not ipos:
        return ([f"\n🏛 <i>IPO budget freed automatically (release date "
                 f"passed): {esc(', '.join(released))}. Send /ipo released "
                 f"if that is wrong.</i>"] if released else [])
    absolute = d.get("budget_mode", "percent") == "absolute"
    V = {"APPLY (LONG TERM)": "🟢", "APPLY (LISTING GAIN)": "🟢",
         "NEUTRAL": "🟡", "AVOID": "🔴",
         "NOT SIZEABLE FOR YOU": "🚫", "NOT SIZEABLE": "🚫",
         "FUND WALLET FIRST": "👛", "BUDGET IN USE": "⏳",
         "DATA UNRELIABLE — VERIFY": "⚠️",
         "INSUFFICIENT DATA": "⚠️"}
    if absolute:
        head = (f"IPO budget ₹{d.get('max_application_inr') or 0:,.0f} "
                f"per application")
    else:
        head = (f"your capital ₹{d.get('your_capital_inr', 0):,} → max lot ₹"
                f"{d.get('max_lot_cost_inr', 0):,} at the "
                f"{d.get('concentration_cap_pct', 25)}% cap")
    lines = [f"\n🏛 <b>IPO WATCH</b> <i>({head})</i>"]
    if released:
        lines.append(f"<i>Budget freed automatically (release date passed): "
                     f"{esc(', '.join(released))}. Send /ipo released if "
                     f"that is wrong.</i>")
    for i in ipos:
        fv = i.get("verdict_final", "")
        lines.append(
            f"\n{V.get(fv, '•')} <b>{esc(i.get('name', '?'))}</b> — "
            f"<b>{esc(fv)}</b>")
        if i.get("doc_check"):
            # the two IPO cards sent after this report carry the detail
            if i.get("affordability_reason"):
                lines.append(f"└ {esc(i['affordability_reason'])} "
                             f"<i>Full card follows.</i>")
            continue
        lines.append(
            f"├ ₹{i.get('price_band_low', '?')}–{i.get('price_band_high', '?')}"
            f" | lot {i.get('lot_size', '?')} = <b>₹"
            f"{i.get('lot_cost_inr', 0):,}</b> "
            f"(<b>{i.get('pct_of_your_portfolio', 0)}%</b> of your book) | "
            f"closes {esc(i.get('close_date', '?'))}")
        if absolute and i.get("affordability_reason"):
            lines.append(f"├ {'✅' if i.get('affordable') else '🚫'} "
                         f"{esc(i['affordability_reason'])}")
            if i.get("wallet_note"):
                lines.append(f"├ 👛 {esc(i['wallet_note'])}")
            if i.get("affordable") and i.get("retail_note"):
                lines.append(f"├ 🎟 {esc(i['retail_note'])}")
            if i.get("concentration_note"):
                lines.append(f"├ ⚖️ {esc(i['concentration_note'])}")
            if not i.get("affordable"):
                lines.append("├ <i>Analysis below is for learning, not for "
                             "acting, until this clears.</i>")
        elif not i.get("affordable", True):
            lines.append(
                f"├ 🚫 One lot is {i.get('pct_of_your_portfolio', 0)}% of your "
                f"capital — far past the {d.get('concentration_cap_pct', 25)}% "
                f"cap. Analysis below is for learning, not for acting.")
        if i.get("pe_at_upper_band"):
            lines.append(
                f"├ PE {i['pe_at_upper_band']} at upper band — "
                f"<b>{esc(i.get('valuation_verdict', '?'))}</b> vs peers. "
                f"{esc(i.get('peer_comparison', ''))}")
        fresh, ofs = i.get("fresh_issue_cr"), i.get("ofs_cr")
        if fresh is not None and ofs is not None and (fresh + ofs) > 0:
            ofs_pct = round(100 * ofs / (fresh + ofs))
            note = " ⚠️ mostly promoters selling" if ofs_pct >= 60 else ""
            lines.append(f"├ Issue ₹{i.get('issue_size_cr', 0):,} Cr: "
                         f"{100 - ofs_pct}% fresh / {ofs_pct}% OFS{note}")
        if i.get("roe_pct") or i.get("debt_to_equity") is not None:
            lines.append(
                f"├ RoE {i.get('roe_pct', '?')}% | D/E "
                f"{i.get('debt_to_equity', '?')} | "
                f"{esc(i.get('pat_trend', ''))}")
        subs = []
        for k, lbl in (("qib_subscription_x", "QIB"),
                       ("hni_subscription_x", "HNI"),
                       ("retail_subscription_x", "Retail")):
            if i.get(k) is not None:
                subs.append(f"{lbl} {i[k]}x")
        if subs:
            lines.append("├ Subscribed: " + ", ".join(subs))
        if i.get("allotment_probability") is not None:
            lines.append(
                f"├ 🎲 Allotment odds ≈ "
                f"<b>{i['allotment_probability'] * 100:.1f}%</b> "
                f"(lottery when oversubscribed)")
        if i.get("gmp") is not None:
            ev = (f" | expected value ≈ ₹{i['expected_value_inr']:,.0f}"
                  if i.get("expected_value_inr") is not None else "")
            lines.append(
                f"├ 🌫 GMP ₹{i['gmp']} → implied "
                f"{i.get('gmp_implied_gain_pct', '?')}%, "
                f"<b>{i.get('net_listing_gain_pct', '?')}% net</b> after "
                f"charges + 20.8% STCG{ev}")
            lines.append(
                "│  <i>GMP is unofficial, unregulated and often manipulated "
                "— treat as weak sentiment, never a target.</i>")
        if i.get("red_flags") and i["red_flags"].lower() != "none found":
            lines.append(f"├ 🚩 {esc(i['red_flags'])}")
        if i.get("thesis"):
            lines.append(f"├ 📌 {esc(i['thesis'])}")
        if i.get("what_would_change_it"):
            lines.append(f"├ 🔄 Would change if: {esc(i['what_would_change_it'])}")
        for p in i.get("data_problems", []):
            lines.append(f"├ ⚠️ Data check: {esc(p)}")
        lines.append(f"└ Funds blocked via ASBA: ₹{i.get('funds_blocked_inr', 0):,} "
                     f"for ~5-7 days")
    return lines



# ------------------------------------------------------- IPO offer-doc card
_DOC_REASON = {
    "not_found": "no RHP or DRHP could be found",     # old log rows
    "not_looked_up": ("the document was not looked up for this name (it was "
                      "not in SEBI's recent RHP list): send /ipo doc {name} "
                      "URL"),
    "not_in_listing": "no RHP in SEBI's RHP filings from {frm} to {to}",
    "listing_unreachable": "SEBI's filing list could not be reached ({detail})",
    "ambiguous_match": ("several SEBI filings match this name: send /ipo doc "
                        "with the right link"),
    "sme_issue": "SME offer documents are filed with the exchange, not SEBI",
    "download_failed": "the download failed",
    "not_a_pdf": "the link did not return a PDF",
    "text_extraction_failed": "no text could be extracted from the PDF",
    "check_failed": "the document check itself failed",
}


def doc_reason(dc: dict, name: str = "NAME") -> str:
    """Why the offer document was not read, as HTML-safe card text."""
    st = dc.get("doc_status")
    if st == "found_late":
        url = dc.get("doc_page_url") or dc.get("doc_url")
        link = f'<a href="{esc(url)}">link</a>' if url else "no link"
        return (f"{esc(dc.get('doc_type') or 'RHP')} found after analysis "
                f"({link}); tomorrow's run reads it and checks the facts")
    text = _DOC_REASON.get(st, st or "unknown")
    return esc(text.format(name=name, frm=dc.get("listing_from") or "?",
                           to=dc.get("listing_to") or "?",
                           detail=dc.get("doc_detail") or "no response"))


def _cr_txt(x) -> str:
    try:
        return f"{float(x):,.1f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "?"


def _fv(f: dict, money: bool = False) -> str:
    """A verified fact's value for display; money is shown in Rs crore."""
    if money and f.get("value_cr") is not None:
        return f"₹{_cr_txt(f['value_cr'])} Cr"
    return f"{f.get('value')}"


def _mark(f: dict) -> str:
    if f.get("status") == "verified":
        return f"✅ verified (p.{f.get('page')})"
    return f"⚠️ unverified ({esc(f.get('reason') or 'no reason')})"


def _month(iso) -> str:
    try:
        import datetime as _dt
        return _dt.date.fromisoformat(str(iso)).strftime("%b %Y")
    except ValueError:
        return str(iso)


def _doc_read(dc: dict) -> bool:
    return dc.get("doc_status") in ("ok", "ok_drhp")


def fmt_ipo_card1(i: dict) -> str:
    """Message 1: the decision summary, readable in 30 seconds. Every figure
    here is the offer document's, or is labelled as not."""
    dc = i.get("doc_check") or {}
    facts = dc.get("facts") or {}
    ok = _doc_read(dc)
    verdict = i.get("verdict", "?")
    lines = [f"🏛 <b>{esc(i.get('name', '?'))}</b> — <b>{esc(verdict)}</b> "
             f"({esc(i.get('affordability') or i.get('verdict_final', '?'))})"]
    if dc.get("gate_reason"):
        lines.append(f"<i>Analyst said {esc(dc.get('verdict_original'))}; "
                     f"{esc(dc['gate_reason'])}</i>")
    if dc.get("matched_name"):
        lines.append(f"<i>SEBI filing matched by name: "
                     f"{esc(dc['matched_name'])}</i>")
    if not ok:
        name = i.get("name", "?")
        hint = ("" if dc.get("doc_status") in
                ("not_looked_up", "ambiguous_match", "found_late")
                else f" Send /ipo doc {esc(name)} &lt;URL&gt; to supply it.")
        lines.append(f"⚠️ Offer document not read ({doc_reason(dc, name)}) — "
                     f"verdict capped at NEUTRAL.{hint}")
    else:
        kind, date = dc.get("doc_type") or "RHP", dc.get("doc_date") or "?"
        head = (f"Checked against {kind} dated {esc(date)}"
                if kind == "RHP" else
                f"Figures from the DRHP dated {esc(date)}; the final RHP "
                f"may differ")
        lines.append(f"📄 {head} · {dc.get('facts_verified', 0)}/"
                     f"{dc.get('facts_total', 0)} facts verified · "
                     f"{dc.get('differs', 0)} differ from web")
    lot_cost = i.get("lot_cost_inr")
    lines.append(
        f"├ Band ₹{i.get('price_band_low', '?')}–{i.get('price_band_high', '?')}"
        f" · lot {i.get('lot_size', '?')} = ₹{lot_cost or 0:,} · closes "
        f"{esc(i.get('close_date', '?'))} · lists "
        f"{esc(i.get('listing_date') or '?')}")

    def good(k):
        f = facts.get(k)
        return f if f and f.get("status") == "verified" else None

    tot, fr, ofs = good("total_issue"), good("fresh_issue"), good("ofs")
    if tot and fr and ofs:
        pct = round(100 * ofs["value_cr"] / tot["value_cr"]) if tot["value_cr"] else 0
        lines.append(f"├ Issue ₹{_cr_txt(tot['value_cr'])} Cr: fresh "
                     f"₹{_cr_txt(fr['value_cr'])} / OFS "
                     f"₹{_cr_txt(ofs['value_cr'])} ({pct}% to selling "
                     f"shareholders)")
    elif i.get("issue_size_cr") is not None:
        lines.append(f"├ Issue ₹{_cr_txt(i.get('issue_size_cr'))} Cr: fresh "
                     f"₹{_cr_txt(i.get('fresh_issue_cr'))} / OFS "
                     f"₹{_cr_txt(i.get('ofs_cr'))} <i>(web, unverified)</i>")
    pe, eps = dc.get("pe_at_upper_band"), good("eps_basic")
    pe_peers = [p["pe"] for p in dc.get("peers") or []
                if p.get("status") == "verified" and p.get("pe") is not None]
    if pe is not None and eps:
        rng = (f"{min(pe_peers):g}–{max(pe_peers):g}" if pe_peers
               else "table not verified")
        lines.append(f"├ P/E at upper band <b>{pe}</b> (EPS ₹{eps['value']}, "
                     f"{kind_or(dc)} p.{eps['page']}) vs peers {rng}")
    elif i.get("pe_at_upper_band"):
        lines.append(f"├ P/E {i['pe_at_upper_band']} <i>(web figure, not "
                     f"checked against the document)</i>")
    pats = [(p, facts[f"pat.{p}"]) for p in dc.get("periods") or []
            if good(f"pat.{p}")]
    if pats:
        txt = " → ".join(_cr_txt(f["value_cr"]) for _p, f in pats)
        mg = next((c for c in dc.get("checks") or []
                   if c.get("name", "").startswith("PAT margin")), {})
        m = " → ".join(f"{v:g}%" for _p, v in mg.get("margins") or [])
        lines.append(f"├ PAT ₹{txt} Cr" + (f" · margin {m}" if m else ""))
    for pr in dc.get("pre_ipo") or []:
        if pr.get("flag"):
            lines.append(f"├ Pre-IPO: shares issued at ₹{pr['price']:g} in "
                         f"{_month(pr['date'])} → <b>{pr['markup_pct']:g}% "
                         f"markup</b> to you")
            break
    flags = [r["text"] for r in dc.get("risks") or []
             if r.get("status") == "verified"][:2]
    if not flags and i.get("red_flags") and \
            str(i["red_flags"]).lower() != "none found":
        flags = [i["red_flags"]]
    if flags:
        lines.append("├ 🚩 " + " · ".join(esc(x) for x in flags))
    lines.append(f"└ Would change if: "
                 f"{esc(i.get('what_would_change_it') or 'n/a')}")
    return "\n".join(lines)


def kind_or(dc: dict) -> str:
    return dc.get("doc_type") or "RHP"


_FACT_GROUPS = (
    ("Issue", ("price_band_low", "price_band_high", "lot_size", "total_issue",
               "fresh_issue", "ofs", "ofs_sellers", "open_date", "close_date",
               "allotment_date", "listing_date", "split_retail_pct",
               "split_qib_pct", "split_nii_pct")),
    ("Per share", ("eps_basic", "ronw_pct", "nav_per_share")),
    ("Ownership", ("promoter_pre_pct", "promoter_post_pct", "pledged_pct")),
    ("Legal", ("litigation_count", "litigation_amount",
               "contingent_liabilities")),
)
_LABEL = {
    "price_band_low": "Price band low", "price_band_high": "Price band high",
    "lot_size": "Lot size", "total_issue": "Total issue",
    "fresh_issue": "Fresh issue", "ofs": "Offer for sale",
    "ofs_sellers": "OFS sellers", "open_date": "Opens",
    "close_date": "Closes", "allotment_date": "Allotment",
    "listing_date": "Listing", "split_retail_pct": "Retail share %",
    "split_qib_pct": "QIB share %", "split_nii_pct": "NII share %",
    "eps_basic": "EPS (basic, latest FY)", "ronw_pct": "RoNW %",
    "nav_per_share": "NAV per share", "promoter_pre_pct": "Promoter pre-issue %",
    "promoter_post_pct": "Promoter post-issue %", "pledged_pct": "Pledged %",
    "litigation_count": "Litigation cases", "litigation_amount": "Litigation ₹",
    "contingent_liabilities": "Contingent liabilities",
    "gcp_amount": "General corporate purposes",
}


def fact_sheet(dc: dict) -> list:
    """[(group title, [(label, fact, is money)])] in the order the second
    Telegram card prints them. The GUI reads this too, so a fact cannot sit
    in one and be missing from the other."""
    facts = dict(dc.get("facts") or {})

    def money(f):
        return f.get("value_cr") is not None

    out, used = [], set()
    for grp, keys in _FACT_GROUPS:
        got = [k for k in keys if k in facts]
        if got:
            used.update(got)
            out.append((grp, [(_LABEL.get(k, k), facts[k], money(facts[k]))
                              for k in got]))
    objs = sorted(k for k in facts
                  if k.startswith("object.") or k == "gcp_amount")
    if objs:
        used.update(objs)
        out.append(("Use of money", [
            (facts[k].get("label") or _LABEL.get(k, k), facts[k],
             money(facts[k])) for k in objs]))
    fin = sorted(k for k in facts if k not in used and "." in k)
    if fin:
        rows = []
        for k in fin:
            metric, _, per = k.partition(".")
            rows.append((f"{metric.replace('_', ' ')} {per}", facts[k],
                         money(facts[k])))
        out.append(("Financials", rows))
    return out


def fmt_ipo_card2(i: dict) -> str:
    """Message 2: the fact sheet. Every fact with its verification mark,
    then the checks, every document-vs-web difference, GMP last."""
    dc = i.get("doc_check") or {}
    title = f"📋 <b>{esc(i.get('name', '?'))} — fact sheet</b>"
    if not _doc_read(dc):
        why = doc_reason(dc, i.get("name", "?"))
        lines = [title, f"<i>No offer document was read ({why}); nothing "
                        f"below is verified.</i>"]
    else:
        lines = [title]

    for grp, rows in fact_sheet(dc):
        lines.append(f"\n<b>{grp}</b>")
        for label, f, money in rows:
            lines.append(f"├ {esc(label)}: {esc(_fv(f, money))} {_mark(f)}")
    if dc.get("peers"):
        lines.append("\n<b>Peer table (Basis for Offer Price)</b>")
        for p in dc["peers"]:
            ok = p.get("status") == "verified"
            lines.append(
                f"├ {esc(p.get('name'))}: EPS {p.get('eps', '–')} · P/E "
                f"{p.get('pe', '–')} · RoNW {p.get('ronw', '–')} "
                + (f"✅ verified (p.{p.get('page')})" if ok else
                   f"⚠️ unverified ({esc(p.get('reason'))})"))
    for pr in dc.get("pre_ipo") or []:
        lines.append(f"├ Pre-IPO issue {esc(pr['date'])}: ₹{pr['price']:g} → "
                     f"{pr['markup_pct']:g}% markup at the upper band "
                     f"(p.{pr['page']})" + (" 🚩" if pr.get("flag") else ""))
    if dc.get("risks"):
        lines.append("\n<b>Material risks</b>")
        for r in dc["risks"]:
            lines.append(f"├ {esc(r['text'])} "
                         + (f"✅ (p.{r.get('page')})"
                            if r.get("status") == "verified" else "⚠️ unverified"))
    if dc.get("checks"):
        lines.append("\n<b>Consistency checks</b>")
        for c in dc["checks"]:
            m = {"pass": "✅ pass", "fail": "❌ FAIL", "n/a": "➖ not checkable"}
            lines.append(f"├ {esc(c['name'])}: {m.get(c['status'], c['status'])}"
                         f" — {esc(c.get('detail', ''))}")
    if dc.get("pe_at_upper_band") is not None:
        lines.append(f"├ P/E at upper band (computed by Python): "
                     f"{dc['pe_at_upper_band']}")
    diffs = [d for d in dc.get("web_vs_doc") or [] if d["status"] != "match"]
    if diffs:
        lines.append("\n<b>Document vs web</b>")
        for d in diffs:
            if d["status"] == "differs":
                lines.append(f"├ ⚠️ {esc(d['key'])}: document "
                             f"{esc(d.get('document'))} vs web "
                             f"{esc(d.get('web'))} ({esc(d.get('source'))})")
            else:
                lines.append(f"├ 🌐 {esc(d['key'])}: web only — "
                             f"{esc(d.get('web'))} ({esc(d.get('source'))})")
    for o in dc.get("overrides") or []:
        lines.append(f"├ Document overrides web — {esc(o)}")
    if i.get("gmp") is not None:
        lines.append(f"\n🌫 GMP ₹{i['gmp']} — source: "
                     f"{esc(i.get('gmp_source') or 'not stated')}")
        lines.append("<i>GMP is unofficial, unregulated and often "
                     "manipulated — treat as weak sentiment, never a "
                     "target.</i>")
    return "\n".join(lines)


def fmt_ipo_cards() -> list:
    """Two messages per live IPO that went through the document check."""
    path = os.path.join(OUT, "ipo.json")
    try:
        with open(path) as f:
            ipos = json.load(f).get("ipos") or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for i in ipos:
        if not i.get("doc_check"):
            continue
        try:
            out += [fmt_ipo_card1(i), fmt_ipo_card2(i)]
        except Exception as e:  # noqa: BLE001
            print(f"[telegram] IPO card for {i.get('name')} failed: {e}")
    return out


LITE_TEXT = "lite run \u2014 nothing needed full research today"


def lite_lines(kind: str) -> list:
    """Said on top of a lite report so it is never mistaken for a full one.
    Python writes out/lite_run.json before the run (brief.py lite), so the
    line appears even if the analyst forgets to mention it."""
    try:
        with open(os.path.join(OUT, "lite_run.json")) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    if d.get("kind") != kind or d.get("date") != dt.date.today().isoformat():
        return []
    why = "; ".join(d.get("reasons") or [])
    return [f"\n\U0001FAB6 <b>{esc(LITE_TEXT)}</b>"
            + (f"\n<i>{esc(why)}</i>" if why else "")]


def usage_lines() -> list:
    """The weekly review's one resource line, from out/usage.jsonl."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import usage
        ln = usage.line(5)
    except Exception:  # noqa: BLE001
        return []
    return [ln] if ln else []


def daily() -> None:
    with open(os.path.join(OUT, "report.json")) as f:
        rep = json.load(f)
    head = [
        f"📡 <b>MARKET SENTINEL — {esc(rep['date'])}</b>",
        f"\n🌐 <b>Regime:</b> {esc(rep.get('regime',''))}",
    ]
    head += fmt_world_block(rep)
    head[1:1] = fmt_capital_line(rep)
    for a in rep.get("exit_alerts", []):
        head.append(
            f"\n🚨 <b>EXIT ALERT — {esc(a['ticker'])}</b>: {esc(a['reason'])}"
        )
    gov = rep.get("governor", {})
    if gov and gov.get("open_count", 0) >= gov.get("cap", 99):
        if rep.get("ideas"):
            head.append(
                f"\n📚 <b>Book status:</b> {gov['open_count']} open vs cap "
                f"{gov['cap']} — new ideas below include swap suggestions; "
                f"prefer replacing over adding.")
        else:
            head.append(
                f"\n📚 <b>Book status:</b> {gov['open_count']} open vs cap "
                f"{gov['cap']} — over the limit, so this is a pruning phase: "
                f"exits first, no new slots.")
    head += update_lines()
    head += health_warning_lines(self_update_health() + backup_health_lines())
    head += lite_lines("india")
    try:
        with open(os.path.join(OUT, "market_context.json")) as f:
            _dq = json.load(f).get("data_quality", {})
        if _dq.get("news_blind"):
            head.append("\n⚠️ <i>News feeds returned nothing today — "
                        "sentiment analysis relied on web search only. "
                        "Treat conviction with extra caution.</i>")
    except Exception:  # noqa: BLE001
        pass
    try:
        ipath = os.path.join(OUT, "intl.json")
        if os.path.exists(ipath):
            with open(ipath) as f:
                _i = json.load(f)
            cheap = cheap_etfs(_i)
            if cheap:
                head.append(
                    "\n🌍 <b>GLOBAL WINDOW OPEN</b> — " + ", ".join(
                        f"{esc(p['ticker'])} at {p['premium_pct']:+.1f}% to NAV"
                        for p in cheap)
                    + ". These normally trade well above NAV; near-NAV is the "
                      "only sane time to buy one.")
    except Exception:  # noqa: BLE001
        pass
    wal = rep.get("wallet") or {}
    if wal.get("balances"):
        head.append("\n\U0001F45B <b>Wallet:</b> " + " | ".join(
            f"{c} {v:,.0f}" for c, v in wal["balances"].items()))
    hr = rep.get("holdings_review") or []
    if hr:
        V = {"HOLD": "✅", "TRIM": "✂️", "EXIT": "🚪", "REVIEW": "🔎"}
        head.append("\n💼 <b>YOUR HOLDINGS</b>")
        for h in hr:
            line = (f"{V.get(h.get('verdict'),'•')} <b>{esc(h['ticker'])}</b> "
                    f"{esc(h.get('verdict',''))} — {esc(h.get('reason',''))}")
            if h.get("tax_note"):
                line += f" 🧾 {esc(h['tax_note'])}"
            head.append(line)
    if rep.get("portfolio_note"):
        head.append(f"📐 {esc(rep['portfolio_note'])}")
    head += fmt_results_block(rep, "india")
    head += fmt_rebalance_lines()
    ideas = rep.get("ideas", [])
    fn = rep.get("funnel") or {}
    if fn and not ideas:
        cause_txt = {
            "filter": ("⚙️ <b>System-driven:</b> Claude found "
                       f"{fn.get('proposed', 0)} idea(s), but the safety "
                       "filters removed all of them."),
            "judgment": ("🌧 <b>Market-driven:</b> Claude considered "
                         f"{fn.get('considered', 0)} candidate(s) and rejected "
                         "every one on research grounds."),
            "empty": ("📭 <b>Nothing reached consideration</b> — the screen "
                      "produced no candidate worth researching."),
        }.get(fn.get("cause"), "")
        head.append(f"\n🔍 <b>WHY NO IDEAS TODAY</b> "
                    f"<i>(regime: {esc(fn.get('regime', '?'))})</i>")
        if cause_txt:
            head.append(cause_txt)
        head.append(
            f"├ Funnel: {fn.get('screened', 0)} screened → "
            f"{fn.get('considered', 0)} considered → "
            f"{fn.get('proposed', 0)} proposed → "
            f"<b>{fn.get('published', 0)} published</b>")
        for g, n in (fn.get("dropped_by_gate") or {}).items():
            head.append(f"├ ⚙️ {n} removed: {GATE_SHORT.get(g, g)}")
        for r in (rep.get("rejected_candidates") or [])[:5]:
            head.append(
                f"├ ✋ {esc(r.get('ticker', ''))} — "
                f"{STAGE_LABELS.get((r.get('stage') or '').lower(), r.get('stage', ''))}"
                f": {esc(r.get('reason', ''))}")
    if rep.get("no_trade_day") or not ideas:
        head.append(
            "\n🧘 <b>No high-conviction setups today.</b> Staying out is a "
            "position. Watchlist below."
        )
    body = [fmt_idea(i, n + 1) for n, i in enumerate(ideas)]
    body += fmt_your_call(rep)
    tail = fmt_ipo_block()
    if rep.get("watchlist"):
        tail.append("\n👀 <b>Watchlist:</b>")
        tail += [
            f" • {esc(w['ticker'])} — {esc(w['note'])}"
            for w in rep["watchlist"][:5]
        ]
    tail.append(
        "\n<i>Research automation, not SEBI-registered advice. "
        "Final decision & execution are yours.</i>"
    )
    if not send("\n".join(head + body + tail)):
        print("[telegram] ❌ DAILY REPORT WAS NOT DELIVERED (see API error "
              "above). Run: python3 scripts/send_telegram.py test")
        sys.exit(1)
    print("[telegram] daily sent ✅")
    # IPO cards go separately and never fail the report that already landed
    for card in fmt_ipo_cards():
        if not send(card):
            print("[telegram] ⚠️ an IPO card was not delivered")



def us_daily() -> None:
    """The US pre-open briefing, ~90 minutes before the NYSE bell.

    Kept separate from daily() because the two runs answer different
    questions at different times of day, and mixing them is how US names
    ended up judged on an eleven-hour-old Indian morning tape.
    """
    path = os.path.join(OUT, "report_us.json")
    if not os.path.exists(path):
        print("[telegram] no report_us.json — nothing to send")
        sys.exit(1)
    with open(path) as f:
        rep = json.load(f)

    sess = {}
    try:
        with open(os.path.join(OUT, "market_status.json")) as f:
            sess = (json.load(f).get("us_session") or {})
    except Exception:  # noqa: BLE001
        pass

    when = ""
    if sess.get("open_ist"):
        mins = sess.get("minutes_to_open")
        when = f" — opens {sess['open_ist']} IST"
        if isinstance(mins, int) and 0 < mins < 600:
            when += f", in {mins} min"
    head = [f"🗽 <b>US PRE-OPEN — {esc(rep.get('date', ''))}</b>{esc(when)}"]
    if sess.get("early_close"):
        head.append("⏱ <i>Early close today (13:00 ET) — short session, "
                    "thinner afternoon liquidity.</i>")
    head += update_lines()
    head += health_warning_lines(self_update_health())
    head += lite_lines("us")
    head[1:1] = fmt_capital_line(rep)
    head.append(f"\n🌐 <b>US tape:</b> {esc(rep.get('us_regime', ''))}")
    head += fmt_world_block(rep)
    if rep.get("macro_today"):
        head.append(f"📅 <b>Today:</b> {esc(rep['macro_today'])}")
    if rep.get("india_regime_note"):
        head.append(f"🇮🇳 <i>{esc(rep['india_regime_note'])}</i>")

    for a in rep.get("exit_alerts", []):
        head.append(f"\n🚨 <b>EXIT ALERT — {esc(a['ticker'])}</b>: "
                    f"{esc(a.get('reason', ''))}")

    hr = rep.get("holdings_review") or []
    if hr:
        V = {"HOLD": "✅", "TRIM": "✂️", "EXIT": "🚪", "REVIEW": "🔎"}
        head.append("\n💼 <b>YOUR US HOLDINGS</b>")
        for h in hr:
            line = (f"{V.get(h.get('verdict'), '•')} <b>{esc(h['ticker'])}</b> "
                    f"{esc(h.get('verdict', ''))} — {esc(h.get('reason', ''))}")
            if h.get("tax_note"):
                line += f" 🧾 {esc(h['tax_note'])}"
            head.append(line)
            if h.get("thesis_still_intact"):
                head.append(f"│ <i>{esc(h['thesis_still_intact'])}</i>")
    head += fmt_results_block(rep, "us")

    ideas = rep.get("ideas") or []
    if not ideas:
        head.append("\n🔍 <b>WHY NO US IDEAS TONIGHT</b>")
        for r in (rep.get("rejected_candidates") or [])[:5]:
            head.append(
                f"├ ✋ {esc(r.get('ticker', ''))} — "
                f"{STAGE_LABELS_US.get((r.get('stage') or '').lower(), r.get('stage', ''))}"
                f": {esc(r.get('reason', ''))}")
        head.append("\n🧘 <b>No US setup worth the FX round trip tonight.</b> "
                    "A 2% cost floor means staying out is often correct.")

    body = [fmt_idea(i, n + 1) for n, i in enumerate(ideas)]
    body += fmt_your_call(rep)
    tail = fmt_intl_block()
    tail += fmt_compliance_block()
    if rep.get("watchlist"):
        tail.append("\n👀 <b>US watchlist:</b>")
        tail += [f" • {esc(w['ticker'])} — {esc(w.get('note', ''))}"
                 for w in rep["watchlist"][:5]]
    tail.append("\n<i>US orders execute on INDmoney (LRS). Foreign holdings "
                "require Schedule FA disclosure in your ITR. Long-term needs "
                "730 days, and the ₹1.25L equity allowance does not apply.</i>")
    tail.append("<i>Research automation, not SEBI-registered advice. "
                "Final decision &amp; execution are yours.</i>")

    if not send("\n".join(head + body + tail)):
        print("[telegram] ❌ US REPORT WAS NOT DELIVERED (see API error "
              "above). Run: python3 scripts/send_telegram.py test")
        sys.exit(1)
    print("[telegram] US pre-open sent ✅")


def fmt_intl_block() -> list:
    """Global diversification section for the weekly review."""
    path = os.path.join(OUT, "intl.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    routes = d.get("routes") or []
    if not routes:
        return []
    lines = [f"\n🌍 <b>GLOBAL DIVERSIFICATION</b> "
             f"<i>(modelled on ₹{d.get('amount_modelled_inr', 0):,} = "
             f"{d.get('planned_allocation_pct', 0)}% of your capital)</i>"]
    aff = [r for r in routes if r.get("affordable")]
    for r in sorted(aff, key=lambda x: x["total_first_year_inr"])[:3]:
        star = "✅ " if r["route"] == d.get("recommended_route") else "• "
        prem = (f" (incl. ₹{r['premium_risk_inr']:,} premium risk)"
                if r.get("premium_risk_inr") else "")
        lines.append(
            f"{star}<b>{esc(r['route'])}</b> — first year ₹"
            f"{r['total_first_year_inr']:,} "
            f"({r['total_first_year_pct']}%){prem}")
    blocked = [r for r in routes if not r.get("affordable")]
    if blocked:
        lines.append("├ 🚫 Out of reach at your size: " + ", ".join(
            f"{esc(r['route'].split('(')[0].strip())} "
            f"(min ₹{r['min_investment_inr']:,})" for r in blocked))
    prems = d.get("etf_premiums") or []
    if prems:
        lines.append("├ 🏷 <b>India-listed global ETF premiums vs NAV:</b>")
        for p in prems:
            pp = p.get("premium_pct")
            icon = ("❓" if pp is None else
                    "✅" if pp <= 2 else "⚠️" if pp <= 10 else "🔴")
            if pp is None:
                lines.append(f"│  {icon} {esc(p['ticker'])}: "
                             f"{esc(p.get('verdict', ''))}")
            else:
                lines.append(
                    f"│  {icon} {esc(p['ticker'])}: <b>{pp:+.1f}%</b> "
                    f"(price {p.get('market_price')} vs NAV {p.get('nav')}) "
                    f"— {p.get('loss_if_premium_closes_pct', 0):.1f}% if it "
                    f"normalises")
        if d.get("premium_blocked"):
            lines.append(
                "│  <i>Premium is a potential loss, not a fee. Buying at "
                "+18% means losing ~15% when it closes, even if the index "
                "rises. Fund-of-funds units are created at NAV and cannot "
                "do this.</i>")
    lines.append("└ <i>Verify a fund is accepting subscriptions before "
                 "planning — SEBI's cap opens and shuts them without "
                 "notice.</i>")
    return lines



def fmt_attribution_block() -> list:
    """Separates 'the system picked badly' from 'I bought different things'."""
    path = os.path.join(OUT, "attribution.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    ft = d.get("follow_through") or {}
    fol, own = ft.get("followed", {}), ft.get("self_picked", {})
    if not (fol.get("count") or own.get("count")):
        return []

    lines = ["\n🔬 <b>ATTRIBUTION</b> <i>(whose picks are actually losing?)</i>"]
    lines.append(
        f"├ Following system calls: <b>{ft.get('follow_rate_by_value_pct', 0)}%"
        f"</b> of your money ({fol.get('count', 0)}/"
        f"{fol.get('count', 0) + own.get('count', 0)} positions)")
    for label, g in (("📡 From system calls", fol), ("✋ Your own picks", own)):
        if not g.get("count"):
            continue
        ret = (f"{g['return_pct']:+.2f}%" if g.get("return_pct") is not None
               else "n/a")
        lines.append(
            f"├ {label}: ₹{g['invested_inr']:,.0f} → "
            f"<b>₹{g['pnl_inr']:+,.0f}</b> ({ret})")
    if (fol.get("return_pct") is not None
            and own.get("return_pct") is not None):
        gap = fol["return_pct"] - own["return_pct"]
        if abs(gap) >= 1.0:
            better = "system calls" if gap > 0 else "your own picks"
            lines.append(
                f"├ 📊 {better.capitalize()} ahead by "
                f"<b>{abs(gap):.2f} points</b>")
        if ft.get("follow_rate_by_value_pct", 0) < 50:
            lines.append(
                "├ ⚠️ <i>Most of your money is not in system picks, so the "
                "scorecard below and your P&L are measuring different "
                "things — they cannot be compared directly.</i>")

    et = d.get("entry_timing") or {}
    if et.get("available"):
        lines.append(
            f"├ ⏱ Entry timing over {et['calls_measured']} calls: "
            f"<b>{et['pct_red_on_day1']}%</b> red on day one "
            f"(~50% = chance), avg day-1 {et['avg_day1_pct']:+.2f}%")
        lines.append(
            f"├ Avg worst drawdown after entry <b>{et['avg_mae_pct']:+.2f}%</b>"
            f" vs best run-up {et['avg_mfe_pct']:+.2f}% | "
            f"{et['near_stop_pct']}% came within 75% of their stop")
        be = et.get("by_epoch") or {}
        eps = list((be.get("epochs") or {}).items())
        for k, (name, e) in enumerate(eps):
            n = e.get("calls_measured", 0)
            pct = e.get("pct_red_day1")
            small = (" — sample still small"
                     if name == be.get("current") and n < 20 else "")
            lines.append(
                f"├ ⏱ Entry timing — {esc(str(name))}: "
                f"<b>{'n/a' if pct is None else str(pct) + '%'}</b> red day "
                f"one ({n} calls){small}")
        if be.get("verdict"):
            lines.append(f"├ <i>{esc(str(be['verdict']))}</i>")
        if lines[-1].startswith("├"):
            lines[-1] = "└" + lines[-1][1:]
    else:
        lines.append("└ <i>Entry-timing stats unavailable "
                     f"({esc(str(et.get('reason', 'no data')))})</i>")
    return lines



def fmt_diagnose_block() -> list:
    """Weekly: why is the portfolio at a loss? Numbers are Python's
    (attribution.diagnose); this only formats the three-line summary."""
    try:
        with open(os.path.join(OUT, "attribution.json")) as f:
            d = (json.load(f).get("diagnose") or {})
    except Exception:  # noqa: BLE001
        return []
    if not d.get("rows"):
        return []
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "attribution", os.path.join(ROOT, "scripts", "attribution.py"))
        att = ilu.module_from_spec(spec)
        spec.loader.exec_module(att)
        summary = att.diagnose_summary(d)
    except Exception:  # noqa: BLE001
        return []
    lines = ["\n\U0001F50E <b>WHY THE PORTFOLIO IS WHERE IT IS</b> "
             "<i>(market vs picks)</i>"]
    for k, ln in enumerate(summary):
        lines.append(("\u2514 " if k == len(summary) - 1 else "\u251c ")
                     + esc(ln))
    lines.append("<i>/diagnose for every holding.</i>")
    return lines


def fmt_us_sections(sc: dict) -> list:
    """Weekly: closed US calls by section, and the recommendation once 20+
    US trade calls have closed with a negative average (shadow, task 14)."""
    u = sc.get("us_by_section") or {}
    secs = u.get("sections") or {}
    if not secs:
        return []
    lines = ["\n\U0001F30E <b>US closed calls by section</b>"]
    for k, (name, st) in enumerate(secs.items()):
        mark = "\u2514" if k == len(secs) - 1 and not u.get(
            "recommendation") else "\u251c"
        lines.append(f"{mark} {esc(name)}: {st['closed']} closed, "
                     f"{st['hit_rate_pct']:g}% won, average "
                     f"{st['avg_return_pct']:+.2f}%")
    if u.get("recommendation"):
        lines.append(f"\u2514 \u26a0\ufe0f {esc(u['recommendation'])}")
    return lines


def fmt_value_book_block() -> list:
    """Weekly: each filled value tranche against NIFTY 50 since its fill.
    Judged on return vs the index, never on a hit rate."""
    try:
        with open(os.path.join(OUT, "scorecard.json")) as f:
            rows = json.load(f).get("value_book") or []
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return []
    lines = ["\n\U0001F48E <b>VALUE BOOK</b> <i>(return since each tranche "
             "filled, vs NIFTY 50)</i>"]
    try:
        with open(os.path.join(OUT, "scorecard.json")) as f:
            sc = json.load(f)
    except Exception:  # noqa: BLE001
        sc = {}
    for a in sc.get("value_alerts") or []:
        lines.append(f"\u26a0\ufe0f {esc(a.get('line', ''))}")
    for k, r in enumerate(rows):
        mark = "\u2514" if k == len(rows) - 1 else "\u251c"
        ret = (f"{r['return_pct']:+.1f}%" if r.get("return_pct") is not None
               else "n/a")
        nf = (f"{r['nifty_pct']:+.1f}%" if r.get("nifty_pct") is not None
              else "n/a")
        lines.append(f"{mark} {esc(r['ticker'])} part {r['tranche']} "
                     f"(filled {esc(r['fill_date'])}): {ret} vs NIFTY {nf}")
    return lines


def fmt_regime_state_block() -> list:
    """Weekly: day-one-red by the regime state each call was published into,
    which is how the 0.25 vs 0.5 ATR patient-entry change is judged."""
    try:
        with open(os.path.join(OUT, "attribution.json")) as f:
            by = ((json.load(f).get("entry_timing") or {})
                  .get("by_regime_state") or {})
    except Exception:  # noqa: BLE001
        return []
    if not by:
        return []
    lines = ["\n\U0001F9ED <b>DAY-ONE RED BY REGIME STATE</b>"]
    items = list(by.items())
    for k, (name, st) in enumerate(items):
        n = st.get("calls_measured", 0)
        small = " (sample small)" if n < 20 else ""
        mark = "\u2514" if k == len(items) - 1 else "\u251c"
        lines.append(f"{mark} {esc(str(name))}: <b>{st.get('pct_red_on_day1')}"
                     f"%</b> red on day one over {n} call(s){small}")
    return lines


def fmt_near_miss_block() -> list:
    """Weekly: did the ideas the gates rejected beat the published ones?"""
    try:
        with open(os.path.join(OUT, "scorecard.json")) as f:
            nm = json.load(f).get("near_misses") or {}
    except Exception:  # noqa: BLE001
        return []
    if not nm.get("verdict") or not (nm.get("near_miss") or {}).get("calls"):
        return []
    mark = "\u26a0\ufe0f " if nm.get("gate_may_be_too_strict") else ""
    return ["\n\U0001F5F3 <b>YOUR CALL ideas, tracked</b>",
            f"\u2514 {mark}{esc(nm['verdict'])}"]


def fmt_compliance_block() -> list:
    """Schedule FA obligations — only shown once foreign assets exist."""
    path = os.path.join(OUT, "compliance.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    s = d.get("status") or {}
    if not s.get("holds_foreign_assets"):
        return []
    lines = ["\n\U0001F4D1 <b>FOREIGN-ASSET COMPLIANCE</b>"]
    lines.append(
        f"├ Schedule FA is <b>required</b> — {s['foreign_position_count']} "
        f"foreign holding(s). File on ITR-2 or ITR-3.")
    lines.append(
        f"├ Reporting window: <b>{esc(s.get('reporting_period', ''))}</b> "
        f"— note this is the calendar year, not the financial year")
    lines.append(
        f"├ Peak value tracked from {s.get('days_recorded_this_year', 0)} "
        f"days of price history | aggregate peak ₹"
        f"{s.get('aggregate_peak_inr', 0):,.0f}")
    if s.get("above_penalty_threshold"):
        lines.append(
            "├ ⚠️ Above the ₹20 lakh aggregate threshold — Black Money "
            "Act penalties can apply to non-disclosure")
    if s.get("days_to_itr_due") is not None and s.get("reminder_active"):
        lines.append(f"├ ⏰ ITR due {esc(s.get('itr_due_date', ''))} "
                     f"({s['days_to_itr_due']} days)")
    fa = (d.get("schedule_fa") or {}).get("holdings") or []
    for h in fa[:4]:
        lines.append(
            f"│  {esc(h['ticker'])}: initial ₹{h['initial_value_inr']:,.0f} | "
            f"peak ₹{h['peak_value_inr']:,.0f} ({esc(h['peak_date'])}) | "
            f"closing ₹{h['closing_value_inr']:,.0f}")
    lines.append(
        f"└ LRS headroom this FY: ${s.get('lrs_headroom_usd', 0):,.0f} of "
        f"${s.get('lrs_limit_usd', 0):,}. <i>Figures approximate — filing "
        f"needs SBI TT rates. Not tax advice.</i>")
    return lines


def weekly() -> None:
    with open(os.path.join(OUT, "scorecard.json")) as f:
        sc = json.load(f)
    msg = [f"📊 <b>WEEKLY REVIEW — w/e {esc(sc['week_ending'])}</b>"]
    msg += update_lines()
    msg += health_warning_lines(self_update_health())
    msg += usage_lines()

    # ============ PART 1: YOUR REAL MONEY ============
    pf = sc.get("portfolio")
    if pf:
        cur = "₹"
        msg.append(
            f"\n💼 <b>YOUR PORTFOLIO</b> — {pf['position_count']} positions")
        inv = pf.get("invested_total")
        mv = pf.get("market_value_total")
        un = pf.get("unrealized_total")
        up = pf.get("unrealized_pct")
        if inv is not None and mv is not None:
            msg.append(
                f"├ Invested {cur}{inv:,.0f} → Value {cur}{mv:,.0f}"
                + (f" (<b>{un:+,.0f}</b>" if un is not None else "")
                + (f", {up:+.2f}%)" if up is not None
                   else ")" if un is not None else ""))
        else:
            msg.append("├ ⚠️ Portfolio totals unavailable — run "
                       "<code>portfolio.py export</code>")
        r = pf.get("realized") or {}
        if r.get("sales_won") or r.get("sales_lost"):
            msg.append(
                f"├ Realized to date: {r['realized_pnl']:+,.0f} "
                f"({r['sales_won']}W/{r['sales_lost']}L sales)")
        msg.append(f"├ Winners {pf['winners']} / Losers {pf['losers']}"
                   + (f" | best {esc(pf['biggest_winner'])}"
                      if pf.get("biggest_winner") else "")
                   + (f" | worst {esc(pf['biggest_loser'])}"
                      if pf.get("biggest_loser") else ""))
        SEGN = {"local": "🇮🇳 India", "global": "🌎 US",
                "commodities": "🥇 Commodities", "crypto": "🪙 Crypto"}
        for seg, d in (pf.get("segments") or {}).items():
            purp = ", ".join(f"{k} {v:+,.0f}"
                             for k, v in (d.get("by_purpose") or {}).items())
            msg.append(
                f"│  {SEGN.get(seg, seg)}: {d['unrealized_pct']:+.2f}% "
                f"({d['unrealized_amt']:+,.0f}) on {d['positions']} pos"
                + (f" — {purp}" if purp else ""))
        for u in pf.get("unresolved") or []:
            msg.append(
                f"├ 🚫 <b>{esc(u)} is valued at COST</b> — no price feed, so "
                f"its gain/loss is invisible and the totals above are wrong. "
                f"Fix: <code>/alias {esc(u)} &lt;symbol&gt;</code>")
        if (pf.get("concentration_top_pct") or 0) > 25:
            msg.append(
                f"├ ⚠️ Concentration: largest position is "
                f"{pf['concentration_top_pct']}% of portfolio")
        for t in pf.get("tax_opportunities", [])[:3]:
            msg.append(
                f"├ 🧾 {esc(t['ticker'])}: {t['days']}d to long-term "
                f"(tax 20.8% → 13%) while {t['unrealized_pct']:+.1f}% up")
        for n in pf.get("near_stop", [])[:4]:
            msg.append(
                f"├ 🛑 {esc(n['ticker'])} only {n['pct_above_stop']}% above "
                f"stop {n['stop']}")
        msg.append("└ Position verdicts below in Week Ahead.")

        rk_path = os.path.join(OUT, "risk.json")
        if os.path.exists(rk_path):
            try:
                with open(rk_path) as f:
                    rk = json.load(f)
                msg.append("\n🧬 <b>RISK X-RAY</b> <i>(what the book is "
                           "actually betting on)</i>")
                if rk.get("coverage_warning"):
                    msg.append(
                        f"├ ⚠️ <b>Incomplete:</b> no price for "
                        f"{esc(', '.join(rk.get('excluded_tickers', [])))} "
                        f"({rk.get('excluded_capital_pct')}% of capital) — "
                        f"figures below cover the rest only. Fix: "
                        f"<code>/alias</code> or <code>/price</code>")
                msg.append(
                    f"├ Effective bets: <b>{rk['effective_bets']}</b> across "
                    f"{rk['position_count']} positions | vol "
                    f"{rk['annualised_vol_pct']}%/yr")
                msg.append(
                    f"├ Bad day (95% VaR): {rk['var95_daily_pct']}% "
                    f"(₹{abs(rk['var95_daily_amt']):,.0f}) | worst 1y day "
                    f"{rk['worst_day_1y_pct']}%")
                heavy = [r for r in rk.get("risk_contribution", [])
                         if (r.get("risk_vs_weight") or 0) > 1.25]
                for r in heavy[:3]:
                    msg.append(
                        f"├ ⚠️ <b>{esc(r['ticker'])}</b>: {r['weight_pct']}% "
                        f"of capital but <b>{r['risk_pct']}% of risk</b> "
                        f"(vol {r['vol_pct']}%)")
                for p in rk.get("correlated_pairs", [])[:2]:
                    msg.append(
                        f"├ 🔗 {esc(p['a'])} ↔ {esc(p['b'])} corr "
                        f"{p['corr']} — one bet, not two")
                fx = rk.get("factor_risk_share_pct") or {}
                if fx:
                    top = list(fx.items())[:3]
                    weak = ("" if (rk.get("model_r2") or 0) >= 0.45
                            else " ⚠️ weak fit")
                    msg.append("├ Driven by: " + ", ".join(
                        f"{k.replace('_',' ')} {v}%" for k, v in top)
                        + f" (R² {rk.get('model_r2')}{weak})")
                for s in (rk.get("scenarios") or [])[:2]:
                    msg.append(
                        f"└ 🌡 {esc(s['scenario'])}: "
                        f"{s['portfolio_pct']:+.2f}% "
                        f"(₹{s['portfolio_amt']:+,.0f}"
                        + (f", {s['capital_pct']:+.1f}% of your planning "
                           f"capital" if s.get("capital_pct") is not None
                           else "") + ")")
            except Exception:  # noqa: BLE001
                pass

    msg += fmt_attribution_block()
    msg += fmt_diagnose_block()
    msg += fmt_near_miss_block()
    msg += fmt_regime_state_block()
    msg += fmt_value_book_block()
    msg += fmt_intl_block()
    msg += fmt_compliance_block()

    # ============ IDEA FUNNEL: market silence vs system silence ============
    fw = sc.get("funnel_week")
    if fw:
        msg.append(f"\n🔍 <b>IDEA FUNNEL</b> — {fw['days']} trading days "
                   f"<i>(regime: {esc(', '.join(fw['regimes']))})</i>")
        pv = fw.get("published_value") or 0
        msg.append(f"├ {fw['screened']} screened → {fw['considered']} "
                   f"considered → {fw['proposed']} proposed → "
                   f"<b>{fw['published']} published</b>"
                   + (f" ({pv} of them value ideas)" if pv else ""))
        sh = fw.get("shadow_trade_long")
        if sh and sh.get("checked"):
            msg.append(
                f"├ Shadow, not switched on: a trade could work for "
                f"{sh['feasible_live']} of {sh['checked']} candidate-days at "
                f"{sh['window_live']} days, {sh['feasible_long']} at "
                f"{sh['window_long']} days")
        if fw["rejected_by_stage"]:
            msg.append("├ Claude said no because: " + ", ".join(
                f"{STAGE_LABELS_WEEK.get(k, k)} {v}"
                for k, v in list(fw["rejected_by_stage"].items())[:4]))
        if fw["dropped_by_gate"]:
            msg.append("├ Filters removed: " + ", ".join(
                f"{GATE_WEEKLY.get(k, k)} {v}"
                for k, v in list(fw["dropped_by_gate"].items())[:4]))
        msg.append(f"└ Verdict: {funnel_verdict(fw)}")

    # ============ SHADOW CHECKS (never gates) ============
    cs, bs = sc.get("chart_shadow"), sc.get("breadth_shadow")
    if cs or bs:
        msg.append("\n🧪 <b>SHADOW CHECKS</b> <i>(recorded only, no gate)</i>")
        if cs:
            b, o = cs["would_block"], cs["would_pass"]
            msg.append(f"├ Chart checks: would-block {b['n']} closed "
                       f"(hit {b['hit_rate_pct']}%, avg {b['avg_return_pct']}%)"
                       f" vs others {o['n']} (hit {o['hit_rate_pct']}%, avg "
                       f"{o['avg_return_pct']}%)")
            msg.append(f"├ {esc(cs['recommendation'])}")
        if bs:
            msg.append(f"└ Breadth regime disagreed with the live regime on "
                       f"{bs['days']} day(s)")
            for r in bs["rows"][-3:]:
                msg.append(f"   {r['date']}: live {r['live']}, shadow "
                           f"{r['shadow']}, NIFTY next 10 sessions "
                           f"{r['next_return_pct']}%")

    # ============ PART 2: SIGNAL TRACK RECORD ============
    msg += [
        "\n<b>📡 Signal performance (paper-tracked)</b>",
        f"├ Published: {sc['published_this_week']} | "
        f"Expired untriggered: {sc['expired_untriggered']}",
        f"├ Closed: {sc['closed']} → ✅ {sc['wins']} / ❌ {sc['losses']}"
        + (f"  ({sc['hit_rate_pct']}% hit rate)" if sc["hit_rate_pct"]
           is not None else ""),
    ]
    avg_parts = []
    if sc["avg_win_pct"] is not None:
        avg_parts.append(f"Avg win {sc['avg_win_pct']}%")
    if sc["avg_loss_pct"] is not None:
        avg_parts.append(f"Avg loss {sc['avg_loss_pct']}%")
    if avg_parts:
        msg.append("├ " + " | ".join(avg_parts))
    if sc["expectancy_r"] is not None:
        msg.append(f"├ Expectancy: {sc['expectancy_r']}R per closed call")
    er_mix = sc.get("exit_reasons") or {}
    if any(er_mix.values()):
        msg.append("├ Exits: " + ", ".join(
            f"{k.lower()} {v}" for k, v in er_mix.items() if v))
    if sc.get("fast_stopouts"):
        msg.append(
            f"└ ⚠️ Fast stop-outs (≤2 days): {sc['fast_stopouts']} — "
            f"if recurring, stops are too tight"
        )

    SEG_META = {
        "local":       ("🇮🇳", "LOCAL — Indian equities"),
        "global":      ("🌎", "GLOBAL — US equities"),
        "commodities": ("🥇", "COMMODITIES — gold/silver ETFs"),
        "crypto":      ("🪙", "CRYPTO"),
    }
    STRAT_ICON = {"trade": "⚡", "invest": "🏦", "short": "🔻"}
    bench_by_seg = {b.get("segment"): b for b in sc["benchmarks"]}
    for w in sc.get("integrity_warnings") or []:
        msg.append(f"\n🚨 <b>Scorecard integrity:</b> {esc(w)}")
    ep, rr, at = (sc.get("epoch_stats"), sc.get("rolling_28d"),
                  sc.get("alltime_stats"))
    if ep:
        msg.append(f"\n<b>🎯 Current ruleset ({esc(sc.get('epoch',''))})</b> "
                   f"<i>— what today's rules actually produce</i>")
        msg.append(
            f"├ Closed {ep['closed']}: ✅{ep['wins']}/❌{ep['losses']}"
            + (f" ({ep['hit_rate_pct']}%)" if ep["hit_rate_pct"] is not None
               else "")
            + (f" | expectancy {ep['expectancy_r']}R"
               if ep["expectancy_r"] is not None else ""))
        if rr:
            msg.append(
                f"├ Closed in last 28 days: {rr['closed']}, "
                + (f"{rr['hit_rate_pct']}% hit, " if rr["hit_rate_pct"]
                   is not None else "")
                + (f"{rr['expectancy_r']}R" if rr["expectancy_r"] is not None
                   else "n/a"))
        if at:
            msg.append(
                f"└ <i>All-time (incl. retired rules): {at['closed']} closed, "
                + (f"{at['hit_rate_pct']}% hit, " if at["hit_rate_pct"]
                   is not None else "")
                + (f"{at['expectancy_r']}R" if at["expectancy_r"] is not None
                   else "n/a") + "</i>")
    msg += fmt_setup_lines(sc)
    msg.append("\n<b>📈 Performance by market</b> "
               "<i>(each judged in its own arena)</i>")
    for seg, (icon, label) in SEG_META.items():
        s = sc.get("segments", {}).get(seg)
        if not s or (s["published_week"] == 0 and s["open"] == 0
                     and s["model_inception_pct"] == 0):
            continue
        msg.append(f"\n{icon} <b>{label}</b>")
        line = (f"├ Model: {s['model_week_pct']:+.2f}% wk | "
                f"{s['model_inception_pct']:+.2f}% incep "
                f"(real {s.get('realized_pct',0):+.2f} / "
                f"unreal {s.get('unrealized_pct',0):+.2f})")
        b = bench_by_seg.get(seg)
        if b and b["week_pct"] is not None:
            line += (f"  vs {esc(b['name'])}: {b['week_pct']:+.2f}% | "
                     f"{b['inception_pct']:+.2f}%")
        msg.append(line)
        if s["closed"]:
            parts = [f"├ Closed {s['closed']}: ✅{s['wins']}/❌{s['losses']}"
                     f" ({s['hit_rate_pct']}%)"]
            if s["avg_win_pct"] is not None:
                parts.append(f"avg win {s['avg_win_pct']}%")
            if s["avg_loss_pct"] is not None:
                parts.append(f"avg loss {s['avg_loss_pct']}%")
            msg.append(" | ".join(parts))
        for strat, ss in s.get("strategies", {}).items():
            if ss["closed"] or ss["open"]:
                msg.append(
                    f"│  {STRAT_ICON.get(strat,'•')} {strat}: "
                    f"{ss['model_inception_pct']:+.2f}% incep, "
                    f"{ss['wins']}W/{ss['losses']}L, open {ss['open']}"
                    + (f", exp {ss['expectancy_r']}R"
                       if ss['expectancy_r'] is not None else ""))
        msg.append(f"└ Open positions: {s['open']}")
    msg += fmt_us_sections(sc)
    msg.append(
        f"\n<b>Σ Combined model:</b> {sc['model_week_pct']:+.2f}% wk | "
        f"{sc['model_inception_pct']:+.2f}% since {esc(sc['inception'])}"
    )

    msg.append(f"\n🩺 <b>Health:</b> {health_verdict(sc)}")
    vs = sc.get("value_summary") or {}
    if vs.get("names"):
        line = (f"💎 Value book: {vs['names']} name(s), "
                f"{vs['tranches_filled']} tranche(s) filled"
                + (f", {vs['tranches_pending']} pending"
                   if vs.get("tranches_pending") else ""))
        if vs.get("avg_return_pct") is not None:
            line += f", average {vs['avg_return_pct']:+.1f}% since fill"
            if vs.get("avg_nifty_pct") is not None:
                line += f" vs NIFTY {vs['avg_nifty_pct']:+.1f}%"
        msg.append(line + " <i>(judged against the index, not a hit "
                   "rate)</i>")
    if sc.get("worst_call"):
        w = sc["worst_call"]
        msg.append(
            f"\n❌ <b>Worst call:</b> {esc(w['ticker'])} {w['pct']}% "
            f"(published {esc(w['pub_date'])}) — owning it."
        )

    if sc["open_positions"]:
        msg.append("\n📂 <b>Open positions</b>")
        for p in sc["open_positions"]:
            unre = (
                f" ({p['unrealized_pct']:+.1f}%)"
                if p["unrealized_pct"] is not None else ""
            )
            last = p["last"] if p["last"] is not None else "—"
            msg.append(
                f" • {esc(p['ticker'])} [{esc(p['status'])}] entry "
                f"{esc(p['entry'])} → now {last}{unre} | "
                f"SL {p['stop']} | T {p['target']}"
            )

    wa_path = os.path.join(OUT, "week_ahead.json")
    if os.path.exists(wa_path):
        with open(wa_path) as f:
            wa = json.load(f)
        pr = wa.get("portfolio_review") or []
        if pr:
            V = {"HOLD": "✅", "ADD": "➕", "TRIM": "✂️", "EXIT": "🚪"}
            msg.append("\n💼 <b>Your positions — week verdicts</b>")
            for h in pr:
                line = (f"{V.get(h.get('verdict'),'•')} <b>"
                        f"{esc(h['ticker'])}</b> {esc(h.get('verdict',''))}"
                        f" — {esc(h.get('reason',''))}")
                if h.get("tax_note"):
                    line += f" 🧾 {esc(h['tax_note'])}"
                msg.append(line)
        dd = wa.get("deep_dive")
        if isinstance(dd, dict) and dd.get("ticker"):
            V = {"ACCUMULATE": "➕", "HOLD": "✅", "TRIM": "✂️", "EXIT": "🚪"}
            d = _durability_of(dd["ticker"])
            msg.append(f"\n🔬 <b>Deep dive: {esc(dd['ticker'])}</b>"
                       + (f" — durability {esc(d['grade'])} {d['score']}/100"
                          if d else ""))
            if dd.get("why_this_one"):
                msg.append(f"<i>{esc(dd['why_this_one'])}</i>")
            for label, key in (("Past", "past"), ("Present", "present"),
                               ("Future", "future")):
                if dd.get(key):
                    msg.append(f"\n<b>{label}:</b> {esc(dd[key])}")
            if dd.get("what_must_go_right"):
                msg.append(f"\n🎯 <b>Must go right:</b> "
                           f"{esc(dd['what_must_go_right'])}")
            if dd.get("sell_condition"):
                msg.append(f"🚪 <b>Sell if:</b> {esc(dd['sell_condition'])}")
            msg.append(f"{V.get(dd.get('verdict'), '•')} <b>Verdict: "
                       f"{esc(dd.get('verdict', '?'))}</b> "
                       f"(confidence {esc(dd.get('confidence', '?'))})")
            if dd.get("sources"):
                msg.append(f"<i>Sources: {esc(dd['sources'])}</i>")
        if wa.get("portfolio_theme"):
            msg.append(f"\n🎯 <b>For money deployed:</b> "
                       f"{esc(wa['portfolio_theme'])}")
        if wa.get("opportunity_theme"):
            msg.append(f"🔍 <b>For new opportunities:</b> "
                       f"{esc(wa['opportunity_theme'])}")
        world = fmt_world_block(wa)
        if world:
            msg.append("")
            msg += world
        try:
            with open(os.path.join(OUT, "news.json")) as f:
                msg += fmt_events_ahead(json.load(f))
        except Exception:  # noqa: BLE001
            pass
        msg.append("\n🔭 <b>Week ahead</b>")
        for e in wa.get("calendar", [])[:8]:
            flag = "💼 " if e.get("holding") else ""
            msg.append(f" • {flag}{esc(e['day'])}: {esc(e['event'])} "
                       f"[{esc(e['market'])}]")
        for lv in wa.get("levels", []):
            msg.append(
                f" • {esc(lv['index'])}: S {lv['support']} / R "
                f"{lv['resistance']} — {esc(lv['bias'])}"
            )
        if wa.get("theme"):
            msg.append(f"\n🎯 <b>Theme:</b> {esc(wa['theme'])}")
        if wa.get("open_positions_note"):
            msg.append(f"\n🧭 {esc(wa['open_positions_note'])}")

    if not send("\n".join(msg)):
        print("[telegram] ❌ WEEKLY REPORT WAS NOT DELIVERED (see API error "
              "above). Run: python3 scripts/send_telegram.py test")
        sys.exit(1)
    print("[telegram] weekly sent ✅")


def error(text: str) -> None:
    send(f"⚠️ <b>Market Sentinel error:</b> {esc(text[:1000])}")


def alert(text: str) -> None:
    """A complete message from Python (the self-update rollback alert)."""
    send(esc(text[:1500]))


def test() -> None:
    """Prove the bot can actually reach you, and diagnose if it can't."""
    print(f"Token : ...{TOKEN[-6:]}   Chat id: {CHAT}")
    try:
        me = requests.get(f"https://api.telegram.org/bot{TOKEN}/getMe",
                          timeout=20).json()
        if me.get("ok"):
            print(f"✅ Bot valid: @{me['result'].get('username')}")
        else:
            print(f"❌ Token rejected: {me}")
            print("   Fix: get a fresh token from @BotFather, update .env")
            sys.exit(1)
    except Exception as e:  # noqa: BLE001
        print(f"❌ Cannot reach api.telegram.org: {e}")
        sys.exit(1)

    ok = send("🔧 <b>Market Sentinel test</b>\nIf you can read this, "
              "delivery works.")
    if ok:
        print("✅ Test message delivered — check your Telegram.")
    else:
        print("❌ Delivery failed. Most likely causes:\n"
              "   • Wrong TELEGRAM_CHAT_ID in .env (most common)\n"
              "   • You never pressed Start on the bot\n"
              "   • You blocked the bot\n"
              "   Get your chat id: send the bot a message, then open\n"
              "   https://api.telegram.org/bot<TOKEN>/getUpdates")
        sys.exit(1)


def resend() -> None:
    """Re-deliver the last generated report without re-running analysis."""
    daily()


if __name__ == "__main__":
    require_credentials()
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    if mode == "daily":
        daily()
    elif mode in ("us", "us_daily"):
        us_daily()
    elif mode == "weekly":
        weekly()
    elif mode == "test":
        test()
    elif mode == "resend":
        resend()
    elif mode == "alert":
        alert(sys.argv[2] if len(sys.argv) > 2 else "")
    else:
        error(sys.argv[2] if len(sys.argv) > 2 else "unknown error")
