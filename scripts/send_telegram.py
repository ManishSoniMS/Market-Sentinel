#!/usr/bin/env python3
"""
Formats report/scorecard JSON into Telegram messages and sends them.

  send_telegram.py daily     out/report.json
  send_telegram.py weekly    out/scorecard.json + out/week_ahead.json
  send_telegram.py error "message"
"""
import html
import json
import os
import sys

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
load_dotenv(os.path.join(ROOT, ".env"))

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

SECTION_ICON = {"trade": "⚡", "invest": "🏦", "crypto": "🪙", "short": "🔻"}
TIER_ICON = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🔴"}


def send(text: str) -> None:
    for i in range(0, len(text), 4000):  # Telegram 4096-char limit
        r = requests.post(
            API,
            json={
                "chat_id": CHAT,
                "text": text[i : i + 4000],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        if not r.ok:
            print(f"[telegram] send failed: {r.text}")


def esc(s) -> str:
    return html.escape(str(s or ""))


def fmt_idea(i: dict, n: int) -> str:
    ic = SECTION_ICON.get(i["section"], "•")
    tier = TIER_ICON.get(i.get("risk_tier", ""), "")
    cur = "₹" if i.get("currency") == "INR" else "$"
    lines = [
        f"\n{ic} <b>{n}. {esc(i['ticker'])} — {esc(i['name'])}</b> "
        f"[{esc(i['section']).upper()}] {tier}{esc(i.get('risk_tier',''))}",
        f"<b>{esc(i.get('action','BUY'))}</b> @ {cur}{i['entry_zone'][0]}–"
        f"{cur}{i['entry_zone'][1]}  (now {cur}{i.get('current_price','?')}, "
        f"Δentry {i.get('delta_to_entry_pct','?')}%)",
        f"🎯 T1 {cur}{i['target_1']}"
        + (f" | T2 {cur}{i['target_2']}" if i.get("target_2") else "")
        + f"  (Δ {i.get('delta_to_target_pct','?')}%)",
        f"🛑 SL {cur}{i['stop_loss']}  |  R:R {i.get('risk_reward','?')}  |  "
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
    m = i.get("money")
    if m:
        lines.append(
            f"💰 Put in ₹{m['put_in_inr']:,} → charges ₹"
            f"{m['total_charges_inr']:,} → at target <b>+₹"
            f"{m['at_target_profit_inr']:,}</b> net | at stop "
            f"−₹{abs(m['at_stop_loss_inr']):,}"
        )
    if i.get("swap_suggestion"):
        lines.append(f"🔁 <b>Swap:</b> {esc(i['swap_suggestion'])}")
    if i.get("governor_flag"):
        lines.append(f"⚠️ <i>{esc(i['governor_flag'])}</i>")
    if i["section"] == "short":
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


def daily() -> None:
    with open(os.path.join(OUT, "report.json")) as f:
        rep = json.load(f)
    head = [
        f"📡 <b>MARKET SENTINEL — {esc(rep['date'])}</b>",
        f"\n🌐 <b>Regime:</b> {esc(rep.get('regime',''))}",
    ]
    for a in rep.get("exit_alerts", []):
        head.append(
            f"\n🚨 <b>EXIT ALERT — {esc(a['ticker'])}</b>: {esc(a['reason'])}"
        )
    gov = rep.get("governor", {})
    if gov and gov.get("open_count", 0) >= gov.get("cap", 99):
        head.append(
            f"\n📚 <b>Book status:</b> {gov['open_count']} open vs cap "
            f"{gov['cap']} — new ideas below include swap suggestions; "
            f"prefer replacing over adding."
        )
    try:
        with open(os.path.join(OUT, "market_context.json")) as f:
            _dq = json.load(f).get("data_quality", {})
        if _dq.get("news_blind"):
            head.append("\n⚠️ <i>News feeds returned nothing today — "
                        "sentiment analysis relied on web search only. "
                        "Treat conviction with extra caution.</i>")
    except Exception:  # noqa: BLE001
        pass
    hr = rep.get("holdings_review") or []
    if hr:
        V = {"HOLD": "✅", "TRIM": "✂️", "EXIT": "🚪"}
        head.append("\n💼 <b>YOUR HOLDINGS</b>")
        for h in hr:
            line = (f"{V.get(h.get('verdict'),'•')} <b>{esc(h['ticker'])}</b> "
                    f"{esc(h.get('verdict',''))} — {esc(h.get('reason',''))}")
            if h.get("tax_note"):
                line += f" 🧾 {esc(h['tax_note'])}"
            head.append(line)
    if rep.get("portfolio_note"):
        head.append(f"📐 {esc(rep['portfolio_note'])}")
    ideas = rep.get("ideas", [])
    if rep.get("no_trade_day") or not ideas:
        head.append(
            "\n🧘 <b>No high-conviction setups today.</b> Staying out is a "
            "position. Watchlist below."
        )
    body = [fmt_idea(i, n + 1) for n, i in enumerate(ideas)]
    tail = []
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
    send("\n".join(head + body + tail))
    print("[telegram] daily sent")


def weekly() -> None:
    with open(os.path.join(OUT, "scorecard.json")) as f:
        sc = json.load(f)
    msg = [f"📊 <b>WEEKLY REVIEW — w/e {esc(sc['week_ending'])}</b>"]

    # ============ PART 1: YOUR REAL MONEY ============
    pf = sc.get("portfolio")
    if pf:
        cur = "₹"
        msg.append(
            f"\n💼 <b>YOUR PORTFOLIO</b> — {pf['position_count']} positions")
        msg.append(
            f"├ Invested {cur}{pf['invested_total']:,.0f} → Value "
            f"{cur}{pf['market_value_total']:,.0f} "
            f"(<b>{pf['unrealized_total']:+,.0f}</b>, "
            f"{pf['unrealized_pct']:+.2f}%)")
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

    # ============ PART 2: SIGNAL TRACK RECORD ============
    msg += [
        "\n<b>📡 Signal performance (paper-tracked)</b>",
        f"├ Published: {sc['published_this_week']} | "
        f"Expired untriggered: {sc['expired_untriggered']}",
        f"├ Closed: {sc['closed']} → ✅ {sc['wins']} / ❌ {sc['losses']}"
        + (f"  ({sc['hit_rate_pct']}% hit rate)" if sc["hit_rate_pct"]
           is not None else ""),
    ]
    if sc["avg_win_pct"] is not None or sc["avg_loss_pct"] is not None:
        msg.append(
            f"├ Avg win {sc['avg_win_pct']}% | Avg loss {sc['avg_loss_pct']}%"
        )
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
    msg.append(
        f"\n<b>Σ Combined model:</b> {sc['model_week_pct']:+.2f}% wk | "
        f"{sc['model_inception_pct']:+.2f}% since {esc(sc['inception'])}"
    )

    # plain-language health verdict
    er = sc.get("expectancy_r")
    if er is not None and sc["closed"] >= 3:
        if er >= 0.3:
            verdict = "healthy — edge is positive after risk"
        elif er >= 0:
            verdict = ("flat — wins aren't paying for losses yet; watch "
                       "avg-loss size vs avg-win size")
        else:
            verdict = ("negative — the system is currently destroying value; "
                       "review lessons.md and cut position count")
        msg.append(f"\n🩺 <b>Health:</b> {verdict}")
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
        if wa.get("portfolio_theme"):
            msg.append(f"\n🎯 <b>For money deployed:</b> "
                       f"{esc(wa['portfolio_theme'])}")
        if wa.get("opportunity_theme"):
            msg.append(f"🔍 <b>For new opportunities:</b> "
                       f"{esc(wa['opportunity_theme'])}")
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

    send("\n".join(msg))
    print("[telegram] weekly sent")


def error(text: str) -> None:
    send(f"⚠️ <b>Market Sentinel error:</b> {esc(text[:1000])}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    if mode == "daily":
        daily()
    elif mode == "weekly":
        weekly()
    else:
        error(sys.argv[2] if len(sys.argv) > 2 else "unknown error")
