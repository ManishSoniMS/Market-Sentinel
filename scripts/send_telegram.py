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
    msg = [
        f"📊 <b>WEEKLY SCORECARD — w/e {esc(sc['week_ending'])}</b>",
        "\n<b>Signal performance (paper-tracked)</b>",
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
    if sc.get("fast_stopouts"):
        msg.append(
            f"└ ⚠️ Fast stop-outs (≤2 days): {sc['fast_stopouts']} — "
            f"if recurring, stops are too tight"
        )

    msg.append("\n<b>📈 Model portfolio vs benchmarks</b>")
    msg.append(
        f"Model: {sc['model_week_pct']:+.2f}% wk | "
        f"{sc['model_inception_pct']:+.2f}% since {esc(sc['inception'])}"
    )
    for b in sc["benchmarks"]:
        if b["week_pct"] is not None:
            msg.append(
                f"{esc(b['name'])}: {b['week_pct']:+.2f}% wk | "
                f"{b['inception_pct']:+.2f}% inception"
            )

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
        msg.append("\n🔭 <b>Week ahead</b>")
        for e in wa.get("calendar", [])[:8]:
            msg.append(f" • {esc(e['day'])}: {esc(e['event'])} [{esc(e['market'])}]")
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
