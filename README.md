# Market Sentinel

A ₹0/month agentic pipeline that runs on an old Android phone (POCO M2
Reloaded). Every weekday before NSE opens it screens Indian equities, US
stocks and crypto majors, has Claude (on your existing Pro subscription) do
deep research — news, sentiment, rumours, valuation — and sends 0–5
decision-ready ideas to your Telegram. Every Sunday it sends an honest
scorecard of its own calls versus NIFTY 50, S&P 500 and Bitcoin, plus a
week-ahead calendar. You make and execute every decision manually.

```
07:15 cron ──> tests/run_tests.py (45 self-tests, fail fast)
          ──> screener.py (quant scan, free data)
          ──> lifecycle.py (past/present dossier per asset)
          ──> claude -p (deep research on your Pro plan)
          ──> costs.py + plan.py (fees, tax, sizing — all arithmetic)
          ──> tracker.py (log calls, judge old calls vs real prices)
          ──> send_telegram.py ──> 📱 your Telegram, ~08:00 IST
```

The split is deliberate: **the model researches and judges, Python computes
and enforces.** Every rupee figure, every gate, every tax calculation is
deterministic code with tests behind it — a prompt cannot be relied on to do
arithmetic, and a validator cannot be argued with.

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
python3 tests/run_tests.py                  # 2 seconds — do this FIRST
python3 scripts/screener.py                 # ~5–10 min on the phone
python3 scripts/tracker.py export
bash scripts/run_daily.sh                   # full end-to-end dry run
```
`tests/run_tests.py` checks the fee and tax arithmetic, the FIFO lot
matching, the safety gates and the message renderer. It needs no network and
never touches your real data. **Both run scripts execute it before anything
else**, so a broken script fails in two seconds instead of after a ten-minute
screen and an LLM call. If it is not green, no report it produces can be
trusted — see `HARDENING.md`.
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
/wallet                               cash balance + tax position this FY
/deposit 25000                        set/top up your cash balance
/withdraw 5000
/fx                                   USD/INR rate used for US trades
/fx 88.50                             stamp an exact TTBR rate (see below)
/help
```

**US trades and the exchange rate.** A US price is a dollar price, so every
rupee figure — cost basis, gain, tax, wallet — depends on the rate used.
Indian tax law values a foreign-share transaction at the **SBI TTBR of the
last day of the month preceding the trade**, not the spot rate. Set it with
`/fx 88.50` *before* registering a US trade and the rate is stamped on that
transaction permanently, so your cost basis stays reconcilable with your ITR
years later. Without it the system uses live spot, which is close but not the
legal figure.

If you register a ticker the system cannot find in either universe, it says
so on the confirmation rather than quietly assuming NSE — guessing the wrong
market would change the asset class, the long-term holding period (365 vs
730 days), the tax rate and the FX treatment all at once.

Import an existing portfolio by sending one `/buy` line per holding with its
original purchase date — back-dating makes the tax-timing advice correct.

**Verifying a registration actually landed:**
```bash
python3 scripts/portfolio.py poll     # read messages you sent the bot
python3 scripts/portfolio.py check    # full ledger diagnostic
```
`check` prints every transaction with its ID and registration timestamp, the
FIFO-derived positions, days held, days to long-term, and — most importantly
— whether a live price resolves for each ticker. A holding whose price does
not resolve cannot be tracked for P&L or stops, so fix those immediately.

Note: the bot only reads your messages when `poll` runs (every 15 min via
cron, and at each daily run). If cron is not installed on that machine,
nothing is registered until you run `poll` manually. Telegram only retains
unread updates for about 24 hours, so poll within a day of sending.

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

## Attribution — whose picks are actually losing?

`scripts/attribution.py report` runs every Sunday and answers three
questions that impressions alone cannot:

1. **Follow-through** — what share of your real money sits in names the
   system actually recommended. If that share is low, the system's scorecard
   and your P&L are measuring different things and cannot be compared.
2. **Attribution** — your profit and loss split between positions that came
   from a system call and positions you picked yourself.
3. **Entry timing** — for every triggered call, the maximum adverse
   excursion: how far underwater it went before recovering, plus the share
   that closed red on day one. Roughly 50% red on day one is chance; well
   above that means entries are genuinely early rather than merely feeling
   that way.

Output lands in `out/attribution.json` and a 🔬 block in the weekly review.

## Foreign-asset compliance (Schedule FA)

`scripts/compliance.py` exists because holding any foreign share creates an
annual ITR obligation that is easy to get wrong in three specific ways:

- **Schedule FA runs on the CALENDAR year** (1 Jan to 31 Dec), while the
  rest of your return runs on the financial year.
- **It wants the PEAK value** during that calendar year, not just the
  closing value. Peak cannot be reconstructed afterwards unless something
  recorded it daily — which the daily run now does automatically.
