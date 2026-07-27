# Market Sentinel

A ₹0/month agentic pipeline that runs on an old Android phone (POCO M2
Reloaded). Every weekday before NSE opens it screens Indian equities, US
stocks and crypto majors, has Claude (on your existing Pro subscription) do
deep research — news, sentiment, rumours, valuation — and sends 0–5
decision-ready ideas to your Telegram. Every Sunday it sends an honest
scorecard of its own calls versus NIFTY 50, S&P 500 and Bitcoin, plus a
week-ahead calendar. You make and execute every decision manually.

```
07:15 cron ──> screener.py (quant scan, free data)
          ──> claude -p (deep research on your Pro plan)
          ──> tracker.py (log calls, judge old calls vs real prices)
          ──> send_telegram.py ──> 📱 your Telegram, ~08:00 IST
```

---

## Part 1 — Prepare the phone (30 min, one time)

1. **Install Termux from F-Droid** (NOT Play Store — that build is dead).
   Get F-Droid from https://f-droid.org, then install "Termux" and
   "Termux:Boot" from it.
2. **Tame MIUI** (or it will kill your 7:15 job):
   - Settings → Apps → Manage apps → Termux → **Autostart: ON**
   - Same screen → Battery saver → **No restrictions**
   - Open Termux once, then in Recents pin/lock it (pull down on the card
     → lock icon).
   - Settings → Battery → uncheck aggressive optimizations for Termux.
3. **Keep it powered safely**: phone plugged in, Wi-Fi on. Old batteries +
   24/7 charging deserve care — ideally use a smart plug on a schedule
   (charge to ~80%, pause, resume) or remove the case to keep it cool.
4. In Termux, allow background wake:
   ```bash
   pkg update -y && pkg install -y termux-services cronie proot-distro
   termux-wake-lock
   ```
5. **Termux:Boot**: open the Termux:Boot app once. Then:
   ```bash
   mkdir -p ~/.termux/boot
   cat > ~/.termux/boot/start.sh <<'EOF'
   #!/data/data/com.termux/files/usr/bin/sh
   termux-wake-lock
   crond
   EOF
   chmod +x ~/.termux/boot/start.sh
   ```
   Now cron survives phone reboots.

## Part 2 — Linux environment with Claude Code (30–45 min)

Claude Code officially supports macOS/Linux/Windows, not Android — so we
run it inside a tiny Ubuntu container via proot (no root needed):

```bash
proot-distro install ubuntu
proot-distro login ubuntu
# --- now inside Ubuntu ---
apt update && apt install -y curl git python3 python3-pip python3-venv nodejs npm
npm install -g @anthropic-ai/claude-code
claude --version
```

**Log in on your Pro subscription** (this is what makes it ₹0/month):
```bash
claude
# choose "Log in with Claude account", open the URL it prints in your
# phone browser, approve, paste the code back. Do NOT set ANTHROPIC_API_KEY
# anywhere — if that variable exists, you'd be billed API usage instead.
```
One daily headless run fits comfortably inside Pro usage limits.

## Part 3 — Install the pipeline

Still inside Ubuntu:
```bash
cd ~ && git init market-sentinel   # or just copy the folder here
# copy/unzip the project into ~/market-sentinel, then:
cd ~/market-sentinel
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/fetch_universe.py     # builds NIFTY500 + US lists
chmod +x scripts/*.sh cron/setup_cron.sh
```
Add the venv to the run scripts' environment by appending to `~/.bashrc`:
```bash
echo 'source ~/market-sentinel/.venv/bin/activate' >> ~/.bashrc
```

## Part 4 — Telegram bot (10 min)

1. In Telegram, talk to **@BotFather** → `/newbot` → pick a name →
   copy the **token**.
