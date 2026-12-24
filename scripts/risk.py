#!/usr/bin/env python3
"""
Risk analytics — the Aladdin-style layer.

Answers questions your P&L cannot:
  * What is this portfolio ACTUALLY a bet on? (factor decomposition)
  * How many independent bets do I really hold? (correlation clustering)
  * Which position drives my volatility, not just my capital? (risk
    contribution — a 25% weight can be 40% of the risk)
  * What happens if Friday's CPI prints hot? (scenario stress tests)
  * How bad is a bad day? (historical VaR)

This measures EXPOSURE, not forecast. It will not improve stock picking;
it makes the bet you are already running legible.

  risk.py analyse    -> out/risk.json  (+ human-readable summary)
"""
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

# Factor proxies: liquid, free, and each maps to a story you can act on.
FACTORS = {
    "gold": ("GC=F", "Gold"),
    "silver": ("SI=F", "Silver"),
    "crude": ("BZ=F", "Brent crude"),
    "india_beta": ("^NSEI", "NIFTY 50"),
    "us_beta": ("^GSPC", "S&P 500"),
    "usdinr": ("INR=X", "USD/INR"),
    "us_rates": ("^TNX", "US 10y yield"),
}

# Shocks applied in stress tests (in % move of the factor itself)
SCENARIOS = {
    "Hot CPI / hawkish Fed": {"gold": -5, "us_rates": 8, "india_beta": -2,
                              "us_beta": -3},
    "Dovish surprise": {"gold": 4, "us_rates": -8, "india_beta": 2,
                        "us_beta": 3},
    "Oil shock (+15%)": {"crude": 15, "india_beta": -3, "usdinr": 2,
                         "gold": 2},
    "India-specific selloff": {"india_beta": -6, "usdinr": 1.5},
    "Risk-off (metals bid)": {"us_beta": -6, "india_beta": -5, "gold": 5},
}


def yahoo_sym(t: str) -> str:
    return t + "-USD" if t.upper() in {
        "BTC", "ETH", "SOL", "XRP", "BNB", "ADA"} else t


def fetch(symbols: list, days: int = 365) -> pd.DataFrame:
    """A year of closes, from the shared price store (task 12)."""
    import prices
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    data = prices.frames(symbols, start=start)
    closes = {}
    for s in symbols:
        try:
            c = data[s]["Close"]
            c = c.dropna()
            if len(c) > 30:
                closes[s] = c
        except Exception:  # noqa: BLE001
            continue
    return pd.DataFrame(closes)


