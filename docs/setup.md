[← Back to README](../README.md)

# Complete setup

About 90 minutes end to end, done once. Work through the parts in order —
each one assumes the previous worked.

| Part                                             | What                          | Time      |
|--------------------------------------------------|-------------------------------|-----------|
| [1](#part-1--prepare-the-phone)                  | Prepare the Android phone     | 30 min    |
| [2](#part-2--linux-environment-with-claude-code) | Linux container + Claude Code | 30–45 min |
| [3](#part-3--install-the-pipeline)               | Install the pipeline          | 10 min    |
| [4](#part-4--telegram-bot)                       | Telegram bot                  | 10 min    |
| [5](#part-5--first-test-run)                     | First test run                | 15 min    |
| [6](#part-6--schedule-it)                        | Schedule it                   | 10 min    |
| [7](#part-7--encrypted-state-backup)             | Encrypted state backup        | 10 min    |

Running on a Mac or Linux laptop instead? Skip Parts 1 and 6, and read
[Operations](operations.md#running-on-a-laptop-as-a-reader-device) for the
reader/writer device roles before you push any state.

---

## Part 1 — Prepare the phone

Reference device: POCO M2 Reloaded. Any Android phone with 3GB+ RAM works.

**1. Install Termux from F-Droid.** Not the Play Store — that build is
abandoned and will fail. Get F-Droid from <https://f-droid.org>, then install
**Termux** and **Termux:Boot** from inside it.

**2. Tame MIUI**, or it will kill your 07:15 job:

- Settings → Apps → Manage apps → Termux → **Autostart: ON**
- Same screen → Battery saver → **No restrictions**
- Open Termux once, then in Recents pin/lock it (pull down on the card → lock
  icon)
- Settings → Battery → uncheck aggressive optimisations for Termux

**3. Keep it powered safely.** Phone plugged in, Wi-Fi on. Old batteries plus
24/7 charging deserve care — ideally use a smart plug on a schedule (charge
to ~80%, pause, resume), and remove the case to keep it cool.

**4. Allow background wake.** In Termux:

```bash
pkg update -y && pkg install -y termux-services cronie proot-distro
termux-wake-lock
```

**5. Survive reboots.** Open the Termux:Boot app once, then:

```bash
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/start.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
crond
EOF
chmod +x ~/.termux/boot/start.sh
```

Cron now restarts after a reboot.

---

## Part 2 — Linux environment with Claude Code

Claude Code supports macOS, Linux and Windows — not Android. So it runs
inside a small Ubuntu container via proot, which needs no root.

```bash
proot-distro install ubuntu
proot-distro login ubuntu
# --- everything below runs INSIDE Ubuntu ---
apt update && apt install -y curl git python3 python3-pip python3-venv nodejs npm tzdata
npm install -g @anthropic-ai/claude-code
claude --version
```

`tzdata` is worth installing: without it the US market calendar falls back to
a built-in daylight-saving rule. That fallback is tested against the timezone
database and matches it, but the real database is better.

**Log in on your Pro subscription.** This is what makes the project ₹0/month:

```bash
claude
# choose "Log in with Claude account", open the URL it prints in your phone
# browser, approve, then paste the code back.
```

> ⚠️ **Never set `ANTHROPIC_API_KEY`.** If that variable exists anywhere in
> the environment, Claude Code bills metered API usage instead of using your
> subscription. The self-test suite checks that no project code ever sets it,
> and `doctor.sh` confirms it is absent.

Two headless runs a day fit comfortably inside Pro limits.

---

## Part 3 — Install the pipeline

Still inside Ubuntu:

```bash
cd ~
# unzip or copy the project so it lands at ~/market-sentinel, then:
cd ~/market-sentinel
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/fetch_universe.py     # builds the NIFTY 500 + US lists
chmod +x scripts/*.sh cron/setup_cron.sh
```

Convenience for interactive use:

```bash
echo 'source ~/market-sentinel/.venv/bin/activate' >> ~/.bashrc
```

The run scripts activate the venv themselves, because cron does not read
`.bashrc`. This line is only for when *you* open a shell.

**Your personal values** (capital, tax slab, broker fees) go in a file that
never leaves the device, not in the tracked `config.yaml`:

```bash
cp config.local.example.yaml config.local.yaml
nano config.local.yaml        # capital.investable_inr, your slab, your broker
```

It is gitignored and deep-merged over `config.yaml` by every script. Why, and
which keys belong there: [Operations → Personal values](operations.md#personal-values-configlocalyaml).

**If `pip install` fails on lxml:**

```bash
apt install -y build-essential python3-dev libxml2-dev libxslt1-dev
pip install -r requirements.txt
```

---

## Part 4 — Telegram bot

1. In Telegram, message **@BotFather** → `/newbot` → pick a name → copy the
   **token**.
2. Press **Start** on your new bot. It cannot message you until you do.
3. Get your chat id: send the bot any message, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and read
   `"chat":{"id": ... }`.
4. In the project folder:

   ```bash
   cp .env.example .env && nano .env    # paste the token and chat id
   chmod 600 .env
   ```

5. Optional privacy: in BotFather, `/setjoingroups` → Disable.

Verify delivery before going further:

```bash
python3 scripts/send_telegram.py test
```

This names the exact fault if it fails, rather than failing silently.

> **`.env` must never be committed.** It is gitignored, but `.gitignore` does
> not untrack a file that was already committed. If you ever see
> `SECRET LEAK: .env is tracked by git` from the doctor, run
> `git rm --cached .env`, commit, **and rotate the token in @BotFather** —
> the old one is in the repository history.

---

## Part 5 — First test run

Run these in order and read the output of each.
```bash
python3 tests/run_tests.py     # 1. ~2 seconds. Expect every test to pass.
bash scripts/doctor.sh         # 2. every requirement, with exact fixes
python3 scripts/screener.py    # 3. ~5–10 min on the phone
python3 scripts/tracker.py export
bash scripts/run_daily.sh --force   # 4. full India run, end to end
```

**On step 1.** The suite covers the fee and tax arithmetic, FIFO lot
matching, the safety gates, the message renderer and the calendar. It needs
no network and never touches your real data. Both run scripts execute it
before anything expensive, so a broken script costs two seconds instead of a
ten-minute screen plus a Claude call. If it is not green, no report it
produces can be trusted.

Advisory warnings (`WARN`) are different from failures. They never block a
report; they ride along into your Telegram message under 🔧 SYSTEM HEALTH.

**On step 4.** `--force` skips the market-calendar check so you can test on a
weekend or holiday. Expect 10–20 minutes on phone hardware.

Then the US side:

```bash
python3 scripts/market_calendar.py us    # the next 10 US sessions, in IST
bash scripts/run_us.sh --force           # full US run, ignoring the clock
```

Detailed walkthroughs of what each run does and what to check:
**[Indian market run](run-india.md)** · **[US market run](run-us.md)**

---

## Part 6 — Schedule it

Cron must run in **Termux**, outside proot, and reach into Ubuntu. So exit
Ubuntu first (`exit`), then in Termux:

```bash
cat > ~/run_sentinel_daily.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && bash scripts/run_daily.sh"
EOF

cat > ~/run_sentinel_us.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && bash scripts/run_us.sh"
EOF

cat > ~/run_sentinel_weekly.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && bash scripts/run_weekly.sh"
EOF

cat > ~/run_sentinel_poll.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && python3 scripts/portfolio.py poll"
EOF

cat > ~/run_sentinel_listen.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
proot-distro login ubuntu -- bash -lc "cd ~/market-sentinel && python3 scripts/portfolio.py listen"
EOF

chmod +x ~/run_sentinel_*.sh
crontab -e
```

Add this (the phone's clock is already IST):

```cron
15 7  * * 1-5 ~/run_sentinel_daily.sh
30 17 * * 1-5 ~/run_sentinel_us.sh
30 18 * * 1-5 ~/run_sentinel_us.sh
0  9  * * 0   ~/run_sentinel_weekly.sh
*/15 7-23 * * * ~/run_sentinel_poll.sh
0  7  * * *   ~/run_sentinel_listen.sh
```

The `listen` line is optional: it makes [Sentinel Terminal](terminal.md)
commands answer in seconds instead of waiting for the next 15-minute poll.
`listen` runs only inside `terminal.listen_hours` (07:00 to 23:30 IST) and
then exits, so the cron line restarts it each morning. A lock file keeps it
and `poll` from reading Telegram at the same time (the poll line stays; it
skips while the listener holds the lock). Run it on the **phone only**: the
bot token is shared, and two devices polling the same bot lose messages.

To also start it after a phone reboot, install the **Termux:Boot** app, open
it once, and create the boot script:

```bash
mkdir -p ~/.termux/boot
cp ~/run_sentinel_listen.sh ~/.termux/boot/sentinel-listen.sh
chmod +x ~/.termux/boot/sentinel-listen.sh
```

A second `listen` (cron and boot both firing) exits at once with "another
update consumer holds the lock", which is the intended behaviour.

`/gp` sends a chart image when matplotlib is available. In proot Ubuntu:
`apt install python3-matplotlib` (it is deliberately not in
`requirements.txt`, which keeps the install small). Without it `/gp` replies
with the averages and levels as text.

**Both US lines are correct and intentional.** Only one runs per day. India
has no daylight saving and the US does, so the US open moves between 19:00
and 20:00 IST; a gate inside the run lets through only the slot that is
really ~90 minutes before the bell. The schedule therefore corrects itself in
March and November with no edit from you. Full explanation:
[US market run](run-us.md#why-two-cron-slots).

Then start cron and confirm it survives a reboot:

```bash
sv-enable crond    # or just: crond
pgrep crond        # should print a pid
```

Reboot the phone once and check `pgrep crond` again.

**If you are running inside Ubuntu rather than Termux** (a laptop, say), the
installer does it for you:

```bash
bash cron/setup_cron.sh
```

### Staying on the newest Claude model

`config.yaml` sets `model:` to a value that resolves to the newest release in
that family, and the Sunday job runs `claude update` to keep the CLI current.
When a whole new model family ships, upgrading is a one-line change in
`config.yaml`. The run scripts also carry a fallback chain, so an unavailable
model degrades to the next one instead of failing the run.

---

## Part 7 — Encrypted state backup

Code lives in git; **your data must too.** The phone holds the only copy of
your track record and your hand-typed ledger. If it dies, both are gone.

1. Create a **private** repo on GitHub. Private is not optional — this
   carries your holdings.

2. In the project folder:

   ```bash
   git init && git branch -M main
   git remote add origin git@github.com:<you>/market-sentinel.git
   ```

3. Choose a passphrase and add it to `.env`:

   ```
   STATE_PASSPHRASE=<a long random phrase stored somewhere else>
   ```

   > ⚠️ **Lose this and your portfolio backup is unrecoverable.** Put it in a
   > password manager *and* write it on paper. `.env` never syncs — that is
   > the point, and also the risk.

4. Mark this device's role:

   ```bash
   echo writer > data/device_role    # the phone: production, may push
   # echo reader > data/device_role  # a laptop: restore-only, never pushes
   ```

   The role also switches on **self-update**: from now on every run on the
   `writer` first pulls the latest code from `origin/main`, verifies it with
   the critical self-tests and rolls back if they fail
   ([Operations → Self-update](operations.md#self-update)). Until both the
   role and `STATE_PASSPHRASE` are set, the daily report carries a 🔧 SYSTEM
   HEALTH line saying your holdings are not backed up. The phone needs
   read access to the repo without a password prompt (an SSH deploy key, or
   the key you already use for `sync.sh push`).

5. First push:

   ```bash
   bash scripts/sync.sh push
   ```

After this, nothing to do — the run scripts push automatically, but only
after every step succeeds, so a failed run never commits half-written state.

Details, including how to pull real data onto a laptop for debugging:
[Operations → State sync](operations.md#state-sync).

---

## Setup complete — verify

```bash
bash scripts/doctor.sh
```

Everything should be ✅ except the scheduler line, which cannot be checked
from inside Ubuntu because cron lives in Termux. It prints a count of passed
and failed checks; aim for zero failures.

If anything is ❌, the fix is printed next to it. The common ones are in
[Operations → Troubleshooting](operations.md#troubleshooting).

---

## Next steps

1. **[Register your existing holdings](portfolio-and-tax.md#registering-trades)** —
   one `/buy` line per position, back-dated, so tax timing is correct.
2. **[Set your cash balance](portfolio-and-tax.md#the-wallet)** with
   `/deposit`, so the system knows what you can actually deploy.
3. **[Read your first report properly](reports.md)** — the blocks are dense
   and worth understanding once.
4. **[Read HARDENING.md](../HARDENING.md)** before you size up.

---

[← Back to README](../README.md) · [Indian market run →](run-india.md)