- **Disclosure is mandatory regardless of size.** The Finance (No. 2) Act
  2024 raised the penalty threshold to Rs 20 lakh aggregate, so a small
  holding is unlikely to attract the Rs 10 lakh Black Money Act penalty,
  but that is penalty relief, not a reporting exemption. Schedule FA also
  requires ITR-2 or ITR-3; ITR-1 and ITR-4 cannot carry it.

```bash
python3 scripts/compliance.py status      # obligations, peak values, LRS headroom
python3 scripts/compliance.py report 2026 # Schedule FA figures for one year
python3 scripts/compliance.py remit 50000 560 "INDmoney funding"
```

The compliance database is encrypted and backed up with the rest of your
state, because peak-value history is irreplaceable. Figures use a market
USD/INR rate; official filing needs the SBI TT buying rate on each date.
Not tax advice — confirm with a CA.

## International diversification

`scripts/intl.py` answers one question properly: what is the cheapest and
safest way for YOU, at YOUR capital, to own global equity. It runs in both
the daily and weekly jobs and writes `out/intl.json`.

```bash
python3 scripts/intl.py routes 50000   # all-in cost of every route
python3 scripts/intl.py premium        # live ETF premium vs NAV
```

**The premium trap this exists to prevent.** SEBI caps the mutual fund
industry at $7bn of overseas investment, and $1bn specifically for overseas
ETFs. Both have been full since 2022, so fund houses cannot create new ETF
units to meet demand. India-listed global ETFs therefore trade ABOVE the
value of what they hold — commonly 15-20%, and one was reported at 235% in
September 2026. That premium is a potential loss, not a fee: buy at +18% and
you lose about 15% when it normalises, even if Nasdaq rises.

The module fetches official NAVs from AMFI's daily file, compares them with
live market prices, and the analyst is forbidden from recommending any
India-listed international ETF trading above the configured premium cap. When
a premium does normalise, the daily report flags it as a buy window.

**Why the answer changes with size.** Some routes carry flat costs:

| Amount | FoF | India ETF | Direct US (LRS) |
|---|---|---|---|
| ₹3,900 | 1.0% | 18.7% | 26.4% |
| ₹50,000 | 1.0% | 18.7% | 2.8% |
| ₹5,00,000 | 1.0% | 18.6% | 1.0% |

A ₹1,000 wire fee is 26% of ₹3,900 and 0.2% of ₹5,00,000. GIFT City funds
need about ₹4.3 lakh (USD 5,000) minimum, so they simply do not exist as an
option below that.

**Tax (verified Oct 2026, recheck after each Budget).** International funds
and foreign stocks are both long-term after 24 months at 12.5%, and taxed at
your slab rate if sold sooner. TCS on LRS is a flat 2% above ₹10 lakh a year
and is creditable against your tax, not an extra cost. Direct foreign holdings
also require Schedule FA disclosure in your ITR every year, and US estate tax
applies above $60,000 of US-situated assets — neither applies to the domestic
fund route. All rates live in `config.yaml` under `intl.rates`.

## IPO analysis

Runs inside the daily job whenever a mainboard IPO is open or opens within
three days. Claude researches each issue; `scripts/ipo.py` then does the
arithmetic that must not be left to a language model.

**What Claude researches** — fresh-issue vs offer-for-sale split (money into
the business, or promoters cashing out), three-year revenue and profit trend,
debt and RoE, P/E at the upper band against named listed peers, use of
proceeds, promoter holding after the issue, anchor-investor quality,
QIB/HNI/retail subscription, and red flags such as a recent pre-IPO placement
at a much lower price.

**What Python computes** — lot cost against YOUR capital, whether it breaches
your concentration cap, retail allotment probability from the subscription
ratio, listing gain after brokerage/STT/DP charges and 20.8% STCG, expected
value (allotment odds × net gain), and sanity checks on every reported number.

**The affordability gate is absolute.** An excellent IPO whose lot exceeds
your concentration cap is reported as NOT SIZEABLE FOR YOU, with the analysis
kept for learning. Quality never overrides position sizing.

**On GMP (grey market premium):** it is unofficial, unregulated and routinely
manipulated by operators who profit from driving subscription. The system
reports it as one weak sentiment input with its source, converts it to a
net-of-tax figure so the real number is visible, and is explicitly forbidden
from using it to justify a verdict on its own.

Commands: `python3 scripts/ipo.py check` shows what lot size your capital can
actually take. Verdicts are appended to `data/ipo_log.jsonl` so listing
outcomes can later be checked against what was said at the time.

## Money in, money out — every figure after tax and fees

`scripts/plan.py` owns all the arithmetic. The analyst never computes a
number; it researches and judges, and Python does the sums. Every idea card
therefore carries the only figures that actually matter:

```
💸 If you put in ₹8,000: fees ₹19 → ₹7,981 invested = 5.6204 units
   breakeven ₹1,423.40
│  At target: gross ₹8,993 − fees ₹45 − tax ₹0 = ₹8,948 back
   (profit ₹+948, +11.9%)
```

Note the breakeven sits **above** your entry price. Fees are sunk on day one,
so a position needs to rise before it is level — at a ₹3,000 ticket that is
over 1%, which is why the system prefers fewer, larger, longer-held
positions.

Plan any trade before placing it:

```bash
python3 scripts/plan.py buy  RELIANCE.NS 10000           # what gets deployed
python3 scripts/plan.py sell RELIANCE.NS 18 1650         # what lands back
python3 scripts/plan.py taxbook                          # the FY so far
```

A sell plan walks your **actual FIFO lots**, splits the gain into short and
long term per lot, and prices the tax **marginally** — what this sale adds to
your year, given what you have already realised. A flat per-trade rate would
be wrong whenever an allowance or a carried loss is in play.

What the engine knows:

- **₹1.25 lakh Sec 112A allowance** per financial year — and that it applies
  to Indian listed equity **only**. Not foreign shares (Sec 112, no
  allowance), not gold/silver ETFs (not equity-oriented), not crypto.
  *This was missing before v3.5, so earlier reports overstated your tax.*
- **Set-off order as the Act writes it**: short-term losses against
  short-term gains first, then long-term; long-term losses against long-term
  only; eight-year carry-forward tracked.
- **Crypto stands alone**: 31.2% flat, 1% TDS on sale, and a loss offsets
  **nothing** — not other coins, not equity, with no carry-forward. The
  report shows the lost amount explicitly, because that number is the best
  argument against trading crypto actively.
- **Holding periods that differ**: 365 days for Indian equity, 730 for
  foreign shares and non-equity ETFs.
- **Wait-for-long-term advice**, but only when it is material: if waiting N
  more days meaningfully cuts the bill, the card says so with the rupee
  saving. It will not nag you about ₹20 of tax while a thesis breaks.

**Wallet.** `/deposit 25000` sets your cash, and every registered buy and
sell moves it automatically, fees included. The daily header then shows what
you can actually deploy, and an idea you cannot afford is marked rather than
silently recommended. A negative balance shows as negative — it never clamps
to zero, because a wrong wallet is worse than an obviously broken one.

Rates live in `config.yaml` under `costs:`, so a Budget change is a config
edit, not a code change. **This is not tax advice** — verify with your CA,
particularly commodity-fund taxation, which has changed in recent budgets.

## Past · Present · Future — the investment lens

A chart setup is a reason to act this week. It is not a reason to own a
business. `scripts/lifecycle.py` builds a dossier for every asset the analyst
will judge, so an invest idea has to survive three questions before it
reaches your phone.

```bash
python3 scripts/lifecycle.py build        # runs automatically in both jobs
python3 scripts/lifecycle.py show         # ranked table, durability + flags
python3 scripts/lifecycle.py one INFY.NS  # full dossier for one asset
```

**PAST** — revenue and profit trajectory across the statement years,
operating-margin direction, loss-making years, worst peak-to-trough drawdown
and how many months it took to recover, calendar-year returns. It also flags
the case where profit more than doubles on flat revenue, which is usually a
one-off (asset sale, tax writeback) and makes any PE built on it fiction.

**PRESENT** — valuation against the asset's **own** 5-year median, not just
the sector, because "PE 28" decides nothing while "PE 28 against its own
median of 17" decides a lot. Plus P/B, ROE, debt direction, interest
coverage, distance from the 52-week high, and a sector PE median computed
across your universe.

**FUTURE** — the dossier supplies only forward *facts* (next earnings date,
consensus target and spread, implied EPS growth). Order book, capex,
guidance and competitive position are researched by the analyst with sources,
and it must state the one thing that must go right and the one thing that
breaks it.

**Durability** is a 0–100 score from eight named components — growth, margin
trend, profit consistency, leverage, interest cover, ROE, valuation versus
its own history, drawdown behaviour. Every component is shown, so you can
disagree with any of them. It is a checklist, not a forecast, and an asset
with too little data scores `unknown` rather than quietly passing.

The analyst must say whether it **agrees** with the computed grade, and your
idea card shows both views — including when they conflict. It must also
address every flag the dossier raised. An unaddressed flag is missing
research, and you are spending real money.

Drawdown history feeds the sizing advice directly. This matters more than it
sounds: a holder who panics at −30% on a stock that routinely falls 50%
loses money on a correct thesis.

**Sunday deep dive.** One holding per week, rotated by rupee value and
staleness, gets the full treatment: did management do what they said three
years ago, where does earnings power come from today, what lands next — and
a verdict with a *sell condition you can check in three months without
re-reading the report*. A deep dive that always ends in HOLD is one that is
not being done.