def analyse() -> None:
    pf_path = os.path.join(OUT, "portfolio.json")
    if not os.path.exists(pf_path):
        print("[risk] no portfolio.json — register holdings first")
        return
    with open(pf_path) as f:
        pf = json.load(f)
    positions = [p for p in pf.get("positions", []) if p.get("qty")]
    if not positions:
        print("[risk] portfolio is empty")
        return

    syms = [yahoo_sym(p["ticker"]) for p in positions]
    fac_syms = [v[0] for v in FACTORS.values()]
    px = fetch(list(dict.fromkeys(syms + fac_syms)))
    if px.empty:
        print("[risk] price download failed")
        return
    rets = px.pct_change().dropna(how="all")

    # ---- weights (by market value, falling back to cost) ----
    # value_inr, because a US holding's market_value is in dollars
    mv = np.array([p.get("value_inr", p.get("market_value") or p["invested"])
                   for p in positions], dtype=float)
    have = [s in rets.columns for s in syms]
    if not any(have):
        print("[risk] no return data for any holding")
        return
    missing = [positions[i]["ticker"] for i, h in enumerate(have) if not h]
    if missing:
        miss_w = sum(mv[i] for i, h in enumerate(have) if not h) / mv.sum()
        print(f"[risk] ⚠️  EXCLUDED {len(missing)} holding(s) with no price "
              f"data: {', '.join(missing)} — {miss_w*100:.1f}% of capital.")
        print("[risk]    Every figure below covers only the priced remainder. "
              "Fix with /alias or /price in Telegram.")
    idx = [i for i, h in enumerate(have) if h]
    syms_ok = [syms[i] for i in idx]
    names_ok = [positions[i]["ticker"] for i in idx]
    w = mv[idx] / mv[idx].sum()

    R = rets[syms_ok].dropna()
    if len(R) < 60:
        print(f"[risk] only {len(R)} overlapping days — results unreliable")
    cov = R.cov().values * 252              # annualised
    vols = np.sqrt(np.diag(cov))
    port_var = float(w @ cov @ w)
    port_vol = float(np.sqrt(max(port_var, 1e-12)))

    # ---- risk contribution: weight != risk ----
    mrc = cov @ w                            # marginal contribution
    rc = w * mrc / max(port_var, 1e-12)      # % of total variance
    weighted_avg_vol = float(w @ vols)
    diversification_ratio = weighted_avg_vol / port_vol if port_vol else 1.0
    effective_bets = float(1.0 / np.sum((rc / rc.sum()) ** 2)) if rc.sum() else 1.0

    # ---- correlation pairs worth knowing about ----
    corr = R.corr()
    pairs = []
    for i in range(len(syms_ok)):
        for j in range(i + 1, len(syms_ok)):
            c = float(corr.iloc[i, j])
            if abs(c) >= 0.55:
                pairs.append({"a": names_ok[i], "b": names_ok[j],
                              "corr": round(c, 2)})
    pairs.sort(key=lambda x: -abs(x["corr"]))

    # ---- factor betas of the whole portfolio (multivariate OLS) ----
    port_ret = (R * w).sum(axis=1)
    fac_avail = {k: v[0] for k, v in FACTORS.items() if v[0] in rets.columns}
    betas, r2 = {}, None
    if fac_avail:
        F = rets[list(fac_avail.values())].reindex(port_ret.index).dropna()
        y = port_ret.reindex(F.index)
        if len(F) > 40:
            X = np.column_stack([np.ones(len(F)), F.values])
            coef, *_ = np.linalg.lstsq(X, y.values, rcond=None)
            pred = X @ coef
            ss_res = float(((y.values - pred) ** 2).sum())
            ss_tot = float(((y.values - y.values.mean()) ** 2).sum())
            r2 = round(1 - ss_res / ss_tot, 3) if ss_tot else None
            for k, b in zip(fac_avail.keys(), coef[1:]):
                betas[k] = round(float(b), 3)

    # ---- risk share explained by each factor (|beta| x factor vol) ----
    exposure = {}
    if betas:
        contrib = {}
        for k, sym in fac_avail.items():
            fv = float(rets[sym].std() * np.sqrt(252))
            contrib[k] = abs(betas.get(k, 0.0)) * fv
        tot = sum(contrib.values()) or 1.0
        exposure = {k: round(100 * v / tot, 1) for k, v in
                    sorted(contrib.items(), key=lambda x: -x[1])}

    # ---- historical VaR / worst day ----
    var95 = float(np.percentile(port_ret, 5)) * 100
    var99 = float(np.percentile(port_ret, 1)) * 100
    worst = float(port_ret.min()) * 100
    value = float(mv.sum())

    # Rupee figures are on the holdings; the same loss as a share of your real
    # planning capital (plan.effective_capital) is what tells you how much it
    # matters, so it is carried alongside, never instead.
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location(
            "plan", os.path.join(ROOT, "scripts", "plan.py"))
        _pm = ilu.module_from_spec(spec)
        spec.loader.exec_module(_pm)
        plan_cap = float(_pm.effective_capital()["capital_inr"])
    except Exception:  # noqa: BLE001
        plan_cap = 0.0

    # ---- scenario stress tests ----
    scenarios = []
    if betas:
        for name, shocks in SCENARIOS.items():
            move = sum(betas.get(f, 0.0) * s for f, s in shocks.items())
            scenarios.append({
                "scenario": name,
                "portfolio_pct": round(move, 2),
                "portfolio_amt": round(value * move / 100, 0),
                "capital_pct": round(value * move / plan_cap, 2)
                if plan_cap else None,
            })
        scenarios.sort(key=lambda x: x["portfolio_pct"])

    out = {
        "as_of": dt.date.today().isoformat(),
        "portfolio_value": round(value, 2),
        "annualised_vol_pct": round(port_vol * 100, 1),
        "var95_daily_pct": round(var95, 2),
        "var95_daily_amt": round(value * var95 / 100, 0),
        "planning_capital_inr": round(plan_cap),
        "var99_daily_pct": round(var99, 2),
        "worst_day_1y_pct": round(worst, 2),
        "diversification_ratio": round(diversification_ratio, 2),
        "effective_bets": round(effective_bets, 1),
        "position_count": len(names_ok),
        "excluded_tickers": missing,
        "excluded_capital_pct": round(
            100 * sum(mv[i] for i, h in enumerate(have) if not h)
            / mv.sum(), 1) if missing else 0.0,
        "coverage_warning": bool(missing),
        "risk_contribution": [
            {"ticker": n, "weight_pct": round(100 * float(wi), 1),
             "risk_pct": round(100 * float(ri), 1),
             "vol_pct": round(100 * float(v), 1),
             "risk_vs_weight": round(float(ri / wi), 2) if wi else None}
            for n, wi, ri, v in sorted(
                zip(names_ok, w, rc, vols), key=lambda x: -x[2])
        ],
        "correlated_pairs": pairs[:6],
        "factor_betas": betas,
        "factor_risk_share_pct": exposure,
        "model_r2": r2,
        "scenarios": scenarios,
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "risk.json"), "w") as f:
        json.dump(out, f, indent=1)

    # ---- readable summary ----
    print("=" * 60)
    print(f"RISK ANALYSIS — ₹{value:,.0f} across {len(names_ok)} positions")
    print("=" * 60)
    print(f"Annualised volatility : {out['annualised_vol_pct']}%")
    print(f"Daily VaR (95%)       : {out['var95_daily_pct']}% "
          f"(₹{abs(out['var95_daily_amt']):,.0f}) — 1 day in 20 is worse")
    print(f"Worst day in 1y       : {out['worst_day_1y_pct']}%")
    print(f"Effective bets        : {out['effective_bets']} "
          f"(you hold {len(names_ok)} positions)")
    print(f"Diversification ratio : {out['diversification_ratio']} "
          f"(1.0 = no diversification at all)")
    print("\nRISK CONTRIBUTION (capital share vs risk share)")
    for r in out["risk_contribution"]:
        flag = "  ⚠️ risk-heavy" if (r["risk_vs_weight"] or 0) > 1.25 else ""
        print(f"  {r['ticker']:<16} weight {r['weight_pct']:>5.1f}%  "
              f"risk {r['risk_pct']:>5.1f}%  vol {r['vol_pct']:>5.1f}%{flag}")
    if pairs:
        print("\nCORRELATED PAIRS (these are one bet, not two)")
        for p in pairs[:5]:
            print(f"  {p['a']} ↔ {p['b']}: {p['corr']}")
    if exposure:
        note = ("" if (r2 or 0) >= 0.45
                else "  ⚠️ weak fit — treat as indicative only")
        print(f"\nWHAT THIS BOOK IS ACTUALLY A BET ON  (model R² {r2})"
              + note)
        for k, v in exposure.items():
            print(f"  {FACTORS[k][1]:<14} {v:>5.1f}% of factor risk "
                  f"(beta {betas.get(k)})")
    if scenarios:
        print("\nSTRESS TESTS")
        for s in scenarios:
            print(f"  {s['scenario']:<24} {s['portfolio_pct']:+6.2f}%  "
                  f"₹{s['portfolio_amt']:+,.0f}")
    print("=" * 60)


if __name__ == "__main__":
    analyse() if (len(sys.argv) < 2 or sys.argv[1] == "analyse") else analyse()