2. Press **Start** on your new bot (it can't message you until you do).
3. Get your chat id: message the bot anything, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and read
   `"chat":{"id": ... }`.
4. In the project folder:
   ```bash
   cp .env.example .env && nano .env    # paste token + chat id
   chmod 600 .env
   ```
5. Optional privacy: in BotFather, `/setjoingroups` → Disable.

## Part 5 — Test, then schedule

```bash
# smoke tests, run each and read the output:
python3 scripts/screener.py                 # ~5–10 min on the phone
python3 scripts/tracker.py export
bash scripts/run_daily.sh                   # full end-to-end dry run
```
If the daily report lands on your Telegram — schedule it. Cron must run in
Termux (outside proot) and reach into Ubuntu, so in **Termux** (not Ubuntu):
```bash
cat > ~/run_sentinel_daily.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && bash scripts/run_daily.sh"
EOF
cat > ~/run_sentinel_weekly.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && bash scripts/run_weekly.sh"
EOF
chmod +x ~/run_sentinel_*.sh
crontab -e
```
and add (phone clock is already IST):
```
15 7 * * 1-5 ~/run_sentinel_daily.sh
0  9 * * 0   ~/run_sentinel_weekly.sh
```
Then `sv-enable crond` (or just `crond`) and reboot once to confirm
Termux:Boot restarts everything.

## Staying on the newest Claude model — automatically

`config.yaml` sets `model: "sonnet"` — an **alias** that always resolves to
the newest release in that family, and the Sunday job runs `claude update`
to keep the CLI itself current. When Anthropic ships a whole new model
family, upgrading is a one-line change in `config.yaml`.

## Failure behavior

Any failed stage sends you a ⚠️ Telegram error message instead of silence.
Logs live in `out/run_*.log` (last 30 kept). If data sources hiccup, the
universe/context fall back to cached files.

## Upgrade paths (when you outgrow the phone)

- **Reliability**: move the same scripts to GitHub Actions + Claude API
  (~$5–15/mo) — only `run_daily.sh` needs edits.
- **v2 ideas**: reply `took RELIANCE 2450 qty 10` to track real positions;
  intraday alert runs; portfolio-aware sizing.

## Registering your real portfolio over Telegram

The system tracks its own signals by default. To also track YOUR money —
and get holdings-specific advice each morning — register trades by messaging
the bot:

```
/buy RELIANCE 12 1418 invest          register a purchase
/buy TATAMOTORS 15 682.5 trade        purpose: trade | invest | crypto
/buy INFY 10 1520 invest 2026-05-14   back-date an older holding
/sell RELIANCE 12 1620                register a sale (FIFO matched)
/holdings                             positions, P&L, tax timing
/list 10                              recent transactions with IDs
/delete 7                             fix a mistake
/undo                                 remove the last entry
/help
```

Import an existing portfolio by sending one `/buy` line per holding with its
original purchase date — back-dating makes the tax-timing advice correct.

**What this unlocks in the daily report:**
- A 💼 YOUR HOLDINGS block: HOLD / TRIM / EXIT verdict per position, with
  reasons from fresh news and technicals
- Tax timing: "35d to long-term" — waiting can cut tax from 20.8% to 13%
- Concentration warnings when one position or sector dominates
- Exit alerts repeated for anything you actually own

Commands are read at every daily run and every 15 minutes via cron (the
`*/15` line the installer adds). Only messages from your own chat ID are
accepted; anything else is ignored. Data lives in `data/portfolio.db`,
which is a transaction ledger — positions are always derived with FIFO, so
history never drifts. Manual run: `python3 scripts/portfolio.py poll`.

## When something fails: run the doctor first

```bash
proot-distro login ubuntu          # if not already inside Ubuntu
cd ~/market-sentinel && bash scripts/doctor.sh
```
It checks every requirement and prints the exact fix for each ❌.

**The most common Android failures (why it "works on Mac but not the phone"):**
1. **Running in raw Termux instead of inside Ubuntu.** Termux's own Python
   can't install pandas/numpy from pip. Always `proot-distro login ubuntu`
   first — the doctor detects this and tells you.
2. **lxml build failure** during `pip install`:
   `apt install -y build-essential python3-dev libxml2-dev libxslt1-dev` then retry.
3. **SSL/DNS errors in proot**: `apt install -y ca-certificates`; if DNS is
   broken: `echo 'nameserver 8.8.8.8' > /etc/resolv.conf`.
4. **Cron job "does nothing"**: cron does not read `.bashrc`, so the venv
   was never activated (the run scripts now self-activate it — fixed), and
   `crond` must actually be running in Termux: `pgrep crond || crond`.
5. **MIUI killed Termux overnight**: re-check Autostart permission, battery
   "No restrictions", and lock Termux in Recents (Part 1 step 2).

## Running the weekly review any time

`bash scripts/run_weekly.sh` is safe on ANY day — it always covers the
trailing 7 days. And if a Sunday is ever missed (phone off, you forgot),
the next daily run detects it and runs the weekly automatically (catch-up
is built in via `data/.last_weekly`).

## Honest limits (read once)

- This is decision support, not SEBI-registered investment advice. Signals
  will be wrong regularly; the stop-loss and the scorecard exist precisely
  because of that. Never allocate money you can't afford to see drawn down.
- Free data (Yahoo/CoinGecko/RSS) can lag or gap; the pipeline degrades
  gracefully but garbage-in days can happen.
- The Termux+proot Claude Code setup is community-supported, not official;
  a CLI update may occasionally need a re-install (10 min).
- Groww's US catalog is limited — the report flags US names "verify on
  Groww" for a reason.
