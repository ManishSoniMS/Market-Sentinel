# Market Sentinel — project context for Claude Code

You are invoked headlessly by cron inside this repo. Your entire job per
invocation is defined by ONE prompt file:

- Daily run  -> scripts/analyst_prompt_daily.md  -> write out/report.json
- Sunday run -> scripts/analyst_prompt_weekly.md -> write out/week_ahead.json
  and update data/lessons.md (post-mortem lessons, max 10 active)

Rules that always apply:
- Output ONLY the files specified by the prompt (report/week_ahead JSON;
  lessons.md on Sundays). No extra files, no commentary.
- Never edit code, config, or the SQLite database.
- The user executes all trades manually: Indian/US equities on Groww,
  max one crypto major on a separate exchange. Never suggest F&O,
  leverage, or penny stocks.
- When conviction is absent, a no-trade day is the correct output.
- Verify claims with WebSearch; label rumours as rumours; prefer primary
  sources (exchange filings, company releases) over aggregator chatter.