## Risk X-ray (Aladdin-style analytics)

`scripts/risk.py analyse` measures what your portfolio is *actually* exposed
to, rather than what you think you bought. It runs automatically in the
daily and weekly jobs and writes `out/risk.json`.

What it computes, all from free data:
- **Effective bets** — 4 positions with correlated holdings may be 2.5 real
  bets. Correlated pairs are listed explicitly.
- **Risk contribution vs capital weight** — the key insight: a position at
  30% of capital can be 58% of your volatility. Flagged when risk/weight > 1.25.
- **Factor decomposition** — regresses the book against gold, silver, crude,
  NIFTY, S&P, USD/INR and US 10y, then reports which factor drives your risk
  and with what beta, plus the model's R².
- **Stress tests** — hot CPI, dovish surprise, oil shock, India selloff,
  risk-off — each as a % and rupee move.
- **Daily VaR (95%/99%)** and the worst single day of the past year.

This is exposure analysis, not forecasting. It will not improve stock
selection; it makes the bet you are already running legible, which matters
most when a book is concentrated.

## State sync — your data outliving the device

Code lives in git; **your data must too**. The phone holds the only copy of
your track record and your hand-typed portfolio ledger. If it dies, both are
gone. This sets up a private GitHub repo as backup, time machine, and the
way you get real data onto the laptop for debugging.

### One-time setup

1. Create a **private** repo on GitHub (private is not optional — this
   carries your holdings).
2. In the project folder:
   ```bash
   git init && git branch -M main
   git remote add origin git@github.com:<you>/market-sentinel.git
   ```
3. Choose a passphrase and add it to `.env`:
   ```
   STATE_PASSPHRASE=a-long-random-passphrase-you-store-elsewhere
   ```
   ⚠️ **Lose this and your portfolio backup is unrecoverable.** Put it in a
   password manager *and* write it on paper. `.env` is gitignored and never
   syncs — that is the point, and also the risk.
4. Mark each device's role:
   ```bash
   echo writer > data/device_role    # the phone — production, may push
   echo reader > data/device_role    # your Mac — restore-only, never pushes
   ```
5. First push: `bash scripts/sync.sh push`

### Daily use

Nothing to do. `run_daily.sh` and `run_weekly.sh` call `sync.sh push` **only
after every step succeeds**, so a failed run never commits half-written
state. The Sunday run additionally sends the encrypted dumps to your
Telegram as files — a third copy you can reach from any device.

### Debugging on the laptop with real data

```bash
git clone git@github.com:<you>/market-sentinel.git && cd market-sentinel
cp .env.example .env        # add your token + the SAME passphrase
echo reader > data/device_role
bash scripts/sync.sh pull   # fetch + rebuild the databases
python3 scripts/state.py status
```
You now have the phone's exact data. To reproduce a specific day:
`git checkout <commit> -- state/ && python3 scripts/state.py restore --force`

### What is synced, and what never is

| Synced (`state/`) | Never synced |
|---|---|
| `calls.sql` — track record, plain text so git can diff it | `.env` (token, passphrase) |
| `portfolio.sql.enc` — holdings, AES-256 encrypted | `data/*.db` (live SQLite; copying mid-write corrupts it) |
| `lessons.md` — the learning file | `out/`, universes, logs (all regenerable) |

### Safety rails built in

- **Split-brain:** only a `writer` device pushes. The laptop dumps locally
  and stops, so it can never overwrite the phone's history.
- **Clobber guard:** `restore` refuses to replace a database that has *more*
  rows than the dump, and backs up the existing file first. `--force`
  overrides, deliberately.
- **Offline:** a failed push leaves data safe locally and retries next run.

## When something fails: run the doctor first

```bash
proot-distro login ubuntu          # if not already inside Ubuntu
cd ~/market-sentinel && bash scripts/doctor.sh
```
It checks every requirement and prints the exact fix for each ❌.

**"The run says done but no Telegram message arrived":**
```bash
python3 scripts/send_telegram.py test      # proves delivery, names the fault
grep -i telegram out/run_$(date +%F).log   # the real API error
python3 scripts/send_telegram.py resend    # re-deliver the last report
```
Delivery failures now exit non-zero and print the Telegram API response, so
a run can never claim success while the message silently vanished.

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
- **The tax engine is defensible, not authoritative.** It implements the
  rates in `config.yaml` and the set-off rules of the Act as of FY 2026-27.
  Rates change every Budget, commodity-fund treatment has changed recently,
  and your slab is yours. Verify with your CA before filing.
- **The predictions are still not good enough to allocate against.** All-time
  41.2% hit rate, +0.02R, and 69.3% of calls close red on day one. The
  engineering is sound; the edge is unproven. `HARDENING.md` says exactly
  what is wrong and what to fix next — read it before you increase size.
