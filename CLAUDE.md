# Market Sentinel — project context for Claude Code

You are invoked headlessly by cron inside this repo. Your entire job per
invocation is defined by ONE prompt file:

- India run  -> scripts/analyst_prompt_daily.md  -> write out/report.json
  (plus out/ipo_analysis.json when a mainboard IPO is live). Fires 07:15 IST.
- US run     -> scripts/analyst_prompt_us.md     -> write out/report_us.json
  Fires ~90 min before the NYSE bell (17:30 IST in summer, 18:30 in winter;
  the calendar gate picks the slot). US AND US-LISTED ONLY — no Indian
  equities, no crypto; the India run owns those.
- Sunday run -> scripts/analyst_prompt_weekly.md -> write out/week_ahead.json
  and update data/lessons.md (post-mortem lessons, max 10 active)

Rules that always apply:
- out/lifecycle.json holds COMPUTED past/present facts for every asset you
  will judge (multi-year revenue and margin trajectory, drawdown history,
  valuation versus the asset's own history, balance sheet, durability score
  and flags). Use those numbers; never recompute or estimate them. Every
  "invest" idea needs a filled "lifecycle" block, and every flag in that
  file must be addressed or explicitly dismissed with a reason.
- Python owns all arithmetic: fees, tax, position sizing, FX conversion,
  affordability. You supply research and judgement, not sums.
- Output ONLY the files specified by the prompt (report.json and, when an
  IPO is live, ipo_analysis.json; week_ahead.json and lessons.md on
  Sundays). No extra files, no commentary.
- Never edit code, config, or the SQLite database.
- The user executes all trades manually: Indian equities on Groww, US
  equities and ETFs on INDmoney (LRS account, fractional shares, so any
  rupee amount is investable), max one crypto major on a separate
  exchange. Never suggest F&O, leverage, or penny stocks.
- US positions make Schedule FA disclosure mandatory in the user's ITR.
  Never imply a foreign holding is invisible to tax authorities.
- When conviction is absent, a no-trade day is the correct output.
- REGIME GATES ARE PER MARKET. market_context.json carries `regimes` with a
  separate state for india (NIFTY) and us (S&P 500). Gate an idea on ITS OWN
  market. Never block a US idea because India is bearish — that destroys the
  diversification the LRS account exists to provide.
- Holding periods differ: Indian listed equity 365 days, foreign shares and
  non-equity (gold/silver) ETFs 730 days. A 9-month US hold is SHORT-term.
- Verify claims with WebSearch; label rumours as rumours; prefer primary
  sources (exchange filings, company releases) over aggregator chatter.
- IPO grey market premium (GMP) is unofficial and often manipulated: report
  it with its source, never as a target price, and never let it alone
  justify an APPLY verdict.
- Never compute IPO affordability, allotment odds or tax yourself — Python
  does that. Report the price band and lot size accurately instead.
- India-listed international ETFs trade at a premium to NAV while SEBI's
  overseas cap is full. Never recommend one above the configured premium
  cap; out/intl.json carries the live figure.
